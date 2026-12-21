"""Analysis of one tubulin channel: segmentation, selection, widths (WP2, WP3).

:func:`analyze_volume` runs the pipeline of docs/METHOD.md §4 on a stack:

1. ridge filtering and threshold of the focus projection (SEG-01);
2. skeleton graph, junction trimming, and segments (SEG-02, SEG-03);
3. station measurements in passes with sub-pixel centrelines (MET-01 … MET-07);
4. selection with one reason per rejected segment, in a fixed order
   (SEG-04 … SEG-10, :data:`REASONS`);
5. length-weighted field summaries with bootstrap CIs, and the field checks
   (SEG-13, SEG-14, MET-05, MET-08, MET-09).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from microtubulewidget.measure.crosssection import (
    CROWDED,
    MASKED,
    OUTLIER,
    POOR_FIT,
    sampling_context,
)
from microtubulewidget.measure.segment import SegmentMeasurement, measure_segment
from microtubulewidget.measure.stats import Summary, summarise
from microtubulewidget.segment.graph import SkeletonGraph, skeleton_graph
from microtubulewidget.segment.ridge import RidgeResult, find_filaments
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.theory.tube import TubeModel, corrected_fwhm_nm

ACCEPTED = "accepted"
REASONS = (
    "saturated",
    "short",
    "curved",
    "z_edge",
    "tilted",
    CROWDED,
    MASKED,
    POOR_FIT,
    "low_snr",
    "low_sbr",
    "bundle",
    "width_outlier",
)
"""Rejection reasons, in the order they are tested; a segment gets the first that applies.

Saturation comes first: it makes the signal unusable and must be reported (SEG-07)."""

EXCLUDED_BY_REVIEWER = "excluded_by_reviewer"
"""Status of a segment a reviewer excluded by hand (SEG-12); not an automatic reason."""

NOT_EVALUATED = "NOT EVALUATED"
EVALUATED = "EVALUATED"
SATURATION_WARNING_FRACTION = 0.001
NYQUIST_SAMPLES_PER_FWHM = 2.3
_MIN_OUTLIER_SEGMENTS = 5
OUTLIER_SPREAD_FLOOR = 0.02
"""Least spread (fraction of the median width) for the outlier test (SEG-09).

In a very uniform field the robust spread shrinks to the measurement noise,
and segments a few nanometres off would be rejected."""


@dataclass(frozen=True)
class SegmentResult:
    """A measured segment and the selection decision."""

    index: int
    measurement: SegmentMeasurement
    status: str
    """:data:`ACCEPTED` or one of :data:`REASONS`."""
    sbr: float
    review: str = ""
    """The reviewer's decision, if the status was set by hand (SEG-12)."""
    manual: bool = False
    """Drawn by hand, not found by the segmentation (SEG-16)."""

    @property
    def accepted(self) -> bool:
        """Whether the segment counts towards the field widths."""
        return self.status == ACCEPTED

    @property
    def length_um(self) -> float:
        """Measured length: the part of the segment its good stations represent."""
        return self.measurement.measured_length_um


@dataclass(frozen=True)
class FieldResult:
    """Result of one channel of one stack."""

    voxel_size_um: tuple[float, float, float]
    expected_fwhm_um: tuple[float, float]
    """Expected width ``(axial, lateral)`` used for the analysis scales."""
    settings: AnalysisSettings
    saturation_level: float | None
    saturated_fraction: float
    segments: tuple[SegmentResult, ...]
    lateral: Summary | None
    """Field lateral width (nm) over accepted segments (MET-05)."""
    axial: Summary | None
    lateral_corrected_nm: float
    """Line-spread width estimate from the mean lateral width (MET-08)."""
    status: str
    """:data:`EVALUATED` or :data:`NOT_EVALUATED` (SEG-14)."""
    warnings: tuple[str, ...]
    ridge: RidgeResult = field(repr=False)
    graph: SkeletonGraph = field(repr=False)
    tube: TubeModel = field(default_factory=TubeModel)

    @property
    def accepted(self) -> tuple[SegmentResult, ...]:
        """Accepted segments."""
        return tuple(s for s in self.segments if s.accepted)

    @property
    def accepted_length_um(self) -> float:
        """Total length of accepted segments."""
        return float(sum(s.length_um for s in self.accepted))

    def counts(self) -> dict[str, int]:
        """Return the number of segments per status, accepted first, then reasons (SEG-13)."""
        tally = Counter(s.status for s in self.segments)
        keys = (ACCEPTED, *REASONS, EXCLUDED_BY_REVIEWER)
        return {
            key: tally.get(key, 0) for key in keys if key != EXCLUDED_BY_REVIEWER or tally[key]
        }


def detector_saturation(
    volume: NDArray[np.generic], configured: float | None, nominal: float | None = None
) -> float | None:
    """Return the saturation level of a stack (SEG-07).

    A configured level wins. Otherwise the nominal level (from the file's
    significant bits, PSFWidget's ``saturation_level``) or the integer data
    type's maximum, lowered to a clipping plateau when PSFWidget's
    ``inferred_saturation`` finds one. Floating-point data has no level unless
    configured.
    """
    if configured is not None:
        return configured
    if not np.issubdtype(volume.dtype, np.integer):
        return None
    from psfwidget.analysis import inferred_saturation

    level = (
        float(nominal) if nominal is not None else float(np.iinfo(np.dtype(volume.dtype).type).max)  # type: ignore[type-var]
    )
    inferred = inferred_saturation(np.asarray(volume), level)
    return float(inferred) if inferred is not None else level


def _reason(
    m: SegmentMeasurement,
    settings: AnalysisSettings,
    expected_fwhm_um: tuple[float, float],
    depth_um: float,
) -> str | None:
    """Return the first reason that rejects a segment on its own data, or ``None``."""
    stations = m.stations
    if m.saturated:
        return "saturated"
    if m.centreline.length_um < settings.min_length_um or not stations:
        return "short"
    if m.min_radius_um < settings.min_curvature_radius_um:
        return "curved"
    margin = expected_fwhm_um[0] / 2.0
    if math.isfinite(m.focus_um) and not margin <= m.focus_um <= depth_um - margin:
        return "z_edge"
    if math.isfinite(m.tilt_deg) and m.tilt_deg > settings.max_tilt_deg:
        return "tilted"
    usable = m.usable
    if usable and m.n_ok < settings.min_station_fraction * len(usable):
        return POOR_FIT
    if m.measured_length_um < settings.min_length_um:
        # Too little left once crowded and masked parts are dropped.
        # Outlier stations hold a second filament the skeleton did not separate.
        failures = Counter(
            CROWDED if s.status == OUTLIER else s.status for s in stations if not s.ok
        )
        return max((CROWDED, MASKED, POOR_FIT), key=lambda r: failures.get(r, 0))
    if m.snr < settings.min_snr:
        return "low_snr"
    if m.sbr(settings.camera_offset) < settings.min_sbr:
        return "low_sbr"
    return None


def select_segments(
    measurements: list[SegmentMeasurement],
    settings: AnalysisSettings,
    expected_fwhm_um: tuple[float, float],
    depth_um: float,
) -> tuple[SegmentResult, ...]:
    """Apply the selection rules and return the decision for each segment."""
    status = [_reason(m, settings, expected_fwhm_um, depth_um) for m in measurements]
    # Bundles: integrated intensity against the median of segments still in (SEG-09).
    survivors = [i for i, s in enumerate(status) if s is None]
    if survivors:
        median_integral = float(np.median([measurements[i].integral for i in survivors]))
        for i in survivors:
            if measurements[i].integral > settings.bundle_factor * median_integral:
                status[i] = "bundle"
    survivors = [i for i, s in enumerate(status) if s is None]
    if len(survivors) >= _MIN_OUTLIER_SEGMENTS:
        widths = np.array([measurements[i].lateral_fwhm_nm for i in survivors])
        centre = float(np.median(widths))
        spread = max(
            1.4826 * float(np.median(np.abs(widths - centre))), OUTLIER_SPREAD_FLOOR * centre
        )
        for i, width in zip(survivors, widths, strict=True):
            if spread > 0 and abs(width - centre) > settings.outlier_mad * spread:
                status[i] = "width_outlier"
    return tuple(
        SegmentResult(
            index=i + 1,
            measurement=m,
            status=s or ACCEPTED,
            sbr=m.sbr(settings.camera_offset),
        )
        for i, (m, s) in enumerate(zip(measurements, status, strict=True))
    )


def field_summaries(
    segments: tuple[SegmentResult, ...] | list[SegmentResult],
    settings: AnalysisSettings,
    tube: TubeModel,
) -> tuple[Summary | None, Summary | None, float, str, str | None]:
    """Field widths over the accepted segments, the status, and why not evaluated.

    Returns
    -------
    lateral, axial, corrected, status, shortfall
        Summaries (``None`` without accepted segments), the corrected lateral
        width (MET-08), :data:`EVALUATED` or :data:`NOT_EVALUATED`, and the
        SEG-14 warning when there is too little to evaluate.
    """
    accepted = [s for s in segments if s.accepted]
    weights = [s.length_um for s in accepted] if settings.length_weighted else None
    lateral_summary = axial_summary = None
    corrected = math.nan
    if accepted:
        lateral_summary = summarise(
            [s.measurement.lateral_fwhm_nm for s in accepted],
            weights,
            draws=settings.bootstrap_draws,
            seed=settings.seed,
        )
        axial_summary = summarise(
            [s.measurement.axial_fwhm_nm for s in accepted],
            weights,
            draws=settings.bootstrap_draws,
            seed=settings.seed,
        )
        corrected = corrected_fwhm_nm(lateral_summary.mean, tube)
    total = sum(s.length_um for s in accepted)
    if len(accepted) < settings.min_segments or total < settings.min_length_total_um:
        return (
            lateral_summary,
            axial_summary,
            corrected,
            NOT_EVALUATED,
            f"{len(accepted)} accepted segments, {total:.1f} µm: at least "
            f"{settings.min_segments} segments and {settings.min_length_total_um:g} µm are "
            "needed for field widths (SEG-14)",
        )
    return lateral_summary, axial_summary, corrected, EVALUATED, None


def analyze_volume(
    volume: NDArray[np.generic],
    voxel_size_um: tuple[float, float, float],
    expected_fwhm_um: tuple[float, float],
    settings: AnalysisSettings | None = None,
    *,
    exclude: NDArray[np.bool_] | None = None,
    tube: TubeModel | None = None,
    nominal_saturation: float | None = None,
    saturated_voxels: NDArray[np.bool_] | None = None,
    manual_paths: Sequence[NDArray[np.float64]] = (),
) -> FieldResult:
    """Segment microtubules in a stack and measure their widths.

    Parameters
    ----------
    volume
        Tubulin channel ``(z, y, x)`` in counts.
    voxel_size_um
        Voxel size ``(z, y, x)``; lateral sizes must be equal.
    expected_fwhm_um
        Expected microtubule width ``(axial, lateral)``, which sets the filter
        scales, profile lengths, and distances (see
        :func:`microtubulewidget.theory.expected_width_um`).
    settings
        Analysis settings; defaults if omitted.
    exclude
        Optional 2D mask ``(y, x)`` of regions not to measure (SEG-11).
    tube
        Labelled-microtubule model for the width correction (MET-08).
    nominal_saturation
        Detector saturation level from the file's metadata, if known.
    saturated_voxels
        Saturated voxels ``(z, y, x)`` found in another acquisition of the same
        field, normally the raw image of a processed one (IMP-07). Replaces the
        check on ``volume``, whose intensities processing has changed.
    manual_paths
        Centrelines drawn by hand, each ``(n, 2)`` vertices ``(y, x)`` in pixels, of
        microtubules the segmentation missed (SEG-16). They are measured and
        selected like found segments, replace found segments they run along, are
        marked as drawn, and always give a warning.
    """
    settings = settings or AnalysisSettings()
    tube = tube or TubeModel()
    vz, pixel, _ = voxel_size_um
    axial, lateral = expected_fwhm_um
    sat_voxels: NDArray[np.bool_] | None
    level: float | None = None  # of ``volume``; a raw image's level is the caller's record
    if saturated_voxels is not None:
        sat_voxels = np.asarray(saturated_voxels, dtype=np.bool_)
        if sat_voxels.shape != volume.shape:
            raise ValueError(
                f"saturated voxels {sat_voxels.shape} do not match the stack {volume.shape}"
            )
    else:
        level = detector_saturation(volume, settings.saturation_level, nominal_saturation)
        sat_voxels = None if level is None else np.asarray(volume) >= level
    saturated = None if sat_voxels is None else sat_voxels.any(axis=0)
    ridge = find_filaments(volume, voxel_size_um, expected_fwhm_um, settings, saturated)
    trim_px = settings.junction_trim_factor * lateral / pixel
    graph = skeleton_graph(
        ridge.mask,
        trim_px,
        spur_px=max(1, round(trim_px)),
        stub_px=max(1, round(settings.spur_factor * lateral / pixel)),
    )
    n_found = len(graph.segments)
    if manual_paths:
        graph, n_found = add_manual_segments(graph, manual_paths, lateral / pixel)

    saturated_fraction = (
        float(np.count_nonzero(sat_voxels)) / volume.size if sat_voxels is not None else 0.0
    )
    context = sampling_context(
        volume,
        voxel_size_um,
        expected_fwhm_um,
        graph.labels,
        ridge.focus_index,
        sat_voxels,
        settings,
        exclude,
        ridge.mask,
    )
    measurements = [
        measure_segment(context, pixels, label)
        for label, pixels in enumerate(graph.segments, start=1)
    ]
    depth_um = (volume.shape[0] - 1) * vz
    segments = select_segments(measurements, settings, expected_fwhm_um, depth_um)
    if len(segments) > n_found:
        segments = tuple(
            replace(segment, manual=True) if number >= n_found else segment
            for number, segment in enumerate(segments)
        )

    lateral_summary, axial_summary, corrected, status, shortfall = field_summaries(
        segments, settings, tube
    )
    warnings: list[str] = [] if shortfall is None else [shortfall]
    drawn = [s for s in segments if s.manual]
    if drawn:
        warnings.append(manual_warning(drawn))
    if saturated_fraction > SATURATION_WARNING_FRACTION:
        warnings.append(
            f"{100 * saturated_fraction:.2f}% of voxels are saturated (above "
            f"{100 * SATURATION_WARNING_FRACTION:.1f}%) (SEG-07)"
        )
    nyquist_lateral = lateral / NYQUIST_SAMPLES_PER_FWHM
    nyquist_axial = axial / NYQUIST_SAMPLES_PER_FWHM
    if pixel > nyquist_lateral * (1 + 1e-9):
        warnings.append(
            f"lateral pixel {1000 * pixel:.0f} nm exceeds Nyquist "
            f"{1000 * nyquist_lateral:.0f} nm for the expected width (MET-09)"
        )
    if vz > nyquist_axial * (1 + 1e-9):
        warnings.append(
            f"z step {1000 * vz:.0f} nm exceeds Nyquist {1000 * nyquist_axial:.0f} nm for "
            "the expected width (MET-09)"
        )
    if sat_voxels is None:
        warnings.append("floating-point data: saturation could not be checked (SEG-07)")
    return FieldResult(
        voxel_size_um=voxel_size_um,
        expected_fwhm_um=expected_fwhm_um,
        settings=settings,
        saturation_level=level,
        saturated_fraction=saturated_fraction,
        segments=segments,
        lateral=lateral_summary,
        axial=axial_summary,
        lateral_corrected_nm=corrected,
        status=status,
        warnings=tuple(warnings),
        ridge=ridge,
        graph=graph,
        tube=tube,
    )


@dataclass(frozen=True)
class SegmentationPreview:
    """The filament mask and candidate segments of one set of settings (SEG-15).

    What the analysis would start from, before any segment is measured: the
    preview is quick enough to try detectors and thresholds on the open field.
    """

    detector: str
    ridge: RidgeResult
    graph: SkeletonGraph
    pixel_um: float
    min_length_um: float

    @property
    def lengths_um(self) -> list[float]:
        """Length of each candidate segment along its skeleton pixels."""
        out = []
        for pixels in self.graph.segments:
            steps = np.diff(pixels.astype(np.float64), axis=0)
            out.append(float(np.hypot(steps[:, 0], steps[:, 1]).sum()) * self.pixel_um)
        return out

    @property
    def n_segments(self) -> int:
        """Candidate segments at least the minimum segment length long."""
        return sum(1 for length in self.lengths_um if length >= self.min_length_um)

    @property
    def total_length_um(self) -> float:
        """Total length of those candidate segments."""
        return sum(length for length in self.lengths_um if length >= self.min_length_um)

    @property
    def n_objects(self) -> int:
        """Connected objects of the filament mask."""
        return int(ndimage.label(self.ridge.mask, structure=np.ones((3, 3)))[1])

    @property
    def coverage(self) -> float:
        """Fraction of the field in the filament mask."""
        return float(self.ridge.mask.mean())


def preview_segmentation(
    volume: NDArray[np.generic],
    voxel_size_um: tuple[float, float, float],
    expected_fwhm_um: tuple[float, float],
    settings: AnalysisSettings | None = None,
    *,
    exclude: NDArray[np.bool_] | None = None,
) -> SegmentationPreview:
    """Return the filament mask and candidate segments the analysis would measure (SEG-15).

    The same steps as :func:`analyze_volume` up to the skeleton graph; regions in
    ``exclude`` are left out of the mask.
    """
    settings = settings or AnalysisSettings()
    pixel = voxel_size_um[1]
    lateral = expected_fwhm_um[1]
    ridge = find_filaments(volume, voxel_size_um, expected_fwhm_um, settings)
    if exclude is not None:
        ridge = replace(ridge, mask=ridge.mask & ~np.asarray(exclude, dtype=np.bool_))
    trim_px = settings.junction_trim_factor * lateral / pixel
    graph = skeleton_graph(
        ridge.mask,
        trim_px,
        spur_px=max(1, round(trim_px)),
        stub_px=max(1, round(settings.spur_factor * lateral / pixel)),
    )
    return SegmentationPreview(settings.line_detector, ridge, graph, pixel, settings.min_length_um)


def compare_detectors(
    volume: NDArray[np.generic],
    voxel_size_um: tuple[float, float, float],
    expected_fwhm_um: tuple[float, float],
    settings: AnalysisSettings | None = None,
    *,
    detectors: Sequence[str] | None = None,
    exclude: NDArray[np.bool_] | None = None,
) -> dict[str, SegmentationPreview]:
    """Preview the segmentation with each line detector and otherwise equal settings (SEG-15)."""
    from microtubulewidget.segment.detectors import DETECTORS

    settings = settings or AnalysisSettings()
    return {
        name: preview_segmentation(
            volume,
            voxel_size_um,
            expected_fwhm_um,
            replace(settings, line_detector=name),
            exclude=exclude,
        )
        for name in (detectors or list(DETECTORS))
    }


def manual_warning(drawn: Sequence[SegmentResult]) -> str:
    """Return the warning a field with segments drawn by hand always carries (SEG-16)."""
    accepted = sum(1 for s in drawn if s.accepted)
    numbers = ", ".join(str(s.index) for s in drawn)
    return (
        f"{len(drawn)} segment(s) drawn by hand ({numbers}), {accepted} accepted: the "
        "segmentation did not find them, so the widths depend on the user's tracing "
        "(SEG-16)"
    )


def _path_pixels(path: NDArray[np.float64], shape: tuple[int, int]) -> NDArray[np.int64]:
    """Ordered, connected pixels ``(y, x)`` along a drawn polyline, inside the image."""
    from skimage.draw import line

    vertices = np.rint(np.asarray(path, dtype=np.float64)[:, -2:]).astype(np.int64)
    pieces = [vertices[:1]]
    for (y0, x0), (y1, x1) in pairwise(vertices):
        rr, cc = line(int(y0), int(x0), int(y1), int(x1))  # type: ignore[no-untyped-call]
        pieces.append(np.column_stack([rr, cc])[1:])
    pixels = np.concatenate(pieces)
    inside = (
        (pixels[:, 0] >= 0)
        & (pixels[:, 0] < shape[0])
        & (pixels[:, 1] >= 0)
        & (pixels[:, 1] < shape[1])
    )
    return pixels[inside]


def add_manual_segments(
    graph: SkeletonGraph, paths: Sequence[NDArray[np.float64]], width_px: float
) -> tuple[SkeletonGraph, int]:
    """Add centrelines drawn by hand to the segments of a skeleton (SEG-16).

    A found segment that runs along a drawn one (more than half of its pixels within
    one expected width of the drawn path) is dropped, so that no filament is
    measured twice. Returns the new graph, with the found segments first and the
    drawn ones after them, and the number of found segments kept.
    """
    shape = (graph.labels.shape[0], graph.labels.shape[1])
    drawn = [p for p in (_path_pixels(path, shape) for path in paths) if len(p) >= 2]
    if not drawn:
        return graph, len(graph.segments)
    near = np.zeros(shape, dtype=np.bool_)
    for pixels in drawn:
        near[pixels[:, 0], pixels[:, 1]] = True
    near = ndimage.distance_transform_edt(~near) <= max(1.0, width_px)
    kept = [
        number
        for number, pixels in enumerate(graph.segments)
        if near[pixels[:, 0], pixels[:, 1]].mean() <= 0.5
    ]
    lookup = np.zeros(len(graph.segments) + 1, dtype=np.int64)
    for new, old in enumerate(kept, start=1):
        lookup[old + 1] = new
    labels = np.where(graph.labels > 0, lookup[np.clip(graph.labels, 0, None)], graph.labels)
    for new, pixels in enumerate(drawn, start=len(kept) + 1):
        labels[pixels[:, 0], pixels[:, 1]] = new
    segments = tuple(graph.segments[i] for i in kept) + tuple(drawn)
    skeleton = graph.skeleton.copy()
    for pixels in drawn:
        skeleton[pixels[:, 0], pixels[:, 1]] = True
    return (
        replace(graph, skeleton=skeleton, labels=labels.astype(np.int64), segments=segments),
        len(kept),
    )


__all__ = [
    "ACCEPTED",
    "EVALUATED",
    "EXCLUDED_BY_REVIEWER",
    "NOT_EVALUATED",
    "REASONS",
    "FieldResult",
    "SegmentResult",
    "SegmentationPreview",
    "add_manual_segments",
    "analyze_volume",
    "compare_detectors",
    "detector_saturation",
    "field_summaries",
    "manual_warning",
    "preview_segmentation",
    "select_segments",
]
