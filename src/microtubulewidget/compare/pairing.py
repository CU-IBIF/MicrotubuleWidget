"""Pairs of a reference and an enhanced acquisition of the same field (CMP-01).

A pair rule of the microtubule profile says what each side is: modality,
resolution enhancement, processing id, and pinhole. Two acquisitions form a
pair when they fit the two sides and were taken close enough in time and, when
the stage position is known, in place. One file with two series, two files
given by the user, or a list of files (:func:`find_pairs`) can be paired.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from microtubulewidget.profiles import PairRule

PINHOLE_TOLERANCE_AU = 0.05
"""Largest difference of pinhole sizes that still fits a pair rule's side."""


@dataclass(frozen=True)
class PairMember:
    """What pairing needs to know of one acquisition."""

    name: str
    """File name, with the series if the file holds several."""
    modality: str | None
    enhancement: str | None
    processing: str
    """Processing id (IMP-05): a profile processing id, ``"raw"``, or ``"unknown"``."""
    pinhole_airy: float | None = None
    acquired_utc: datetime | None = None
    stage_um: tuple[float, float] | None = None
    """Stage position ``(y, x)``; not read from files yet."""

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "name": self.name,
            "modality": self.modality,
            "enhancement": self.enhancement,
            "processing": self.processing,
            "pinhole_airy": self.pinhole_airy,
            "acquired_utc": None if self.acquired_utc is None else self.acquired_utc.isoformat(),
            "stage_um": None if self.stage_um is None else list(self.stage_um),
        }


def side_fits(member: PairMember, side: Mapping[str, Any]) -> bool:
    """Whether an acquisition fits one side of a pair rule.

    ``enhancement = "none"`` matches an image without resolution enhancement;
    text compares without regard to case; pinholes within
    :data:`PINHOLE_TOLERANCE_AU`.
    """
    for key, wanted in side.items():
        if key == "modality" and str(wanted).lower() != (member.modality or "").lower():
            return False
        if key == "enhancement":
            have = (member.enhancement or "none").lower()
            if str(wanted).lower() != have:
                return False
        if key == "processing" and str(wanted) != member.processing:
            return False
        if key == "pinhole_airy" and (
            member.pinhole_airy is None
            or abs(float(wanted) - member.pinhole_airy) > PINHOLE_TOLERANCE_AU
        ):
            return False
    return True


def choose_rule(
    rules: Sequence[PairRule],
    reference: PairMember,
    enhanced: PairMember,
    rule_id: str | None = None,
) -> tuple[PairRule | None, list[str]]:
    """Return the pair rule the two acquisitions fit, and notes.

    With ``rule_id``, that rule is used and a side that does not fit is noted.
    Otherwise the first rule both sides fit is used; with none, ``None``.

    Raises
    ------
    ValueError
        If ``rule_id`` names no rule.
    """
    notes: list[str] = []
    if rule_id is not None:
        for rule in rules:
            if rule.id == rule_id:
                for side, member, spec in (
                    ("reference", reference, rule.reference),
                    ("enhanced", enhanced, rule.enhanced),
                ):
                    if not side_fits(member, spec):
                        notes.append(
                            f"{member.name} does not fit the {side} side of pair rule "
                            f"{rule.id!r} (CMP-01)"
                        )
                return rule, notes
        raise ValueError(f"no pair rule {rule_id!r} in the profile")
    for rule in rules:
        if side_fits(reference, rule.reference) and side_fits(enhanced, rule.enhanced):
            return rule, notes
    if rules:
        notes.append("the two images fit no pair rule of the profile (CMP-01)")
    return None, notes


def _minutes_apart(a: PairMember, b: PairMember) -> float | None:
    if a.acquired_utc is None or b.acquired_utc is None:
        return None
    return abs((a.acquired_utc - b.acquired_utc).total_seconds()) / 60.0


def _stage_apart(a: PairMember, b: PairMember) -> float | None:
    if a.stage_um is None or b.stage_um is None:
        return None
    return math.dist(a.stage_um, b.stage_um)


def check_pair(rule: PairRule | None, reference: PairMember, enhanced: PairMember) -> list[str]:
    """Return notes on a pair the user formed: time and stage distance against the rule."""
    notes: list[str] = []
    minutes = _minutes_apart(reference, enhanced)
    if minutes is None:
        notes.append("acquisition times unknown: the pair is taken as given (CMP-01)")
    elif rule is not None and minutes > rule.max_time_min:
        notes.append(
            f"the images were taken {minutes:.0f} min apart, more than the pair rule's "
            f"{rule.max_time_min:g} min (CMP-01)"
        )
    distance = _stage_apart(reference, enhanced)
    if distance is not None and rule is not None and distance > rule.max_stage_distance_um:
        notes.append(
            f"the stage positions are {distance:.1f} µm apart, more than the pair rule's "
            f"{rule.max_stage_distance_um:g} µm (CMP-01)"
        )
    return notes


def find_pairs(
    members: Sequence[PairMember], rule: PairRule
) -> tuple[list[tuple[PairMember, PairMember]], list[PairMember]]:
    """Pair acquisitions by a rule: each enhanced one with the closest reference in time.

    Candidates must be within the rule's time and (when known) stage distance;
    each acquisition is used once, closest pairs first. Acquisitions without a
    time are not paired automatically.

    Returns
    -------
    pairs, unpaired
        ``(reference, enhanced)`` pairs, and the members of either side left over.
    """
    references = [m for m in members if side_fits(m, rule.reference)]
    enhanced = [m for m in members if side_fits(m, rule.enhanced) and m not in references]
    options: list[tuple[float, int, int]] = []
    for i, ref in enumerate(references):
        for j, enh in enumerate(enhanced):
            minutes = _minutes_apart(ref, enh)
            if minutes is None or minutes > rule.max_time_min:
                continue
            distance = _stage_apart(ref, enh)
            if distance is not None and distance > rule.max_stage_distance_um:
                continue
            options.append((minutes, i, j))
    used_ref: set[int] = set()
    used_enh: set[int] = set()
    pairs: list[tuple[PairMember, PairMember]] = []
    for _, i, j in sorted(options):
        if i in used_ref or j in used_enh:
            continue
        used_ref.add(i)
        used_enh.add(j)
        pairs.append((references[i], enhanced[j]))
    unpaired = [m for i, m in enumerate(references) if i not in used_ref] + [
        m for j, m in enumerate(enhanced) if j not in used_enh
    ]
    return pairs, unpaired


__all__ = [
    "PINHOLE_TOLERANCE_AU",
    "PairMember",
    "check_pair",
    "choose_rule",
    "find_pairs",
    "side_fits",
]
