"""``mtwidget run``, ``watch``, and ``check-config`` (AUT-01 … AUT-03).

Exit codes as PSFWidget: 0 done, 2 error (invalid configuration), 5 an alert
was raised (``run --fail-on-alert``), 6 another run is in progress.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from microtubulewidget.automation.config import load_config
from microtubulewidget.automation.runner import JOBS, RunLockedError, RunSummary, run_due, watch

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_ALERT = 5
EXIT_LOCKED = 6


def _print_summaries(summaries: list[RunSummary]) -> None:
    if not summaries:
        print("Nothing was due.")
    for s in summaries:
        parts = [
            f"{len(s.sessions)} fields",
            f"{len(s.pairs)} pairs",
            f"{len(s.waiting)} waiting for a partner",
            f"{len(s.orphans)} analysed alone after waiting",
            f"{len(s.skipped)} skipped",
            f"{len(s.errors)} errors",
        ]
        print(f"{s.job}: " + ", ".join(parts))
        for orphan in s.orphans:
            print(f"  orphan: {orphan['file']} series {orphan['series']}: {orphan['reason']}")
        for error in s.errors:
            where = error.get("file") or error.get("reference") or error.get("folder") or ""
            message = str(error.get("error", "")).strip().splitlines()
            print(f"  error: {where}: {message[-1] if message else ''}")
        for report in s.reports:
            print(f"  wrote {report}")


def _run(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    try:
        summaries, alert = run_due(config, force=tuple(args.job or ()))
    except RunLockedError as exc:
        print(f"mtwidget: {exc}", file=sys.stderr)
        return EXIT_LOCKED
    _print_summaries(summaries)
    if alert:
        print(f"ALERT: see {config.alert_file}")
    return EXIT_ALERT if alert and args.fail_on_alert else EXIT_OK


def _watch(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    print(f"Watching with {config.path}; every {args.poll:g} s. Stop with Ctrl+C.")
    try:
        watch(config, poll_seconds=args.poll, on_run=_print_summaries)
    except KeyboardInterrupt:  # pragma: no cover - interactive
        print("Stopped.")
    return EXIT_OK


def _check_config(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    print(f"{config.path} is valid (SHA-256 {config.sha256[:12]}…).")
    print(f"  database: {config.database}")
    if config.psf_database is not None:
        state = "found" if config.psf_database.exists() else "NOT FOUND"
        print(f"  PSFWidget database: {config.psf_database} ({state})")
    print(f"  output: {config.root} ({config.folder_template}/{config.report_template})")
    problems = 0
    for w in config.watches:
        exists = w.folder.is_dir()
        problems += not exists
        rules = ", ".join(r.id for r in w.profile.pairs) or "none"
        print(
            f"  watch {w.folder} ({'ok' if exists else 'NOT FOUND'}): profile {w.profile.id}, "
            f"{', '.join(w.patterns)}, pair rules {rules}, pair wait {w.pair_wait}"
        )
    for name, schedule in (
        ("ingest", config.ingest),
        ("trend_report", config.trend_report),
        ("backup", config.backup),
    ):
        print(f"  {name}: {schedule.text or schedule.kind}")
    if problems:
        print(f"{problems} watched folder(s) not found (they may be on a share not mounted now).")
    return EXIT_OK


def add_parsers(commands: Any) -> None:
    """Add run, watch, and check-config."""
    run = commands.add_parser(
        "run",
        help="run the due jobs of an automation configuration once (for a scheduler)",
        description=(
            "Run the jobs that are due: ingest (watch folders, with pairing), trend_report, "
            f"backup. Exit {EXIT_ALERT} with --fail-on-alert if an alert was raised, "
            f"{EXIT_LOCKED} if another run is in progress."
        ),
    )
    run.add_argument("--config", required=True, help="automation configuration (TOML)")
    run.add_argument(
        "--job", action="append", choices=JOBS, help="run this job now, due or not (repeatable)"
    )
    run.add_argument(
        "--fail-on-alert", action="store_true", help=f"exit with {EXIT_ALERT} on an alert"
    )
    run.set_defaults(run=_run)

    watching = commands.add_parser("watch", help="keep running due jobs (a built-in scheduler)")
    watching.add_argument("--config", required=True, help="automation configuration (TOML)")
    watching.add_argument("--poll", type=float, default=60.0, help="seconds between checks")
    watching.set_defaults(run=_watch)

    check = commands.add_parser("check-config", help="check an automation configuration")
    check.add_argument("config", help="automation configuration (TOML)")
    check.set_defaults(run=_check_config)


__all__ = ["EXIT_ALERT", "EXIT_LOCKED", "add_parsers"]
