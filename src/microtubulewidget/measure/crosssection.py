"""Cross-section profiles at stations along a segment (MET-01 … MET-03).

A segment's centreline is sampled at stations every ``station_spacing_um``.
At each station:

1. **Axial fit.** The intensity along z at the station centre (averaged over
   the window along the segment) is fitted with a Gaussian; its centre is the
   station's focus.
2. **Lateral fit.** The pixels whose centres lie within
   ``±profile_half_width_factor × w / 2`` of the centreline along the normal
   (``w`` the expected lateral FWHM) and within half the window along it
   are taken at the focus, and their values against their distance along
   the normal are fitted with a Gaussian plus offset and slope. The fitted
   centre refines the station position.
3. **Axial fit again** at the refined position.

Lateral profiles use the pixels themselves, interpolated only along z (with
a cubic B-spline): interpolating across a narrow lateral profile sampled near
Nyquist would widen it by up to 1.4% depending on the sampling phase, while
an interpolation along z scales every pixel of the profile alike for a
separable PSF. Axial profiles use the planes themselves for the same reason.

A station is *ok* when both fits converge and pass the quality checks;
otherwise it is marked ``crowded`` (within the isolation distance of the
station's piece of centreline lies another filament's skeleton, a junction,
skeleton of its own branch away from its centreline, or filament pixels far
from every skeleton; such stations are still fitted, for the centreline, but
do not count), ``masked`` (inside an excluded region), or ``poor_fit``. A
station whose profile touches saturated voxels is flagged as saturated. The
segment measurement may later mark good stations as ``outlier``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from microtubulewidget.measure.fit import FitError, ProfileFit, fit_profile
from microtubulewidget.segment.centreline import Centreline
from microtubulewidget.settings import AnalysisSettings

OK = "ok"
CROWDED = "crowded"
MASKED = "masked"
POOR_FIT = "poor_fit"
OUTLIER = "outlier"
"""A good fit that disagrees with the rest of its segment (set by the segment measurement)."""

_MIN_WIDTH_RATIO = 0.3
_MAX_WIDTH_RATIO = 3.0
_COVERAGE = 0.8
_LOST_FILAMENT_FWHM = 1.0


@dataclass(frozen=True)
class Station:
    """Measurement at one station; lengths in micrometres."""

    s_um: float
    """Arc length along the centreline."""
    centre_um: tuple[float, float, float]
    """Refined centre ``(z, y, x)``; the centreline point and projection focus if not fitted."""
    tangent: tuple[float, float]
    """Unit tangent ``(ty, tx)``."""
    status: str
    saturated: bool
    lateral: ProfileFit | None
    axial: ProfileFit | None
    n_pixels: int
    """Number of pixels in the lateral profile."""
    lateral_x_um: NDArray[np.float64] | None = None
    lateral_y: NDArray[np.float64] | None = None
    """The lateral profile: pixel offsets along the normal (sorted) and values."""
    fitted: bool = False
    """Whether both fits passed, whatever the status (crowded stations are fitted too)."""

    @property
    def ok(self) -> bool:
        """Whether the station is measured."""
        return self.status == OK


@dataclass(frozen=True)
class SamplingContext:
    """Per-stack data shared by all stations.

    Build it once per stack with :func:`sampling_context`.
    """

    coefficients: NDArray[np.float64]
    """Cubic B-spline coefficients of the stack."""
    voxel_size_um: tuple[float, float, float]
    expected_fwhm_um: tuple[float, float]
    """Expected width ``(axial, lateral)``."""
    nearest_label: NDArray[np.int64]
    """Label of the nearest skeleton pixel (0 background, −1 junction, else segment)."""
    nearest_distance_px: NDArray[np.float64]
    mask: NDArray[np.bool_] | None
    """Filament mask ``(y, x)``, for filaments the skeleton lost; ``None`` to skip."""
    saturated: NDArray[np.bool_]
    """Projection of saturated voxels, dilated by one pixel."""
    focus_index: NDArray[np.int64]
    exclude: NDArray[np.bool_] | None
    settings: AnalysisSettings


def sampling_context(
    volume: NDArray[np.generic],
    voxel_size_um: tuple[float, float, float],
    expected_fwhm_um: tuple[float, float],
    labels: NDArray[np.int64],
    focus_index: NDArray[np.int64],
    saturation_level: float | NDArray[np.bool_] | None,
    settings: AnalysisSettings,
    exclude: NDArray[np.bool_] | None = None,
    mask: NDArray[np.bool_] | None = None,
) -> SamplingContext:
    """Prepare a stack for station sampling.

    Parameters
    ----------
    volume
        Stack ``(z, y, x)`` in counts.
    voxel_size_um, expected_fwhm_um
        Voxel size ``(z, y, x)`` and expected width ``(axial, lateral)``.
    labels
        Skeleton labels from :func:`~microtubulewidget.segment.skeleton_graph`.
    focus_index
        Plane of the projection maximum per pixel.
    saturation_level
        Counts at or above which a voxel is saturated; ``None`` for never; or
        a boolean array ``(z, y, x)`` of saturated voxels, e.g. from the raw
        acquisition of a processed image (IMP-07).
    settings
        Analysis settings.
    exclude
        Optional 2D mask of regions not to measure.
    mask
        Optional filament mask: mask pixels farther than one expected width
        from every skeleton pixel are taken for a filament the skeleton lost.
    """
    data = np.asarray(volume, dtype=np.float64)
    coefficients = ndimage.spline_filter(data, order=3, mode="nearest")
    if saturation_level is None:
        saturated = np.zeros(data.shape[1:], dtype=np.bool_)
    else:
        voxels = (
            np.asarray(saturation_level, dtype=np.bool_)
            if isinstance(saturation_level, np.ndarray)
            else data >= saturation_level
        )
        if voxels.shape != data.shape:
            raise ValueError(
                f"saturated voxels {voxels.shape} do not match the stack {data.shape}"
            )
        saturated = ndimage.binary_dilation(
            voxels.any(axis=0), structure=np.ones((3, 3), dtype=np.bool_)
        )
    background = labels == 0
    if background.all():
        distance = np.full(labels.shape, np.inf)
        nearest = np.zeros(labels.shape, dtype=np.int64)
    else:
        distance, indices = ndimage.distance_transform_edt(background, return_indices=True)
        nearest = labels[indices[0], indices[1]]
    return SamplingContext(
        coefficients=coefficients,
        voxel_size_um=voxel_size_um,
        expected_fwhm_um=expected_fwhm_um,
        nearest_label=np.asarray(nearest, dtype=np.int64),
        nearest_distance_px=np.asarray(distance, dtype=np.float64),
        mask=None if mask is None else np.asarray(mask, dtype=np.bool_),
        saturated=np.asarray(saturated, dtype=np.bool_),
        focus_index=focus_index,
        exclude=exclude,
        settings=settings,
    )


def _sample(
    context: SamplingContext, z_px: NDArray[np.float64], yx_um: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Interpolate the stack at ``z`` (planes) and ``(y, x)`` (µm), broadcast together."""
    _, vy, vx = context.voxel_size_um
    coords = np.stack(np.broadcast_arrays(z_px, yx_um[..., 0] / vy, yx_um[..., 1] / vx), axis=0)
    return np.asarray(
        ndimage.map_coordinates(
            context.coefficients, coords, order=3, mode="nearest", prefilter=False
        ),
        dtype=np.float64,
    )


def _pixel_lookup(
    image: NDArray[np.generic], yx_um: NDArray[np.float64], pixel_um: float
) -> NDArray[np.generic]:
    index = np.rint(yx_um / pixel_um).astype(np.int64)
    iy = np.clip(index[..., 0], 0, image.shape[0] - 1)
    ix = np.clip(index[..., 1], 0, image.shape[1] - 1)
    values: NDArray[np.generic] = image[iy, ix]
    return values


def _passes(fit: ProfileFit, expected: float, settings: AnalysisSettings) -> bool:
    return (
        fit.r_squared >= settings.min_r_squared
        and math.isfinite(fit.fwhm_se)
        and fit.fwhm_se <= settings.max_relative_se * fit.fwhm
        and _MIN_WIDTH_RATIO * expected <= fit.fwhm <= _MAX_WIDTH_RATIO * expected
    )


def _axial_fit(
    context: SamplingContext, centres_um: NDArray[np.float64], z_guess: float
) -> ProfileFit:
    """Fit the window-averaged z profile through ``centres_um`` (``(k, 2)`` points)."""
    vz = context.voxel_size_um[0]
    axial = context.expected_fwhm_um[0]
    half = context.settings.profile_half_width_factor * axial / 2.0 / vz
    nz = context.coefficients.shape[0]
    lo, hi = max(0, math.floor(z_guess - half)), min(nz - 1, math.ceil(z_guess + half))
    planes = np.arange(lo, hi + 1, dtype=np.float64)
    values = _sample(context, planes[:, None], centres_um[None, :, :]).mean(axis=1)
    return fit_profile(planes * vz, values, fwhm_guess=axial, slope=False)


def _window_pixels(
    context: SamplingContext,
    point: NDArray[np.float64],
    tangent: NDArray[np.float64],
    normal: NDArray[np.float64],
    half_um: float,
    half_window_um: float,
) -> tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.float64]]:
    """Return the pixels whose centres lie in the station rectangle, and their offsets.

    The rectangle spans ``±half_um`` along the normal and ``±half_window_um``
    along the tangent. Offsets are distances along the normal.
    """
    pixel = context.voxel_size_um[1]
    ny, nx = context.coefficients.shape[1:]
    radius = math.hypot(half_um, half_window_um)
    y0, x0 = (max(0, math.floor((c - radius) / pixel)) for c in point)
    y1 = min(ny - 1, math.ceil((point[0] + radius) / pixel))
    x1 = min(nx - 1, math.ceil((point[1] + radius) / pixel))
    if y1 < y0 or x1 < x0:
        empty = np.empty(0, dtype=np.int64)
        return empty, empty, np.empty(0)
    rows, cols = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
    rel_y = rows * pixel - point[0]
    rel_x = cols * pixel - point[1]
    u = rel_y * normal[0] + rel_x * normal[1]
    v = rel_y * tangent[0] + rel_x * tangent[1]
    keep = (np.abs(u) <= half_um) & (np.abs(v) <= half_window_um)
    return (
        rows[keep].astype(np.int64),
        cols[keep].astype(np.int64),
        np.asarray(u[keep], dtype=np.float64),
    )


def _sample_pixels(
    context: SamplingContext, z_px: float, rows: NDArray[np.int64], cols: NDArray[np.int64]
) -> NDArray[np.float64]:
    """Interpolate pixel columns at plane ``z_px``; exact in y and x, cubic along z."""
    coords = np.stack(
        [np.full(rows.shape, z_px), rows.astype(np.float64), cols.astype(np.float64)]
    )
    return np.asarray(
        ndimage.map_coordinates(
            context.coefficients, coords, order=3, mode="nearest", prefilter=False
        ),
        dtype=np.float64,
    )


def measure_station(
    context: SamplingContext, centreline: Centreline, s_um: float, own_label: int
) -> Station:
    """Measure the cross-section of a segment at arc length ``s_um``."""
    settings = context.settings
    vz, pixel, _ = context.voxel_size_um
    axial, lateral = context.expected_fwhm_um
    point = centreline.position([s_um])[0]
    tangent = centreline.tangent([s_um])[0]
    normal = np.array([-tangent[1], tangent[0]])

    along = np.linspace(
        -settings.window_um / 2.0,
        settings.window_um / 2.0,
        max(1, round(settings.window_um / pixel) + 1),
    )
    half = settings.profile_half_width_factor * lateral / 2.0
    rows, cols, across = _window_pixels(
        context, point, tangent, normal, half, settings.window_um / 2.0
    )
    order = np.argsort(across, kind="stable")
    rows, cols, across = rows[order], cols[order], across[order]

    focus_guess = float(_pixel_lookup(context.focus_index, point, pixel))
    base = (focus_guess * vz, float(point[0]), float(point[1]))

    def station(
        status: str,
        saturated: bool,
        centre: tuple[float, float, float] = base,
        lateral_fit: ProfileFit | None = None,
        axial_fit: ProfileFit | None = None,
        values: NDArray[np.float64] | None = None,
        *,
        fitted: bool = False,
    ) -> Station:
        return Station(
            s_um=s_um,
            centre_um=centre,
            tangent=(float(tangent[0]), float(tangent[1])),
            status=status,
            saturated=saturated,
            lateral=lateral_fit,
            axial=axial_fit,
            n_pixels=int(across.size),
            lateral_x_um=None if values is None else across,
            lateral_y=values,
            fitted=fitted,
        )

    core = np.abs(across) <= lateral
    saturated = bool(context.saturated[rows[core], cols[core]].any())
    if context.exclude is not None and bool(_pixel_lookup(context.exclude, point, pixel)):
        return station(MASKED, saturated)

    # Crowding (SEG-06): another filament's skeleton, or a junction, within the
    # isolation distance of the station's piece of centreline (the window), in
    # any direction, but not along the segment's own line (|u| < inner), where
    # its own path continues into a junction zone. A crossing filament still
    # crosses the region away from the line.
    reach = settings.isolation_factor * lateral
    inner = max(1.5 * pixel, 0.5 * lateral)
    half_window = settings.window_um / 2.0
    near_rows, near_cols, near_u = _window_pixels(
        context, point, tangent, normal, reach, half_window + reach
    )
    rel = np.column_stack([near_rows, near_cols]) * pixel - point
    beyond = np.maximum(np.abs(rel @ tangent) - half_window, 0.0)
    keep = (np.hypot(near_u, beyond) <= reach) & (np.abs(near_u) >= inner)
    rows_k, cols_k = near_rows[keep], near_cols[keep]
    other = context.nearest_label[rows_k, cols_k]
    distance = context.nearest_distance_px[rows_k, cols_k]
    on_skeleton = distance <= 1.0
    crowded = bool(np.any(on_skeleton & (other != own_label) & (other != 0)))
    if not crowded:
        # Skeleton with this segment's label but away from its centreline: another
        # filament joined to its branch (a T-junction or a shallow crossing).
        own = on_skeleton & (other == own_label)
        if own.any():
            span = half_window + reach
            along_s = np.arange(s_um - span, s_um + span + pixel / 4.0, pixel / 2.0)
            curve = centreline.position(along_s)
            spots = np.column_stack([rows_k[own], cols_k[own]]) * pixel
            gap = np.sqrt(((spots[:, None, :] - curve[None, :, :]) ** 2).sum(axis=2)).min(axis=1)
            crowded = bool(np.any(gap > _LOST_FILAMENT_FWHM * lateral))
    if context.mask is not None and not crowded:
        # Filament pixels far from every skeleton: a filament the skeleton lost
        # (broken at a crossing, or pruned), which still adds to the profile.
        lost = distance * pixel > _LOST_FILAMENT_FWHM * lateral
        crowded = bool(np.any(context.mask[rows_k, cols_k] & lost))

    # The profile must reach well out on both sides (not cut by the image edge).
    if across.size == 0 or across[0] > -_COVERAGE * half or across[-1] < _COVERAGE * half:
        return station(CROWDED if crowded else POOR_FIT, saturated)

    centres = point + along[:, None] * tangent
    try:
        first = _axial_fit(context, centres, focus_guess)
        z_px = first.centre / vz
        values = _sample_pixels(context, z_px, rows, cols)
        lateral_fit = fit_profile(across, values, fwhm_guess=lateral, slope=settings.lateral_slope)
        shift = lateral_fit.centre
        refined = point + shift * normal
        axial_fit = _axial_fit(context, centres + shift * normal, z_px)
    except FitError:
        return station(CROWDED if crowded else POOR_FIT, saturated)
    centre = (axial_fit.centre, float(refined[0]), float(refined[1]))
    good = _passes(lateral_fit, lateral, settings) and _passes(axial_fit, axial, settings)
    status = POOR_FIT if not good else CROWDED if crowded else OK
    return station(status, saturated, centre, lateral_fit, axial_fit, values, fitted=good)


def station_positions(length_um: float, settings: AnalysisSettings) -> NDArray[np.float64]:
    """Return station arc lengths, keeping the window inside the segment."""
    start = settings.window_um / 2.0
    stop = length_um - settings.window_um / 2.0
    if stop < start:
        return np.empty(0)
    count = math.floor((stop - start) / settings.station_spacing_um + 1e-9) + 1
    offset = (stop - start - (count - 1) * settings.station_spacing_um) / 2.0
    return np.asarray(
        start + offset + settings.station_spacing_um * np.arange(count), dtype=np.float64
    )


__all__ = [
    "CROWDED",
    "MASKED",
    "OK",
    "OUTLIER",
    "POOR_FIT",
    "SamplingContext",
    "Station",
    "measure_station",
    "sampling_context",
    "station_positions",
]
