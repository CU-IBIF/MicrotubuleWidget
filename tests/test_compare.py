"""Tests for modality comparison: pairing, registration, matching, statistics (CMP)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest

from microtubulewidget.analysis import FieldResult, analyze_volume
from microtubulewidget.compare import (
    PAIRED,
    UNPAIRED,
    PairMember,
    check_pair,
    choose_rule,
    compare_fields,
    find_pairs,
    improvement,
    match_segments,
    register,
    side_fits,
    signal_change,
    unpaired,
)
from microtubulewidget.compare.matching import MatchedSegment, distance_to_polyline
from microtubulewidget.compare.register import Registration, _overlap, resample
from microtubulewidget.expectations import FAIL, NO_LIMITS, NOT_EVALUATED, PASS
from microtubulewidget.profiles import PairRule
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.synthetic import OpticsSpec, SyntheticField, make_pair
from microtubulewidget.theory import expected_width_um

T0 = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
RULE = PairRule(
    id="confocal-vs-sr",
    reference={"modality": "confocal", "processing": "raw", "pinhole_airy": 1.0},
    enhanced={"enhancement": "Airyscan", "processing": "sr"},
    max_time_min=10.0,
    max_stage_distance_um=5.0,
)
SHIFT = (0.1, 0.27, -0.33)


def confocal(name: str = "c", minutes: float = 0.0, **kw: Any) -> PairMember:
    values: dict[str, Any] = {
        "modality": "confocal",
        "enhancement": None,
        "processing": "raw",
        "pinhole_airy": 1.02,
        "acquired_utc": T0 + timedelta(minutes=minutes),
    }
    return PairMember(name=name, **{**values, **kw})


def airyscan(name: str = "a", minutes: float = 3.0, **kw: Any) -> PairMember:
    values: dict[str, Any] = {
        "modality": "confocal",
        "enhancement": "Airyscan",
        "processing": "sr",
        "acquired_utc": T0 + timedelta(minutes=minutes),
    }
    return PairMember(name=name, **{**values, **kw})


@pytest.mark.req("CMP-01")
def test_pair_rules() -> None:
    assert side_fits(confocal(), RULE.reference)
    assert not side_fits(confocal(pinhole_airy=0.6), RULE.reference)
    assert not side_fits(confocal(pinhole_airy=None), RULE.reference)
    assert not side_fits(airyscan(), RULE.reference)
    assert side_fits(airyscan(), RULE.enhanced)
    assert side_fits(confocal(), {"enhancement": "none", "modality": "CONFOCAL"})
    rule, notes = choose_rule([RULE], confocal(), airyscan())
    assert rule is RULE
    assert notes == []
    rule, notes = choose_rule([RULE], airyscan(), confocal())
    assert rule is None
    assert "fit no pair rule" in notes[0]
    assert choose_rule([], confocal(), airyscan()) == (None, [])
    rule, notes = choose_rule([RULE], airyscan(), confocal(), "confocal-vs-sr")
    assert rule is RULE
    assert len(notes) == 2
    with pytest.raises(ValueError, match="no pair rule"):
        choose_rule([RULE], confocal(), airyscan(), "other")
    assert check_pair(RULE, confocal(), airyscan()) == []
    late = check_pair(RULE, confocal(), airyscan(minutes=25))
    assert "25 min apart" in late[0]
    assert "times unknown" in check_pair(RULE, confocal(acquired_utc=None), airyscan())[0]
    far = check_pair(RULE, confocal(stage_um=(0.0, 0.0)), airyscan(stage_um=(30.0, 40.0)))
    assert "50.0 µm apart" in far[0]
    assert check_pair(None, confocal(), airyscan(minutes=99)) == []


@pytest.mark.req("CMP-01")
def test_find_pairs_by_time_and_stage() -> None:
    members = [
        confocal("c1", 0),
        airyscan("a1", 2),
        confocal("c2", 30, stage_um=(0.0, 0.0)),
        airyscan("a2", 33, stage_um=(1.0, 1.0)),
        airyscan("a3", 31, stage_um=(500.0, 0.0)),  # closer in time, but elsewhere
        confocal("c3", 60),
        airyscan("late", 200),
        airyscan("undated", acquired_utc=None),
    ]
    pairs, left = find_pairs(members, RULE)
    named = {(r.name, e.name) for r, e in pairs}
    assert named == {("c1", "a1"), ("c2", "a2")}
    assert {m.name for m in left} == {"c3", "a3", "late", "undated"}


def lines_volume(shape: tuple[int, int, int], seed: int = 1) -> np.ndarray:

    rng = np.random.default_rng(seed)
    data = np.zeros(shape, np.float32)
    for _ in range(10):
        y0, x0, angle = (
            rng.uniform(10, shape[1] - 10),
            rng.uniform(10, shape[2] - 10),
            rng.uniform(0, np.pi),
        )
        t = np.linspace(-shape[1], shape[1], 4 * shape[1])
        ys, xs = y0 + t * np.sin(angle), x0 + t * np.cos(angle)
        keep = (ys >= 0) & (ys < shape[1] - 1) & (xs >= 0) & (xs < shape[2] - 1)
        data[shape[0] // 2, ys[keep].astype(int), xs[keep].astype(int)] = 1.0
    return data


@pytest.mark.req("CMP-02")
def test_registration_recovers_shift_and_scale() -> None:
    from scipy import ndimage

    fine = lines_volume((16, 160, 160))
    voxel_enh, voxel_ref = (0.1, 0.04, 0.04), (0.1, 0.08, 0.08)
    shift = np.array([0.12, 0.31, -0.22])
    enhanced = ndimage.gaussian_filter(
        ndimage.shift(fine, -shift / np.array(voxel_enh), order=1), (2, 1.5, 1.5)
    )
    reference = ndimage.gaussian_filter(fine, (3, 2.5, 2.5))[:, ::2, ::2]
    r = register(reference, voxel_ref, enhanced, voxel_enh)
    assert r.shift_um == pytest.approx(tuple(shift), abs=0.01)
    assert r.scale == (1.0, 2.0, 2.0)
    assert r.correlation > 0.8
    assert 0.8 < r.overlap < 1.0
    assert r.to_reference([[0.0, 1.0, 1.0]])[0] == pytest.approx([0.12, 1.31, 0.78], abs=0.01)
    assert set(r.as_dict()) == {"shift_um", "scale", "error", "correlation", "overlap"}
    assert resample(fine, voxel_enh, voxel_enh) is not None
    assert resample(fine, voxel_ref, voxel_enh).shape == (16, 319, 319)
    assert _overlap((10, 10), (1, 10), np.array([20.0, 0.0])) == 0.0
    assert _overlap((10, 10), (1, 10), np.array([5.0, 0.0])) == 1.0


@dataclass
class Pair:
    reference: SyntheticField
    enhanced: SyntheticField
    reference_result: FieldResult
    enhanced_result: FieldResult


@pytest.fixture(scope="module")
def pair() -> Pair:
    """SYN-PAIR: a confocal-like and an SR-like image of the same filaments."""
    reference, enhanced = make_pair(
        np.random.default_rng(5),
        reference_optics=OpticsSpec((0.6, 0.2, 0.2)),
        enhanced_optics=OpticsSpec((0.45, 0.13, 0.13)),
        shift_um=SHIFT,
        signal_kept=0.7,
        n_single=14,
        shape=(24, 256, 256),
    )
    settings = AnalysisSettings(min_segments=5, min_length_total_um=5.0)
    return Pair(
        reference,
        enhanced,
        analyze_volume(
            reference.data, reference.voxel_size_um, expected_width_um(0.6, 0.2), settings
        ),
        analyze_volume(
            enhanced.data, enhanced.voxel_size_um, expected_width_um(0.45, 0.13), settings
        ),
    )


@pytest.mark.req("CMP-03")
def test_segment_matching(pair: Pair) -> None:
    assert distance_to_polyline(np.array([[1.0, 0.5]]), np.array([[0.0, 0.0], [0.0, 1.0]]))[
        0
    ] == pytest.approx(1.0)
    assert distance_to_polyline(np.array([[3.0, 4.0]]), np.array([[0.0, 0.0]]))[0] == 5.0
    registration = Registration(SHIFT, (1.0, 1.4, 1.4), 0.0, 1.0, 1.0)
    matches = match_segments(pair.reference_result, pair.enhanced_result, registration)
    assert len(matches) >= 0.7 * min(
        len(pair.reference_result.accepted), len(pair.enhanced_result.accepted)
    )
    assert all(m.coverage >= 0.7 for m in matches)
    assert len({m.reference_index for m in matches}) == len(matches)
    assert len({m.enhanced_index for m in matches}) == len(matches)
    truth = pair.reference.truth.lateral_fwhm_nm / pair.enhanced.truth.lateral_fwhm_nm
    assert np.median([m.ratio_lateral for m in matches]) == pytest.approx(truth, rel=0.02)
    row = matches[0].as_row()
    assert row["ratio_lateral"] == matches[0].ratio_lateral
    # Without the shift, the same filaments lie 0.4 µm apart: only segments that run
    # along the shift still match.
    unregistered = Registration((0.0, 0.0, 0.0), (1.0, 1.4, 1.4), 0.0, 1.0, 1.0)
    few = match_segments(pair.reference_result, pair.enhanced_result, unregistered)
    assert len(few) <= len(matches) // 3
    with pytest.raises(ValueError, match="tolerance"):
        match_segments(pair.reference_result, pair.enhanced_result, registration, tolerance_um=0)


@pytest.mark.req("CMP-04")
def test_improvement_statistics() -> None:
    reference = np.array([200.0, 210, 190, 205, 198, 202])
    enhanced = reference / np.array([1.5, 1.45, 1.55, 1.5, 1.48, 1.52])
    result = improvement(reference, enhanced, field_ratio=1.5)
    assert result is not None
    assert result.factor == pytest.approx(1.5, abs=0.01)
    assert result.ci_low <= result.factor <= result.ci_high
    assert result.n == 6
    assert result.p_value == pytest.approx(0.03125)  # all six differ the same way
    assert result.as_dict()["field_ratio"] == 1.5
    assert improvement([], []) is None
    single = improvement([200.0], [130.0], field_ratio=float("nan"))
    assert single is not None
    assert single.p_value is None
    assert single.field_ratio is None
    same = improvement([200.0, 190.0], [200.0, 190.0])
    assert same is not None
    assert same.p_value == 1.0
    with pytest.raises(ValueError, match="pair up"):
        improvement([1.0, 2.0], [1.0])


@pytest.mark.req("CMP-05")
def test_unpaired_comparison() -> None:
    rng = np.random.default_rng(0)
    reference = rng.normal(200, 5, 30)
    enhanced = rng.normal(140, 5, 25)
    result = unpaired(reference, np.ones(30), enhanced, np.ones(25))
    assert result is not None
    assert result.ratio == pytest.approx(200 / 140, rel=0.03)
    assert result.ci_low < result.ratio < result.ci_high
    assert result.p_value is not None
    assert result.p_value < 1e-6
    assert result.as_dict()["label"] == "unpaired"
    assert unpaired([], [], enhanced, np.ones(25)) is None
    lonely = unpaired([200.0], [1.0], [140.0], [1.0])
    assert lonely is not None
    assert lonely.p_value is None


def matched(ref_integral: float, enh_integral: float) -> MatchedSegment:
    return MatchedSegment(
        1, 1, 1.0, 3.0, 200, 130, 600, 450, 30, 30, 900, 700, ref_integral, enh_integral
    )


@pytest.mark.req("CMP-07")
def test_bleaching_check(pair: Pair) -> None:
    later = T0 + timedelta(minutes=4)
    faded = signal_change([matched(100, 70)], T0, later)
    assert faded is not None
    assert faded.first == "reference"
    assert faded.integral_ratio == pytest.approx(0.7)
    assert faded.drop == pytest.approx(0.3)
    assert faded.warning is not None
    assert "30%" in faded.warning
    reverse = signal_change([matched(100, 70)], later, T0)
    assert reverse is not None
    assert reverse.first == "enhanced"
    assert reverse.integral_ratio == pytest.approx(100 / 70)
    assert reverse.warning is None
    unknown = signal_change([matched(100, 70)], None, T0)
    assert unknown is not None
    assert unknown.first is None
    assert unknown.warning is None
    assert signal_change([], T0, later) is None
    assert signal_change([matched(100, 85)], T0, later).warning is None  # type: ignore[union-attr]
    # On real matches, the signal per µm does not depend on resolution or sampling.
    registration = Registration(SHIFT, (1.0, 1.4, 1.4), 0.0, 1.0, 1.0)
    matches = match_segments(pair.reference_result, pair.enhanced_result, registration)
    measured = signal_change(matches, T0, later)
    assert measured is not None
    assert measured.integral_ratio == pytest.approx(0.7, rel=0.03)


@pytest.mark.req("CMP-02", "CMP-03", "CMP-04", "CMP-05", "CMP-07", "THE-04")
def test_compare_fields(pair: Pair) -> None:
    ref_member, enh_member = confocal(), airyscan(minutes=4)
    paired = compare_fields(
        pair.reference_result,
        pair.enhanced_result,
        pair.reference.data,
        pair.enhanced.data,
        ref_member,
        enh_member,
        rule_id=RULE.id,
        spec={
            "improvement_lateral_min": 1.3,
            "improvement_axial_min": 1.5,
            "lateral_width_nm_max": 1,
        },
    )
    assert paired.kind == PAIRED
    assert paired.status == "EVALUATED"
    assert paired.registration is not None
    assert paired.registration.shift_um == pytest.approx(SHIFT, abs=0.01)
    truth = pair.reference.truth
    sr = pair.enhanced.truth
    assert paired.lateral is not None
    assert paired.axial is not None
    assert paired.lateral.factor == pytest.approx(
        truth.lateral_fwhm_nm / sr.lateral_fwhm_nm, rel=0.02
    )
    assert paired.axial.factor == pytest.approx(truth.axial_fwhm_nm / sr.axial_fwhm_nm, rel=0.02)
    assert paired.lateral.field_ratio == pytest.approx(paired.lateral.factor, rel=0.02)
    assert [c.passed for c in paired.checks] == [True, False]
    assert paired.spec_status == FAIL
    assert any("photobleaching" in w for w in paired.warnings)
    record = paired.as_dict()
    assert record["matched_segments"] == len(paired.matches)
    assert record["improvement_lateral"]["factor"] == paired.lateral.factor

    alone = compare_fields(
        pair.reference_result,
        pair.enhanced_result,
        pair.reference.data,
        pair.enhanced.data,
        ref_member,
        enh_member,
        paired=False,
        spec={"improvement_lateral_min": 1.3},
    )
    assert alone.kind == UNPAIRED
    assert alone.registration is None
    assert alone.matches == ()
    assert alone.unpaired_lateral is not None
    assert alone.unpaired_lateral.ratio == pytest.approx(paired.lateral.factor, rel=0.03)
    assert alone.spec_status == PASS
    assert any("unpaired" in n for n in alone.notes)

    strict = compare_fields(
        pair.reference_result,
        pair.enhanced_result,
        pair.reference.data,
        pair.enhanced.data,
        confocal(acquired_utc=None),
        enh_member,
        min_coverage=1.0,
        tolerance_um=0.001,
        spec={"improvement_lateral_min": 1.3},
    )
    assert strict.status == "NOT EVALUATED"
    assert strict.spec_status == NOT_EVALUATED
    assert strict.lateral is None
    assert strict.signal is None
    assert (
        compare_fields(
            pair.reference_result,
            pair.enhanced_result,
            pair.reference.data,
            pair.enhanced.data,
            confocal(acquired_utc=None),
            enh_member,
            paired=False,
        ).spec_status
        == NO_LIMITS
    )


@pytest.mark.req("CMP-02")
def test_large_shift_and_low_overlap(pair: Pair) -> None:
    """A view of one corner of the field, placed at the image's origin, is still found."""
    data = pair.enhanced.data
    n = data.shape[1] // 3
    corner = np.full_like(data, int(np.median(data)))
    corner[:, :n, :n] = data[:, -n:, -n:]
    result = compare_fields(
        pair.reference_result,
        pair.enhanced_result,
        pair.reference.data,
        corner,
        confocal(),
        airyscan(),
    )
    assert result.registration is not None
    offset = (data.shape[1] - n) * pair.enhanced.voxel_size_um[1]
    expected = (SHIFT[0], SHIFT[1] + offset, SHIFT[2] + offset)
    assert result.registration.shift_um == pytest.approx(expected, abs=0.02)  # half a voxel
    assert result.registration.overlap < 0.5
    assert any("overlaps the reference" in w for w in result.warnings)
