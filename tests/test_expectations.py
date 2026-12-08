"""Tests for measured against expected widths (THE-02, THE-04, THE-05)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime

import numpy as np
import pytest

from microtubulewidget.analysis import NOT_EVALUATED as NOT_EVALUATED_FIELD
from microtubulewidget.analysis import FieldResult, analyze_volume
from microtubulewidget.beadlink import BeadReference
from microtubulewidget.expectations import (
    FAIL,
    NO_LIMITS,
    NOT_EVALUATED,
    PASS,
    evaluate,
    measured_lateral_profile,
    profile_rows,
)
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.synthetic import make_microtubule_field
from microtubulewidget.theory import expected_width_um, profile_fwhm
from microtubulewidget.theory.predict import PROCESSED_NOTE, gaussian_prediction


@pytest.fixture(scope="module")
def result() -> FieldResult:
    field = make_microtubule_field(np.random.default_rng(4), n_single=14)
    return analyze_volume(
        field.data,
        field.voxel_size_um,
        expected_width_um(*field.optics.fwhm_um[:2]),
        AnalysisSettings(min_segments=5, min_length_total_um=5.0),
    )


def bead(lateral_um: float = 0.21) -> BeadReference:
    return BeadReference(
        session_id=3,
        configuration="scope / 63x / green / confocal",
        file_name="beads.tif",
        acquired_utc=datetime(2026, 11, 2, tzinfo=UTC),
        days_apart=1.0,
        lateral_um=lateral_um,
        axial_um=0.6,
        n_beads=12,
        prediction=gaussian_prediction(0.6, lateral_um),
    )


@pytest.mark.req("THE-02", "THE-03", "THE-04")
def test_ratios_and_spec(result: FieldResult) -> None:
    assert result.lateral is not None
    assert result.axial is not None
    prediction = gaussian_prediction(0.6, 0.2)
    spec = {
        "lateral_width_nm_max": 260.0,
        "ratio_lateral_max": 1.3,
        "improvement_lateral_min": 1.3,  # a pair limit: not checked here
    }
    e = evaluate(result, prediction, bead(), spec)
    assert e.ratio_lateral == pytest.approx(result.lateral.mean / prediction.lateral_nm)
    assert e.ratio_axial == pytest.approx(result.axial.mean / prediction.axial_nm)
    assert e.bead_ratio_lateral < e.ratio_lateral  # the bead PSF is wider
    assert [c.name for c in e.checks] == ["lateral_width_nm_max", "ratio_lateral_max"]
    assert e.spec_status == PASS
    assert e.notes == ()
    failing = evaluate(result, prediction, None, {"lateral_width_nm_max": 150.0})
    assert failing.spec_status == FAIL
    assert not failing.checks[0].passed
    assert math.isnan(failing.bead_ratio_lateral)
    assert evaluate(result, prediction).spec_status == NO_LIMITS
    assert (
        evaluate(result, prediction, spec={"improvement_lateral_min": 1.3}).spec_status
        == NO_LIMITS
    )
    not_evaluated = replace(result, status=NOT_EVALUATED_FIELD)
    assert evaluate(not_evaluated, prediction, spec=spec).spec_status == NOT_EVALUATED
    no_prediction = evaluate(result, None, spec={"ratio_lateral_max": 1.3})
    assert math.isnan(no_prediction.ratio_lateral)
    assert no_prediction.spec_status == NOT_EVALUATED  # no value to check
    processed = evaluate(result, prediction, processed=True, notes=["x"])
    assert processed.notes == ("x", PROCESSED_NOTE)
    record = e.as_dict()
    assert record["spec_status"] == PASS
    assert record["bead"]["session_id"] == 3
    assert record["prediction"]["lateral_nm"] == prediction.lateral_nm
    assert no_prediction.as_dict()["ratio_lateral"] is None


@pytest.mark.req("THE-05")
def test_profiles(result: FieldResult) -> None:
    assert result.lateral is not None
    measured = measured_lateral_profile(result)
    assert measured is not None
    x, y = measured
    assert np.all(np.diff(x) > 0)
    assert y.max() == pytest.approx(1.0, abs=0.1)
    # The binned average has about the measured width.
    assert 1000 * profile_fwhm(x, y) == pytest.approx(result.lateral.mean, rel=0.05)
    rows = profile_rows(result, evaluate(result, gaussian_prediction(0.6, 0.2), bead()))
    sources = {(r["quantity"], r["source"]) for r in rows}
    assert sources == {
        ("lateral", "measured average"),
        ("lateral", "measured fit"),
        ("axial", "measured fit"),
        ("lateral", "predicted"),
        ("axial", "predicted"),
        ("lateral", "bead predicted"),
        ("axial", "bead predicted"),
    }
    assert {(r["quantity"], r["source"]) for r in profile_rows(result, None)} == {
        ("lateral", "measured average"),
        ("lateral", "measured fit"),
        ("axial", "measured fit"),
    }
    empty = replace(result, segments=(), lateral=None, axial=None)
    assert measured_lateral_profile(empty) is None
    assert profile_rows(empty, None) == []
