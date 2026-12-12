"""Comparison of a reference and an enhanced (SR) acquisition (WP5, CMP)."""

from microtubulewidget.compare.matching import MatchedSegment, match_segments
from microtubulewidget.compare.pair import PAIRED, UNPAIRED, PairResult, compare_fields
from microtubulewidget.compare.pairing import (
    PairMember,
    check_pair,
    choose_rule,
    find_pairs,
    side_fits,
)
from microtubulewidget.compare.register import Registration, register
from microtubulewidget.compare.statistics import (
    Improvement,
    SignalChange,
    Unpaired,
    improvement,
    signal_change,
    unpaired,
)

__all__ = [
    "PAIRED",
    "UNPAIRED",
    "Improvement",
    "MatchedSegment",
    "PairMember",
    "PairResult",
    "Registration",
    "SignalChange",
    "Unpaired",
    "check_pair",
    "choose_rule",
    "compare_fields",
    "find_pairs",
    "improvement",
    "match_segments",
    "register",
    "side_fits",
    "signal_change",
    "unpaired",
]
