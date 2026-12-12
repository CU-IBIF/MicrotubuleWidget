"""Agreement of the tool's widths with manual measurement (VAL-01, NFR-03).

An expert measures microtubules by hand (in Fiji: a line across the filament,
a Gaussian fit to its profile), blind to the tool's result, and saves a table
with the centre of each line and the FWHM. This script pairs each manual
measurement with the tool's nearest measured station (``*_stations.csv`` of
``mtwidget analyze``), so manual and tool widths of the **same microtubule**
are compared, and compares the field means.

The manifest is a CSV with one row per field::

    field,stations,segments,field_csv,manual
    cellA,out/cellA_s0_c1_stations.csv,out/cellA_s0_c1_segments.csv,out/cellA_s0_c1_field.csv,manual/cellA.csv

Paths are relative to the manifest. The manual table needs the line centre in
µm and the FWHM; ``--x``, ``--y``, ``--fwhm`` name its columns and
``--fwhm-scale`` converts the FWHM to nm (1000 for µm).

Per microtubule: the mean of the manual widths matched to a tool segment is
compared with the tool's width of that segment (all its fitted stations, the
value the field summary uses). Bland–Altman on relative differences: bias,
95% limits of agreement, and the inter-segment SD as the alternative limit
(VV_PLAN VAL-01). Per field: the manual field mean against the tool's own
field mean (its own selection).

Usage::

    python tools/manual_comparison.py manifest.csv --out val01/
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

BIAS_LIMIT = 0.05
"""Mean relative bias, and field-mean difference (VV_PLAN VAL-01)."""
LOA_LIMIT = 0.10
"""95% limits of agreement, unless within the inter-segment SD."""


@dataclass(frozen=True)
class Matched:
    """A tool segment and the manual widths measured on it."""

    field: str
    segment: int
    tool_nm: float
    manual_nm: float
    manual_n: int
    distance_um: float

    @property
    def relative(self) -> float:
        """(tool − manual) / mean of the two."""
        return (self.tool_nm - self.manual_nm) / ((self.tool_nm + self.manual_nm) / 2)


@dataclass(frozen=True)
class FieldComparison:
    """Manual and tool field means of one field."""

    field: str
    manual_mean_nm: float
    manual_n: int
    tool_mean_nm: float
    unmatched: int

    @property
    def relative(self) -> float:
        """(tool − manual) / manual."""
        return (self.tool_mean_nm - self.manual_mean_nm) / self.manual_mean_nm


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _number(text: str | None) -> float:
    try:
        return float(text) if text not in (None, "") else math.nan
    except ValueError:
        return math.nan


def compare_field(
    field: str,
    stations: list[dict[str, str]],
    segments: list[dict[str, str]],
    field_rows: list[dict[str, str]],
    manual: list[dict[str, str]],
    *,
    columns: tuple[str, str, str] = ("x_um", "y_um", "fwhm_nm"),
    fwhm_scale: float = 1.0,
    max_distance_um: float = 0.5,
) -> tuple[list[Matched], FieldComparison]:
    """Pair the manual measurements of one field with the tool's segments."""
    x_col, y_col, fwhm_col = columns
    width = {
        int(row["segment"]): _number(row["lateral_fwhm_nm"])
        for row in segments
        if math.isfinite(_number(row["lateral_fwhm_nm"]))
    }
    points = np.array(
        [(_number(r["y_um"]), _number(r["x_um"])) for r in stations], dtype=float
    ).reshape(-1, 2)
    owner = np.array([int(r["segment"]) for r in stations], dtype=int)
    by_segment: dict[int, list[tuple[float, float]]] = {}
    manual_values: list[float] = []
    unmatched = 0
    for row in manual:
        try:
            x, y = float(row[x_col]), float(row[y_col])
            value = float(row[fwhm_col]) * fwhm_scale
        except (KeyError, ValueError) as exc:
            raise ValueError(f"{field}: manual table needs {x_col}, {y_col}, {fwhm_col}") from exc
        manual_values.append(value)
        if not len(points):
            unmatched += 1
            continue
        distance = np.hypot(points[:, 0] - y, points[:, 1] - x)
        nearest = int(np.nanargmin(distance))
        segment = int(owner[nearest])
        if distance[nearest] > max_distance_um or segment not in width:
            unmatched += 1
            continue
        by_segment.setdefault(segment, []).append((value, float(distance[nearest])))
    matched = [
        Matched(
            field,
            segment,
            width[segment],
            float(np.mean([v for v, _ in values])),
            len(values),
            max(d for _, d in values),
        )
        for segment, values in sorted(by_segment.items())
    ]
    lateral = next((r for r in field_rows if r.get("quantity") == "lateral"), None)
    tool_mean = _number(lateral["mean_nm"]) if lateral else math.nan
    comparison = FieldComparison(
        field,
        float(np.mean(manual_values)) if manual_values else math.nan,
        len(manual_values),
        tool_mean,
        unmatched,
    )
    return matched, comparison


@dataclass(frozen=True)
class Agreement:
    """Bland–Altman summary and the VAL-01 verdict."""

    n: int
    bias: float
    loa_low: float
    loa_high: float
    inter_segment_sd: float
    field_max_difference: float
    passed: bool
    reasons: tuple[str, ...]


def agreement(matched: list[Matched], fields: list[FieldComparison]) -> Agreement:
    """Bland–Altman on relative differences, and the acceptance criteria."""
    if len(matched) < 2:
        raise ValueError("fewer than two microtubules matched; check coordinates and units")
    rel = np.array([m.relative for m in matched])
    bias = float(rel.mean())
    sd = float(rel.std(ddof=1))
    low, high = bias - 1.96 * sd, bias + 1.96 * sd
    tool = np.array([m.tool_nm for m in matched])
    inter_sd = float(tool.std(ddof=1) / tool.mean())
    differences = [abs(f.relative) for f in fields if math.isfinite(f.relative)]
    field_max = max(differences) if differences else math.nan
    reasons = []
    if abs(bias) > BIAS_LIMIT:
        reasons.append(f"bias {bias:+.1%} beyond ±{BIAS_LIMIT:.0%}")
    limit = max(LOA_LIMIT, inter_sd)
    if max(abs(low), abs(high)) > limit:
        reasons.append(f"limits of agreement {low:+.1%} … {high:+.1%} beyond ±{limit:.1%}")
    if not math.isfinite(field_max) or field_max > BIAS_LIMIT:
        reasons.append(f"field means differ by up to {field_max:.1%} (limit {BIAS_LIMIT:.0%})")
    return Agreement(
        len(matched), bias, low, high, inter_sd, field_max, not reasons, tuple(reasons)
    )


def summary_markdown(result: Agreement, fields: list[FieldComparison]) -> str:
    """The study's summary as Markdown."""
    lines = [
        "# VAL-01: agreement with manual measurement",
        "",
        f"**Result: {'PASS' if result.passed else 'FAIL'}**"
        + ("" if result.passed else " (" + "; ".join(result.reasons) + ")"),
        "",
        "| Quantity | Value | Criterion |",
        "|---|---|---|",
        f"| Microtubules compared | {result.n} | |",
        f"| Mean relative bias (tool − manual) | {result.bias:+.1%} | ≤ ±{BIAS_LIMIT:.0%} |",
        f"| 95% limits of agreement | {result.loa_low:+.1%} … {result.loa_high:+.1%} "
        f"| within ±{LOA_LIMIT:.0%} or the inter-segment SD ({result.inter_segment_sd:.1%}) |",
        f"| Largest field-mean difference | {result.field_max_difference:.1%} "
        f"| ≤ {BIAS_LIMIT:.0%} |",
        "",
        "| Field | Manual mean (nm) | n | Tool mean, own selection (nm) | Difference "
        "| Unmatched |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {f.field} | {f.manual_mean_nm:.1f} | {f.manual_n} | {f.tool_mean_nm:.1f} "
        f"| {f.relative:+.1%} | {f.unmatched} |"
        for f in fields
    ]
    return "\n".join(lines) + "\n"


def _plot(matched: list[Matched], result: Agreement, path: Path) -> bool:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    mean = [(m.tool_nm + m.manual_nm) / 2 for m in matched]
    figure, axes = plt.subplots(figsize=(6, 4))
    axes.scatter(mean, [100 * m.relative for m in matched], s=12)
    for value, style in ((result.bias, "-"), (result.loa_low, "--"), (result.loa_high, "--")):
        axes.axhline(100 * value, linestyle=style, color="gray")
    axes.set_xlabel("mean of tool and manual width (nm)")
    axes.set_ylabel("(tool − manual) / mean (%)")
    axes.set_title("VAL-01 Bland–Altman")
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    plt.close(figure)
    return True


def main(argv: list[str] | None = None) -> int:
    """Run the comparison; 0 if the criteria are met, 1 if not, 2 on an error."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--x", default="x_um", help="manual column of the line centre x (µm)")
    parser.add_argument("--y", default="y_um", help="manual column of the line centre y (µm)")
    parser.add_argument("--fwhm", default="fwhm_nm", help="manual column of the FWHM")
    parser.add_argument("--fwhm-scale", type=float, default=1.0, help="to nm (1000 for µm)")
    parser.add_argument("--max-distance", type=float, default=0.5, help="µm to a tool station")
    args = parser.parse_args(argv)
    base = args.manifest.parent
    matched: list[Matched] = []
    fields: list[FieldComparison] = []
    try:
        for row in _read(args.manifest):
            pairs, comparison = compare_field(
                row["field"],
                _read(base / row["stations"]),
                _read(base / row["segments"]),
                _read(base / row["field_csv"]),
                _read(base / row["manual"]),
                columns=(args.x, args.y, args.fwhm),
                fwhm_scale=args.fwhm_scale,
                max_distance_um=args.max_distance,
            )
            matched += pairs
            fields.append(comparison)
        result = agreement(matched, fields)
    except (OSError, KeyError, ValueError) as exc:
        print(f"manual_comparison: {exc}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "pairs.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ("field", "segment", "tool_nm", "manual_nm", "manual_n", "max_distance_um")
        )
        for m in matched:
            writer.writerow(
                (
                    m.field,
                    m.segment,
                    f"{m.tool_nm:.2f}",
                    f"{m.manual_nm:.2f}",
                    m.manual_n,
                    f"{m.distance_um:.3f}",
                )
            )
    (args.out / "summary.md").write_text(summary_markdown(result, fields), encoding="utf-8")
    _plot(matched, result, args.out / "bland_altman.png")
    print(f"{'PASS' if result.passed else 'FAIL'}: {result.n} microtubules; see {args.out}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
