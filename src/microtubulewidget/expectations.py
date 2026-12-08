"""Measured against expected widths: ratios, spec limits, profiles (THE-02, THE-04, THE-05).

The field's mean widths are compared with the width predicted from theory
(:mod:`microtubulewidget.theory.predict`) and, when a PSFWidget database is
linked, with the width predicted from the beads
(:mod:`microtubulewidget.beadlink`). The facility's specification limits from
the profile are checked; none are shipped (THE-04).

Spec limits checked for a single field: ``lateral_width_nm_max``,
``axial_width_nm_max``, ``ratio_lateral_max``, ``ratio_axial_max`` (measured /
predicted). The improvement-factor limits need a pair (CMP-04).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.analysis import EVALUATED, FieldResult
from microtubulewidget.beadlink import BeadReference
from microtubulewidget.theory import FWHM_PER_SIGMA
from microtubulewidget.theory.predict import PROCESSED_NOTE, Prediction

PASS, FAIL, NO_LIMITS, NOT_EVALUATED = "pass", "fail", "no limits", "not evaluated"
FIELD_LIMITS = (
    "lateral_width_nm_max",
    "axial_width_nm_max",
    "ratio_lateral_max",
    "ratio_axial_max",
)
PROFILE_BIN_FRACTION = 0.25
"""Bin width of the measured average profile, in pixels."""


@dataclass(frozen=True)
class SpecCheck:
    """One specification limit checked (THE-04)."""

    name: str
    value: float
    limit: float
    passed: bool


@dataclass(frozen=True)
class Expectations:
    """A field's widths against prediction, beads, and spec limits."""

    prediction: Prediction | None
    bead: BeadReference | None
    ratio_lateral: float
    """Measured / predicted (theory), lateral (THE-02)."""
    ratio_axial: float
    bead_ratio_lateral: float
    bead_ratio_axial: float
    checks: tuple[SpecCheck, ...]
    spec_status: str
    notes: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "prediction": None if self.prediction is None else self.prediction.as_dict(),
            "bead": None if self.bead is None else self.bead.as_dict(),
            "ratio_lateral": _number(self.ratio_lateral),
            "ratio_axial": _number(self.ratio_axial),
            "bead_ratio_lateral": _number(self.bead_ratio_lateral),
            "bead_ratio_axial": _number(self.bead_ratio_axial),
            "spec_status": self.spec_status,
            "spec": [
                {"name": c.name, "value": c.value, "limit": c.limit, "passed": c.passed}
                for c in self.checks
            ],
            "notes": list(self.notes),
        }


def _number(value: float) -> float | None:
    return None if math.isnan(value) else value


def _ratio(measured: float | None, expected: float | None) -> float:
    if measured is None or expected is None or not expected > 0:
        return math.nan
    return measured / expected


def evaluate(
    result: FieldResult,
    prediction: Prediction | None,
    bead: BeadReference | None = None,
    spec: Mapping[str, float] | None = None,
    *,
    processed: bool = False,
    notes: list[str] | None = None,
) -> Expectations:
    """Compare a field's widths with what is expected (THE-02, THE-03, THE-04)."""
    lateral = result.lateral.mean if result.lateral is not None else None
    axial = result.axial.mean if result.axial is not None else None
    found = list(notes or [])
    if prediction is not None and processed:
        found.append(PROCESSED_NOTE)
    ratio_lateral = _ratio(lateral, prediction.lateral_nm if prediction else None)
    ratio_axial = _ratio(axial, prediction.axial_nm if prediction else None)
    values = {
        "lateral_width_nm_max": lateral,
        "axial_width_nm_max": axial,
        "ratio_lateral_max": ratio_lateral,
        "ratio_axial_max": ratio_axial,
    }
    checks = []
    for name, limit in (spec or {}).items():
        if name not in FIELD_LIMITS:
            continue  # pair limits (CMP-04)
        value = values[name]
        if value is None or math.isnan(value):
            continue
        checks.append(SpecCheck(name, float(value), float(limit), float(value) <= limit))
    if not any(name in FIELD_LIMITS for name in spec or {}):
        status = NO_LIMITS
    elif result.status != EVALUATED or not checks:
        status = NOT_EVALUATED
    else:
        status = PASS if all(c.passed for c in checks) else FAIL
    return Expectations(
        prediction=prediction,
        bead=bead,
        ratio_lateral=ratio_lateral,
        ratio_axial=ratio_axial,
        bead_ratio_lateral=_ratio(lateral, bead.prediction.lateral_nm if bead else None),
        bead_ratio_axial=_ratio(axial, bead.prediction.axial_nm if bead else None),
        checks=tuple(checks),
        spec_status=status,
        notes=tuple(found),
    )


def measured_lateral_profile(
    result: FieldResult,
) -> tuple[NDArray[np.float64], NDArray[np.float64]] | None:
    """Return the field's average lateral profile (THE-05).

    The usable stations of accepted segments, background removed, divided by
    their amplitude, and shifted to their fitted centres, are pooled and
    averaged in bins of a quarter pixel.
    """
    xs: list[NDArray[np.float64]] = []
    ys: list[NDArray[np.float64]] = []
    for segment in result.accepted:
        for station in segment.measurement.stations:
            fit, x, y = station.lateral, station.lateral_x_um, station.lateral_y
            if not station.ok or fit is None or x is None or y is None:
                continue
            background = fit.offset + fit.slope * (x - x.mean())
            xs.append(x - fit.centre)
            ys.append((y - background) / fit.amplitude)
    if not xs:
        return None
    x = np.concatenate(xs)
    y = np.concatenate(ys)
    step = PROFILE_BIN_FRACTION * result.voxel_size_um[1]
    index = np.round(x / step).astype(np.int64)
    bins = np.unique(index)
    sums = np.bincount(index - bins[0], weights=y)
    counts = np.bincount(index - bins[0])
    keep = counts > 0
    positions = (np.arange(counts.size)[keep] + bins[0]) * step
    return positions, sums[keep] / counts[keep]


def _gaussian(fwhm_nm: float, x: NDArray[np.float64]) -> NDArray[np.float64]:
    sigma = fwhm_nm / 1000.0 / FWHM_PER_SIGMA
    return np.asarray(np.exp(-0.5 * (x / sigma) ** 2), dtype=np.float64)


def profile_rows(result: FieldResult, expectations: Expectations | None) -> list[dict[str, Any]]:
    """Rows of ``<stem>_profiles.csv``: measured and expected profiles (THE-05).

    Columns: ``quantity`` (lateral, axial), ``source`` (measured average,
    measured fit, predicted, bead predicted), ``position_um``, ``value``
    (peak 1).
    """
    rows: list[dict[str, Any]] = []

    def add(quantity: str, source: str, x: NDArray[np.float64], y: NDArray[np.float64]) -> None:
        rows.extend(
            {"quantity": quantity, "source": source, "position_um": float(a), "value": float(b)}
            for a, b in zip(x, y, strict=True)
        )

    measured = measured_lateral_profile(result)
    if measured is not None:
        add("lateral", "measured average", *measured)
    for quantity, summary in (("lateral", result.lateral), ("axial", result.axial)):
        if summary is None:
            continue
        half = 2.0 * summary.mean / 1000.0
        x = np.linspace(-half, half, 161)
        add(quantity, "measured fit", x, _gaussian(summary.mean, x))
    sources = []
    if expectations is not None and expectations.prediction is not None:
        sources.append(("predicted", expectations.prediction))
    if expectations is not None and expectations.bead is not None:
        sources.append(("bead predicted", expectations.bead.prediction))
    for name, prediction in sources:
        add(
            "lateral",
            name,
            prediction.lateral_profile.position_um,
            prediction.lateral_profile.value,
        )
        add("axial", name, prediction.axial_profile.position_um, prediction.axial_profile.value)
    return rows


__all__ = [
    "FAIL",
    "FIELD_LIMITS",
    "NOT_EVALUATED",
    "NO_LIMITS",
    "PASS",
    "Expectations",
    "SpecCheck",
    "evaluate",
    "measured_lateral_profile",
    "profile_rows",
]
