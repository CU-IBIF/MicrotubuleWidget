"""Summary statistics of widths (MET-05; decision D-05).

The headline is the mean (optionally weighted by segment length) with a
percentile bootstrap 95% confidence interval over segments; the median, SD,
and IQR describe the distribution.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike


@dataclass(frozen=True)
class Summary:
    """Summary of a set of values (e.g. segment widths in nm)."""

    n: int
    mean: float
    ci95_low: float
    ci95_high: float
    sd: float
    median: float
    q1: float
    q3: float

    @property
    def iqr(self) -> float:
        """Interquartile range."""
        return self.q3 - self.q1


def _weighted_mean(values: np.ndarray, weights: np.ndarray) -> float:
    return float(np.sum(values * weights) / np.sum(weights))


def summarise(
    values: ArrayLike,
    weights: ArrayLike | None = None,
    *,
    draws: int = 2000,
    seed: int = 0,
) -> Summary:
    """Summarise values with a (weighted) mean and a bootstrap 95% CI.

    Parameters
    ----------
    values
        One value per unit (segment).
    weights
        Optional non-negative weights (segment lengths) for the mean and its CI.
    draws
        Bootstrap resamples; 0 gives no CI (``nan``).
    seed
        Seed of the resampling, so results are reproducible (NFR-04).
    """
    v = np.asarray(values, dtype=np.float64)
    w = np.ones_like(v) if weights is None else np.asarray(weights, dtype=np.float64)
    if v.shape != w.shape:
        raise ValueError("values and weights must have the same shape")
    if np.any(w < 0):
        raise ValueError("weights must not be negative")
    nan = math.nan
    if v.size == 0:
        return Summary(0, nan, nan, nan, nan, nan, nan, nan)
    mean = _weighted_mean(v, w) if w.sum() > 0 else float(v.mean())
    low = high = nan
    if draws > 0 and v.size > 1:
        rng = np.random.default_rng(seed)
        index = rng.integers(0, v.size, size=(draws, v.size))
        sw = w[index]
        sums = sw.sum(axis=1)
        means = np.where(
            sums > 0,
            (v[index] * sw).sum(axis=1) / np.where(sums > 0, sums, 1),
            v[index].mean(axis=1),
        )
        low, high = (float(q) for q in np.percentile(means, [2.5, 97.5]))
    q1, median, q3 = (float(q) for q in np.percentile(v, [25, 50, 75]))
    sd = float(v.std(ddof=1)) if v.size > 1 else nan
    return Summary(int(v.size), mean, low, high, sd, median, q1, q3)


__all__ = ["Summary", "summarise"]
