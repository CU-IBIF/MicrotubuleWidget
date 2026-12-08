"""Matching segments between the two images of a pair (CMP-03).

After registration, an accepted segment of the reference image and one of the
enhanced image match when, over at least ``min_coverage`` of the shorter one,
their station centres lie within ``tolerance_um`` of the other's centreline
(in the focal plane). Widths are compared on the common part only: the
measured stations of each segment that lie within the tolerance of the other.
Each segment is matched at most once, best coverage first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.analysis import FieldResult, SegmentResult
from microtubulewidget.compare.register import Registration

DEFAULT_TOLERANCE_UM = 0.15
DEFAULT_MIN_COVERAGE = 0.7
MIN_COMMON_STATIONS = 3
"""Least number of measured stations in the common part of each segment."""


@dataclass(frozen=True)
class MatchedSegment:
    """A segment seen in both images; widths in nm, medians over the common part."""

    reference_index: int
    enhanced_index: int
    coverage: float
    """Fraction of the shorter segment's stations within the tolerance of the other."""
    common_length_um: float
    reference_lateral_nm: float
    enhanced_lateral_nm: float
    reference_axial_nm: float
    enhanced_axial_nm: float
    reference_stations: int
    enhanced_stations: int
    reference_peak: float
    enhanced_peak: float
    reference_integral: float
    enhanced_integral: float
    """Median signal per µm of filament (counts above background), for CMP-07.

    The cross-section's Gaussian volume, amplitude × lateral FWHM × axial FWHM
    × (π / 4 ln 2), over the voxel volume: it does not depend on the resolution
    or the sampling, so the two images of a pair can be compared."""

    @property
    def ratio_lateral(self) -> float:
        """Reference / enhanced lateral width."""
        return self.reference_lateral_nm / self.enhanced_lateral_nm

    @property
    def ratio_axial(self) -> float:
        """Reference / enhanced axial width."""
        return self.reference_axial_nm / self.enhanced_axial_nm

    def as_row(self) -> dict[str, Any]:
        """One row of ``_pair_segments.csv``."""
        return {
            "reference_segment": self.reference_index,
            "enhanced_segment": self.enhanced_index,
            "coverage": self.coverage,
            "common_length_um": self.common_length_um,
            "reference_lateral_nm": self.reference_lateral_nm,
            "enhanced_lateral_nm": self.enhanced_lateral_nm,
            "ratio_lateral": self.ratio_lateral,
            "reference_axial_nm": self.reference_axial_nm,
            "enhanced_axial_nm": self.enhanced_axial_nm,
            "ratio_axial": self.ratio_axial,
            "reference_stations": self.reference_stations,
            "enhanced_stations": self.enhanced_stations,
            "reference_peak": self.reference_peak,
            "enhanced_peak": self.enhanced_peak,
            "reference_integral": self.reference_integral,
            "enhanced_integral": self.enhanced_integral,
        }


@dataclass(frozen=True)
class _Track:
    index: int
    points: NDArray[np.float64]
    """Station centres ``(y, x)`` in the reference frame, in arc-length order."""
    ok: NDArray[np.bool_]
    lateral_nm: NDArray[np.float64]
    axial_nm: NDArray[np.float64]
    peak: NDArray[np.float64]
    integral: NDArray[np.float64]
    spacing_um: float


_GAUSS_AREA = np.pi / (4.0 * np.log(2.0))
"""Area of a 2D Gaussian of unit height and unit FWHMs."""


def _track(
    segment: SegmentResult,
    shift_yx: NDArray[np.float64],
    spacing_um: float,
    voxel_um: tuple[float, float, float],
) -> _Track:
    stations = segment.measurement.stations
    volume = voxel_um[0] * voxel_um[1] * voxel_um[2]
    points = np.array([s.centre_um[1:] for s in stations], dtype=np.float64) + shift_yx
    ok = np.array([s.ok and s.lateral is not None and s.axial is not None for s in stations])

    def values(get: Any) -> NDArray[np.float64]:
        return np.array(
            [get(s) if o else np.nan for s, o in zip(stations, ok, strict=True)], dtype=np.float64
        )

    return _Track(
        index=segment.index,
        points=points.reshape(-1, 2),
        ok=ok.astype(bool),
        lateral_nm=values(lambda s: 1000.0 * s.lateral.fwhm),
        axial_nm=values(lambda s: 1000.0 * s.axial.fwhm),
        peak=values(lambda s: s.lateral.amplitude),
        integral=values(
            lambda s: s.lateral.amplitude * s.lateral.fwhm * s.axial.fwhm * _GAUSS_AREA / volume
        ),
        spacing_um=spacing_um,
    )


def distance_to_polyline(
    points: NDArray[np.float64], line: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Distance from each point to a polyline (a single point if it has one vertex)."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    line = np.asarray(line, dtype=np.float64).reshape(-1, 2)
    if len(line) == 1:
        return np.asarray(np.linalg.norm(points - line[0], axis=1), dtype=np.float64)
    a, b = line[:-1], line[1:]
    ab = b - a
    length2 = np.maximum((ab**2).sum(axis=1), 1e-24)
    ap = points[:, None, :] - a[None, :, :]
    t = np.clip((ap * ab[None]).sum(axis=2) / length2[None], 0.0, 1.0)
    nearest = a[None] + t[..., None] * ab[None]
    return np.asarray(np.linalg.norm(points[:, None, :] - nearest, axis=2).min(axis=1))


def _box_apart(a: _Track, b: _Track, margin: float) -> bool:
    lo_a, hi_a = a.points.min(axis=0), a.points.max(axis=0)
    lo_b, hi_b = b.points.min(axis=0), b.points.max(axis=0)
    return bool(np.any(lo_a > hi_b + margin) or np.any(lo_b > hi_a + margin))


def _compare(
    ref: _Track, enh: _Track, tolerance_um: float, min_coverage: float
) -> MatchedSegment | None:
    if _box_apart(ref, enh, tolerance_um):
        return None
    near_ref = distance_to_polyline(ref.points, enh.points) <= tolerance_um
    near_enh = distance_to_polyline(enh.points, ref.points) <= tolerance_um
    shorter = (
        near_ref
        if len(ref.points) * ref.spacing_um <= len(enh.points) * enh.spacing_um
        else near_enh
    )
    coverage = float(shorter.mean())
    if coverage < min_coverage:
        return None
    use_ref, use_enh = near_ref & ref.ok, near_enh & enh.ok
    if use_ref.sum() < MIN_COMMON_STATIONS or use_enh.sum() < MIN_COMMON_STATIONS:
        return None
    common = min(near_ref.sum() * ref.spacing_um, near_enh.sum() * enh.spacing_um)
    return MatchedSegment(
        reference_index=ref.index,
        enhanced_index=enh.index,
        coverage=coverage,
        common_length_um=float(common),
        reference_lateral_nm=float(np.median(ref.lateral_nm[use_ref])),
        enhanced_lateral_nm=float(np.median(enh.lateral_nm[use_enh])),
        reference_axial_nm=float(np.median(ref.axial_nm[use_ref])),
        enhanced_axial_nm=float(np.median(enh.axial_nm[use_enh])),
        reference_stations=int(use_ref.sum()),
        enhanced_stations=int(use_enh.sum()),
        reference_peak=float(np.median(ref.peak[use_ref])),
        enhanced_peak=float(np.median(enh.peak[use_enh])),
        reference_integral=float(np.median(ref.integral[use_ref])),
        enhanced_integral=float(np.median(enh.integral[use_enh])),
    )


def match_segments(
    reference: FieldResult,
    enhanced: FieldResult,
    registration: Registration,
    *,
    tolerance_um: float = DEFAULT_TOLERANCE_UM,
    min_coverage: float = DEFAULT_MIN_COVERAGE,
) -> tuple[MatchedSegment, ...]:
    """Match the accepted segments of two registered fields (CMP-03).

    Raises
    ------
    ValueError
        If the tolerance is not positive or the coverage not in (0, 1].
    """
    if tolerance_um <= 0 or not 0 < min_coverage <= 1:
        raise ValueError("the match tolerance must be positive and the coverage in (0, 1]")
    shift = np.asarray(registration.shift_um[1:], dtype=np.float64)
    refs = [
        _track(s, np.zeros(2), reference.settings.station_spacing_um, reference.voxel_size_um)
        for s in reference.accepted
        if s.measurement.stations
    ]
    enhs = [
        _track(s, shift, enhanced.settings.station_spacing_um, enhanced.voxel_size_um)
        for s in enhanced.accepted
        if s.measurement.stations
    ]
    candidates = [
        m
        for r in refs
        for e in enhs
        if (m := _compare(r, e, tolerance_um, min_coverage)) is not None
    ]
    candidates.sort(key=lambda m: (-m.coverage, -m.common_length_um))
    used_ref: set[int] = set()
    used_enh: set[int] = set()
    matches: list[MatchedSegment] = []
    for m in candidates:
        if m.reference_index in used_ref or m.enhanced_index in used_enh:
            continue
        used_ref.add(m.reference_index)
        used_enh.add(m.enhanced_index)
        matches.append(m)
    matches.sort(key=lambda m: m.reference_index)
    return tuple(matches)


__all__ = [
    "DEFAULT_MIN_COVERAGE",
    "DEFAULT_TOLERANCE_UM",
    "MIN_COMMON_STATIONS",
    "MatchedSegment",
    "distance_to_polyline",
    "match_segments",
]
