"""Accuracy and selection on synthetic fields (NFR-01, NFR-02).

The full study, over more fields and configurations, is
``tools/width_accuracy.py`` (docs/validation/width_accuracy.md).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from microtubulewidget.analysis import analyze_volume
from microtubulewidget.benchmark import (
    CROSSING,
    VALID,
    SegmentTruth,
    segment_truth,
    selection_score,
)
from microtubulewidget.synthetic import OpticsSpec, make_microtubule_field
from microtubulewidget.theory import expected_width_um


@pytest.mark.req("NFR-01", "MET-01", "MET-02", "MET-05")
@pytest.mark.parametrize(
    ("psf_um", "snr"),
    [((0.30, 0.09, 0.09), 20.0), ((0.60, 0.20, 0.20), 20.0), ((0.90, 0.39, 0.39), 30.0)],
)
def test_width_accuracy_at_nyquist(psf_um: tuple[float, float, float], snr: float) -> None:
    expected = expected_width_um(psf_um[0], psf_um[1])
    pixel = round(expected[1] / 2.5, 3)
    step = round(expected[0] / 2.5, 3)
    shape = (math.ceil(5 * expected[0] / step), int(15 / pixel), int(15 / pixel))
    field = make_microtubule_field(
        np.random.default_rng(0),
        shape=shape,
        voxel_size_um=(step, pixel, pixel),
        optics=OpticsSpec(psf_um),
        n_single=14,
        peak_snr=snr,
    )
    result = analyze_volume(field.data, field.voxel_size_um, expected)
    assert result.lateral is not None
    assert result.axial is not None
    assert abs(result.lateral.mean / field.truth.lateral_fwhm_nm - 1) <= 0.02
    assert abs(result.axial.mean / field.truth.axial_fwhm_nm - 1) <= 0.02
    segments = np.array([s.measurement.lateral_fwhm_nm for s in result.accepted])
    assert abs(np.median(segments) / field.truth.lateral_fwhm_nm - 1) <= 0.02


@pytest.mark.req("NFR-02", "SEG-03", "SEG-06", "SEG-07", "SEG-09", "SEG-10")
def test_selection_on_fields_with_defects() -> None:
    truths: list[SegmentTruth] = []
    for seed in range(6):
        field = make_microtubule_field(
            np.random.default_rng(seed), n_single=12, n_bundles=3, n_tilted=3, n_saturated=2
        )
        result = analyze_volume(
            field.data, field.voxel_size_um, expected_width_um(*field.optics.fwhm_um[:2])
        )
        truths += segment_truth(result, field)
    score = selection_score(truths)
    assert score.valid >= 30
    assert score.defects >= 60
    assert score.acceptance >= 0.90
    assert score.rejection >= 0.95
    assert sum(n for n, _ in score.by_class.values()) == len(truths)


@pytest.mark.req("NFR-02")
def test_truth_decisions() -> None:
    def truth(cls: str, status: str, label: str = "single") -> SegmentTruth:
        return SegmentTruth(1, 0, 0.0, 1.0, 5.0, cls, status, label)

    assert truth(VALID, "accepted").correct
    assert not truth(VALID, "crowded").correct
    assert truth("bundle", "bundle", "bundle").correct
    assert truth("bundle", "short", "bundle").correct  # tested first, judged on the data
    assert not truth("bundle", "accepted", "bundle").correct
    assert truth(CROSSING, "tilted", "tilted").correct  # a crowded tilted filament
    assert not truth(CROSSING, "accepted").correct
    assert truth("ineligible", "accepted").correct
    empty = selection_score([])
    assert math.isnan(empty.acceptance)
    assert math.isnan(empty.rejection)
