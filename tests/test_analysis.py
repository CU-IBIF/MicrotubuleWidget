"""Tests for the analysis pipeline: selection, summaries, checks (SEG-04 … SEG-14, MET-04 … MET-09)."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from helpers import EXPECTED, VOXEL, line, stack
from microtubulewidget.analysis import (
    ACCEPTED,
    EVALUATED,
    NOT_EVALUATED,
    REASONS,
    FieldResult,
    SegmentResult,
    analyze_volume,
    detector_saturation,
)
from microtubulewidget.measure.crosssection import OUTLIER
from microtubulewidget.measure.segment import flag_outliers
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.synthetic import SyntheticField, make_microtubule_field
from microtubulewidget.theory import corrected_fwhm_nm, expected_width_um


def analyse(field: SyntheticField, settings: AnalysisSettings | None = None) -> FieldResult:
    return analyze_volume(
        field.data, field.voxel_size_um, expected_width_um(*field.optics.fwhm_um[:2]), settings
    )


@pytest.fixture(scope="module")
def defect_field() -> tuple[SyntheticField, FieldResult]:
    field = make_microtubule_field(
        np.random.default_rng(1), n_single=12, n_bundles=2, n_tilted=2, n_saturated=1
    )
    return field, analyse(field)


@pytest.fixture(scope="module")
def dense_field() -> tuple[SyntheticField, FieldResult]:
    field = make_microtubule_field(
        np.random.default_rng(4), shape=(24, 384, 384), n_single=30, length_um=(4.0, 10.0)
    )
    return field, analyse(field)


@pytest.mark.req("SEG-13", "MET-04", "MET-07")
def test_every_segment_is_counted_once_with_a_known_status(
    defect_field: tuple[SyntheticField, FieldResult],
) -> None:
    _, result = defect_field
    counts = result.counts()
    assert list(counts) == [ACCEPTED, *REASONS]
    assert sum(counts.values()) == len(result.segments) > 0
    assert counts[ACCEPTED] == len(result.accepted)
    for segment in result.accepted:
        m = segment.measurement
        assert m.n_ok >= 1
        assert segment.length_um >= result.settings.min_length_um
        assert m.lateral_fwhm_se_nm > 0
        assert m.axial_fwhm_se_nm > 0
        assert m.profile_fwhm_nm == pytest.approx(m.lateral_fwhm_nm, rel=0.03)
        assert m.snr >= result.settings.min_snr
        assert segment.sbr >= result.settings.min_sbr
        assert m.peak > 0
        assert m.integral > 0


@pytest.mark.req("SEG-07", "SEG-09", "SEG-10")
def test_injected_defects_are_rejected_for_their_reason(
    defect_field: tuple[SyntheticField, FieldResult],
) -> None:
    field, result = defect_field
    statuses = {s.status for s in result.segments}
    assert {"saturated", "tilted", "bundle"} <= statuses
    assert result.saturated_fraction > 0
    for segment in result.segments:
        if segment.status == "saturated":
            assert segment.measurement.saturated
        if segment.status == "tilted":
            assert segment.measurement.tilt_deg > result.settings.max_tilt_deg
    accepted = np.array([s.measurement.lateral_fwhm_nm for s in result.accepted])
    assert np.all(np.abs(accepted / field.truth.lateral_fwhm_nm - 1) < 0.03)


@pytest.mark.req("SEG-04", "SEG-05", "SEG-08", "SEG-10", "SEG-14")
def test_thresholds_move_segments_between_reasons(
    defect_field: tuple[SyntheticField, FieldResult],
) -> None:
    field, base = defect_field
    strict = analyse(
        field,
        AnalysisSettings(min_length_um=4.0, min_curvature_radius_um=3.0, min_snr=200.0),
    )
    counts = strict.counts()
    assert counts["short"] > base.counts()["short"]
    assert counts[ACCEPTED] == 0
    assert counts["low_snr"] > 0
    assert strict.status == NOT_EVALUATED
    assert strict.lateral is None
    assert any("SEG-14" in w for w in strict.warnings)
    low_sbr = analyse(field, AnalysisSettings(min_sbr=50.0))
    assert low_sbr.counts()["low_sbr"] > 0
    deep = analyse(field, AnalysisSettings(max_tilt_deg=0.0))
    assert deep.counts()["tilted"] > base.counts()["tilted"]


@pytest.mark.req("MET-05", "MET-08", "SEG-14")
def test_field_summary_of_a_dense_field(dense_field: tuple[SyntheticField, FieldResult]) -> None:
    field, result = dense_field
    assert result.status == EVALUATED
    assert len(result.accepted) >= 15
    assert result.accepted_length_um >= 20.0
    assert result.lateral is not None
    assert result.axial is not None
    lengths = np.array([s.length_um for s in result.accepted])
    widths = np.array([s.measurement.lateral_fwhm_nm for s in result.accepted])
    assert result.lateral.mean == pytest.approx(np.average(widths, weights=lengths))
    assert result.lateral.ci95_low < result.lateral.mean < result.lateral.ci95_high
    assert result.lateral.mean == pytest.approx(field.truth.lateral_fwhm_nm, rel=0.01)
    assert result.axial.mean == pytest.approx(field.truth.axial_fwhm_nm, rel=0.01)
    assert result.lateral_corrected_nm == pytest.approx(corrected_fwhm_nm(result.lateral.mean))
    assert result.warnings == ()
    unweighted = analyse(field, AnalysisSettings(length_weighted=False))
    assert unweighted.lateral is not None
    assert unweighted.lateral.mean == pytest.approx(
        np.mean([s.measurement.lateral_fwhm_nm for s in unweighted.accepted])
    )


@pytest.mark.req("NFR-04")
def test_reanalysis_is_identical(defect_field: tuple[SyntheticField, FieldResult]) -> None:
    field, first = defect_field
    second = analyse(field)
    assert first.counts() == second.counts()
    assert first.lateral == second.lateral
    assert first.axial == second.axial
    for a, b in zip(first.segments, second.segments, strict=True):
        np.testing.assert_array_equal(np.array(_numbers(a)), np.array(_numbers(b)))


def _numbers(segment: SegmentResult) -> list[float]:
    m = segment.measurement
    values = [m.lateral_fwhm_nm, m.axial_fwhm_nm, m.profile_fwhm_nm, m.snr, m.tilt_deg]
    values += [c for s in m.stations for c in s.centre_um]
    return values


@pytest.mark.req("MET-09", "SEG-07")
def test_sampling_and_saturation_checks() -> None:
    volume = stack([line((2.5, 0.5), (2.5, 4.5))]).astype(np.float32)
    coarse = analyze_volume(volume[:, ::3, ::3], (0.13, 0.15, 0.15), EXPECTED)
    assert any("lateral pixel" in w and "MET-09" in w for w in coarse.warnings)
    thick = analyze_volume(volume[::3], (0.39, 0.05, 0.05), EXPECTED)
    assert any("z step" in w for w in thick.warnings)
    assert any("floating-point" in w for w in thick.warnings)
    assert coarse.saturation_level is None

    clipped = np.minimum(stack([line((2.5, 0.5), (2.5, 4.5))]), 511).astype(np.uint16)
    result = analyze_volume(clipped, VOXEL, EXPECTED)
    assert result.saturation_level == 511.0  # PSFWidget finds the clipping plateau (2^9 - 1)
    assert result.saturated_fraction > 0.001
    assert any("saturated" in w for w in result.warnings)
    assert {s.status for s in result.segments} == {"saturated"}


@pytest.mark.req("SEG-07")
def test_saturation_level_sources() -> None:
    data = np.zeros((4, 4, 4), dtype=np.uint16)
    assert detector_saturation(data, 1000.0) == 1000.0
    assert detector_saturation(data, None) == 65535.0
    assert detector_saturation(data, None, nominal=4095.0) == 4095.0
    assert detector_saturation(data.astype(np.float32), None) is None


@pytest.mark.req("SEG-11")
def test_excluded_regions_are_not_measured() -> None:
    volume = stack([line((2.5, 0.5), (2.5, 4.5))])
    exclude = np.ones(volume.shape[1:], dtype=bool)
    result = analyze_volume(volume, VOXEL, EXPECTED, exclude=exclude)
    assert {s.status for s in result.segments} == {"masked"}


@pytest.mark.req("SEG-06", "SEG-09")
def test_station_outliers_are_flagged(defect_field: tuple[SyntheticField, FieldResult]) -> None:
    _, result = defect_field
    stations = result.accepted[0].measurement.stations
    good = [s for s in stations if s.ok]
    assert good[0].lateral is not None
    wide = replace(good[0], lateral=replace(good[0].lateral, fwhm=good[0].lateral.fwhm * 1.5))
    changed = tuple(wide if s is good[0] else s for s in stations)
    flagged = flag_outliers(changed, 1.6, 4.0)
    assert flagged[stations.index(good[0])].status == OUTLIER
    assert sum(s.status == OUTLIER for s in flagged) == 1
    assert flag_outliers(stations[:3], 1.6, 4.0) == stations[:3]
    assert math.isfinite(result.accepted[0].measurement.min_radius_um)
