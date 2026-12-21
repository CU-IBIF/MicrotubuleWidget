"""Manual review of segments: include or exclude segments by hand (SEG-12).

As PSFWidget's bead review (DET-07): a review returns a new
:class:`~microtubulewidget.analysis.FieldResult`; the original is unchanged.
Each changed segment keeps the decision (who, why, and the automatic
decision) in :attr:`~microtubulewidget.analysis.SegmentResult.review`, the
field widths, counts, and status are recomputed from the new set of accepted
segments, and a warning lists every decision, so exports, reports, and the
database show the reviewed result and how it was reached.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from microtubulewidget.analysis import (
    ACCEPTED,
    EXCLUDED_BY_REVIEWER,
    FieldResult,
    SegmentResult,
    field_summaries,
    manual_warning,
)

REVIEW_TAG = "(SEG-12)"


class ReviewError(ValueError):
    """Raised when a review decision cannot be applied."""


@dataclass(frozen=True)
class Decision:
    """A reviewer's decision about one segment."""

    accept: bool
    reason: str
    reviewer: str


def measurable(segment: SegmentResult) -> bool:
    """Whether a segment has the widths needed to be accepted."""
    m = segment.measurement
    return math.isfinite(m.lateral_fwhm_nm) and math.isfinite(m.axial_fwhm_nm)


def _apply(segment: SegmentResult, decision: Decision) -> SegmentResult:
    if not decision.reason.strip():
        raise ReviewError(f"segment {segment.index}: a review decision needs a reason")
    who = decision.reviewer.strip() or "unknown reviewer"
    if decision.accept == segment.accepted:
        return segment
    if decision.accept:
        if not measurable(segment):
            raise ReviewError(
                f"segment {segment.index} cannot be included: its widths could not be measured "
                f"({segment.status})"
            )
        note = f"included by {who}: {decision.reason.strip()} (was {segment.status})"
        return replace(segment, status=ACCEPTED, review=note)
    note = f"excluded by {who}: {decision.reason.strip()} (was {segment.status})"
    return replace(segment, status=EXCLUDED_BY_REVIEWER, review=note)


def review(result: FieldResult, decisions: Mapping[int, Decision]) -> FieldResult:
    """Apply decisions (keyed by segment index) and recompute the field (SEG-12).

    Raises
    ------
    ReviewError
        If a segment index is unknown, a reason is missing, or an unmeasurable
        segment is included.
    """
    known = {s.index for s in result.segments}
    unknown = sorted(set(decisions) - known)
    if unknown:
        raise ReviewError(f"unknown segment(s) {unknown}")
    segments = tuple(
        _apply(s, decisions[s.index]) if s.index in decisions else s for s in result.segments
    )
    lateral, axial, corrected, status, shortfall = field_summaries(
        segments, result.settings, result.tube
    )
    kept = [
        w
        for w in result.warnings
        if not w.endswith(("(SEG-14)", "(SEG-16)")) and not w.endswith(REVIEW_TAG)
    ]
    drawn = [s for s in segments if s.manual]
    if drawn:
        kept.insert(0, manual_warning(drawn))  # its accepted count follows the review
    notes = [f"segment {s.index} {s.review} {REVIEW_TAG}" for s in segments if s.review]
    return replace(
        result,
        segments=segments,
        lateral=lateral,
        axial=axial,
        lateral_corrected_nm=corrected,
        status=status,
        warnings=tuple([*([shortfall] if shortfall else []), *kept, *notes]),
    )


__all__ = ["Decision", "ReviewError", "measurable", "review"]
