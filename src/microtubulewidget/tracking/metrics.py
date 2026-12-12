"""Trackable metrics of a field and of a pair (TRK-03, manual §15.1).

Widths are in nm. ``signal_level`` is the median fitted peak (counts above
background) of the accepted segments, the covariate of TRK-05.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from microtubulewidget.analysis import FieldResult
from microtubulewidget.compare.pair import PairResult
from microtubulewidget.expectations import Expectations

FIELD_METRICS: tuple[str, ...] = (
    "lateral_width_mean",
    "lateral_width_median",
    "axial_width_mean",
    "axial_width_median",
    "lateral_width_corrected",
    "ratio_lateral_predicted",
    "ratio_axial_predicted",
    "ratio_lateral_bead",
    "ratio_axial_bead",
    "segments_accepted",
    "length_accepted_um",
    "snr_median",
    "signal_level",
)
PAIR_METRICS: tuple[str, ...] = (
    "improvement_lateral",
    "improvement_axial",
    "matched_segments",
    "bleaching_fraction",
)
TRACKED_BY_DEFAULT: tuple[str, ...] = (
    "lateral_width_mean",
    "axial_width_mean",
    "signal_level",
)
SIGNAL_METRIC = "signal_level"
UNITS = {
    "lateral_width_mean": "nm",
    "lateral_width_median": "nm",
    "axial_width_mean": "nm",
    "axial_width_median": "nm",
    "lateral_width_corrected": "nm",
    "length_accepted_um": "µm",
    "signal_level": "counts",
}


@dataclass(frozen=True)
class MetricValue:
    """A metric's value, with a 95% CI and the number of segments when it has them."""

    value: float | None
    ci_low: float | None = None
    ci_high: float | None = None
    n: int | None = None


def _finite(value: float | None) -> float | None:
    return None if value is None or not math.isfinite(value) else float(value)


def field_metrics(
    result: FieldResult, expectations: Expectations | None = None
) -> dict[str, MetricValue]:
    """Return the trackable metrics of an analysed field."""
    out: dict[str, MetricValue] = {}
    for prefix, summary in (("lateral", result.lateral), ("axial", result.axial)):
        if summary is None:
            out[f"{prefix}_width_mean"] = MetricValue(None)
            out[f"{prefix}_width_median"] = MetricValue(None)
            continue
        out[f"{prefix}_width_mean"] = MetricValue(
            _finite(summary.mean), _finite(summary.ci95_low), _finite(summary.ci95_high), summary.n
        )
        out[f"{prefix}_width_median"] = MetricValue(_finite(summary.median), n=summary.n)
    out["lateral_width_corrected"] = MetricValue(_finite(result.lateral_corrected_nm))
    e = expectations
    out["ratio_lateral_predicted"] = MetricValue(_finite(e.ratio_lateral) if e else None)
    out["ratio_axial_predicted"] = MetricValue(_finite(e.ratio_axial) if e else None)
    out["ratio_lateral_bead"] = MetricValue(_finite(e.bead_ratio_lateral) if e else None)
    out["ratio_axial_bead"] = MetricValue(_finite(e.bead_ratio_axial) if e else None)
    accepted = result.accepted
    out["segments_accepted"] = MetricValue(float(len(accepted)), n=len(accepted))
    out["length_accepted_um"] = MetricValue(float(result.accepted_length_um), n=len(accepted))
    snr = [s.measurement.snr for s in accepted if math.isfinite(s.measurement.snr)]
    peak = [s.measurement.peak for s in accepted if math.isfinite(s.measurement.peak)]
    out["snr_median"] = MetricValue(float(np.median(snr)) if snr else None, n=len(snr))
    out[SIGNAL_METRIC] = MetricValue(float(np.median(peak)) if peak else None, n=len(peak))
    return out


def pair_metrics(pair: PairResult) -> dict[str, MetricValue]:
    """Return the trackable metrics of a pair: paired factors, or unpaired ratios."""
    out: dict[str, MetricValue] = {}
    for metric, paired, alone in (
        ("improvement_lateral", pair.lateral, pair.unpaired_lateral),
        ("improvement_axial", pair.axial, pair.unpaired_axial),
    ):
        if pair.kind == "paired":
            out[metric] = (
                MetricValue(paired.factor, paired.ci_low, paired.ci_high, paired.n)
                if paired
                else MetricValue(None)
            )
        else:
            out[metric] = (
                MetricValue(alone.ratio, alone.ci_low, alone.ci_high, alone.n_enhanced)
                if alone
                else MetricValue(None)
            )
    out["matched_segments"] = MetricValue(float(len(pair.matches)), n=len(pair.matches))
    drop = pair.signal.drop if pair.signal is not None and pair.signal.first else None
    out["bleaching_fraction"] = MetricValue(_finite(drop))
    return out


__all__ = [
    "FIELD_METRICS",
    "PAIR_METRICS",
    "SIGNAL_METRIC",
    "TRACKED_BY_DEFAULT",
    "UNITS",
    "MetricValue",
    "field_metrics",
    "pair_metrics",
]
