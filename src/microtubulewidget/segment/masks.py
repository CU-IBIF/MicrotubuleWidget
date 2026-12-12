"""Exclusion masks (SEG-11).

Nuclei are found in the DAPI channel: the stack is projected to its maximum
along z, smoothed by 0.5 µm, thresholded with Otsu's method, holes are filled
and objects smaller than 10 µm² dropped, and the mask is dilated by a margin,
because microtubules over the nucleus lie at another height and are crowded.

User regions are polygons drawn in the GUI, in ``(y, x)`` pixels; they apply to
every plane of the stack.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

MIN_NUCLEUS_AREA_UM2 = 10.0
_SMOOTHING_UM = 0.5


def nucleus_mask(
    volume: NDArray[np.generic], pixel_um: float, margin_um: float = 1.0
) -> NDArray[np.bool_]:
    """Return a 2D ``(y, x)`` mask of nuclei, dilated by ``margin_um``.

    An empty mask is returned when the channel has no contrast.
    """
    from skimage.filters import threshold_otsu

    if pixel_um <= 0 or margin_um < 0:
        raise ValueError("pixel_um must be positive and margin_um not negative")
    data = np.asarray(volume, dtype=np.float64)
    projection = data.max(axis=0) if data.ndim == 3 else data
    smooth = ndimage.gaussian_filter(projection, _SMOOTHING_UM / pixel_um)
    if float(smooth.max()) <= float(smooth.min()):
        return np.zeros(projection.shape, dtype=np.bool_)
    level = float(threshold_otsu(smooth))  # type: ignore[no-untyped-call]
    mask = ndimage.binary_fill_holes(smooth > level)
    labels, count = ndimage.label(mask)
    if count:
        areas = ndimage.sum_labels(mask, labels, index=np.arange(1, count + 1))
        keep = np.flatnonzero(areas * pixel_um * pixel_um >= MIN_NUCLEUS_AREA_UM2) + 1
        mask = np.isin(labels, keep)
    radius = round(margin_um / pixel_um)
    if radius > 0 and mask.any():
        distance = ndimage.distance_transform_edt(~mask)
        mask = distance <= radius
    return np.asarray(mask, dtype=np.bool_)


def region_mask(
    shape: tuple[int, int], polygons: Sequence[NDArray[np.floating] | Sequence[Sequence[float]]]
) -> NDArray[np.bool_]:
    """Return a 2D ``(y, x)`` mask of user-drawn polygons with vertices in ``(y, x)`` pixels.

    Polygons with fewer than three vertices are ignored.
    """
    from skimage.draw import polygon2mask

    mask = np.zeros(shape, dtype=np.bool_)
    for polygon in polygons:
        vertices = np.asarray(polygon, dtype=np.float64)
        if vertices.ndim != 2 or vertices.shape[1] != 2:
            raise ValueError("each region must be a list of (y, x) vertices")
        if len(vertices) >= 3:
            mask |= polygon2mask(shape, vertices)  # type: ignore[no-untyped-call]
    return mask


__all__ = ["MIN_NUCLEUS_AREA_UM2", "nucleus_mask", "region_mask"]
