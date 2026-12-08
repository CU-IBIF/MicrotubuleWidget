"""Tests for field summaries (MET-05)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from microtubulewidget.measure import summarise


@pytest.mark.req("MET-05")
def test_unweighted_summary_matches_numpy() -> None:
    values = np.array([180.0, 182.0, 185.0, 179.0, 190.0])
    s = summarise(values)
    assert s.n == 5
    assert s.mean == pytest.approx(values.mean())
    assert s.sd == pytest.approx(values.std(ddof=1))
    assert s.median == pytest.approx(182.0)
    assert s.iqr == pytest.approx(np.percentile(values, 75) - np.percentile(values, 25))
    assert s.ci95_low < s.mean < s.ci95_high


@pytest.mark.req("MET-05")
def test_length_weighting_and_bootstrap_coverage() -> None:
    s = summarise([100.0, 200.0], [3.0, 1.0])
    assert s.mean == pytest.approx(125.0)
    rng = np.random.default_rng(3)
    covered = 0
    for _ in range(200):
        sample = rng.normal(180.0, 10.0, 30)
        summary = summarise(sample, rng.uniform(1, 5, 30), draws=500, seed=int(rng.integers(1000)))
        covered += summary.ci95_low <= 180.0 <= summary.ci95_high
    assert 0.88 <= covered / 200 <= 0.99


@pytest.mark.req("MET-05", "NFR-04")
def test_summaries_are_reproducible_and_edge_cases_are_defined() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert summarise(values, seed=7) == summarise(values, seed=7)
    empty = summarise([])
    assert empty.n == 0
    assert math.isnan(empty.mean)
    one = summarise([5.0])
    assert one.mean == 5.0
    assert math.isnan(one.ci95_low)
    assert math.isnan(one.sd)
    assert math.isnan(summarise(values, draws=0).ci95_high)
    assert summarise([1.0, 3.0], [0.0, 0.0]).mean == 2.0
    with pytest.raises(ValueError, match="same shape"):
        summarise([1.0, 2.0], [1.0])
    with pytest.raises(ValueError, match="negative"):
        summarise([1.0, 2.0], [1.0, -1.0])
