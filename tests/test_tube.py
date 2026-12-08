"""Tests for the labelled-microtubule model (MET-08; METHOD.md §2)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import integrate

from microtubulewidget.theory import (
    FWHM_PER_SIGMA,
    TubeModel,
    convolved_fwhm_nm,
    corrected_fwhm_nm,
    profile_fwhm,
)


@pytest.mark.req("MET-08")
def test_projection_matches_numerical_integration_of_the_shell() -> None:
    tube = TubeModel(12.5, 30.0)
    area = math.pi * (30.0**2 - 12.5**2)
    for offset in (0.0, 5.0, 12.4, 12.6, 20.0, 29.9):
        # Integrate the uniform shell along the line of sight at this offset.
        def inside(y: float, x: float = offset) -> float:
            r = math.hypot(x, y)
            return 1.0 if 12.5 <= r <= 30.0 else 0.0

        reference, _ = integrate.quad(inside, -30.0, 30.0, points=[-12.5, 12.5], limit=200)
        assert tube.projected(np.array([offset]))[0] == pytest.approx(reference / area, abs=2e-4)
    x = np.linspace(-31, 31, 20001)
    assert np.trapezoid(tube.projected(x), x) == pytest.approx(1.0, rel=1e-4)


@pytest.mark.req("MET-08")
def test_tube_widths() -> None:
    tube = TubeModel()
    assert tube.sigma_nm == pytest.approx(math.sqrt((12.5**2 + 30.0**2) / 4))
    assert tube.equivalent_fwhm_nm == pytest.approx(FWHM_PER_SIGMA * tube.sigma_nm)
    assert tube.fwhm_nm == pytest.approx(53.4, abs=0.1)  # METHOD.md §2 table
    solid = TubeModel(0.0, 30.0)  # a solid rod: projection is a semicircle-like ellipse
    assert solid.fwhm_nm == pytest.approx(2 * 30.0 * math.sqrt(3) / 2, rel=1e-3)


@pytest.mark.req("MET-08")
@pytest.mark.parametrize("lsf", [100.0, 176.0, 250.0, 600.0])
def test_convolved_width_is_close_to_quadrature(lsf: float) -> None:
    tube = TubeModel()
    exact = convolved_fwhm_nm(lsf, tube)
    quadrature = math.hypot(lsf, tube.equivalent_fwhm_nm)
    assert lsf < exact == pytest.approx(quadrature, rel=0.006)
    # The quadrature correction recovers the line-spread width within 0.6% for
    # line-spread widths of 100 nm and more (METHOD.md §2).
    assert corrected_fwhm_nm(exact, tube) == pytest.approx(lsf, rel=0.006)


@pytest.mark.req("MET-08")
def test_convolved_width_reproduces_method_table() -> None:
    """METHOD.md §3: a 176 nm (1 AU confocal) PSF gives a 180 nm microtubule."""
    assert convolved_fwhm_nm(175.7) == pytest.approx(180.0, abs=0.2)
    assert convolved_fwhm_nm(123.8) == pytest.approx(129.8, abs=0.2)


def test_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="radii"):
        TubeModel(30.0, 12.5)
    with pytest.raises(ValueError, match="positive"):
        convolved_fwhm_nm(0.0)
    assert math.isnan(corrected_fwhm_nm(10.0))
    with pytest.raises(ValueError, match="half maximum"):
        profile_fwhm(np.arange(5.0), np.ones(5))


def test_profile_fwhm_of_a_gaussian() -> None:
    x = np.linspace(-500, 500, 2001)
    sigma = 80.0
    assert profile_fwhm(x, np.exp(-0.5 * (x / sigma) ** 2)) == pytest.approx(
        FWHM_PER_SIGMA * sigma, rel=1e-4
    )
