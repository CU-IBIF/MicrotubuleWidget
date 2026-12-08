"""Tests for centrelines and curvature (SEG-02, SEG-05)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from microtubulewidget.segment import fit_centreline


@pytest.mark.req("SEG-02")
def test_straight_staircase_gives_the_true_line() -> None:
    t = np.arange(0, 80)
    pixels = np.column_stack([np.rint(10 + 0.3 * t), t])  # 16.7° staircase
    curve = fit_centreline(pixels, 0.05)
    assert curve.length_um == pytest.approx(79 * 0.05 * math.hypot(1, 0.3), rel=0.01)
    angle = np.degrees(np.arctan2(*curve.tangent(np.linspace(0.5, 3.5, 20)).T))
    assert np.abs(angle - np.degrees(np.arctan(0.3))).max() < 3.0
    assert curve.min_turning_radius_um() > 20.0
    mid = curve.position([curve.length_um / 2])[0]
    assert mid[0] == pytest.approx((10 + 0.3 * 39.5) * 0.05, abs=0.03)


@pytest.mark.req("SEG-05")
@pytest.mark.parametrize("radius_um", [1.0, 2.0, 5.0])
def test_turning_radius_of_an_arc(radius_um: float) -> None:
    angle = np.linspace(0, 2.5 / radius_um, 400)
    points = np.column_stack([radius_um * np.sin(angle), radius_um * (1 - np.cos(angle))]) / 0.01
    curve = fit_centreline(points, 0.01, smoothing_px=0.01)
    assert curve.min_turning_radius_um() == pytest.approx(radius_um, rel=0.05)
    middle = curve.curvature(np.linspace(0.5, 2.0, 10))
    assert np.allclose(middle, 1 / radius_um, rtol=0.05)


@pytest.mark.req("SEG-02")
def test_extensions_continue_along_the_end_tangents() -> None:
    points = np.column_stack([np.zeros(20), np.arange(20.0)])
    curve = fit_centreline(points, 0.1, extend_um=0.5)
    assert curve.length_um == pytest.approx(1.9 + 1.0)
    start, end = curve.position([0.0, curve.length_um])
    assert start == pytest.approx([0.0, -0.5], abs=1e-6)
    assert end == pytest.approx([0.0, 2.4], abs=1e-6)
    assert curve.curvature([0.0])[0] == 0.0
    assert curve.tangent([0.1])[0] == pytest.approx([0.0, 1.0], abs=1e-6)


@pytest.mark.req("SEG-02")
def test_short_inputs() -> None:
    with pytest.raises(ValueError, match="two"):
        fit_centreline([[1, 1]], 0.05)
    with pytest.raises(ValueError, match="distinct"):
        fit_centreline([[1, 1], [1, 1]], 0.05)
    two = fit_centreline([[0, 0], [0, 1]], 0.05)
    assert two.length_um == pytest.approx(0.05)
    assert two.min_turning_radius_um() == math.inf
