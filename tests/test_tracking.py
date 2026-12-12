"""Tests for the results database and tracking (TRK-01 … TRK-06, CMP-06, QA-06)."""

from __future__ import annotations

import csv
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from microtubulewidget.cli import EXIT_ERROR, EXIT_OK, main
from microtubulewidget.tracking.commands import EXIT_REJECTION, comparison_rows, parse_time
from microtubulewidget.tracking.control import (
    field_series,
    signal_warning,
    spec_line,
    status_lines,
    tracking_settings,
)
from microtubulewidget.tracking.metrics import MetricValue
from microtubulewidget.tracking.schema import SchemaError
from microtubulewidget.tracking.store import (
    SLIDE_EVENT,
    FieldRecord,
    MTConfiguration,
    PairConfiguration,
    PairRecord,
    ResultsStore,
    SegmentRow,
    TrackingError,
)

START = datetime(2026, 9, 1, 9, tzinfo=UTC)
CONFOCAL = MTConfiguration("scope", "63x", "488/515", "confocal", None, "raw")
AIRYSCAN = MTConfiguration("scope", "63x", "488/515", "confocal", "Airyscan", "sr")


def field(
    day: int,
    lateral: float,
    *,
    configuration: MTConfiguration = CONFOCAL,
    signal: float = 1000.0,
    slide: str | None = "slide-1",
    sha: str | None = None,
) -> FieldRecord:
    """A stored field without running an analysis."""
    return FieldRecord(
        configuration=configuration,
        acquired_utc=START + timedelta(days=day),
        date_source="metadata",
        channel_index=0,
        file_name=f"day{day}.czi",
        file_path=f"/data/day{day}.czi",
        file_sha256=sha,
        series=0,
        timepoint=0,
        tile=0,
        status="EVALUATED",
        spec_status="pass" if lateral <= 260 else "fail",
        metrics={
            "lateral_width_mean": MetricValue(lateral, lateral - 3, lateral + 3, 20),
            "axial_width_mean": MetricValue(3 * lateral, None, None, 20),
            "signal_level": MetricValue(signal),
            "ratio_lateral_predicted": MetricValue(lateral / 200),
        },
        segments=(SegmentRow(0, "accepted", 4.0, lateral, 3 * lateral, {"snr": 30.0}),),
        slide_id=slide,
    )


def baseline(store: ResultsStore, n: int = 20, configuration: MTConfiguration = CONFOCAL) -> None:
    for day in range(n):
        store.record_field(
            field(day, 200 + (-1) ** day * 2 + day % 3, configuration=configuration), user="qa"
        )


@pytest.mark.req("TRK-01", "TRK-02", "NFR-08")
def test_store_is_append_only(tmp_path: Path) -> None:
    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        recorded = store.record_field(field(0, 200, sha="ab" * 32), user="qa")
        assert recorded.session_id == 1
        assert recorded.notes == ()
        session = store.session(1)
        assert session["recorded_by"] == "qa"
        assert session["modality"] == "confocal"
        assert store.session_metrics(1)["lateral_width_mean"].n == 20
        assert store.find_recorded("ab" * 32, 0, 0, 0, 0) == [1]
        assert store.find_recorded("ab" * 32, 1, 0, 0, 0) == []
        assert store.configurations() == [CONFOCAL]
        with pytest.raises(TrackingError, match="no session"):
            store.session(9)
    raw = sqlite3.connect(db)
    for statement in (
        "UPDATE sessions SET status = 'x'",
        "DELETE FROM field_metrics",
        "DELETE FROM audit_log",
    ):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            raw.execute(statement)
    raw.close()
    # The configuration key: enhancement and processing keep modes apart.
    assert CONFOCAL.label != AIRYSCAN.label
    assert CONFOCAL.slug != AIRYSCAN.slug
    assert "Airyscan" in AIRYSCAN.mode
    naive = field(0, 200)
    object.__setattr__(naive, "acquired_utc", datetime(2026, 9, 1))
    with ResultsStore(db) as store, pytest.raises(TrackingError, match="time zone"):
        store.record_field(naive)


@pytest.mark.req("TRK-01", "NFR-12")
def test_store_refuses_other_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    psf = tmp_path / "beads.sqlite"
    connection = sqlite3.connect(psf)
    connection.execute("CREATE TABLE schema_version (version INTEGER)")
    connection.execute("INSERT INTO schema_version VALUES (3)")
    connection.commit()
    connection.close()
    with pytest.raises(SchemaError, match="PSFWidget"):
        ResultsStore(psf)
    other = tmp_path / "other.sqlite"
    connection = sqlite3.connect(other)
    connection.execute("CREATE TABLE things (x)")
    connection.commit()
    connection.close()
    with pytest.raises(SchemaError, match="no schema_version"):
        ResultsStore(other)
    with pytest.raises(TrackingError, match="no results database"):
        ResultsStore(tmp_path / "missing.sqlite", create=False)
    monkeypatch.setattr("microtubulewidget.tracking.store.is_network_path", lambda path: True)
    with pytest.raises(TrackingError, match="network share"):
        ResultsStore(tmp_path / "net.sqlite")


@pytest.mark.req("TRK-04")
def test_slide_change_adds_an_event(tmp_path: Path) -> None:
    with ResultsStore(tmp_path / "mt.sqlite") as store:
        assert store.record_field(field(0, 200, slide="A")).notes == ()
        assert store.record_field(field(1, 201, slide="A")).notes == ()
        assert store.record_field(field(2, 202, slide=None)).notes == ()
        changed = store.record_field(field(3, 210, slide="B"))
        assert len(changed.notes) == 1
        assert "from A to B" in changed.notes[0]
        events = store.events(CONFOCAL)
        assert [e.kind for e in events] == [SLIDE_EVENT]
        assert not events[0].rebaseline
        # Another instrument's slide is not compared.
        other = MTConfiguration("scope2", "63x", "488/515", "confocal", None, "raw")
        assert store.record_field(field(4, 200, configuration=other, slide="C")).notes == ()


@pytest.mark.req("TRK-03", "TRK-05")
def test_control_series_and_status(tmp_path: Path) -> None:
    with ResultsStore(tmp_path / "mt.sqlite") as store:
        baseline(store)
        settings = tracking_settings(None)
        series = field_series(store, CONFOCAL, "lateral_width_mean", settings)
        assert len(series.points) == 20
        assert series.latest is not None
        assert series.latest.severity == "ok"
        lines, worst = status_lines(store, [CONFOCAL])
        assert worst == "ok"
        assert "lateral_width_mean" in "\n".join(lines)
        # A wide result breaks 1-3s; the spec line says FAIL too.
        store.record_field(field(21, 260 + 40, signal=300), user="qa")
        series = field_series(
            store, CONFOCAL, "lateral_width_mean", settings, {"lateral_width_nm_max": 260}
        )
        assert series.latest is not None
        assert series.latest.severity == "rejection"
        assert series.spec is not None
        assert series.spec.kind == "max"
        lines, worst = status_lines(store, [CONFOCAL])
        text = "\n".join(lines)
        assert worst == "rejection"
        assert "REJECTION" in text
        assert "slide may be fading" in text  # signal at 30% of its baseline
        signal = field_series(store, CONFOCAL, "signal_level", settings)
        assert signal_warning(signal, 0.2) is None
        # Excluding it brings the status back.
        store.set_excluded("session", 21, True, "dust on the slide", user="qa")
        assert store.exclusions("session") == {21: "dust on the slide"}
        excluded = [p for p in store.points(CONFOCAL, "lateral_width_mean") if p.excluded]
        assert [p.session_id for p in excluded] == [21]
        store.set_excluded("session", 21, False, "dust was elsewhere", user="qa")
        assert store.exclusions("session") == {}
        with pytest.raises(TrackingError, match="reason"):
            store.set_excluded("session", 21, True, " ")
        with pytest.raises(TrackingError, match="cannot exclude"):
            store.set_excluded("segment", 1, True, "no")


@pytest.mark.req("TRK-03")
def test_rebaseline_event(tmp_path: Path) -> None:
    with ResultsStore(tmp_path / "mt.sqlite") as store:
        baseline(store)
        store.add_event(
            occurred=START + timedelta(days=20, hours=1),
            instrument_id="scope",
            kind="service",
            description="pinhole realigned",
            rebaseline=True,
            user="qa",
        )
        for day in range(21, 24):
            store.record_field(field(day, 230 + day % 2))
        series = field_series(store, CONFOCAL, "lateral_width_mean", tracking_settings(None))
        assert len(series.segments) == 2
        assert series.latest is not None
        assert series.latest.segment == 1
        with pytest.raises(TrackingError, match="description"):
            store.add_event(occurred=START, instrument_id="scope", kind="other", description="")
        with pytest.raises(TrackingError, match="time zone"):
            store.add_event(
                occurred=datetime(2026, 1, 1),
                instrument_id="scope",
                kind="other",
                description="x",
            )
        with pytest.raises(TrackingError, match="rebaselining"):
            store.add_event(
                occurred=START,
                instrument_id="scope",
                kind="other",
                description="x",
                baseline={"method": "first_n", "sessions": 5},
            )


def test_spec_lines() -> None:
    assert spec_line("lateral_width_mean", None) is None
    line = spec_line("lateral_width_mean", {"lateral_width_nm_max": 250})
    assert line is not None
    assert (line.value, line.kind) == (250, "max")
    line = spec_line("improvement_lateral", {"improvement_lateral_min": 1.3})
    assert line is not None
    assert line.kind == "min"
    assert spec_line("signal_level", {"lateral_width_nm_max": 250}) is None


def _pair(store: ResultsStore, day: int, factor: float) -> int:
    ref = store.record_field(field(day, 200)).session_id
    enh = store.record_field(field(day, 200 / factor, configuration=AIRYSCAN)).session_id
    return store.record_pair(
        PairRecord(
            ref,
            enh,
            "paired",
            "confocal-vs-sr",
            "EVALUATED",
            "pass",
            {
                "improvement_lateral": MetricValue(factor, factor - 0.02, factor + 0.02, 12),
                "improvement_axial": MetricValue(1.1),
            },
            {"note": "test"},
        ),
        user="qa",
    )


@pytest.mark.req("TRK-01", "TRK-06", "CMP-06", "QA-06")
def test_pairs_export_backup_merge_audit(tmp_path: Path) -> None:
    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        for day in range(6):
            _pair(store, day, 1.4 + 0.01 * day)
        (pc,) = store.pair_configurations()
        assert pc == PairConfiguration(CONFOCAL, AIRYSCAN)
        assert "vs" in pc.label
        points = store.pair_points(pc, "improvement_lateral")
        assert [p.value for p in points] == pytest.approx([1.4 + 0.01 * d for d in range(6)])
        assert store.pair_metric_values(1)["improvement_lateral"].n == 12
        with pytest.raises(TrackingError):
            store.record_pair(PairRecord(1, 99, "paired", None, "EVALUATED", "pass", {}))
        store.set_excluded("pair", 2, True, "misregistered", user="qa")
        rows = comparison_rows(store)
        kinds = {r["configuration"]: r for r in rows}
        assert kinds[pc.label]["results"] == 5
        assert kinds[pc.label]["improvement_lateral"] == pytest.approx(1.42, abs=0.01)
        assert kinds[CONFOCAL.label]["lateral_width_nm"] == pytest.approx(200)
        late = comparison_rows(store, since=START + timedelta(days=4))
        assert {r["configuration"]: r["results"] for r in late}[CONFOCAL.label] == 2

        exported = tmp_path / "all.csv"
        count = store.export_csv(exported)
        with exported.open(encoding="utf-8") as handle:
            table = list(csv.DictReader(handle))
        assert len(table) == count == 12 * 4 + 6 * 2
        assert {r["kind"] for r in table} == {"session", "pair"}
        assert any(r["exclusion_reason"] == "misregistered" for r in table)

        copy = tmp_path / "backup.sqlite"
        digest = store.backup(copy)
        assert len(digest) == 64
        with pytest.raises(TrackingError, match="exists"):
            store.backup(copy)

        actions = [e["action"] for e in store.audit_log()]
        assert actions.count("record session") == 12
        assert actions.count("record pair") == 6
        assert actions[-2:] == ["exclude", "backup"]
        assert store.audit_log(since=datetime.now(UTC) + timedelta(hours=1)) == []
        audit = tmp_path / "audit.csv"
        assert store.export_audit_csv(audit) == len(actions)

    # A second site's database merges in; merging again copies nothing.
    other = tmp_path / "site2.sqlite"
    with ResultsStore(other) as site:
        _pair(site, 10, 1.5)
        site.add_event(
            occurred=START + timedelta(days=10),
            instrument_id="scope",
            kind="other",
            description="moved",
        )
        site.set_excluded("session", 1, True, "out of focus")
    with ResultsStore(db) as store:
        assert store.merge(other, dry_run=True)["sessions"] == 2
        assert len(store.configurations()) == 2  # dry run copied nothing
        before = len(store.points(CONFOCAL, "lateral_width_mean"))
        counts = store.merge(other, user="qa")
        assert counts == {
            "sessions": 2,
            "pairs": 1,
            "events": 1,
            "exclusions": 1,
            "approvals": 0,
        }
        assert len(store.points(CONFOCAL, "lateral_width_mean")) == before + 1
        assert store.session_metrics(13)["lateral_width_mean"].value == 200
        assert 13 in store.exclusions("session")
        assert set(store.merge(other).values()) == {0}
        with pytest.raises(TrackingError, match="itself"):
            store.merge(db)
    with ResultsStore(copy) as restored:
        assert len(restored.configurations()) == 2


def test_parse_time() -> None:
    assert parse_time("2026-09-01") == datetime(2026, 9, 1, tzinfo=UTC)
    assert parse_time("2026-09-01T10:00:00+02:00").hour == 10
    with pytest.raises(ValueError, match="ISO"):
        parse_time("yesterday")


@pytest.mark.req("TRK-03", "TRK-06", "CMP-06", "QA-06", "AUT-01")
def test_track_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        baseline(store)
        _pair(store, 25, 1.4)
    capsys.readouterr()
    track = ["track"]
    assert main([*track, "list", "--db", str(db)]) == EXIT_OK
    out = capsys.readouterr().out
    assert CONFOCAL.label in out
    assert "vs" in out
    assert main([*track, "status", "--db", str(db), "--instrument", "scope"]) == EXIT_OK
    assert "lateral_width_mean" in capsys.readouterr().out
    assert main([*track, "status", "--db", str(tmp_path / "none.sqlite")]) == EXIT_ERROR
    assert not (tmp_path / "none.sqlite").exists()

    common = ["--db", str(db), "--user", "qa", "--reason", "smudge"]
    assert main([*track, "exclude", "--session", "3", *common]) == EXIT_OK
    assert main([*track, "include", "--session", "3", *common]) == EXIT_OK
    assert main([*track, "exclude", "--pair", "1", *common]) == EXIT_OK
    assert main([*track, "exclude", *common]) == EXIT_ERROR
    assert "give --session or --pair" in capsys.readouterr().err

    event = [*track, "event", "--db", str(db), "--instrument", "scope", "--kind", "service"]
    assert main([*event, "--description", "laser replaced", "--date", "2026-09-22"]) == EXIT_OK
    assert "Recorded event" in capsys.readouterr().out
    assert (
        main([*event, "--description", "x", "--baseline-sessions", "5"]) == EXIT_ERROR
    )  # needs --rebaseline
    rebase = [*event, "--description", "new laser", "--rebaseline"]
    assert main([*rebase, "--target", "lateral_width_mean=200,4"]) == EXIT_OK
    assert main([*rebase, "--target", "lateral_width_mean=200"]) == EXIT_ERROR
    assert main([*rebase, "--baseline-range", "2026-09-01", "2026-09-09"]) == EXIT_OK
    assert (
        main([*rebase, "--baseline-range", "2026-09-01", "2026-09-09", "--target", "a=1,2"])
        == EXIT_ERROR
    )
    assert main([*rebase, "--baseline-sessions", "6"]) == EXIT_OK
    with ResultsStore(db) as store:
        kinds = [(e.kind, e.rebaseline) for e in store.events()]
    assert kinds[0] == ("service", False)
    assert sum(r for _, r in kinds) == 3

    assert main([*track, "export", "--db", str(db), "--out", str(tmp_path / "x.csv")]) == EXIT_OK
    backup = tmp_path / "copy.sqlite"
    assert main([*track, "backup", "--db", str(db), "--out", str(backup)]) == EXIT_OK
    assert "verified" in capsys.readouterr().out
    merged = tmp_path / "merged.sqlite"
    assert main([*track, "import", str(backup), "--db", str(merged), "--dry-run"]) == EXIT_OK
    assert "would copy: 22 sessions, 1 pairs" in capsys.readouterr().out
    assert main([*track, "import", str(backup), "--db", str(merged)]) == EXIT_OK
    assert "copied: 22 sessions" in capsys.readouterr().out

    assert main([*track, "audit", "--db", str(db), "--since", "2020-01-01"]) == EXIT_OK
    assert "record session" in capsys.readouterr().out
    audit = tmp_path / "audit.csv"
    assert main([*track, "audit", "--db", str(db), "--csv", str(audit)]) == EXIT_OK
    assert audit.exists()

    charts = tmp_path / "charts"
    assert main([*track, "chart", "--db", str(db), "--out", str(charts)]) == EXIT_OK
    drawn = sorted(p.name for p in charts.iterdir())
    assert any("lateral_width_mean" in n for n in drawn)
    assert any("improvement_lateral" in n for n in drawn)
    assert main([*track, "chart", "--db", str(db), "--metric", "nonsense"]) == EXIT_ERROR

    assert main(["compare", "--db", str(db)]) == EXIT_OK
    assert "pairs; improvement" not in capsys.readouterr().out  # the pair is excluded
    assert main([*track, "include", "--pair", "1", *common]) == EXIT_OK
    assert main(["compare", "--db", str(db), "--out", str(tmp_path / "cmp")]) == EXIT_OK
    out = capsys.readouterr().out
    assert "1 pairs; improvement lateral 1.40" in out
    (written,) = (tmp_path / "cmp").iterdir()
    assert written.name.startswith("comparison_")
    assert main(["compare", "--db", str(db), "--since", "2030-01-01"]) == EXIT_OK
    assert "No results" in capsys.readouterr().out


@pytest.mark.req("TRK-03")
def test_status_fail_on_rejection(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        baseline(store)
        store.record_field(field(21, 300))
    status = ["track", "status", "--db", str(db)]
    assert main(status) == EXIT_OK
    assert main([*status, "--fail-on-rejection"]) == EXIT_REJECTION
    assert "REJECTION" in capsys.readouterr().out
