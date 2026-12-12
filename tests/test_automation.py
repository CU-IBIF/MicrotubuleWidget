"""Tests for scheduled runs: watch folders, pairing, trend reports, backups (AUT-02, AUT-03)."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import tifffile

from microtubulewidget.automation import runner
from microtubulewidget.automation.commands import EXIT_ALERT, EXIT_LOCKED
from microtubulewidget.automation.config import ConfigError, load_config, parse_duration
from microtubulewidget.cli import EXIT_ERROR, EXIT_OK, main
from microtubulewidget.tracking.store import ResultsStore
from test_profiles import INSTRUMENT, PROFILE

CONFIG = """
[database]
path = "db/mt.sqlite"

[output]
root = "out"
reports = ["html"]
xlsx = false

[branding]
facility = "Test Core"

[[watch]]
folder = "incoming"
profile = "mt.toml"
patterns = ["*.tif"]
settle_seconds = 0
pair_wait = "1 hour"
set = [
    "numerical_aperture=1.4",
    "immersion_ri=1.518",
    "modality=confocal",
    "channel.0.excitation_nm=488",
    "channel.0.pinhole_airy=1",
]
set_by_pattern = { "conf*" = ["acquired_utc=2026-11-11T10:00:00+00:00"], "sr*" = [
    "resolution_enhancement=Airyscan",
    "acquired_utc=2026-11-11T10:04:00+00:00",
], "lone*" = ["acquired_utc=2026-11-11T14:00:00+00:00"] }

[schedule]
ingest = "every 30 minutes"
trend_report = "off"
low_priority = false

[backup]
folder = "backups"
schedule = "off"
keep = 1
"""


@pytest.fixture(scope="module")
def images(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """A confocal and an Airyscan-like image of one field, written as ImageJ TIFFs."""
    from microtubulewidget.synthetic import OpticsSpec, make_pair

    folder = tmp_path_factory.mktemp("images")
    reference, enhanced = make_pair(
        np.random.default_rng(5),
        reference_optics=OpticsSpec((0.45, 0.18, 0.18)),
        enhanced_optics=OpticsSpec((0.40, 0.125, 0.125)),
        shift_um=(0.1, 0.27, -0.33),
        signal_kept=0.9,
        n_single=14,
        shape=(24, 256, 256),
    )
    for name, f, data in (
        ("conf", reference, reference.data),
        ("sr", enhanced, enhanced.data),
        ("lone", reference, np.flip(reference.data, axis=2)),  # another field
    ):
        vz, vy, vx = f.voxel_size_um
        tifffile.imwrite(
            folder / f"{name}.tif",
            data,
            imagej=True,
            resolution=(1 / vx, 1 / vy),
            metadata={"spacing": vz, "unit": "um", "axes": "ZYX"},
        )
    return {p.stem: p for p in folder.iterdir()}


def _setup(folder: Path, config: str = CONFIG) -> Path:
    (folder / "incoming").mkdir()
    (folder / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    profile = PROFILE.replace("min_snr = 8", "min_segments = 5")
    (folder / "mt.toml").write_text(profile, encoding="utf-8")
    path = folder / "automation.toml"
    path.write_text(config, encoding="utf-8")
    return path


def test_parse_duration() -> None:
    assert parse_duration("2 hours") == timedelta(hours=2)
    assert parse_duration("30 minutes") == timedelta(minutes=30)
    assert parse_duration("1.5 days") == timedelta(days=1.5)
    assert parse_duration("90 seconds") == timedelta(seconds=90)
    assert parse_duration(45) == timedelta(minutes=45)
    for bad in ("soon", "-2 hours", -1):
        with pytest.raises(ConfigError):
            parse_duration(bad)


@pytest.mark.req("AUT-02")
def test_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _setup(tmp_path)
    config = load_config(path)
    assert config.database == tmp_path / "db" / "mt.sqlite"
    assert config.state_dir == tmp_path / "out" / "_mtwidget"
    assert len(config.sha256) == 64
    (watch,) = config.watches
    assert watch.pair_wait == timedelta(hours=1)
    assert watch.assignments_for("SR_cell1.tif")[-2:] == [
        "resolution_enhancement=Airyscan",
        "acquired_utc=2026-11-11T10:04:00+00:00",
    ]
    assert len(watch.assignments_for("other.tif")) == 5
    assert main(["check-config", str(path)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "is valid" in out
    assert "pair rules confocal-vs-sr" in out
    shutil.rmtree(tmp_path / "incoming")
    assert main(["check-config", str(path)]) == EXIT_OK
    assert "1 watched folder(s) not found" in capsys.readouterr().out

    def bad(old: str, new: str) -> str:
        assert old in CONFIG
        return CONFIG.replace(old, new)

    for text, message in (
        (CONFIG + "\n[extra]\n", "unknown section"),
        (bad('path = "db/mt.sqlite"', 'where = "x"'), "unknown key"),
        (bad('path = "db/mt.sqlite"', ""), "needs path"),
        (bad('root = "out"', ""), "needs root"),
        (bad('reports = ["html"]', 'reports = ["doc"]'), "reports"),
        (bad("xlsx = false", 'page_size = "b5"'), "page_size"),
        (bad('facility = "Test Core"', 'logo = "none.png"'), "logo not found"),
        (bad('pair_wait = "1 hour"', 'pair_wait = "later"'), "not a duration"),
        (bad("settle_seconds = 0", "settle_seconds = -1"), "settle_seconds"),
        (bad('patterns = ["*.tif"]', "patterns = []"), "patterns"),
        (bad('patterns = ["*.tif"]', 'series = "some"'), "series"),
        (bad('"immersion_ri=1.518",', '"immersion_ri",'), "set"),
        (bad('profile = "mt.toml"', 'profile = "none.toml"'), "profile"),
        (bad('profile = "mt.toml"', 'colour = "red"'), "unknown key"),
        (bad('ingest = "every 30 minutes"', 'ingest = "sometimes"'), "ingest"),
        (bad('trend_report = "off"', "trend_days = 0"), "trend_days"),
        (bad("keep = 1", "keep = 0"), "keep"),
        (
            bad('folder = "backups"\nschedule = "off"', 'schedule = "daily 22:00"'),
            "needs a folder",
        ),
        ("[database\n", "cannot read"),
    ):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError, match=message):
            load_config(path)
    assert main(["check-config", str(path)]) == EXIT_ERROR


@pytest.mark.req("AUT-02", "AUT-03", "TRK-01", "REP-03", "NFR-12")
def test_watch_folder_with_pairing(
    images: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = load_config(_setup(tmp_path))
    incoming = tmp_path / "incoming"
    shutil.copy(images["conf"], incoming / "conf.tif")
    shutil.copy(images["sr"], incoming / "sr.tif")
    shutil.copy(images["lone"], incoming / "lone.tif")
    (incoming / "broken.tif").write_bytes(b"not a TIFF")
    now = datetime.now(UTC)

    summaries, alert = runner.run_due(config, now=now)
    (summary,) = summaries
    assert summary.job == "ingest"
    # The pair is compared; the lone confocal image waits for a partner.
    (pair,) = summary.pairs
    assert Path(pair["reference"]).name == "conf.tif"
    assert Path(pair["enhanced"]).name == "sr.tif"
    assert pair["rule"] == "confocal-vs-sr"
    assert pair["pair_ids"] == [1]
    assert pair["exit_status"] == EXIT_OK
    (waiting,) = summary.waiting
    assert Path(waiting["file"]).name == "lone.tif"
    assert not summary.sessions
    # The broken file is isolated and raises the alert.
    (error,) = summary.errors
    assert Path(error["file"]).name == "broken.tif"
    assert alert
    assert "broken.tif" in config.alert_file.read_text(encoding="utf-8")
    status = json.loads(config.status_file.read_text(encoding="utf-8"))
    assert status["run_errors"] == 1
    assert {c["kind"] for c in status["configurations"]} == {"field", "pair"}
    folder = tmp_path / "out" / "scope" / "2026"
    assert any(folder.glob("2026-11-11_conf__sr_s0.html"))
    runs = list((config.state_dir / "runs").glob("*_ingest.json"))
    assert len(runs) == 1
    assert (config.state_dir / "mtwidget.log").exists()
    with ResultsStore(config.database, create=False) as store:
        assert len(store.pairs_of(store.pair_configurations()[0])) == 1
        sessions = [s for c in store.configurations() for s in store.sessions_of(c)]
        assert len(sessions) == 2
        assert all(s["config_sha256"] == config.sha256 for s in sessions)
        assert all(s["recorded_by"].startswith("mtwidget-scheduler") for s in sessions)

    # Not yet due: nothing runs. Forced: nothing new; the lone image keeps waiting.
    assert runner.run_due(config, now=now + timedelta(minutes=5)) == ([], False)
    summaries, _ = runner.run_due(config, now=now + timedelta(minutes=10), force=("ingest",))
    (summary,) = summaries
    assert not summary.pairs
    assert summary.waiting[0]["since"] == now.isoformat()
    # After pair_wait it is analysed alone, as an orphan.
    (broken := incoming / "broken.tif").unlink()
    summaries, alert = runner.run_due(config, now=now + timedelta(hours=2))
    (summary,) = summaries
    (orphan,) = summary.orphans
    assert Path(orphan["file"]).name == "lone.tif"
    (session,) = summary.sessions
    assert session["session_ids"]
    assert not summary.waiting
    assert not alert
    assert not config.alert_file.exists()
    state = json.loads((config.state_dir / "state.json").read_text(encoding="utf-8"))
    assert not state["pending"]
    assert not broken.exists()

    # Backups: verified copies, the oldest removed by retention.
    for hours in (3, 4):
        summaries, _ = runner.run_due(config, now=now + timedelta(hours=hours), force=("backup",))
        backup = next(s for s in summaries if s.job == "backup")
        assert not backup.errors
    backups = sorted((tmp_path / "backups").glob("mt_*.sqlite"))
    assert len(backups) == 1
    assert (tmp_path / "backups" / f"{backups[0].name}.sha256").exists()
    # Trend report, per instrument.
    summaries, _ = runner.run_due(config, now=now + timedelta(hours=5), force=("trend_report",))
    trend = next(s for s in summaries if s.job == "trend_report")
    assert not trend.errors
    assert any("trend" in r for r in trend.reports)

    # The command line: a lock means exit 6; an alert with --fail-on-alert exit 5.
    lock = config.state_dir / "run.lock"
    lock.write_text(json.dumps({"since": datetime.now(UTC).isoformat()}), encoding="utf-8")
    assert main(["run", "--config", str(config.path)]) == EXIT_LOCKED
    lock.write_text("{}", encoding="utf-8")  # unreadable: its file time decides
    assert main(["run", "--config", str(config.path)]) == EXIT_LOCKED
    lock.write_text(
        json.dumps({"since": (datetime.now(UTC) - timedelta(hours=7)).isoformat()}),
        encoding="utf-8",
    )
    (incoming / "broken2.tif").write_bytes(b"still not a TIFF")
    capsys.readouterr()
    assert main(["run", "--config", str(config.path), "--job", "ingest", "--fail-on-alert"]) == (
        EXIT_ALERT
    )
    out = capsys.readouterr().out
    assert "error:" in out
    assert "ALERT" in out
    assert not lock.exists()
    assert main(["run", "--config", str(config.path), "--job", "ingest"]) == EXIT_OK
    assert "0 fields" in capsys.readouterr().out


@pytest.mark.req("AUT-02")
def test_jobs_without_data(tmp_path: Path) -> None:
    config = load_config(_setup(tmp_path))
    now = datetime.now(UTC)
    # No database: no trend report, a failed backup, an empty status.
    assert runner.run_trend_report(config, now).skipped
    assert runner.run_backup(config, now).errors
    assert not runner.write_status(config, [], now)
    status = json.loads(config.status_file.read_text(encoding="utf-8"))
    assert status["overall"] == "NOT EVALUATED"
    # A missing folder is an error of that folder only.
    shutil.rmtree(tmp_path / "incoming")
    summary = runner.run_ingest(config, runner.load_state(config, now), now)
    assert "does not exist" in summary.errors[0]["error"]
    # Files still being written wait; unknown jobs are refused.
    with pytest.raises(ValueError, match="unknown job"):
        runner.run_due(config, now=now, force=("dust",))
    calls: list[float] = []
    runner.watch(config, poll_seconds=7, iterations=2, sleep=calls.append)
    assert calls == [7]


def test_settling_and_series(images: dict[str, Path], tmp_path: Path) -> None:
    text = CONFIG.replace("settle_seconds = 0", "settle_seconds = 3600").replace(
        'patterns = ["*.tif"]', 'patterns = ["*.tif"]\nseries = [3]'
    )
    config = load_config(_setup(tmp_path, text))
    shutil.copy(images["conf"], tmp_path / "incoming" / "conf.tif")
    now = datetime.now(UTC)
    state = runner.load_state(config, now)
    summary = runner.run_ingest(config, state, now)
    assert summary.skipped[0]["reason"] == "still being written"
    summary = runner.run_ingest(config, state, now + timedelta(hours=2))
    assert summary.skipped[0]["reason"] == "none of the configured series"
