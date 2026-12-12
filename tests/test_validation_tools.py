"""Tests for the validation study tools (VAL-01, VAL-03)."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

import manual_comparison
import repeatability
from microtubulewidget.cli import main
from microtubulewidget.tracking.store import ResultsStore
from test_cli import cells  # noqa: F401 - fixture
from test_review_session import CELL_SETS
from test_tracking import AIRYSCAN, field


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@pytest.mark.req("NFR-03")
def test_manual_comparison(cells: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    out = tmp_path / "out"
    sets = [part for k, v in CELL_SETS.items() for part in ("--set", f"{k}={v}")]
    assert (
        main(
            [
                "analyze",
                str(cells["cells"]),
                "--profile",
                str(cells["mt"]),
                "--no-hash",
                *sets,
                "--out",
                str(out),
            ]
        )
        == 0
    )
    (stations,) = out.glob("*_stations.csv")
    (segments,) = out.glob("*_segments.csv")
    (field_csv,) = out.glob("*_field.csv")
    accepted = {
        r["segment"]: float(r["lateral_fwhm_nm"])
        for r in _rows(segments)
        if r["status"] == "accepted"
    }
    # An "expert" measures three places on each accepted microtubule, 2% wider ± 3%.
    rng = np.random.default_rng(1)
    manual = [["x_um", "y_um", "fwhm_um"]]
    for row in _rows(stations)[::7]:
        if row["segment"] in accepted:
            width = accepted[row["segment"]] * 1.02 * (1 + rng.normal(0, 0.03))
            manual.append([row["x_um"], row["y_um"], f"{width / 1000:.5f}"])
    manual.append(["9999", "9999", "0.2"])  # far from any filament: not matched
    with (tmp_path / "manual.csv").open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(manual)
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "field,stations,segments,field_csv,manual\n"
        f"cells,out/{stations.name},out/{segments.name},out/{field_csv.name},manual.csv\n",
        encoding="utf-8",
    )
    args = [
        str(manifest),
        "--out",
        str(tmp_path / "val01"),
        "--fwhm",
        "fwhm_um",
        "--fwhm-scale",
        "1000",
    ]
    status = manual_comparison.main(args)
    summary = (tmp_path / "val01" / "summary.md").read_text(encoding="utf-8")
    pairs = _rows(tmp_path / "val01" / "pairs.csv")
    assert len(pairs) >= 5
    assert "| cells |" in summary
    assert "| 1 |" in summary  # one unmatched line
    bias = np.mean(
        [(float(p["tool_nm"]) - float(p["manual_nm"])) / float(p["manual_nm"]) for p in pairs]
    )
    assert bias == pytest.approx(-0.02, abs=0.02)
    assert status in (0, 1)  # the field-mean criterion depends on the "expert's" sample
    assert manual_comparison.main([str(manifest), "--out", str(tmp_path / "x")]) == 2  # columns


@pytest.mark.req("TRK-06")
def test_repeatability(tmp_path: Path) -> None:
    db = tmp_path / "mt.sqlite"
    rng = np.random.default_rng(2)
    with ResultsStore(db) as store:
        for day in range(5):
            for _ in range(3):
                store.record_field(field(day, 200 * (1 + rng.normal(0, 0.01))))
                store.record_field(
                    field(day, 120 * (1 + rng.normal(0, 0.10)), configuration=AIRYSCAN)
                )
    export = tmp_path / "export.csv"
    assert main(["track", "export", "--db", str(db), "--out", str(export)]) == 0
    results = repeatability.precision(_rows(export))
    lateral = [r for r in results if r.metric == "lateral_width_mean"]
    assert len(lateral) == 2
    steady, noisy = sorted(lateral, key=lambda r: r.reproducibility_cv)
    assert steady.repeatability_cv < 0.03
    assert noisy.reproducibility_cv > 0.06
    assert not noisy.passed
    assert repeatability.main([str(export), "--out", str(tmp_path / "val03")]) == 1
    assert "FAIL" in (tmp_path / "val03" / "summary.md").read_text(encoding="utf-8")
    assert repeatability.main([str(tmp_path / "none.csv"), "--out", str(tmp_path)]) == 2
