"""Improvement factors, unpaired comparison, and the bleaching check (CMP-04, -05, -07)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

from microtubulewidget.compare.matching import MatchedSegment

DEFAULT_DRAWS = 2000
DEFAULT_MAX_SIGNAL_DROP = 0.2
"""Signal drop between the two images above which the bleaching check warns (CMP-07)."""


def _nan_or(value: float | None) -> float | None:
    return None if value is None or not math.isfinite(value) else float(value)


@dataclass(frozen=True)
class Improvement:
    """Paired improvement factor of one width metric (CMP-04): reference / enhanced."""

    factor: float
    """Median of the matched segments' ratios."""
    ci_low: float
    ci_high: float
    n: int
    p_value: float | None
    """Wilcoxon signed-rank test of the log widths (two-sided); ``None`` below 2 pairs."""
    field_ratio: float | None
    """Ratio of the two fields' mean widths."""

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "factor": self.factor,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            "n": self.n,
            "p_value": self.p_value,
            "field_ratio": self.field_ratio,
        }


def _bootstrap(statistic: Any, n: int, draws: int, seed: int) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    values = np.array([statistic(rng.integers(0, n, n)) for _ in range(draws)])
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


def improvement(
    reference_nm: ArrayLike,
    enhanced_nm: ArrayLike,
    *,
    field_ratio: float | None = None,
    draws: int = DEFAULT_DRAWS,
    seed: int = 0,
) -> Improvement | None:
    """Improvement factor from matched widths (CMP-04); ``None`` without matches.

    The CI is a percentile bootstrap over matched segments; the test asks
    whether the widths differ, on a log scale, so that it tests a ratio.
    """
    ref = np.asarray(reference_nm, dtype=np.float64)
    enh = np.asarray(enhanced_nm, dtype=np.float64)
    if ref.shape != enh.shape:
        raise ValueError("reference and enhanced widths must pair up")
    if ref.size == 0:
        return None
    ratios = ref / enh
    low, high = _bootstrap(lambda i: np.median(ratios[i]), ratios.size, draws, seed)
    p_value: float | None = None
    if ratios.size >= 2:
        from scipy.stats import wilcoxon

        difference = np.log(ref) - np.log(enh)
        p_value = 1.0 if np.all(difference == 0) else float(wilcoxon(difference).pvalue)
    return Improvement(
        factor=float(np.median(ratios)),
        ci_low=low,
        ci_high=high,
        n=int(ratios.size),
        p_value=_nan_or(p_value),
        field_ratio=_nan_or(field_ratio),
    )


def paired_improvements(
    matches: Sequence[MatchedSegment],
    *,
    field_ratios: tuple[float | None, float | None] = (None, None),
    draws: int = DEFAULT_DRAWS,
    seed: int = 0,
) -> tuple[Improvement | None, Improvement | None]:
    """Lateral and axial improvement factors of matched segments."""
    lateral = improvement(
        [m.reference_lateral_nm for m in matches],
        [m.enhanced_lateral_nm for m in matches],
        field_ratio=field_ratios[0],
        draws=draws,
        seed=seed,
    )
    axial = improvement(
        [m.reference_axial_nm for m in matches],
        [m.enhanced_axial_nm for m in matches],
        field_ratio=field_ratios[1],
        draws=draws,
        seed=seed,
    )
    return lateral, axial


@dataclass(frozen=True)
class Unpaired:
    """Ratio of two fields' length-weighted mean widths, not paired (CMP-05)."""

    ratio: float
    ci_low: float
    ci_high: float
    n_reference: int
    n_enhanced: int
    p_value: float | None
    """Mann-Whitney U test of the segment widths (two-sided)."""
    label: str = "unpaired"

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "label": self.label,
            "ratio": self.ratio,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            "n_reference": self.n_reference,
            "n_enhanced": self.n_enhanced,
            "p_value": self.p_value,
        }


def _weighted_mean(values: NDArray[np.float64], weights: NDArray[np.float64]) -> float:
    return float(np.sum(values * weights) / np.sum(weights))


def unpaired(
    reference_nm: ArrayLike,
    reference_length_um: ArrayLike,
    enhanced_nm: ArrayLike,
    enhanced_length_um: ArrayLike,
    *,
    draws: int = DEFAULT_DRAWS,
    seed: int = 0,
) -> Unpaired | None:
    """Unpaired ratio of field means with a CI from two independent bootstraps (CMP-05)."""
    ref, ref_w = np.asarray(reference_nm, float), np.asarray(reference_length_um, float)
    enh, enh_w = np.asarray(enhanced_nm, float), np.asarray(enhanced_length_um, float)
    if ref.size == 0 or enh.size == 0:
        return None
    rng = np.random.default_rng(seed)
    values = np.empty(draws)
    for k in range(draws):
        i = rng.integers(0, ref.size, ref.size)
        j = rng.integers(0, enh.size, enh.size)
        values[k] = _weighted_mean(ref[i], ref_w[i]) / _weighted_mean(enh[j], enh_w[j])
    low, high = np.percentile(values, [2.5, 97.5])
    p_value: float | None = None
    if ref.size >= 2 and enh.size >= 2:
        from scipy.stats import mannwhitneyu

        p_value = float(mannwhitneyu(ref, enh).pvalue)
    return Unpaired(
        ratio=_weighted_mean(ref, ref_w) / _weighted_mean(enh, enh_w),
        ci_low=float(low),
        ci_high=float(high),
        n_reference=int(ref.size),
        n_enhanced=int(enh.size),
        p_value=_nan_or(p_value),
    )


@dataclass(frozen=True)
class SignalChange:
    """Change in signal from the first to the second acquisition of a pair (CMP-07)."""

    first: str | None
    """``"reference"`` or ``"enhanced"``; ``None`` when the order is unknown."""
    peak_ratio: float
    """Second / first median peak over matched segments."""
    integral_ratio: float
    """Second / first median signal per µm of filament."""
    drop: float
    """1 − integral ratio."""
    warning: str | None

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "first": self.first,
            "peak_ratio": self.peak_ratio,
            "integral_ratio": self.integral_ratio,
            "drop": self.drop,
            "warning": self.warning,
        }


def signal_change(
    matches: Sequence[MatchedSegment],
    reference_utc: datetime | None,
    enhanced_utc: datetime | None,
    *,
    max_drop: float = DEFAULT_MAX_SIGNAL_DROP,
) -> SignalChange | None:
    """Signal of the second image relative to the first, on matched segments (CMP-07).

    The signal per µm of filament does not depend on resolution or sampling,
    but detector gain, detection efficiency, and processing differ between the
    two images and enter the ratio. The check is for a drop beyond what a pair
    usually shows, which the SOP's alternating acquisition order lets the
    facility see. The peak ratio is reported too; it also grows with resolution.
    With the order unknown, enhanced / reference is reported and nothing warns.
    """
    if not matches:
        return None
    ref_peak = np.median([m.reference_peak for m in matches])
    enh_peak = np.median([m.enhanced_peak for m in matches])
    ref_int = np.median([m.reference_integral for m in matches])
    enh_int = np.median([m.enhanced_integral for m in matches])
    first: str | None = None
    if reference_utc is not None and enhanced_utc is not None and reference_utc != enhanced_utc:
        first = "reference" if reference_utc < enhanced_utc else "enhanced"
    if first == "enhanced":
        peak, integral = ref_peak / enh_peak, ref_int / enh_int
    else:
        peak, integral = enh_peak / ref_peak, enh_int / ref_int
    drop = 1.0 - float(integral)
    warning = None
    if first is not None and drop > max_drop:
        warning = (
            f"the signal fell by {100 * drop:.0f}% from the {first} image to the other, "
            f"more than {100 * max_drop:.0f}%: check for photobleaching (CMP-07)"
        )
    return SignalChange(
        first=first,
        peak_ratio=float(peak),
        integral_ratio=float(integral),
        drop=drop,
        warning=warning,
    )


__all__ = [
    "DEFAULT_DRAWS",
    "DEFAULT_MAX_SIGNAL_DROP",
    "Improvement",
    "SignalChange",
    "Unpaired",
    "improvement",
    "paired_improvements",
    "signal_change",
    "unpaired",
]
