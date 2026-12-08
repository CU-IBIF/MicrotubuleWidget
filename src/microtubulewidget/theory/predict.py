"""Predicted microtubule widths from PSFWidget's theoretical PSF (THE-01, THE-02).

A microtubule is a line: its image across the filament is the PSF integrated
along the filament, the *line-spread function* (LSF), blurred by the
labelled tube's cross-section. Here:

1. PSFWidget's theoretical PSF of the channel (its scalar or vectorial
   model, with the pinhole, :func:`psfwidget.theory.psf3d.theoretical_psf`)
   is rendered on a fine isotropic lateral grid;
2. summed along x, giving the LSF in the (z, y) cross-section plane;
3. convolved with the tube's annular cross-section (fluorophores uniform
   between the inner and outer radius, :class:`TubeModel`);
4. the lateral and axial FWHM are read through the maximum.

For resolution-enhanced modes (Airyscan, NSPARC, Live-SR) PSFWidget gives
image-scanning (ISM) widths but no ISM PSF image. The prediction then takes
the ISM PSF widths, scales them by the LSF/PSF ratio of the rendered base
model, and convolves a Gaussian LSF of that width with the tube; the model
name says so. Neither model describes deconvolution or vendor processing
(THE-02): processed data are compared with the optical prediction.

The LSF of a confocal PSF is narrower laterally than the PSF (the line
integral weights the narrow core) and wider axially (out-of-focus light
along the line adds up); for NA 1.4, 488/515 nm, 1 AU: PSF 176 × 397 nm,
LSF 168 × 424 nm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray
from scipy import interpolate

from microtubulewidget.theory.tube import (
    TubeModel,
    convolved_fwhm_nm,
    expected_width_um,
    profile_fwhm,
)

if TYPE_CHECKING:
    from psfwidget.theory import Theory

LATERAL_STEPS_PER_FWHM = 9.0
AXIAL_STEPS_PER_FWHM = 16.0
LATERAL_HALF_EXTENT_FWHM = 8.5
AXIAL_HALF_EXTENT_FWHM = 2.5
_TUBE_RINGS = 12
_TUBE_SECTORS = 48


@dataclass(frozen=True)
class Profile:
    """A predicted profile through the maximum, normalised to a peak of 1."""

    position_um: NDArray[np.float64]
    value: NDArray[np.float64]


@dataclass(frozen=True)
class Prediction:
    """Predicted widths of the labelled microtubule for one channel (THE-01)."""

    lateral_nm: float
    axial_nm: float
    model: str
    """``"<PSFWidget model>; LSF ⊗ tube"`` or ``"ISM (Gaussian LSF) ⊗ tube"``."""
    psf_lateral_nm: float
    psf_axial_nm: float
    lsf_lateral_nm: float
    lsf_axial_nm: float
    tube: TubeModel
    lateral_profile: Profile = field(repr=False)
    axial_profile: Profile = field(repr=False)
    notes: tuple[str, ...] = ()

    def ratios(self, lateral_nm: float, axial_nm: float) -> tuple[float, float]:
        """Measured / predicted, lateral and axial (THE-02)."""
        return (lateral_nm / self.lateral_nm, axial_nm / self.axial_nm)

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "lateral_nm": self.lateral_nm,
            "axial_nm": self.axial_nm,
            "model": self.model,
            "psf_lateral_nm": self.psf_lateral_nm,
            "psf_axial_nm": self.psf_axial_nm,
            "lsf_lateral_nm": self.lsf_lateral_nm,
            "lsf_axial_nm": self.lsf_axial_nm,
            "tube_inner_nm": self.tube.inner_nm,
            "tube_outer_nm": self.tube.outer_nm,
            "notes": list(self.notes),
        }


def _tube_points(tube: TubeModel) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Points (z, y) in µm with equal area weights covering the tube's annulus."""
    r1, r2 = tube.inner_nm / 1000.0, tube.outer_nm / 1000.0
    # Equal-area rings: r² uniformly spaced between r1² and r2².
    edges = np.sqrt(np.linspace(r1 * r1, r2 * r2, _TUBE_RINGS + 1))
    radius = 0.5 * (edges[:-1] + edges[1:])
    angle = (np.arange(_TUBE_SECTORS) + 0.5) * 2.0 * math.pi / _TUBE_SECTORS
    rr, aa = np.meshgrid(radius, angle, indexing="ij")
    return (rr * np.sin(aa)).ravel(), (rr * np.cos(aa)).ravel()


def _render_lsf(
    theory: Theory,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64], float, float]:
    """Return ``z``, ``y`` (µm), the LSF ``(z, y)``, and the PSF FWHM (lateral, axial) in µm."""
    from psfwidget.theory.psf3d import theoretical_psf

    lateral, axial = theory.lateral_um, theory.axial_um
    dl = lateral / LATERAL_STEPS_PER_FWHM
    dz = axial / AXIAL_STEPS_PER_FWHM
    ny = 2 * math.ceil(LATERAL_HALF_EXTENT_FWHM * LATERAL_STEPS_PER_FWHM) + 1
    nz = 2 * math.ceil(AXIAL_HALF_EXTENT_FWHM * AXIAL_STEPS_PER_FWHM) + 1
    psf = theoretical_psf(theory, (dz, dl, dl), (nz, ny, ny), oversample=1)
    y = np.asarray((np.arange(ny) - ny // 2) * dl, dtype=np.float64)
    z = np.asarray((np.arange(nz) - nz // 2) * dz, dtype=np.float64)
    centre = ny // 2
    iz = int(np.argmax(psf[:, centre, centre]))
    psf_lateral = profile_fwhm(y, psf[iz, :, centre])
    psf_axial = profile_fwhm(z, psf[:, centre, centre])
    lsf = psf.sum(axis=2)
    return z, y, np.asarray(lsf / lsf.max(), dtype=np.float64), psf_lateral, psf_axial


def _with_tube(
    z: NDArray[np.float64], y: NDArray[np.float64], lsf: NDArray[np.float64], tube: TubeModel
) -> NDArray[np.float64]:
    """Convolve the LSF ``(z, y)`` with the tube's annular cross-section."""
    spline = interpolate.RectBivariateSpline(z, y, lsf, kx=3, ky=3)
    tz, ty = _tube_points(tube)
    total = np.zeros_like(lsf)
    for dz, dy in zip(tz, ty, strict=True):
        total += spline(z - dz, y - dy, grid=True)
    return np.asarray(total / total.max(), dtype=np.float64)


def _profiles(
    z: NDArray[np.float64], y: NDArray[np.float64], image: NDArray[np.float64]
) -> tuple[Profile, Profile]:
    iz, iy = np.unravel_index(int(np.argmax(image)), image.shape)
    lateral = image[iz, :] / image[iz, :].max()
    axial = image[:, iy] / image[:, iy].max()
    return Profile(y, lateral), Profile(z - z[iz], axial)


def _gaussian_profile(fwhm_nm: float, tube: TubeModel) -> Profile:
    sigma = fwhm_nm / 1000.0 / (2.0 * math.sqrt(2.0 * math.log(2.0)))
    x = np.linspace(-4 * sigma - tube.outer_nm / 1000, 4 * sigma + tube.outer_nm / 1000, 401)
    u = np.linspace(-tube.outer_nm, tube.outer_nm, 801) / 1000.0
    weights = tube.projected(u * 1000.0)
    blurred = np.exp(-0.5 * ((x[:, None] - u[None, :]) / sigma) ** 2) @ weights
    return Profile(x, blurred / blurred.max())


def predict_width(theory: Theory, tube: TubeModel | None = None) -> Prediction:
    """Return the predicted microtubule width for a PSFWidget theory (THE-01)."""
    tube = tube or TubeModel()
    z, y, lsf, psf_lateral, psf_axial = _render_lsf(theory)
    lsf_lateral = profile_fwhm(y, lsf[int(np.argmax(lsf.max(axis=1)))])
    lsf_axial = profile_fwhm(z, lsf[:, int(np.argmax(lsf.max(axis=0)))])
    notes = list(theory.notes)
    if theory.ism_lateral_um is not None and theory.ism_axial_um is not None:
        # ISM: scale the ISM PSF widths by this model's LSF/PSF ratios.
        ism_lsf = (
            theory.ism_lateral_um * lsf_lateral / psf_lateral,
            theory.ism_axial_um * lsf_axial / psf_axial,
        )
        lateral_nm = convolved_fwhm_nm(1000.0 * ism_lsf[0], tube)
        axial_nm = convolved_fwhm_nm(1000.0 * ism_lsf[1], tube)
        notes.append(
            "resolution-enhanced mode: image-scanning PSF widths, scaled to line-spread "
            "widths by the base model's LSF/PSF ratios, Gaussian LSF ⊗ tube"
        )
        return Prediction(
            lateral_nm=lateral_nm,
            axial_nm=axial_nm,
            model="ISM (Gaussian LSF) ⊗ tube",
            psf_lateral_nm=1000.0 * theory.ism_lateral_um,
            psf_axial_nm=1000.0 * theory.ism_axial_um,
            lsf_lateral_nm=1000.0 * ism_lsf[0],
            lsf_axial_nm=1000.0 * ism_lsf[1],
            tube=tube,
            lateral_profile=_gaussian_profile(1000.0 * ism_lsf[0], tube),
            axial_profile=_gaussian_profile(1000.0 * ism_lsf[1], tube),
            notes=tuple(notes),
        )
    image = _with_tube(z, y, lsf, tube)
    lateral_profile, axial_profile = _profiles(z, y, image)
    return Prediction(
        lateral_nm=1000.0 * profile_fwhm(lateral_profile.position_um, lateral_profile.value),
        axial_nm=1000.0 * profile_fwhm(axial_profile.position_um, axial_profile.value),
        model=f"{theory.model}; LSF ⊗ tube",
        psf_lateral_nm=1000.0 * psf_lateral,
        psf_axial_nm=1000.0 * psf_axial,
        lsf_lateral_nm=1000.0 * lsf_lateral,
        lsf_axial_nm=1000.0 * lsf_axial,
        tube=tube,
        lateral_profile=lateral_profile,
        axial_profile=axial_profile,
        notes=tuple(notes),
    )


def gaussian_prediction(
    psf_axial_um: float, psf_lateral_um: float, tube: TubeModel | None = None, model: str = ""
) -> Prediction:
    """Predicted width for a Gaussian PSF of the given FWHM (e.g. a bead's, THE-03).

    For a Gaussian PSF the LSF has the PSF's width.
    """
    tube = tube or TubeModel()
    axial, lateral = expected_width_um(psf_axial_um, psf_lateral_um, tube)
    return Prediction(
        lateral_nm=1000.0 * lateral,
        axial_nm=1000.0 * axial,
        model=model or "Gaussian PSF ⊗ tube",
        psf_lateral_nm=1000.0 * psf_lateral_um,
        psf_axial_nm=1000.0 * psf_axial_um,
        lsf_lateral_nm=1000.0 * psf_lateral_um,
        lsf_axial_nm=1000.0 * psf_axial_um,
        tube=tube,
        lateral_profile=_gaussian_profile(1000.0 * psf_lateral_um, tube),
        axial_profile=_gaussian_profile(1000.0 * psf_axial_um, tube),
    )


PROCESSED_NOTE = (
    "the prediction describes the optical PSF, not the processed image "
    "(deconvolution or vendor SR processing) (THE-02)"
)


__all__ = [
    "PROCESSED_NOTE",
    "Prediction",
    "Profile",
    "gaussian_prediction",
    "predict_width",
]
