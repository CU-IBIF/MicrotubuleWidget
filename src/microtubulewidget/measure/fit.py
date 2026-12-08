"""Gaussian fits to cross-section profiles (MET-01, MET-02, MET-06).

The model is ``A · exp(−(x − c)² / 2σ²) + b + m · (x − x̄)``, with the
slope term optional (lateral profiles, where a neighbouring structure or
cell background can tilt the baseline). Fitted with Levenberg–Marquardt and
an analytic Jacobian, as PSFWidget's bead fits; PSFWidget's own 1D fit has
no slope term, so this one is separate.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy import optimize

from microtubulewidget.theory.tube import FWHM_PER_SIGMA

_TOLERANCE = 1e-10


class FitError(RuntimeError):
    """The fit did not converge or its result is not physical."""


@dataclass(frozen=True)
class ProfileFit:
    """Result of a profile fit; lengths in the units of the coordinates."""

    amplitude: float
    centre: float
    fwhm: float
    offset: float
    slope: float
    fwhm_se: float
    """Standard error of the FWHM from the fit covariance."""
    r_squared: float
    residual_sd: float
    """Standard deviation of the residuals (counts)."""

    @property
    def integral(self) -> float:
        """Area under the Gaussian, ``A · σ · √(2π)`` (for the bundle test, SEG-09)."""
        return self.amplitude * self.fwhm / FWHM_PER_SIGMA * math.sqrt(2.0 * math.pi)


def _model(
    x: NDArray[np.float64], a: float, c: float, s: float, b: float, m: float, x0: float
) -> NDArray[np.float64]:
    return np.asarray(a * np.exp(-0.5 * ((x - c) / s) ** 2) + b + m * (x - x0), dtype=np.float64)


def fit_profile(
    x: ArrayLike,
    y: ArrayLike,
    *,
    fwhm_guess: float,
    slope: bool = False,
) -> ProfileFit:
    """Fit a Gaussian with offset (and optionally a linear slope) to a profile.

    Parameters
    ----------
    x, y
        Coordinates (increasing) and values.
    fwhm_guess
        Starting FWHM, in the units of ``x``.
    slope
        Whether to fit a linear background slope.

    Raises
    ------
    FitError
        If the profile is too short or flat, the fit fails, or the result is
        not physical (no positive peak, centre outside the profile, width
        not narrower than the profile).
    """
    xs = np.asarray(x, dtype=np.float64)
    ys = np.asarray(y, dtype=np.float64)
    n_params = 5 if slope else 4
    if xs.size != ys.size or xs.size < n_params + 3:
        raise FitError(f"profile has fewer than {n_params + 3} points")
    if not np.all(np.isfinite(ys)):
        raise FitError("profile has non-finite values")
    low, high = float(ys.min()), float(ys.max())
    if high <= low:
        raise FitError("profile is flat")
    x0 = float(xs.mean())
    span = float(xs[-1] - xs[0])
    edge = max(2, xs.size // 8)
    base = float(np.median(np.concatenate([ys[:edge], ys[-edge:]])))
    start = [high - base, float(xs[int(np.argmax(ys))]), fwhm_guess / FWHM_PER_SIGMA, base]
    if slope:
        start.append(float((ys[-edge:].mean() - ys[:edge].mean()) / max(span, 1e-12)))

    def model(xv: NDArray[np.float64], *p: float) -> NDArray[np.float64]:
        return _model(xv, p[0], p[1], p[2], p[3], p[4] if slope else 0.0, x0)

    def jacobian(xv: NDArray[np.float64], *p: float) -> NDArray[np.float64]:
        a, c, s = p[0], p[1], p[2]
        u = (xv - c) / s
        g = np.exp(-0.5 * u * u)
        columns = [g, a * g * u / s, a * g * u * u / s, np.ones_like(xv)]
        if slope:
            columns.append(xv - x0)
        return np.column_stack(columns)

    try:
        # An ill-conditioned fit can overflow in the covariance; its standard
        # error is then infinite and the quality checks reject it.
        with warnings.catch_warnings(), np.errstate(over="ignore", invalid="ignore"):
            warnings.simplefilter("ignore", optimize.OptimizeWarning)
            warnings.simplefilter("ignore", RuntimeWarning)
            params, covariance = optimize.curve_fit(
                model,
                xs,
                ys,
                p0=start,
                jac=jacobian,
                method="lm",
                maxfev=2000,
                ftol=_TOLERANCE,
                xtol=_TOLERANCE,
            )
    except (RuntimeError, ValueError) as exc:
        raise FitError(f"Gaussian fit failed: {exc}") from exc
    a, c, s, b = (float(v) for v in params[:4])
    m = float(params[4]) if slope else 0.0
    s = abs(s)
    if a <= 0:
        raise FitError("fit has no positive peak")
    if not xs[0] <= c <= xs[-1]:
        raise FitError("fit centre is outside the profile")
    if FWHM_PER_SIGMA * s >= span:
        raise FitError("fit is wider than the profile")
    residual = ys - model(xs, *params)
    total = float(np.sum((ys - ys.mean()) ** 2))
    variance = float(covariance[2, 2]) if np.all(np.isfinite(covariance)) else math.inf
    dof = max(xs.size - n_params, 1)
    return ProfileFit(
        amplitude=a,
        centre=c,
        fwhm=FWHM_PER_SIGMA * s,
        offset=b,
        slope=m,
        fwhm_se=FWHM_PER_SIGMA * math.sqrt(variance) if variance >= 0 else math.inf,
        r_squared=1.0 - float(np.sum(residual**2)) / total if total > 0 else 0.0,
        residual_sd=math.sqrt(float(np.sum(residual**2)) / dof),
    )


__all__ = ["FitError", "ProfileFit", "fit_profile"]
