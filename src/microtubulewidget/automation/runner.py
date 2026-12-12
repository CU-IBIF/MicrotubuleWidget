"""Scheduled runs: watch folders, pairs, trend reports, backups, status (AUT-02, AUT-03).

As PSFWidget's runner: jobs (``ingest``, ``trend_report``, ``backup``) run
when their schedule is due, under a lock against overlapping runs, at a
lower process priority, with a log, a JSON summary per run, ``STATUS.json``,
and ``ALERT.txt`` while anything needs attention. Every file is processed on
its own, so one bad file does not stop the others.

What MicrotubuleWidget adds is pairing (AUT-03): new images in a watch
folder are matched with the profile's pair rules (CMP-01). A pair is
analysed together once both images have arrived and settled; an image that
fits a pair rule but has no partner waits ``pair_wait``, then is analysed
alone and listed in the run summary as an orphan. Images that fit no rule
are analysed at once.

Each file or pair is processed by the same code as ``mtwidget analyze`` and
``mtwidget pair``, with the configuration's database, reports, and branding,
so unattended results are the same as interactive ones.
"""

from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
import socket
import sqlite3
import time
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import Any

from microtubulewidget import __version__
from microtubulewidget.automation.config import AutomationConfig, WatchFolder

JOBS = ("ingest", "trend_report", "backup")
LOCK_STALE_AFTER = timedelta(hours=6)
OPERATOR = "mtwidget-scheduler"
_RECORDED = re.compile(r"recorded (session|pair) (\d+)")
_WROTE = re.compile(r"wrote (.+)$", re.MULTILINE)

log = logging.getLogger("microtubulewidget.automation")


def scheduler_identity() -> str:
    """Return the name scheduled runs record: the scheduler and the OS account (QA-01)."""
    import getpass

    try:
        account = getpass.getuser()
    except (KeyError, OSError):
        account = "unknown"
    return f"{OPERATOR} ({account})"


@dataclass
class RunSummary:
    """What one run of one job did."""

    job: str
    started_utc: datetime
    finished_utc: datetime | None = None
    sessions: list[dict[str, Any]] = field(default_factory=list)
    pairs: list[dict[str, Any]] = field(default_factory=list)
    waiting: list[dict[str, Any]] = field(default_factory=list)
    """Pair members waiting for their partner (AUT-03)."""
    orphans: list[dict[str, Any]] = field(default_factory=list)
    """Pair members analysed alone after waiting ``pair_wait`` (AUT-03)."""
    skipped: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    reports: list[str] = field(default_factory=list)
    config_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return the summary as JSON-ready data."""
        return {
            "job": self.job,
            "started_utc": self.started_utc.isoformat(),
            "finished_utc": None if self.finished_utc is None else self.finished_utc.isoformat(),
            "software_version": __version__,
            "config_sha256": self.config_sha256,
            "host": socket.gethostname(),
            "sessions": self.sessions,
            "pairs": self.pairs,
            "waiting": self.waiting,
            "orphans": self.orphans,
            "skipped": self.skipped,
            "errors": self.errors,
            "reports": self.reports,
        }


class RunLockedError(RuntimeError):
    """Raised when another run holds the lock."""


# ---------------------------------------------------------------------- state


def _state_path(config: AutomationConfig) -> Path:
    return config.state_dir / "state.json"


def load_state(config: AutomationConfig, now: datetime) -> dict[str, Any]:
    """Return the saved state, creating it on first use."""
    path = _state_path(config)
    state: dict[str, Any] = json.loads(path.read_text("utf-8")) if path.exists() else {}
    state.setdefault("created", now.isoformat())
    for key in ("jobs", "files", "pending"):
        state.setdefault(key, {})
    return state


def save_state(config: AutomationConfig, state: dict[str, Any]) -> None:
    """Write the state atomically."""
    path = _state_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def file_key(path: Path, stat: os.stat_result) -> str:
    """Identify a file by path, size, and modification time: a changed file is new."""
    return f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"


class _Lock:
    def __init__(self, path: Path, now: datetime) -> None:
        self.path = path
        self.now = now

    def __enter__(self) -> _Lock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                taken = datetime.fromisoformat(json.loads(self.path.read_text("utf-8"))["since"])
            except (ValueError, KeyError, json.JSONDecodeError):
                taken = datetime.fromtimestamp(self.path.stat().st_mtime, tz=UTC)
            if self.now - taken < LOCK_STALE_AFTER:
                raise RunLockedError(f"another run has held {self.path} since {taken.isoformat()}")
            log.warning("removing stale lock %s from %s", self.path, taken.isoformat())
            self.path.unlink()
        handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(
                {"since": self.now.isoformat(), "pid": os.getpid(), "host": socket.gethostname()},
                stream,
            )
        return self

    def __exit__(self, *exc: object) -> None:
        self.path.unlink(missing_ok=True)


def _configure_logging(config: AutomationConfig) -> logging.Handler:
    config.state_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(config.state_dir / "mtwidget.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    return handler


# ---------------------------------------------------------------------- commands


def _command(argv: Sequence[str]) -> tuple[int, str]:
    """Run an ``mtwidget`` command; return its exit status and its output."""
    from microtubulewidget.cli import main

    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = main(list(argv))
    text = out.getvalue() + err.getvalue()
    for line in text.splitlines():
        if line.strip():
            log.info("  %s", line.rstrip())
    return status, text


def _report_args(config: AutomationConfig) -> list[str]:
    args = ["--page-size", config.page_size]
    if config.reports:
        args += ["--report", ",".join(sorted(config.reports))]
    if config.branding.facility:
        args += ["--facility", config.branding.facility]
    if config.branding.logo is not None:
        args += ["--logo", str(config.branding.logo)]
    if config.branding.footer:
        args += ["--footer", config.branding.footer]
    return args


def _analysis_args(config: AutomationConfig, watch: WatchFolder, out: Path) -> list[str]:
    args = [
        "--profile",
        str(watch.profile_path),
        "--db",
        str(config.database),
        "--out",
        str(out),
        "--user",
        scheduler_identity(),
        "--report-template",
        config.report_template,
        "--config-sha256",
        config.sha256,
        *_report_args(config),
    ]
    if config.xlsx:
        args.append("--xlsx")
    if config.psf_database is not None:
        args += ["--psf-db", str(config.psf_database)]
    return args


# ---------------------------------------------------------------------- ingest


@dataclass
class _Item:
    """One series of one new file."""

    path: Path
    key: str
    series: int
    name: str
    member: Any = None
    out: Path | None = None

    @property
    def item_key(self) -> str:
        return f"{self.key}#s{self.series}"


def _candidates(watch: WatchFolder) -> Iterator[Path]:
    if not watch.folder.is_dir():
        raise FileNotFoundError(f"watched folder {watch.folder} does not exist")
    files = watch.folder.rglob("*") if watch.recursive else watch.folder.iterdir()
    for path in sorted(files):
        if path.is_file() and any(
            fnmatch.fnmatch(path.name.lower(), p.lower()) for p in watch.patterns
        ):
            yield path


def _open(item: _Item, config: AutomationConfig, watch: WatchFolder) -> None:
    """Read an item's metadata for pairing and choose its output folder."""
    from psfwidget.report import paths

    from microtubulewidget.cli import build_parser, member_of, open_field

    sets = [part for a in watch.assignments_for(item.path.name) for part in ("--set", a)]
    args = build_parser().parse_args(
        [
            "analyze",
            str(item.path),
            "--series",
            str(item.series),
            "--profile",
            str(watch.profile_path),
            *sets,
        ]
    )
    opened = open_field(args)
    item.member = member_of(opened, item.name)
    metadata = opened.stack.metadata
    acquired = metadata.acquired_utc
    values = paths.token_values(
        instrument=watch.profile.instrument.instrument_id
        if metadata.instrument_id is None
        else str(metadata.instrument_id.value),
        objective=None if metadata.objective_id is None else str(metadata.objective_id.value),
        acquired=datetime.now(UTC) if acquired is None else acquired.value,
        file_stem=item.path.stem,
        series=item.series,
        session=None,
        kind="session",
    )
    item.out = paths.render(config.folder_template, config.root, values)


def _found(text: str, kind: str) -> list[int]:
    return [int(n) for k, n in _RECORDED.findall(text) if k == kind]


def _analyse_alone(
    item: _Item, config: AutomationConfig, watch: WatchFolder, summary: RunSummary
) -> None:
    assert item.out is not None
    status, text = _command(
        [
            "analyze",
            str(item.path),
            "--series",
            str(item.series),
            *[part for a in watch.assignments_for(item.path.name) for part in ("--set", a)],
            *_analysis_args(config, watch, item.out),
        ]
    )
    entry = {
        "file": str(item.path),
        "series": item.series,
        "exit_status": status,
        "session_ids": _found(text, "session"),
        "outputs": [w.strip() for w in _WROTE.findall(text)],
    }
    if status in (0, 3):
        entry["spec"] = "fail" if status == 3 else "pass or none"
        summary.sessions.append(entry)
        log.info("analysed %s series %d", item.path.name, item.series)
    elif status == 1:
        summary.skipped.append(entry | {"reason": "not ready for analysis", "detail": text[-800:]})
    else:
        summary.errors.append(entry | {"error": text.strip()[-800:]})


def _analyse_pair(
    reference: _Item,
    enhanced: _Item,
    rule_id: str,
    config: AutomationConfig,
    watch: WatchFolder,
    summary: RunSummary,
) -> None:
    assert reference.out is not None
    status, text = _command(
        [
            "pair",
            str(reference.path),
            str(enhanced.path),
            "--reference-series",
            str(reference.series),
            "--enhanced-series",
            str(enhanced.series),
            "--rule",
            rule_id,
            *[
                part
                for side, item in (("reference", reference), ("enhanced", enhanced))
                for a in watch.assignments_for(item.path.name)
                for part in (f"--{side}-set", a)
            ],
            *_analysis_args(config, watch, reference.out),
        ]
    )
    entry = {
        "reference": str(reference.path),
        "reference_series": reference.series,
        "enhanced": str(enhanced.path),
        "enhanced_series": enhanced.series,
        "rule": rule_id,
        "exit_status": status,
        "session_ids": _found(text, "session"),
        "pair_ids": _found(text, "pair"),
        "outputs": [w.strip() for w in _WROTE.findall(text)],
    }
    if status in (0, 3):
        summary.pairs.append(entry)
        log.info("compared %s with %s (%s)", reference.path.name, enhanced.path.name, rule_id)
    elif status == 1:
        summary.skipped.append(entry | {"reason": "not ready for analysis", "detail": text[-800:]})
    else:
        summary.errors.append(entry | {"error": text.strip()[-800:]})


def _items(
    watch: WatchFolder, state: dict[str, Any], now: datetime, summary: RunSummary
) -> list[_Item]:
    from psfwidget.io import list_series

    items: list[_Item] = []
    for path in _candidates(watch):
        try:
            stat = path.stat()
        except OSError:
            continue  # removed while scanning
        # With settle_seconds = 0 nothing waits, even a file stamped a little ahead of
        # the clock (Windows clocks before Python 3.13 tick in 15 ms steps).
        if watch.settle_seconds > 0 and now.timestamp() - stat.st_mtime < watch.settle_seconds:
            summary.skipped.append({"file": str(path), "reason": "still being written"})
            continue
        key = file_key(path, stat)
        if key in state["files"]:
            continue
        try:
            available = [s.index for s in list_series(path)]
        except Exception as exc:  # unreadable file: isolate it
            summary.errors.append({"file": str(path), "error": f"{type(exc).__name__}: {exc}"})
            state["files"][key] = {"outcome": "error", "when": now.isoformat()}
            continue
        chosen = available if watch.series is None else [s for s in watch.series if s in available]
        if not chosen:
            summary.skipped.append({"file": str(path), "reason": "none of the configured series"})
            state["files"][key] = {"outcome": "no matching series", "when": now.isoformat()}
            continue
        relative = path.relative_to(watch.folder).as_posix()
        items += [_Item(path, key, s, f"{relative} series {s}") for s in chosen]
    return items


def _ingest_watch(
    watch: WatchFolder,
    config: AutomationConfig,
    state: dict[str, Any],
    now: datetime,
    summary: RunSummary,
) -> None:
    from microtubulewidget.compare.pairing import find_pairs, side_fits

    items = []
    for item in _items(watch, state, now, summary):
        try:
            _open(item, config, watch)
            items.append(item)
        except Exception as exc:  # isolate every file
            summary.errors.append(
                {
                    "file": str(item.path),
                    "series": item.series,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            log.error("cannot open %s series %d: %s", item.path, item.series, exc)
            state["files"][item.key] = {"outcome": "error", "when": now.isoformat()}
    done: set[str] = set()
    by_name = {item.name: item for item in items}
    rules = watch.profile.pairs
    for rule in rules:
        free = [i.member for i in items if i.item_key not in done]
        pairs, _ = find_pairs(free, rule)
        for reference, enhanced in pairs:
            ref, enh = by_name[reference.name], by_name[enhanced.name]
            try:
                _analyse_pair(ref, enh, rule.id, config, watch, summary)
            except Exception as exc:  # isolate every pair
                summary.errors.append(
                    {
                        "reference": str(ref.path),
                        "enhanced": str(enh.path),
                        "error": f"{type(exc).__name__}: {exc}",
                        "trace": traceback.format_exc(limit=5),
                    }
                )
            done |= {ref.item_key, enh.item_key}
    for item in items:
        if item.item_key in done:
            continue
        fits = item.member.acquired_utc is not None and any(
            side_fits(item.member, r.reference) or side_fits(item.member, r.enhanced)
            for r in rules
        )
        first = datetime.fromisoformat(state["pending"].get(item.item_key, now.isoformat()))
        if fits and now - first < watch.pair_wait:
            state["pending"][item.item_key] = first.isoformat()
            summary.waiting.append(
                {
                    "file": str(item.path),
                    "series": item.series,
                    "since": first.isoformat(),
                    "until": (first + watch.pair_wait).isoformat(),
                }
            )
            continue
        if fits:
            summary.orphans.append(
                {
                    "file": str(item.path),
                    "series": item.series,
                    "waited_since": first.isoformat(),
                    "reason": f"no pair partner within {watch.pair_wait}; analysed alone",
                }
            )
        try:
            _analyse_alone(item, config, watch, summary)
        except Exception as exc:  # isolate every file
            summary.errors.append(
                {
                    "file": str(item.path),
                    "series": item.series,
                    "error": f"{type(exc).__name__}: {exc}",
                    "trace": traceback.format_exc(limit=5),
                }
            )
        done.add(item.item_key)
    for item in items:
        if item.item_key in done:
            state["pending"].pop(item.item_key, None)
    for key in {i.key for i in items}:
        if all(i.item_key in done for i in items if i.key == key):
            state["files"][key] = {"outcome": "processed", "when": now.isoformat()}
    # Waiting entries whose file is gone or changed are dropped.
    live = {i.item_key for i in items}
    folder = str(watch.folder.resolve())
    for stale in [k for k in state["pending"] if k.startswith(folder) and k not in live]:
        state["pending"].pop(stale)


def run_ingest(config: AutomationConfig, state: dict[str, Any], now: datetime) -> RunSummary:
    """Process new files and pairs in every watched folder (AUT-02, AUT-03)."""
    summary = RunSummary("ingest", now)
    for watch in config.watches:
        try:
            _ingest_watch(watch, config, state, now, summary)
        except OSError as exc:
            summary.errors.append({"folder": str(watch.folder), "error": str(exc)})
            log.error("cannot read %s: %s", watch.folder, exc)
    return summary


# ---------------------------------------------------------------------- trend, backup


def run_trend_report(config: AutomationConfig, now: datetime) -> RunSummary:
    """Write a trend report per instrument over the last ``trend_days`` (REP-03)."""
    from microtubulewidget.tracking.store import ResultsStore

    summary = RunSummary("trend_report", now)
    if not config.database.exists():
        summary.skipped.append({"reason": "no results database yet"})
        return summary
    with ResultsStore(config.database, create=False) as store:
        instruments = sorted({c.instrument_id for c in store.configurations()})
    profiles = {w.profile.instrument.instrument_id: w.profile_path for w in config.watches}
    since = (now - timedelta(days=config.trend_days)).date().isoformat()
    for instrument in instruments:
        argv = [
            "report",
            "trend",
            "--db",
            str(config.database),
            "--instrument",
            instrument,
            "--since",
            since,
            "--until",
            now.isoformat(),
            "--out",
            str(config.root),
            "--report-template",
            "{instrument}/trend/{date}_{instrument}_trend",
            *_report_args(config),
        ]
        if instrument in profiles:
            argv += ["--profile", str(profiles[instrument])]
        status, text = _command(argv)
        if status == 0:
            summary.reports += [w.strip() for w in _WROTE.findall(text)]
        else:
            summary.errors.append({"instrument": instrument, "error": text.strip()[-800:]})
    return summary


def run_backup(config: AutomationConfig, now: datetime) -> RunSummary:
    """Copy the database to the backup folder, verify it, and keep the newest ``keep``."""
    from microtubulewidget.tracking.store import ResultsStore, TrackingError

    summary = RunSummary("backup", now)
    if config.backup_folder is None:
        summary.errors.append({"error": "no [backup] folder is configured"})
        return summary
    try:
        config.backup_folder.mkdir(parents=True, exist_ok=True)
        target = config.backup_folder / f"{config.database.stem}_{now:%Y%m%dT%H%M%SZ}.sqlite"
        with ResultsStore(config.database, create=False) as store:
            digest = store.backup(target)
        target.with_name(target.name + ".sha256").write_text(
            f"{digest}  {target.name}\n", encoding="utf-8"
        )
    except (TrackingError, OSError, sqlite3.DatabaseError) as exc:
        summary.errors.append(
            {"folder": str(config.backup_folder), "error": f"{type(exc).__name__}: {exc}"}
        )
        log.error("backup failed: %s", exc)
        return summary
    summary.reports.append(str(target))
    pattern = f"{config.database.stem}_*.sqlite"
    backups = sorted(config.backup_folder.glob(pattern))
    for old in backups[: max(0, len(backups) - config.backup_keep)]:
        old.unlink()
        old.with_name(old.name + ".sha256").unlink(missing_ok=True)
        summary.skipped.append({"file": str(old), "reason": "removed by retention"})
    log.info("backed up %s to %s (sha256 %s)", config.database.name, target, digest)
    return summary


# ---------------------------------------------------------------------- status


def current_status(config: AutomationConfig) -> list[dict[str, Any]]:
    """Return the latest state of every tracked configuration and pair configuration."""
    from psfwidget.report import document as doc

    from microtubulewidget.report.field import SEVERITY_STATUS
    from microtubulewidget.tracking.control import (
        PAIR_TRACKED_BY_DEFAULT,
        field_series,
        pair_series,
        tracking_settings,
    )
    from microtubulewidget.tracking.metrics import PAIR_METRICS
    from microtubulewidget.tracking.store import ResultsStore

    profiles = {w.profile.instrument.instrument_id: w.profile for w in config.watches}
    entries = []
    with ResultsStore(config.database, create=False) as store:
        groups: list[tuple[Any, Any, list[str], Callable[..., Any], list[dict[str, Any]]]] = []
        for c in store.configurations():
            groups.append(
                (c, profiles.get(c.instrument_id), [], field_series, store.sessions_of(c))
            )
        for p in store.pair_configurations():
            groups.append(
                (p, profiles.get(p.reference.instrument_id), [], pair_series, store.pairs_of(p))
            )
        for configuration, profile, reasons, series_of, rows in groups:
            settings = tracking_settings(profile)
            spec = profile.spec if profile else None
            is_pair = series_of is pair_series
            metrics = [m for m in settings.metrics if (m in PAIR_METRICS) == is_pair] or (
                list(PAIR_TRACKED_BY_DEFAULT) if is_pair else []
            )
            statuses: list[doc.Status] = []
            latest = rows[-1] if rows else None
            if latest is not None and latest["spec_status"] == "fail":
                statuses.append(doc.Status.FAIL)
                reasons.append("spec limits failed")
            for metric in metrics:
                point = series_of(store, configuration, metric, settings, spec).latest
                if point is None or point.session.value is None:
                    continue
                status = SEVERITY_STATUS[point.severity]
                statuses.append(status)
                if status in (doc.Status.FAIL, doc.Status.WARNING):
                    rules = ", ".join(sorted(r.value for r in point.violations))
                    reasons.append(f"{metric}: Westgard {rules}")
            entries.append(
                {
                    "configuration": configuration.label,
                    "kind": "pair" if is_pair else "field",
                    "latest_id": None if latest is None else latest["id"],
                    "status": doc.worst(statuses).value,
                    "reasons": reasons,
                }
            )
    return entries


def write_status(config: AutomationConfig, summaries: list[RunSummary], now: datetime) -> bool:
    """Write STATUS.json and create or remove ALERT.txt; return whether an alert is raised."""
    configurations = current_status(config) if config.database.exists() else []
    errors = [e for s in summaries for e in s.errors]
    orphans = [o for s in summaries for o in s.orphans]
    failing = [c for c in configurations if c["status"] == "FAIL"]
    ranks = {"NOT EVALUATED": 0, "PASS": 1, "WARNING": 2, "FAIL": 3}
    overall = max(
        (c["status"] for c in configurations), key=ranks.__getitem__, default="NOT EVALUATED"
    )
    status = {
        "updated_utc": now.isoformat(),
        "overall": overall,
        "run_errors": len(errors),
        "orphans": len(orphans),
        "configurations": configurations,
        "last_runs": [
            s.to_dict()
            | {
                "sessions": len(s.sessions),
                "pairs": len(s.pairs),
                "waiting": len(s.waiting),
                "orphans": len(s.orphans),
                "errors": len(s.errors),
            }
            for s in summaries
        ],
    }
    config.status_file.parent.mkdir(parents=True, exist_ok=True)
    config.status_file.write_text(json.dumps(status, indent=2), encoding="utf-8")
    if not failing and not errors:
        config.alert_file.unlink(missing_ok=True)
        return False
    lines = [f"MicrotubuleWidget alert, {now.strftime('%Y-%m-%d %H:%M UTC')}", ""]
    for entry in failing:
        lines.append(
            f"FAIL  {entry['configuration']} (latest {entry['latest_id']}): "
            + "; ".join(entry["reasons"])
        )
    for error in errors:
        where = (
            error.get("file")
            or error.get("reference")
            or error.get("folder")
            or error.get("instrument")
            or "?"
        )
        lines.append(
            f"ERROR {where}: {str(error['error']).splitlines()[-1] if error['error'] else ''}"
        )
    lines += ["", f"Details: {config.status_file}"]
    config.alert_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


# ---------------------------------------------------------------------- driver


def due_jobs(config: AutomationConfig, state: dict[str, Any], now: datetime) -> list[str]:
    """Return the jobs due at ``now``."""
    local = now.astimezone()
    first_seen = datetime.fromisoformat(state["created"]).astimezone()
    schedules = {
        "ingest": config.ingest,
        "trend_report": config.trend_report,
        "backup": config.backup,
    }
    due = []
    for job in JOBS:
        value = state["jobs"].get(job)
        last = None if value is None else datetime.fromisoformat(value).astimezone()
        if schedules[job].is_due(local, last, first_seen):
            due.append(job)
    return due


_PRIORITY_LOWERED = False


def _lower_priority_once(config: AutomationConfig) -> None:
    global _PRIORITY_LOWERED
    if config.low_priority and not _PRIORITY_LOWERED:
        from psfwidget.automation.backup import lower_priority

        _PRIORITY_LOWERED = True
        if not lower_priority():
            log.warning("could not lower the process priority")


def run_due(
    config: AutomationConfig, *, now: datetime | None = None, force: tuple[str, ...] = ()
) -> tuple[list[RunSummary], bool]:
    """Run the jobs that are due (and any in ``force``); return the summaries and the alert.

    Raises
    ------
    RunLockedError
        If another run is in progress.
    ValueError
        If ``force`` names an unknown job.
    """
    unknown = sorted(set(force) - set(JOBS))
    if unknown:
        raise ValueError(f"unknown job(s) {unknown}; jobs are {', '.join(JOBS)}")
    now = now or datetime.now(UTC)
    handler = _configure_logging(config)
    _lower_priority_once(config)
    try:
        with _Lock(config.state_dir / "run.lock", now):
            state = load_state(config, now)
            jobs = list(dict.fromkeys([*due_jobs(config, state, now), *force]))
            summaries: list[RunSummary] = []
            for job in jobs:
                log.info("starting %s", job)
                if job == "ingest":
                    summary = run_ingest(config, state, now)
                elif job == "trend_report":
                    summary = run_trend_report(config, now)
                else:
                    summary = run_backup(config, now)
                summary.finished_utc = datetime.now(UTC)
                summary.config_sha256 = config.sha256
                state["jobs"][job] = now.isoformat()
                save_state(config, state)
                runs = config.state_dir / "runs"
                runs.mkdir(parents=True, exist_ok=True)
                stamp = now.strftime("%Y%m%dT%H%M%SZ")
                (runs / f"{stamp}_{job}.json").write_text(
                    json.dumps(summary.to_dict(), indent=2), encoding="utf-8"
                )
                log.info(
                    "finished %s: %d sessions, %d pairs, %d waiting, %d orphans, %d errors",
                    job,
                    len(summary.sessions),
                    len(summary.pairs),
                    len(summary.waiting),
                    len(summary.orphans),
                    len(summary.errors),
                )
                summaries.append(summary)
            save_state(config, state)
            alert = write_status(config, summaries, now)
            return summaries, alert
    finally:
        log.removeHandler(handler)
        handler.close()


def watch(
    config: AutomationConfig,
    *,
    poll_seconds: float = 60.0,
    iterations: int | None = None,
    on_run: Callable[[list[RunSummary]], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Run due jobs every ``poll_seconds`` until stopped (the built-in scheduler)."""
    count = 0
    while iterations is None or count < iterations:
        try:
            summaries, _ = run_due(config)
            if on_run is not None and summaries:
                on_run(summaries)
        except RunLockedError as exc:
            log.warning("%s", exc)
        count += 1
        if iterations is None or count < iterations:
            sleep(poll_seconds)


__all__ = [
    "JOBS",
    "RunLockedError",
    "RunSummary",
    "current_status",
    "due_jobs",
    "file_key",
    "load_state",
    "run_backup",
    "run_due",
    "run_ingest",
    "run_trend_report",
    "scheduler_identity",
    "watch",
    "write_status",
]
