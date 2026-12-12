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
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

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

    lateral_summary, axial_summary, corrected, status, shortfall = field_summaries(
        segments, settings, tube
    )
    warnings: list[str] = [] if shortfall is None else [shortfall]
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


__all__ = [
    "ACCEPTED",
    "EVALUATED",
    "EXCLUDED_BY_REVIEWER",
    "NOT_EVALUATED",
    "REASONS",
    "FieldResult",
    "SegmentResult",
    "analyze_volume",
    "detector_saturation",
    "field_summaries",
    "select_segments",
]
