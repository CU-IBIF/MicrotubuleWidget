"""Scoring of an analysis against a synthetic field's ground truth (NFR-01, NFR-02).

Each analysed segment is matched to the rendered filament it follows, and
classed from the ground truth alone:

``valid``
    Follows one single microtubule, away from every other filament (isolation
    distance), long enough, and no more curved than allowed: it should be
    accepted.
``bundle``, ``tilted``, ``saturated``
    Follows a filament of that class: it should be rejected for that reason.
``crossing``
    Another filament comes within the isolation distance (SEG-06), less one
    pixel, of a good station's piece of centreline (one window long), so a contaminated
    profile would enter the widths; or the stations clear of other filaments
    (by the isolation distance plus one pixel) cover less than the minimum
    length; or the segment follows no single
    filament (it jumps between filaments at a crossing). It should be
    rejected as crowded, curved, or poor fit, or, where two filaments overlap
    over a stretch, as a bundle (a doublet, SEG-09).
``ineligible``
    A single microtubule too short or too curved by the truth: not scored.

A segment whose measurement volume holds a saturated voxel of the field is
rightly rejected as saturated, whatever its class (SEG-07). Otherwise a
defect counts as correctly rejected when its reason is one expected for its
class or for the class of its filament (a crowded bundle may be rejected as
either), or ``short`` or ``curved``: those are tested early (``REASONS``) and
are judged from the measured centreline, so a defect that is also short or
curved is rightly rejected for that.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage
from scipy.spatial import cKDTree

from microtubulewidget.analysis import ACCEPTED, FieldResult, SegmentResult
from microtubulewidget.measure.crosssection import CROWDED, POOR_FIT
from microtubulewidget.segment.centreline import fit_centreline
from microtubulewidget.synthetic import SyntheticField

VALID = "valid"
CROSSING = "crossing"
INELIGIBLE = "ineligible"
DEFECTS = ("bundle", "tilted", "saturated", CROSSING)
EXPECTED_REASONS: dict[str, frozenset[str]] = {
    # A bundle's members are other microtubules well within the isolation distance.
    "bundle": frozenset({"bundle", "width_outlier", CROWDED}),
    "tilted": frozenset({"tilted", "z_edge"}),
    "saturated": frozenset({"saturated"}),
    # Where two filaments overlap over a stretch they form a doublet (SEG-09).
    CROSSING: frozenset({CROWDED, POOR_FIT, "width_outlier", "bundle"}),
}
GEOMETRIC_REASONS = frozenset({"short", "curved"})
_SAMPLE_STEP_UM = 0.05


@dataclass(frozen=True)
class SegmentTruth:
    """The ground truth of one analysed segment."""

    index: int
    filament: int | None
    """Index of the matched filament in :attr:`SyntheticField.filaments`."""
    distance_um: float
    """Largest distance of the centreline from the matched filament (projected)."""
    neighbour_um: float
    """Smallest distance of any other filament from a good station's piece of centreline."""
    radius_um: float
    """Smallest turning radius of the matched filament over the segment."""
    truth_class: str
    status: str
    label: str = "single"
    """Class of the matched filament (``single``, ``bundle``, ``tilted``, ``saturated``)."""
    touches_saturation: bool = False
    """Whether a usable station's profile core holds a saturated voxel of the field."""

    @property
    def correct(self) -> bool:
        """Whether the selection decision is the expected one."""
        if self.truth_class == VALID:
            return self.status == ACCEPTED
        if self.truth_class in EXPECTED_REASONS:
            expected = EXPECTED_REASONS[self.truth_class] | GEOMETRIC_REASONS
            if self.touches_saturation:
                expected = expected | {"saturated"}  # SEG-07 applies to any segment
            return self.status in expected | EXPECTED_REASONS.get(self.label, frozenset())
        return True


@dataclass(frozen=True)
class SelectionScore:
    """Selection performance over one or more fields (NFR-02)."""

    valid: int
    valid_accepted: int
    defects: int
    defects_rejected: int
    defects_correct: int
    by_class: dict[str, tuple[int, int]]
    """Per truth class: (segments, correct decisions)."""

    @property
    def acceptance(self) -> float:
        """Fraction of valid segments accepted."""
        return self.valid_accepted / self.valid if self.valid else math.nan

    @property
    def rejection(self) -> float:
        """Fraction of defective segments rejected for the correct reason."""
        return self.defects_correct / self.defects if self.defects else math.nan


def _true_radius(points_yx: NDArray[np.float64], pixel_um: float) -> float:
    if len(points_yx) < 4:
        return math.inf
    curve = fit_centreline(points_yx / pixel_um, pixel_um, smoothing_px=0.01)
    return curve.min_turning_radius_um()


def segment_truth(result: FieldResult, field: SyntheticField) -> tuple[SegmentTruth, ...]:
    """Match every analysed segment of ``result`` to the ground truth of ``field``."""
    settings = result.settings
    lateral = result.expected_fwhm_um[1]
    pixel = result.voxel_size_um[1]
    reach = settings.isolation_factor * lateral
    tolerance = 0.5 * lateral + pixel
    points = [np.asarray(f.points_um, dtype=np.float64)[:, 1:] for f in field.filaments]
    saturated = ndimage.binary_dilation(
        field.saturated.any(axis=0), structure=np.ones((3, 3), dtype=np.bool_)
    )
    trees = [cKDTree(p) for p in points]
    truths = []
    for segment in result.segments:
        measurement = segment.measurement
        centreline = measurement.centreline
        count = max(2, math.ceil(centreline.length_um / _SAMPLE_STEP_UM) + 1)
        samples = centreline.position(np.linspace(0.0, centreline.length_um, count))
        worst = np.array([np.max(tree.query(samples)[0]) for tree in trees])
        best = int(np.argmin(worst))
        station_distance = _station_distances(segment, points, best, settings.window_um / 2.0)
        ok = np.array([s.ok for s in measurement.stations], dtype=bool)
        # Decisions within one pixel of the isolation distance are not scored:
        # the analysis places filaments by their skeleton, to about a pixel.
        crowded = station_distance < reach - pixel
        clean = int(np.count_nonzero(station_distance >= reach + pixel))
        clean_length = (
            clean * settings.station_spacing_um + settings.window_um - settings.station_spacing_um
            if clean
            else 0.0
        )
        neighbour = float(station_distance[ok].min()) if ok.any() else math.inf
        filament: int | None = None
        radius = math.inf
        label = "single"
        if worst[best] > tolerance or bool(np.any(crowded & ok)):
            truth_class = CROSSING
            if worst[best] <= tolerance:
                filament, label = best, field.filaments[best].label
        else:
            filament = best
            label = field.filaments[best].label
            nearest = np.asarray(trees[best].query(samples)[1], dtype=np.int64)
            radius = _true_radius(points[best][int(nearest.min()) : int(nearest.max()) + 1], pixel)
            if label != "single":
                truth_class = label
            elif centreline.length_um < settings.min_length_um:
                truth_class = INELIGIBLE
            elif clean_length < settings.min_length_um:
                truth_class = CROSSING
            elif radius < settings.min_curvature_radius_um:
                truth_class = INELIGIBLE
            else:
                truth_class = VALID
        truths.append(
            SegmentTruth(
                index=segment.index,
                filament=filament,
                distance_um=float(worst[best]),
                neighbour_um=neighbour,
                radius_um=radius,
                truth_class=truth_class,
                status=segment.status,
                label=label,
                touches_saturation=_touches_saturation(segment, saturated, pixel, lateral),
            )
        )
    return tuple(truths)


def _touches_saturation(
    segment: SegmentResult, saturated: NDArray[np.bool_], pixel: float, lateral: float
) -> bool:
    """Whether the profile core (±1 width) of a usable station holds a saturated pixel."""
    usable = segment.measurement.usable
    if not usable or not saturated.any():
        return False
    curve = segment.measurement.centreline
    offsets = np.arange(-lateral, lateral + pixel / 4.0, pixel / 2.0)
    for station in usable:
        centre = curve.position([station.s_um])[0]
        normal = np.array([-station.tangent[1], station.tangent[0]])
        index = np.rint((centre + offsets[:, None] * normal) / pixel).astype(np.int64)
        iy = np.clip(index[:, 0], 0, saturated.shape[0] - 1)
        ix = np.clip(index[:, 1], 0, saturated.shape[1] - 1)
        if saturated[iy, ix].any():
            return True
    return False


def _station_distances(
    segment: SegmentResult,
    points: list[NDArray[np.float64]],
    own: int,
    half_window_um: float,
) -> NDArray[np.float64]:
    """Return per station the distance of the nearest other filament to its centreline piece."""
    stations = segment.measurement.stations
    result = np.full(len(stations), math.inf)
    if not stations:
        return result
    centres = segment.measurement.centreline.position([s.s_um for s in stations])
    tangents = np.array([s.tangent for s in stations])
    for index, other in enumerate(points):
        if index == own:
            continue
        rel = other[None, :, :] - centres[:, None, :]  # (stations, points, 2)
        along = np.einsum("spk,sk->sp", rel, tangents)
        across = np.sqrt(np.maximum(np.einsum("spk,spk->sp", rel, rel) - along**2, 0.0))
        distance = np.hypot(across, np.maximum(np.abs(along) - half_window_um, 0.0))
        result = np.minimum(result, distance.min(axis=1))
    return result


def selection_score(truths: list[SegmentTruth] | tuple[SegmentTruth, ...]) -> SelectionScore:
    """Return the selection performance over matched segments."""
    valid = [t for t in truths if t.truth_class == VALID]
    defects = [t for t in truths if t.truth_class in DEFECTS]
    by_class: dict[str, tuple[int, int]] = {}
    totals = Counter(t.truth_class for t in truths)
    correct = Counter(t.truth_class for t in truths if t.correct)
    for name in (VALID, *DEFECTS, INELIGIBLE):
        by_class[name] = (totals.get(name, 0), correct.get(name, 0))
    return SelectionScore(
        valid=len(valid),
        valid_accepted=sum(1 for t in valid if t.status == ACCEPTED),
        defects=len(defects),
        defects_rejected=sum(1 for t in defects if t.status != ACCEPTED),
        defects_correct=sum(1 for t in defects if t.correct),
        by_class=by_class,
    )


__all__ = [
    "CROSSING",
    "DEFECTS",
    "EXPECTED_REASONS",
    "INELIGIBLE",
    "VALID",
    "SegmentTruth",
    "SelectionScore",
    "segment_truth",
    "selection_score",
]
