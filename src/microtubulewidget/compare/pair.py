"""Comparison of the two images of a pair: paired or unpaired (CMP-01 … CMP-05, CMP-07).

:func:`compare_fields` takes the analysed reference and enhanced fields and
either registers them, matches segments, and reports paired improvement
factors, or, for images of different fields, compares the field summaries
only (labelled *unpaired*). Spec limits ``improvement_lateral_min`` and
``improvement_axial_min`` of the profile are checked on the improvement
factor (THE-04).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.analysis import FieldResult
from microtubulewidget.compare.matching import (
    DEFAULT_MIN_COVERAGE,
    DEFAULT_TOLERANCE_UM,
    MatchedSegment,
    match_segments,
)
from microtubulewidget.compare.pairing import PairMember
from microtubulewidget.compare.register import Registration, register
from microtubulewidget.compare.statistics import (
    DEFAULT_MAX_SIGNAL_DROP,
    Improvement,
    SignalChange,
    Unpaired,
    paired_improvements,
    signal_change,
    unpaired,
)
from microtubulewidget.expectations import FAIL, NO_LIMITS, NOT_EVALUATED, PASS, SpecCheck
from microtubulewidget.theory.predict import Prediction

PAIRED, UNPAIRED = "paired", "unpaired"
PAIR_LIMITS = ("improvement_lateral_min", "improvement_axial_min")
MIN_MATCHED_SEGMENTS = 5
"""Fewer matched segments leave a pair NOT EVALUATED."""
MIN_OVERLAP = 0.5
"""Less overlap after registration is reported: the images may not show the same field."""


@dataclass(frozen=True)
class PairResult:
    """Result of comparing a reference and an enhanced image."""

    kind: str
    """:data:`PAIRED` or :data:`UNPAIRED`."""
    reference: PairMember
    enhanced: PairMember
    rule_id: str | None
    registration: Registration | None
    matches: tuple[MatchedSegment, ...]
    lateral: Improvement | None
    axial: Improvement | None
    unpaired_lateral: Unpaired | None
    unpaired_axial: Unpaired | None
    signal: SignalChange | None
    predicted_lateral: float | None
    """Predicted improvement: reference / enhanced predicted width."""
    predicted_axial: float | None
    checks: tuple[SpecCheck, ...]
    spec_status: str
    status: str
    """``"EVALUATED"`` or ``"NOT EVALUATED"``."""
    notes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the pair record."""

        def plain(item: Any) -> Any:
            return None if item is None else item.as_dict()

        return {
            "kind": self.kind,
            "status": self.status,
            "reference": self.reference.as_dict(),
            "enhanced": self.enhanced.as_dict(),
            "rule": self.rule_id,
            "registration": plain(self.registration),
            "matched_segments": len(self.matches),
            "improvement_lateral": plain(self.lateral),
            "improvement_axial": plain(self.axial),
            "unpaired_lateral": plain(self.unpaired_lateral),
            "unpaired_axial": plain(self.unpaired_axial),
            "signal": plain(self.signal),
            "predicted_improvement": {
                "lateral": self.predicted_lateral,
                "axial": self.predicted_axial,
            },
            "checks": [
                {"name": c.name, "value": c.value, "limit": c.limit, "passed": c.passed}
                for c in self.checks
            ],
            "spec_status": self.spec_status,
            "notes": list(self.notes),
            "warnings": list(self.warnings),
        }


def _mean(result: FieldResult, metric: str) -> float | None:
    summary = getattr(result, metric)
    return None if summary is None else float(summary.mean)


def _ratio(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0 or not (math.isfinite(a) and math.isfinite(b)):
        return None
    return a / b


def _widths(result: FieldResult, metric: str) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    accepted = result.accepted
    values = np.array(
        [getattr(s.measurement, f"{metric}_fwhm_nm") for s in accepted], dtype=np.float64
    )
    lengths = np.array([s.length_um for s in accepted], dtype=np.float64)
    keep = np.isfinite(values) & (lengths > 0)
    return values[keep], lengths[keep]


def _checks(
    spec: Mapping[str, float] | None, lateral: float | None, axial: float | None, evaluated: bool
) -> tuple[tuple[SpecCheck, ...], str]:
    values = {"improvement_lateral_min": lateral, "improvement_axial_min": axial}
    limits = {k: v for k, v in (spec or {}).items() if k in PAIR_LIMITS}
    checks = tuple(
        SpecCheck(name, float(values[name]), float(limit), float(values[name]) >= limit)  # type: ignore[arg-type]
        for name, limit in limits.items()
        if values[name] is not None
    )
    if not limits:
        return checks, NO_LIMITS
    if not evaluated or not checks:
        return checks, NOT_EVALUATED
    return checks, PASS if all(c.passed for c in checks) else FAIL


def compare_fields(
    reference: FieldResult,
    enhanced: FieldResult,
    reference_volume: Any,
    enhanced_volume: Any,
    reference_member: PairMember,
    enhanced_member: PairMember,
    *,
    paired: bool = True,
    rule_id: str | None = None,
    predictions: tuple[Prediction | None, Prediction | None] = (None, None),
    spec: Mapping[str, float] | None = None,
    tolerance_um: float = DEFAULT_TOLERANCE_UM,
    min_coverage: float = DEFAULT_MIN_COVERAGE,
    max_signal_drop: float = DEFAULT_MAX_SIGNAL_DROP,
    notes: Sequence[str] = (),
    seed: int = 0,
) -> PairResult:
    """Compare an analysed reference and enhanced field (CMP-02 … CMP-05, CMP-07)."""
    found = list(notes)
    warnings: list[str] = []
    ref_pred, enh_pred = predictions
    predicted_lateral = _ratio(
        ref_pred.lateral_nm if ref_pred else None, enh_pred.lateral_nm if enh_pred else None
    )
    predicted_axial = _ratio(
        ref_pred.axial_nm if ref_pred else None, enh_pred.axial_nm if enh_pred else None
    )
    field_ratios = (
        _ratio(_mean(reference, "lateral"), _mean(enhanced, "lateral")),
        _ratio(_mean(reference, "axial"), _mean(enhanced, "axial")),
    )
    un_lat = unpaired(*_widths(reference, "lateral"), *_widths(enhanced, "lateral"), seed=seed)
    un_ax = unpaired(*_widths(reference, "axial"), *_widths(enhanced, "axial"), seed=seed)
    registration = None
    matches: tuple[MatchedSegment, ...] = ()
    lateral = axial = None
    signal = None
    if paired:
        registration = register(
            reference_volume, reference.voxel_size_um, enhanced_volume, enhanced.voxel_size_um
        )
        if registration.overlap < MIN_OVERLAP:
            warnings.append(
                f"only {100 * registration.overlap:.0f}% of the enhanced image overlaps the "
                "reference after registration: check that both show the same field (CMP-02)"
            )
        matches = match_segments(
            reference,
            enhanced,
            registration,
            tolerance_um=tolerance_um,
            min_coverage=min_coverage,
        )
        lateral, axial = paired_improvements(matches, field_ratios=field_ratios, seed=seed)
        signal = signal_change(
            matches,
            reference_member.acquired_utc,
            enhanced_member.acquired_utc,
            max_drop=max_signal_drop,
        )
        if signal is not None and signal.warning:
            warnings.append(signal.warning)
        if signal is not None and signal.first is None:
            found.append("acquisition order unknown: no bleaching check (CMP-07)")
        evaluated = len(matches) >= MIN_MATCHED_SEGMENTS
        if not evaluated:
            found.append(
                f"{len(matches)} matched segments: at least {MIN_MATCHED_SEGMENTS} are "
                "needed for improvement factors (CMP-04)"
            )
        value_lat = lateral.factor if lateral else None
        value_ax = axial.factor if axial else None
    else:
        found.append("unpaired: field summaries of different fields compared (CMP-05)")
        evaluated = un_lat is not None and un_ax is not None
        value_lat = un_lat.ratio if un_lat else None
        value_ax = un_ax.ratio if un_ax else None
    checks, spec_status = _checks(spec, value_lat, value_ax, evaluated)
    return PairResult(
        kind=PAIRED if paired else UNPAIRED,
        reference=reference_member,
        enhanced=enhanced_member,
        rule_id=rule_id,
        registration=registration,
        matches=matches,
        lateral=lateral,
        axial=axial,
        unpaired_lateral=un_lat,
        unpaired_axial=un_ax,
        signal=signal,
        predicted_lateral=predicted_lateral,
        predicted_axial=predicted_axial,
        checks=checks,
        spec_status=spec_status,
        status="EVALUATED" if evaluated else "NOT EVALUATED",
        notes=tuple(found),
        warnings=tuple(warnings),
    )


__all__ = [
    "MIN_MATCHED_SEGMENTS",
    "MIN_OVERLAP",
    "PAIRED",
    "PAIR_LIMITS",
    "UNPAIRED",
    "PairResult",
    "compare_fields",
]
