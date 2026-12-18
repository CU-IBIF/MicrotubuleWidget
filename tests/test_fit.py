"""Tests for the 1D Gaussian profile fit (MET-01, MET-02, MET-06)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from microtubulewidget.measure import FitError, fit_profile
from microtubulewidget.theory import FWHM_PER_SIGMA


def gaussian(
    x: np.ndarray, a: float, c: float, fwhm: float, b: float, m: float = 0.0
) -> np.ndarray:
    s = fwhm / FWHM_PER_SIGMA
    y = a * np.exp(-0.5 * ((x - c) / s) ** 2) + b + m * (x - x.mean())
    return np.asarray(y, dtype=float)


@pytest.mark.req("MET-01", "MET-02", "MET-06")
@pytest.mark.parametrize("fwhm", [2.0, 4.0, 12.0])
@pytest.mark.parametrize("centre", [-0.37, 0.0, 0.5])
def test_noiseless_profiles_are_recovered(fwhm: float, centre: float) -> None:
    x = np.arange(-3 * fwhm, 3 * fwhm + 0.5, 1.0)
    fit = fit_profile(x, gaussian(x, 100.0, centre, fwhm, 10.0), fwhm_guess=fwhm * 1.3)
    assert fit.fwhm == pytest.approx(fwhm, rel=1e-6)
    assert fit.centre == pytest.approx(centre, abs=1e-6)
    assert fit.amplitude == pytest.approx(100.0, rel=1e-6)
    assert fit.offset == pytest.approx(10.0, rel=1e-6)
    assert fit.r_squared == pytest.approx(1.0)
    assert fit.integral == pytest.approx(100.0 * fwhm / FWHM_PER_SIGMA * math.sqrt(2 * math.pi))


@pytest.mark.req("MET-01")
def test_linear_background_is_fitted_when_asked() -> None:
    x = np.arange(-12.0, 12.5, 1.0)
    y = gaussian(x, 50.0, 0.2, 4.0, 20.0, m=0.8)
    with_slope = fit_profile(x, y, fwhm_guess=5.0, slope=True)
    assert with_slope.fwhm == pytest.approx(4.0, rel=1e-6)
    assert with_slope.slope == pytest.approx(0.8, rel=1e-6)
    without = fit_profile(x, y, fwhm_guess=5.0, slope=False)
    assert without.slope == 0.0
    assert abs(without.fwhm - 4.0) > abs(with_slope.fwhm - 4.0)


@pytest.mark.req("MET-06")
def test_standard_error_matches_the_scatter_of_noisy_fits() -> None:
    rng = np.random.default_rng(1)
    x = np.arange(-10.0, 10.5, 0.5)
    truth = gaussian(x, 100.0, 0.0, 4.0, 10.0)
    fits = [fit_profile(x, truth + rng.normal(0, 3.0, x.size), fwhm_guess=4.0) for _ in range(300)]
    widths = np.array([f.fwhm for f in fits])
    reported = np.median([f.fwhm_se for f in fits])
    assert widths.mean() == pytest.approx(4.0, rel=0.01)
    assert reported == pytest.approx(widths.std(ddof=1), rel=0.2)


@pytest.mark.req("MET-06")
@pytest.mark.parametrize(
    ("x", "y", "message"),
    [
        (np.arange(5.0), np.arange(5.0), "fewer than"),
        (np.arange(20.0), np.ones(20), "flat"),
        (np.arange(20.0), np.r_[np.ones(19), np.nan], "non-finite"),
        (
            np.arange(20.0),
            -gaussian(np.arange(20.0), 10.0, 10.0, 3.0, 0.0),
            "positive peak|outside",
        ),
        (np.arange(20.0), np.linspace(0.0, 1.0, 20) ** 3, "outside|wider|failed"),
    ],
)
def test_unphysical_or_degenerate_profiles_are_refused(
    x: np.ndarray, y: np.ndarray, message: str
) -> None:
    with pytest.raises(FitError, match=message):
        fit_profile(x, y, fwhm_guess=3.0)
