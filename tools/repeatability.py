"""Repeatability and reproducibility of field widths (VAL-03).

Reads the long CSV of ``mtwidget track export`` and, per configuration,
computes for the lateral and axial field mean widths:

* **repeatability:** the pooled within-day coefficient of variation (the same
  fields re-imaged on one day; days with one session are not used);
* **reproducibility:** the coefficient of variation over all sessions (other
  days, operators, and fields).

Excluded sessions are left out. The limits are VV_PLAN VAL-03's: CV ≤ 4%
lateral and ≤ 6% axial (repeatability), ≤ 6% and ≤ 8% (reproducibility).
The study's means and SDs set the Levey-Jennings limits.

Usage::

    mtwidget track export --db mt.sqlite --out export.csv
    python tools/repeatability.py export.csv --out val03/
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

LIMITS = {
    "lateral_width_mean": (0.04, 0.06),
    "axial_width_mean": (0.06, 0.08),
}
"""Metric: (repeatability CV, reproducibility CV) limits."""


@dataclass(frozen=True)
class Precision:
    """Precision of one metric of one configuration."""

    configuration: str
    metric: str
    sessions: int
    days: int
    mean: float
    repeatability_cv: float
    reproducibility_cv: float

    @property
    def passed(self) -> bool:
        """Whether both CVs are within the limits (a missing CV fails)."""
        repeat, reproduce = LIMITS[self.metric]
        return self.repeatability_cv <= repeat and self.reproducibility_cv <= reproduce


def precision(rows: list[dict[str, str]]) -> list[Precision]:
    """Compute the precision of every configuration in an export."""
    values: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row.get("kind") != "session" or row.get("metric") not in LIMITS:
            continue
        if row.get("excluded", "").lower() in ("1", "true", "yes"):
            continue
        try:
            value = float(row["value"])
        except (KeyError, ValueError):
            continue
        if math.isfinite(value):
            day = row["acquired_utc"][:10]
            values[(row["configuration"], row["metric"])][day].append(value)
    results = []
    for (configuration, metric), by_day in sorted(values.items()):
        every = np.array([v for day in by_day.values() for v in day])
        groups = [np.array(day) for day in by_day.values() if len(day) > 1]
        mean = float(every.mean())
        if groups:
            within = sum(float(((g - g.mean()) ** 2).sum()) for g in groups)
            dof = sum(len(g) - 1 for g in groups)
            repeat = math.sqrt(within / dof) / mean
        else:
            repeat = math.nan
        reproduce = float(every.std(ddof=1) / mean) if len(every) > 1 else math.nan
        results.append(
            Precision(configuration, metric, len(every), len(by_day), mean, repeat, reproduce)
        )
    return results


def summary_markdown(results: list[Precision]) -> str:
    """The study's summary as Markdown."""
    passed = bool(results) and all(r.passed for r in results)
    lines = [
        "# VAL-03: repeatability and reproducibility",
        "",
        f"**Result: {'PASS' if passed else 'FAIL'}**",
        "",
        "| Configuration | Metric | Sessions | Days | Mean (nm) | Repeatability CV | "
        "Reproducibility CV | Limits | Result |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        repeat, reproduce = LIMITS[r.metric]
        lines.append(
            f"| {r.configuration} | {r.metric} | {r.sessions} | {r.days} | {r.mean:.1f} "
            f"| {r.repeatability_cv:.1%} | {r.reproducibility_cv:.1%} "
            f"| ≤ {repeat:.0%}, ≤ {reproduce:.0%} | {'pass' if r.passed else 'FAIL'} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run the study; 0 if every configuration passes, 1 if not, 2 on an error."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("export", type=Path, help="CSV of mtwidget track export")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        with args.export.open(newline="", encoding="utf-8") as handle:
            results = precision(list(csv.DictReader(handle)))
    except OSError as exc:
        print(f"repeatability: {exc}", file=sys.stderr)
        return 2
    if not results:
        print("repeatability: no session widths in the export", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.md").write_text(summary_markdown(results), encoding="utf-8")
    passed = all(r.passed for r in results)
    print(f"{'PASS' if passed else 'FAIL'}: {len(results)} configuration metrics; see {args.out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
