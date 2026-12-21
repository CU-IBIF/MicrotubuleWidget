"""Ridge filtering of the focus projection (SEG-01).

1. The stack is smoothed lightly (half the expected PSF sigma in each axis)
   and projected along z by its maximum; the plane of the maximum is kept as
   a first focus estimate.
2. A broad background (Gaussian of ``background_sigma_um``) is subtracted.
3. A line detector (``line_detector``, :mod:`.detectors`) gives the line
   response at scales around the expected lateral sigma. The default is the
   scale-normalised Hessian: the largest ``−σ² · λ_min`` over scales, where
   ``λ_min`` is the most negative Hessian eigenvalue (bright lines have one
   strongly negative eigenvalue).
4. The threshold is the median of the response plus ``k`` robust standard
   deviations (1.4826 × MAD), unless an absolute threshold is given. With
   ``hysteresis_k``, pixels above a lower threshold also join the mask where
   they connect to pixels above the threshold, keeping dim stretches. A pixel
   must also reach ``relative_threshold`` of the largest response within one
   expected width, so that the valley between two resolved neighbouring
   filaments is not part of the mask. Objects too small to hold a measurable
   segment are removed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from microtubulewidget.segment.detectors import hessian_response, line_response
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.theory.tube import FWHM_PER_SIGMA


@dataclass(frozen=True)
class RidgeResult:
    """Outputs of the ridge stage, all 2D ``(y, x)``."""

    projection: NDArray[np.float64]
    """Maximum projection of the lightly smoothed stack."""
    focus_index: NDArray[np.int64]
    """Plane of the projection maximum."""
    response: NDArray[np.float64]
    threshold: float
    mask: NDArray[np.bool_]


def ridge_response(
    image: NDArray[np.float64], sigmas_px: tuple[float, ...]
) -> NDArray[np.float64]:
    """Return the largest scale-normalised ``−σ² λ_min`` over the scales (signed)."""
    return hessian_response(image, sigmas_px)


def robust_threshold(response: NDArray[np.float64], k: float) -> float:
    """Return ``median + k · 1.4826 · MAD`` of the response.

    When most of the response is constant (MAD 0, as in noise-free images) the
    standard deviation stands in for the robust spread.
    """
    median = float(np.median(response))
    spread = 1.4826 * float(np.median(np.abs(response - median)))
    if spread <= 0:
        spread = float(np.std(response))
    return median + k * spread


def find_filaments(
    volume: NDArray[np.generic],
    voxel_size_um: tuple[float, float, float],
    expected_fwhm_um: tuple[float, float],
    settings: AnalysisSettings | None = None,
    saturated: NDArray[np.bool_] | None = None,
) -> RidgeResult:
    """Return the filament mask of a 3D stack.

    Parameters
    ----------
    volume
        Stack ``(z, y, x)``.
    voxel_size_um
        Voxel size ``(z, y, x)``; the lateral sizes must be equal.
    expected_fwhm_um
        Expected microtubule width ``(axial, lateral)``.
    settings
        Analysis settings; defaults if omitted.
    saturated
        Optional 2D mask ``(y, x)`` of saturated pixels (in any plane). They join
        the filament mask: a clipped filament has a flat top, which the ridge
        filter sees only at its edges, yet it must be found to be rejected (SEG-07).
    """
    settings = settings or AnalysisSettings()
    if volume.ndim != 3:
        raise ValueError(f"expected a 3D stack, got {volume.ndim} dimensions")
    vz, vy, vx = voxel_size_um
    if not np.isclose(vy, vx, rtol=1e-6):
        raise ValueError(f"lateral voxel sizes must be equal, got {vy} and {vx}")
    axial, lateral = expected_fwhm_um
    sigma_lat_px = lateral / FWHM_PER_SIGMA / vy
    sigma_ax_px = axial / FWHM_PER_SIGMA / vz
    data = np.asarray(volume, dtype=np.float64)
    smooth = ndimage.gaussian_filter(
        data, (0.5 * sigma_ax_px, 0.5 * sigma_lat_px, 0.5 * sigma_lat_px)
    )
    projection = smooth.max(axis=0)
    focus = smooth.argmax(axis=0).astype(np.int64)
    image = projection
    if settings.background_sigma_um > 0:
        image = projection - ndimage.gaussian_filter(projection, settings.background_sigma_um / vy)
    response = line_response(
        image,
        settings.line_detector,
        tuple(s * sigma_lat_px for s in settings.ridge_scales),
        width_px=lateral / vy,
        elongation=settings.line_elongation,
    )
    threshold = (
        settings.threshold
        if settings.threshold is not None
        else robust_threshold(response, settings.threshold_k)
    )
    mask = response > threshold
    if settings.hysteresis_k is not None:
        from skimage.filters import apply_hysteresis_threshold

        low = min(threshold, robust_threshold(response, settings.hysteresis_k))
        strong = apply_hysteresis_threshold(response, low, threshold)  # type: ignore[no-untyped-call]
        mask = np.asarray(strong, dtype=np.bool_)
    if settings.relative_threshold > 0:
        # Valleys between resolved neighbours respond weakly but positively; keep only
        # pixels near the local ridge maximum so that neighbours stay apart.
        size = 2 * max(1, round(lateral / vy)) + 1
        local = ndimage.maximum_filter(response, size=size)
        mask &= response >= settings.relative_threshold * local
    if saturated is not None:
        mask |= np.asarray(saturated, dtype=np.bool_)
    labels, count = ndimage.label(mask, structure=np.ones((3, 3)))
    if count:
        # An object must be long enough to hold a segment: area of a line of the
        # minimum object length and the expected width.
        min_area = settings.min_object_length_um * lateral / (vy * vx)
        sizes = ndimage.sum_labels(np.ones_like(labels), labels, index=np.arange(1, count + 1))
        keep = np.concatenate([[False], sizes >= min_area])
        mask = keep[labels]
    return RidgeResult(projection, focus, response, float(threshold), mask)


__all__ = ["RidgeResult", "find_filaments", "ridge_response", "robust_threshold"]
