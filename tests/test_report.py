"""Tests for reports and workbooks (REP-01 … REP-07, QA-06)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from psfwidget.report import document as doc
from psfwidget.report.render_html import render_html

from microtubulewidget.cli import EXIT_ERROR, EXIT_OK, main
from microtubulewidget.report.database import (
    build_audit_report,
    build_comparison_report,
    build_trend_report,
)
from microtubulewidget.report.publish import (
    ReportError,
    ReportOptions,
    base_path,
    parse_formats,
    write_report,
    write_workbook,
)
from microtubulewidget.tracking.store import ResultsStore
from test_cli import CELL_METADATA, PAIR_METADATA, cells, pair_files  # noqa: F401
from test_tracking import CONFOCAL, _pair, baseline, field


def _html(report: doc.Report) -> str:
    return render_html(report)


def test_options() -> None:
    assert parse_formats("html, PDF") == frozenset({"html", "pdf"})
    assert parse_formats(None) == frozenset()
    with pytest.raises(ReportError, match="unknown report format"):
        parse_formats("docx")
    with pytest.raises(ReportError, match="page size"):
        ReportOptions(page_size="a3")
    with pytest.raises(ReportError, match="relative"):
        ReportOptions(template="/abs/{date}")
    with pytest.raises(ReportError, match="unknown token"):
        ReportOptions(template="{nope}")
    with pytest.raises(ReportError, match="logo"):
        ReportOptions(branding=doc.Branding(logo=Path("missing.png")))
    assert not ReportOptions().wanted
    assert ReportOptions(xlsx=True).wanted


@pytest.mark.req("REP-05", "QA-04")
def test_templates_and_no_overwrite(tmp_path: Path) -> None:
    base = base_path(
        tmp_path,
        "{instrument}/{yyyy}/{date}_{file_stem}_s{series}_{kind}",
        instrument="lsm/980",
        objective=None,
        acquired=datetime(2027, 1, 5, tzinfo=UTC),
        file_stem="cells",
        series=2,
        session=7,
        kind="session",
    )
    assert base == tmp_path / "lsm-980" / "2027" / "2027-01-05_cells_s2_session"
    report = doc.Report("T", "S", doc.Status.PASS, datetime.now(UTC), (doc.Paragraph("x"),))
    options = ReportOptions(formats=frozenset({"html", "pdf"}), page_size="a4")
    first = write_report(report, base, options)
    second = write_report(report, base, options)
    assert [p.name for p in first] == [
        "2027-01-05_cells_s2_session.html",
        "2027-01-05_cells_s2_session.pdf",
    ]
    assert [p.name for p in second] == [
        "2027-01-05_cells_s2_session_2.html",
        "2027-01-05_cells_s2_session_2.pdf",
    ]
    assert second[1].read_bytes().startswith(b"%PDF")
    assert "MicrotubuleWidget" in first[0].read_text(encoding="utf-8")
    book = write_workbook(tmp_path / "a.xlsx", [("Sheet", ("a", "b"), [(1, float("nan"))])])
    again = write_workbook(tmp_path / "a.xlsx", [("Sheet", ("a",), [(1,)])])
    assert (book.name, again.name) == ("a.xlsx", "a_2.xlsx")


@pytest.mark.req("REP-03", "REP-06", "REP-07", "CMP-06", "QA-06")
def test_database_reports(tmp_path: Path) -> None:
    with ResultsStore(tmp_path / "mt.sqlite") as store:
        baseline(store)
        for day in range(22, 27):
            _pair(store, day, 1.4)
        store.record_field(field(30, 300, signal=300))
        store.set_excluded("session", 3, True, "dust", user="qa")
        branding = doc.Branding(facility="Imaging Facility", footer="QC")
        trend = build_trend_report(
            store, store.configurations(), store.pair_configurations(), branding=branding
        )
        assert trend.status is doc.Status.FAIL  # the wide session breaks 1-3s
        html = _html(trend)
        assert "Imaging Facility" in html
        assert "1_3s" in html
        assert "fading" in html
        assert "1 excluded (dust)" in html
        assert sum(isinstance(b, doc.Figure) for b in trend.blocks) >= 4
        late = build_trend_report(store, [CONFOCAL], since=datetime(2027, 1, 1, tzinfo=UTC))
        assert "No sessions in the period" in _html(late)
        comparison = build_comparison_report(store)
        text = _html(comparison)
        assert CONFOCAL.label in text
        assert "1.40" in text
        assert any(isinstance(b, doc.Figure) for b in comparison.blocks)
        audit = build_audit_report(store)
        text = _html(audit)
        assert "record session" in text
        assert "dust" in text
        assert "mtwidget approve" in text
        empty = build_audit_report(store, since=datetime(2100, 1, 1, tzinfo=UTC))
        assert "No audit entries" in _html(empty)


@pytest.mark.req("REP-03", "AUT-01")
def test_report_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        baseline(store)
        _pair(store, 25, 1.4)
    out = tmp_path / "reports"
    common = ["--db", str(db), "--out", str(out)]
    assert main(["report", "trend", *common, "--until", "2026-12-31"]) == EXIT_OK
    assert (out / "trend_2026-12-31.html").exists()
    assert "trend report (PASS)" in capsys.readouterr().out
    assert main(["report", "comparison", *common, "--report", "pdf"]) == EXIT_OK
    assert main(["report", "audit", *common, "--report", "html,pdf", "--page-size", "a4"]) == 0
    names = sorted(p.name for p in out.iterdir())
    assert sum(n.startswith("comparison_") and n.endswith(".pdf") for n in names) == 1
    assert sum(n.startswith("audit_") for n in names) == 2
    template = ["--report-template", "{instrument}/{kind}"]
    assert main(["report", "trend", *common, *template, "--instrument", "scope"]) == EXIT_OK
    assert (out / "scope" / "trend.html").exists()
    assert main(["report", "trend", *common, "--instrument", "nope"]) == EXIT_ERROR
    assert main(["report", "trend", *common, "--report", "docx"]) == EXIT_ERROR


@pytest.mark.req("REP-01", "REP-04", "REP-06", "REP-07")
def test_field_report(
    cells: dict[str, Path],  # noqa: F811
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from openpyxl import load_workbook

    args = [
        "analyze",
        str(cells["cells"]),
        "--profile",
        str(cells["mt"]),
        *CELL_METADATA,
        "--db",
        str(tmp_path / "mt.sqlite"),
        "--out",
        str(tmp_path),
        "--report",
        "html,pdf",
        "--xlsx",
        "--facility",
        "Imaging Facility",
        "--user",
        "qa",
    ]
    assert main(args) == EXIT_OK
    out = capsys.readouterr().out
    html = tmp_path / "cells_s0_report.html"
    assert f"wrote {html}" in out
    assert (tmp_path / "cells_s0_report.pdf").read_bytes().startswith(b"%PDF")
    text = html.read_text(encoding="utf-8")
    for expected in (
        "field report",
        "Imaging Facility",
        "accepted",
        "Example cross-sections",
        "Field dependence",
        "Sampling and saturation",
        "Acquisition metadata",
        "profile",  # origin of the emission
        "Results database session",
        "qa",
        "Tracked metric",
        "data:image/png;base64",
    ):
        assert expected in text, expected
    book = load_workbook(tmp_path / "cells_s0_report.xlsx")
    assert book.sheetnames == ["Field", "Segments", "Stations", "Profiles", "Inputs"]
    assert book["Segments"].max_row > 1
    # A second report never replaces the first.
    again = [*args, "--overwrite", "--record-again", "--report", "html"]
    assert main(again) == EXIT_OK
    assert (tmp_path / "cells_s0_report_2.html").exists()
    assert main([*args, "--overwrite", "--report", "doc"]) == EXIT_ERROR


@pytest.mark.req("REP-02", "REP-04")
def test_pair_report(
    pair_files: dict[str, Path],  # noqa: F811
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from openpyxl import load_workbook

    args = [
        "pair",
        str(pair_files["conf"]),
        str(pair_files["sr"]),
        "--profile",
        str(pair_files["mt"]),
        *PAIR_METADATA,
        "--out",
        str(tmp_path),
        "--no-hash",
        "--report",
        "html",
        "--xlsx",
    ]
    assert main(args) == EXIT_OK
    capsys.readouterr()
    html = tmp_path / "conf__sr_pair_report.html"
    text = html.read_text(encoding="utf-8")
    for expected in (
        "pair report",
        "Improvement",
        "Registration",
        "Bleaching check",
        "Matched segments",
        "Per-segment widths",
        "Predicted widths of each image",
    ):
        assert expected in text, expected
    book = load_workbook(tmp_path / "conf__sr_pair_report.xlsx")
    assert book.sheetnames[:2] == ["Pair", "Summary"]
    assert book["Pair"].max_row > 5
