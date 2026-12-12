"""Registration of the two images of a pair (CMP-02).

The reference image is resampled onto the enhanced image's (finer) voxel grid,
which takes care of the scale. The translation is found by cross-correlation
refined to sub-voxel precision (upsampled DFT, Guizar-Sicairos et al. 2008, as
in :func:`skimage.registration.phase_cross_correlation`): first laterally, on
the maximum projections padded so that large shifts do not wrap around, then
in 3D on the parts of the two images that overlap. Both images are taken to
start at the same stage position apart from that shift.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy import ndimage

DEFAULT_UPSAMPLE = 20
"""Sub-voxel precision of the shift: 1/20 of an enhanced voxel."""


@dataclass(frozen=True)
class Registration:
    """Where the enhanced image lies in the reference image; lengths in µm."""

    shift_um: tuple[float, float, float]
    """Add to a position ``(z, y, x)`` in the enhanced image to get it in the reference."""
    scale: tuple[float, float, float]
    """Reference voxel size / enhanced voxel size, per axis."""
    error: float
    """Normalised RMS error of the cross-correlation (0 for identical images)."""
    correlation: float
    """Pearson correlation of the two images over their overlap after registration."""
    overlap: float
    """Fraction of the enhanced image's volume inside the reference image."""

    def to_reference(self, points_um: ArrayLike) -> NDArray[np.float64]:
        """Map ``(z, y, x)`` positions in the enhanced image to the reference image."""
        return np.asarray(points_um, dtype=np.float64) + np.asarray(
            self.shift_um, dtype=np.float64
        )

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "shift_um": list(self.shift_um),
            "scale": list(self.scale),
            "error": self.error,
            "correlation": self.correlation,
            "overlap": self.overlap,
        }


def resample(
    volume: ArrayLike, voxel_um: tuple[float, float, float], target_um: tuple[float, float, float]
) -> NDArray[np.float32]:
    """Resample a volume onto a grid of another voxel size, first voxels aligned."""
    data = np.asarray(volume, dtype=np.float32)
    factor = np.asarray(voxel_um, dtype=np.float64) / np.asarray(target_um, dtype=np.float64)
    shape = tuple(
        int(np.floor((n - 1) * f + 1e-9)) + 1 for n, f in zip(data.shape, factor, strict=True)
    )
    if np.allclose(factor, 1.0):
        return data
    return np.asarray(
        ndimage.affine_transform(data, 1.0 / factor, output_shape=shape, order=1, mode="nearest"),
        dtype=np.float32,
    )


def _pad(a: NDArray[np.float32], shape: tuple[int, ...]) -> NDArray[np.float32]:
    """Place ``a`` less its median in the corner of a zero array of ``shape``."""
    out = np.zeros(shape, dtype=np.float32)
    out[tuple(slice(0, n) for n in a.shape)] = a - float(np.median(a))
    return out


def _correlate(
    reference: NDArray[np.float32], moving: NDArray[np.float32], upsample: int
) -> tuple[NDArray[np.float64], float]:
    """Shift of ``moving`` onto ``reference``, zero-padded so shifts do not wrap."""
    from skimage.registration import phase_cross_correlation

    shape = tuple(a + b for a, b in zip(reference.shape, moving.shape, strict=True))
    shift, error, _ = phase_cross_correlation(  # type: ignore[no-untyped-call]
        _pad(reference, shape), _pad(moving, shape), upsample_factor=upsample, normalization=None
    )
    return np.asarray(shift, dtype=np.float64), float(error)


def _overlap(
    n_ref: tuple[int, ...],
    n_enh: tuple[int, ...],
    shift_px: NDArray[np.float64],
) -> float:
    fraction = 1.0
    for nr, ne, s in zip(n_ref, n_enh, shift_px, strict=True):
        low, high = max(0.0, s), min(nr - 1.0, ne - 1.0 + s)
        if ne == 1:
            fraction *= 1.0 if 0.0 <= s <= nr - 1.0 else 0.0
            continue
        fraction *= max(0.0, high - low) / (ne - 1.0)
    return float(fraction)


def register(
    reference: ArrayLike,
    reference_voxel_um: tuple[float, float, float],
    enhanced: ArrayLike,
    enhanced_voxel_um: tuple[float, float, float],
    *,
    upsample: int = DEFAULT_UPSAMPLE,
) -> Registration:
    """Register the enhanced image onto the reference image (CMP-02).

    Parameters
    ----------
    reference, enhanced
        Tubulin channels ``(z, y, x)``.
    reference_voxel_um, enhanced_voxel_um
        Voxel sizes ``(z, y, x)``.
    upsample
        Sub-voxel refinement factor.
    """
    ref = resample(reference, reference_voxel_um, enhanced_voxel_um)
    enh = np.asarray(enhanced, dtype=np.float32)
    # Lateral shift from the maximum projections, then 3D on the overlapping parts.
    lateral, error = _correlate(ref.max(axis=0), enh.max(axis=0), upsample)
    iy, ix = (round(v) for v in lateral)
    ys = slice(max(0, -iy), min(enh.shape[1], ref.shape[1] - iy))
    xs = slice(max(0, -ix), min(enh.shape[2], ref.shape[2] - ix))
    shift = np.array([0.0, lateral[0], lateral[1]])
    if ys.stop - ys.start > 1 and xs.stop - xs.start > 1:
        part = enh[:, ys, xs]
        under = ref[:, ys.start + iy : ys.stop + iy, xs.start + ix : xs.stop + ix]
        fine, error = _correlate(under, part, upsample)
        shift = np.array([fine[0], iy + fine[1], ix + fine[2]])
    moved = ndimage.shift(enh, shift, order=1, mode="constant", cval=np.nan)
    common = tuple(slice(0, min(a, b)) for a, b in zip(ref.shape, moved.shape, strict=True))
    a, b = ref[common].ravel(), moved[common].ravel()
    valid = np.isfinite(b)
    a, b = a[valid], b[valid]
    correlation = float("nan")
    if a.size > 2 and float(a.std()) > 0 and float(b.std()) > 0:
        correlation = float(np.corrcoef(a, b)[0, 1])
    voxel = np.asarray(enhanced_voxel_um, dtype=np.float64)
    return Registration(
        shift_um=tuple(float(v) for v in shift * voxel),  # type: ignore[arg-type]
        scale=tuple(  # type: ignore[arg-type]
            float(r / e) for r, e in zip(reference_voxel_um, enhanced_voxel_um, strict=True)
        ),
        error=float(error),
        correlation=correlation,
        overlap=_overlap(ref.shape, enh.shape, shift),
    )


__all__ = ["DEFAULT_UPSAMPLE", "Registration", "register", "resample"]
