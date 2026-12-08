"""The labelled microtubule as an object of finite size (MET-08; METHOD.md §2).

An immunolabelled microtubule is modelled as fluorophores spread uniformly
over a cylindrical shell (the area between two radii in the cross-section).
Seen from the side, the shell projects to the profile

    p(x) ∝ √(r₂² − x²) − √(max(r₁² − x², 0)),   |x| < r₂.

The image across the microtubule is the line-spread function (LSF)
convolved with p. For a Gaussian LSF the width of that convolution is
computed here numerically; :func:`corrected_fwhm_nm` inverts it, in the
quadrature approximation, to estimate the LSF width from a measured width.

Lengths are in nanometres.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

FWHM_PER_SIGMA = 2.0 * math.sqrt(2.0 * math.log(2.0))
"""Ratio of the full width at half maximum of a Gaussian to its standard deviation."""

_SAMPLES_PER_FEATURE = 400
_TUBE_SAMPLES = 2000


@dataclass(frozen=True)
class TubeModel:
    """Fluorophores uniform in a cylindrical shell.

    The default (12.5 nm inner, 30 nm outer radius) represents a 25 nm
    microtubule decorated with a primary and a secondary antibody, about
    60 nm across (Weber et al., 1978).
    """

    inner_nm: float = 12.5
    outer_nm: float = 30.0

    def __post_init__(self) -> None:
        if not 0 <= self.inner_nm < self.outer_nm:
            raise ValueError(
                "tube radii must satisfy 0 <= inner < outer, got "
                f"inner={self.inner_nm:g} nm, outer={self.outer_nm:g} nm"
            )

    def projected(self, x_nm: ArrayLike) -> NDArray[np.float64]:
        """Return the projected profile at ``x_nm``, normalised to unit area."""
        r1, r2 = self.inner_nm, self.outer_nm
        x2 = np.square(np.asarray(x_nm, dtype=np.float64))
        outer = np.sqrt(np.clip(r2 * r2 - x2, 0.0, None))
        inner = np.sqrt(np.clip(r1 * r1 - x2, 0.0, None))
        area = math.pi * (r2 * r2 - r1 * r1)
        return np.asarray(2.0 * (outer - inner) / area, dtype=np.float64)

    @property
    def sigma_nm(self) -> float:
        """Standard deviation of the projected profile, √((r₁² + r₂²) / 4)."""
        return math.sqrt((self.inner_nm**2 + self.outer_nm**2) / 4.0)

    @property
    def equivalent_fwhm_nm(self) -> float:
        """FWHM of the Gaussian with the projected profile's variance."""
        return FWHM_PER_SIGMA * self.sigma_nm

    @property
    def fwhm_nm(self) -> float:
        """FWHM of the projected profile itself (no blur)."""
        step = self.outer_nm / _SAMPLES_PER_FEATURE
        x = np.arange(-self.outer_nm - 2 * step, self.outer_nm + 2 * step + step / 2, step)
        return profile_fwhm(x, self.projected(x))


def profile_fwhm(x: ArrayLike, profile: ArrayLike) -> float:
    """Return the FWHM of a single-peaked profile by linear interpolation.

    The half-maximum crossings nearest the peak on each side are used.

    Raises
    ------
    ValueError
        If the profile does not fall below half its maximum on both sides.
    """
    y = np.asarray(profile, dtype=np.float64)
    xs = np.asarray(x, dtype=np.float64)
    peak = int(np.argmax(y))
    half = y[peak] / 2.0
    below_left = np.flatnonzero(y[:peak] < half)
    below_right = np.flatnonzero(y[peak:] < half)
    if half <= 0 or below_left.size == 0 or below_right.size == 0:
        raise ValueError("profile does not fall below half maximum on both sides")
    i = below_left[-1]
    j = peak + below_right[0]
    left = xs[i] + (half - y[i]) * (xs[i + 1] - xs[i]) / (y[i + 1] - y[i])
    right = xs[j - 1] + (half - y[j - 1]) * (xs[j] - xs[j - 1]) / (y[j] - y[j - 1])
    return float(right - left)


def convolved_fwhm_nm(lsf_fwhm_nm: float, tube: TubeModel | None = None) -> float:
    """Return the FWHM of a Gaussian line-spread function convolved with the tube.

    This is the width a microtubule should have in an image whose line-spread
    function is a Gaussian of FWHM ``lsf_fwhm_nm``; it is the ground truth of
    the synthetic fields (:mod:`microtubulewidget.synthetic`).

    Parameters
    ----------
    lsf_fwhm_nm
        FWHM of the Gaussian line-spread function.
    tube
        Labelled-microtubule model; :class:`TubeModel` defaults if omitted.
    """
    if lsf_fwhm_nm <= 0:
        raise ValueError(f"line-spread FWHM must be positive, got {lsf_fwhm_nm:g} nm")
    tube = tube or TubeModel()
    sigma = lsf_fwhm_nm / FWHM_PER_SIGMA
    # Sum over the tube's support only (midpoints of _TUBE_SAMPLES cells), so
    # the cost does not depend on how small the tube is relative to the LSF.
    du = 2.0 * tube.outer_nm / _TUBE_SAMPLES
    u = -tube.outer_nm + du * (np.arange(_TUBE_SAMPLES) + 0.5)
    weights = tube.projected(u) * du
    step = sigma / _SAMPLES_PER_FEATURE
    count = math.ceil((4.0 * sigma + tube.outer_nm) / step)
    x = np.arange(-count, count + 1, dtype=np.float64) * step
    blurred = np.exp(-0.5 * ((x[:, None] - u[None, :]) / sigma) ** 2) @ weights
    return profile_fwhm(x, blurred)


def corrected_fwhm_nm(measured_fwhm_nm: float, tube: TubeModel | None = None) -> float:
    """Estimate the line-spread FWHM from a measured width (quadrature, MET-08).

    ``√(w² − w_tube²)``, with ``w_tube`` the tube's equivalent Gaussian FWHM.
    Returns ``nan`` when the measured width is not larger than ``w_tube``.
    """
    tube = tube or TubeModel()
    excess = measured_fwhm_nm**2 - tube.equivalent_fwhm_nm**2
    return math.sqrt(excess) if excess > 0 else math.nan


def expected_width_um(
    psf_axial_um: float, psf_lateral_um: float, tube: TubeModel | None = None
) -> tuple[float, float]:
    """Return the expected microtubule width ``(axial, lateral)`` in µm for a PSF.

    The line-spread function of a Gaussian PSF has the PSF's FWHM; each is
    convolved with the projected tube. This sets the analysis scales; the full
    prediction from PSFWidget's theory (THE-01) replaces it in M3.
    """
    tube = tube or TubeModel()
    return (
        convolved_fwhm_nm(psf_axial_um * 1000.0, tube) / 1000.0,
        convolved_fwhm_nm(psf_lateral_um * 1000.0, tube) / 1000.0,
    )
