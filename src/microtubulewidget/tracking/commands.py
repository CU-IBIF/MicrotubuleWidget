"""``mtwidget track`` and ``mtwidget compare`` (TRK-03 … TRK-06, CMP-06, QA-06).

The subcommands mirror ``psfwidget track``: list, status, chart, event,
exclude, include, export, backup, import, and audit.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psfwidget.tracking.control import BaselineMethod
from psfwidget.tracking.store import EventKind

from microtubulewidget.profiles import MicrotubuleProfile, load_microtubule_profile
from microtubulewidget.tracking.control import (
    PAIR_TRACKED_BY_DEFAULT,
    field_series,
    pair_series,
    status_lines,
    tracking_settings,
)
from microtubulewidget.tracking.metrics import FIELD_METRICS, PAIR_METRICS
from microtubulewidget.tracking.store import (
    SLIDE_EVENT,
    MTConfiguration,
    PairConfiguration,
    ResultsStore,
    TrackingError,
)

EXIT_OK = 0
EXIT_REJECTION = 4
"""``track status --fail-on-rejection``: a latest result broke a rejection rule."""
EVENT_KINDS = (*(k.value for k in EventKind), SLIDE_EVENT)


def parse_time(text: str) -> datetime:
    """Parse an ISO date or date-time; a bare date or naive time is taken as UTC.

    Raises
    ------
    ValueError
        If the text is not an ISO date.
    """
    try:
        moment = datetime.fromisoformat(text.strip())
    except ValueError:
        raise ValueError(f"not an ISO date or date-time: {text!r}") from None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _profile(args: argparse.Namespace) -> MicrotubuleProfile | None:
    path = getattr(args, "profile", None)
    return load_microtubule_profile(path) if path else None


def _matches(c: MTConfiguration, args: argparse.Namespace) -> bool:
    return (
        (getattr(args, "instrument", None) in (None, c.instrument_id))
        and (getattr(args, "objective", None) in (None, c.objective_id))
        and (getattr(args, "channel_key", None) in (None, c.channel_key))
    )


def selected(
    store: ResultsStore, args: argparse.Namespace
) -> tuple[list[MTConfiguration], list[PairConfiguration]]:
    """Return the configurations and pair configurations that match the filters.

    Raises
    ------
    TrackingError
        If nothing matches.
    """
    fields = [c for c in store.configurations() if _matches(c, args)]
    pairs = [p for p in store.pair_configurations() if _matches(p.reference, args)]
    if not fields and not pairs:
        raise TrackingError(
            "no recorded results match the given instrument, objective, and channel"
        )
    return fields, pairs


def _run_list(args: argparse.Namespace) -> int:
    with ResultsStore(args.db, create=False) as store:
        configurations = store.configurations()
        pairs = store.pair_configurations()
        if not configurations and not pairs:
            print("No results recorded yet.")
            return EXIT_OK
        for c in configurations:
            print(
                f"{c.label}: {len(store.sessions_of(c))} sessions, {len(store.events(c))} events"
            )
        for p in pairs:
            print(f"{p.label}: {len(store.pairs_of(p))} pairs")
    return EXIT_OK


def _run_status(args: argparse.Namespace) -> int:
    with ResultsStore(args.db, create=False) as store:
        fields, pairs = selected(store, args)
        lines, worst = status_lines(
            store, fields, pairs, profile=_profile(args), metrics=args.metrics or ()
        )
    print("\n".join(lines).rstrip())
    return EXIT_REJECTION if args.fail_on_rejection and worst == "rejection" else EXIT_OK


def _run_chart(args: argparse.Namespace) -> int:
    from psfwidget.tracking.chart import ChartError, draw

    profile = _profile(args)
    settings = tracking_settings(profile, metrics=args.metrics or ())
    spec = profile.spec if profile else None
    unknown = sorted(set(args.metrics or ()) - set(FIELD_METRICS) - set(PAIR_METRICS))
    if unknown:
        raise TrackingError(f"unknown metric(s) {unknown}")
    written: list[Path] = []
    out = Path(args.out)
    with ResultsStore(args.db, create=False) as store:
        fields, pairs = selected(store, args)
        jobs: list[tuple[str, Any]] = []
        for c in fields:
            for metric in (m for m in settings.metrics if m in FIELD_METRICS):
                jobs.append((f"{c.slug}_{metric}", field_series(store, c, metric, settings, spec)))
        pair_metrics = [m for m in settings.metrics if m in PAIR_METRICS] or list(
            PAIR_TRACKED_BY_DEFAULT
        )
        for p in pairs:
            for metric in pair_metrics:
                jobs.append((f"{p.slug}_{metric}", pair_series(store, p, metric, settings, spec)))
        for stem, series in jobs:
            path = out / f"{stem}.{args.format}"
            try:
                written.append(draw(series, path))
            except ChartError as exc:
                print(f"skipped {stem}: {exc}")
    for path in written:
        print(f"wrote {path}")
    return EXIT_OK


def _baseline(args: argparse.Namespace) -> dict[str, Any] | None:
    if args.baseline_range and args.targets:
        raise TrackingError("choose either --baseline-range or --target, not both")
    sessions = args.baseline_sessions or 20
    if args.baseline_range:
        start, end = (parse_time(v) for v in args.baseline_range)
        data: dict[str, Any] = {
            "method": "range",
            "sessions": sessions,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
    elif args.targets:
        targets: dict[str, list[float]] = {}
        for item in args.targets:
            metric, _, values = item.partition("=")
            mean, _, sd = values.partition(",")
            if metric not in (*FIELD_METRICS, *PAIR_METRICS) or not sd:
                raise TrackingError(f"targets look like lateral_width_mean=190,6; got {item!r}")
            targets[metric] = [float(mean), float(sd)]
        data = {"method": "target", "sessions": sessions, "targets": targets}
    elif args.baseline_sessions:
        data = {"method": "first_n", "sessions": sessions}
    else:
        return None
    return BaselineMethod.from_dict(data).to_dict()


def _run_event(args: argparse.Namespace) -> int:
    baseline = _baseline(args)
    if baseline is not None and not args.rebaseline:
        raise TrackingError(
            "--baseline-sessions, --baseline-range, and --target need --rebaseline"
        )
    occurred = parse_time(args.date) if args.date else datetime.now(UTC)
    with ResultsStore(args.db) as store:
        event_id = store.add_event(
            occurred=occurred,
            instrument_id=args.instrument,
            kind=args.kind,
            description=args.description,
            objective_id=args.objective,
            channel_key=args.channel_key,
            rebaseline=args.rebaseline,
            baseline=baseline,
            user=args.user,
        )
    reset = " and starts a new baseline" if args.rebaseline else ""
    print(f"Recorded event {event_id} ({args.kind}, {occurred.date()}){reset}.")
    return EXIT_OK


def _run_exclusion(args: argparse.Namespace, excluded: bool) -> int:
    target, target_id = ("pair", args.pair) if args.pair is not None else ("session", args.session)
    if target_id is None:
        raise TrackingError("give --session or --pair")
    with ResultsStore(args.db, create=False) as store:
        store.set_excluded(target, target_id, excluded, args.reason, user=args.user)
    print(f"{'Excluded' if excluded else 'Included'} {target} {target_id}.")
    return EXIT_OK


def _run_export(args: argparse.Namespace) -> int:
    with ResultsStore(args.db, create=False) as store:
        count = store.export_csv(args.out)
    print(f"wrote {count} rows to {args.out}")
    return EXIT_OK


def _run_backup(args: argparse.Namespace) -> int:
    with ResultsStore(args.db, create=False) as store:
        digest = store.backup(args.out)
    print(f"backed up {args.db} to {args.out} (verified; SHA-256 {digest[:12]}…)")
    return EXIT_OK


def _run_import(args: argparse.Namespace) -> int:
    with ResultsStore(args.db) as store:
        counts = store.merge(args.source, dry_run=args.dry_run, user=args.user)
    text = ", ".join(f"{n} {table}" for table, n in counts.items())
    print(f"{'would copy' if args.dry_run else 'copied'}: {text}")
    return EXIT_OK


def _run_audit(args: argparse.Namespace) -> int:
    since = parse_time(args.since) if args.since else None
    until = parse_time(args.until) if args.until else None
    with ResultsStore(args.db, create=False) as store:
        if args.csv:
            count = store.export_audit_csv(args.csv, since, until)
            print(f"Wrote {count} audit entries to {args.csv}")
            return EXIT_OK
        for entry in store.audit_log(since, until):
            details = ", ".join(
                f"{k}={v}" for k, v in entry["details"].items() if v not in (None, [])
            )
            who = f"{entry['user']}@{entry['host']}"
            print(f"{entry['utc']}  {who:<28} {entry['action']:<16} {details}")
    return EXIT_OK


# ---------------------------------------------------------------- compare (CMP-06)

COMPARISON_COLUMNS = (
    "configuration",
    "kind",
    "results",
    "first_utc",
    "last_utc",
    "lateral_width_nm",
    "axial_width_nm",
    "predicted_lateral_nm",
    "predicted_axial_nm",
    "bead_lateral_fwhm_nm",
    "bead_axial_fwhm_nm",
    "bead_predicted_lateral_nm",
    "bead_predicted_axial_nm",
    "improvement_lateral",
    "improvement_axial",
)


def _mean(values: Sequence[float | None]) -> float | None:
    usable = [v for v in values if v is not None and math.isfinite(v)]
    return sum(usable) / len(usable) if usable else None


def comparison_rows(
    store: ResultsStore, since: datetime | None = None, until: datetime | None = None
) -> list[dict[str, Any]]:
    """One row per configuration and pair configuration of a period (CMP-06).

    Values are means over the included results of the period: field widths,
    predicted and bead-predicted widths, the bead FWHMs, and improvement
    factors of pairs.
    """

    def within(text: str) -> bool:
        moment = datetime.fromisoformat(text)
        return (since is None or moment >= since) and (until is None or moment <= until)

    excluded_sessions = store.exclusions("session")
    excluded_pairs = store.exclusions("pair")
    rows: list[dict[str, Any]] = []
    for c in store.configurations():
        sessions = [
            s
            for s in store.sessions_of(c)
            if within(s["acquired_utc"]) and s["id"] not in excluded_sessions
        ]
        if not sessions:
            continue
        metrics = [store.session_metrics(s["id"]) for s in sessions]
        expectations = [json.loads(s["expectations_json"]) for s in sessions]
        predictions = [e.get("prediction") or {} for e in expectations]
        beads = [e.get("bead") or {} for e in expectations]

        def bead(
            key: str, scale: float = 1.0, items: list[dict[str, Any]] = beads
        ) -> float | None:
            values = [b.get(key) for b in items]
            return _mean([None if v is None else scale * float(v) for v in values])

        rows.append(
            {
                "configuration": c.label,
                "kind": "field",
                "results": len(sessions),
                "first_utc": sessions[0]["acquired_utc"],
                "last_utc": sessions[-1]["acquired_utc"],
                "lateral_width_nm": _mean(
                    [m["lateral_width_mean"].value for m in metrics if "lateral_width_mean" in m]
                ),
                "axial_width_nm": _mean(
                    [m["axial_width_mean"].value for m in metrics if "axial_width_mean" in m]
                ),
                "predicted_lateral_nm": _mean([p.get("lateral_nm") for p in predictions]),
                "predicted_axial_nm": _mean([p.get("axial_nm") for p in predictions]),
                "bead_lateral_fwhm_nm": bead("lateral_um", 1000.0),
                "bead_axial_fwhm_nm": bead("axial_um", 1000.0),
                "bead_predicted_lateral_nm": bead("predicted_lateral_nm"),
                "bead_predicted_axial_nm": bead("predicted_axial_nm"),
                "improvement_lateral": None,
                "improvement_axial": None,
            }
        )
    for p in store.pair_configurations():
        pairs = [
            r
            for r in store.pairs_of(p)
            if within(r["acquired_utc"]) and r["id"] not in excluded_pairs
        ]
        if not pairs:
            continue
        values = [store.pair_metric_values(r["id"]) for r in pairs]
        rows.append(
            {
                "configuration": p.label,
                "kind": "pair",
                "results": len(pairs),
                "first_utc": pairs[0]["acquired_utc"],
                "last_utc": pairs[-1]["acquired_utc"],
                **{k: None for k in COMPARISON_COLUMNS[5:13]},
                "improvement_lateral": _mean(
                    [v["improvement_lateral"].value for v in values if "improvement_lateral" in v]
                ),
                "improvement_axial": _mean(
                    [v["improvement_axial"].value for v in values if "improvement_axial" in v]
                ),
            }
        )
    return rows


def _fmt(value: Any, digits: int = 0) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def _run_compare(args: argparse.Namespace) -> int:
    since = parse_time(args.since) if args.since else None
    until = parse_time(args.until) if args.until else None
    with ResultsStore(args.db, create=False) as store:
        rows = comparison_rows(store, since, until)
    if not rows:
        print("No results in the period.")
        return EXIT_OK
    for row in rows:
        if row["kind"] == "field":
            lateral = (
                f"lateral {_fmt(row['lateral_width_nm'])} nm (predicted "
                f"{_fmt(row['predicted_lateral_nm'])}, from beads "
                f"{_fmt(row['bead_predicted_lateral_nm'])})"
            )
            axial = (
                f"axial {_fmt(row['axial_width_nm'])} nm (predicted "
                f"{_fmt(row['predicted_axial_nm'])}, from beads "
                f"{_fmt(row['bead_predicted_axial_nm'])})"
            )
            print(f"{row['configuration']}: {row['results']} sessions; {lateral}; {axial}")
        else:
            print(
                f"{row['configuration']}: {row['results']} pairs; improvement lateral "
                f"{_fmt(row['improvement_lateral'], 2)}, axial {_fmt(row['improvement_axial'], 2)}"
            )
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        target = out / f"comparison_{stamp}.csv"
        if target.exists():
            raise FileExistsError(f"output exists: {target}")
        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, COMPARISON_COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {target}")
    return EXIT_OK


# ---------------------------------------------------------------- report (REP-03, QA-06)


def _run_report(args: argparse.Namespace) -> int:
    from microtubulewidget.cli import report_options
    from microtubulewidget.report.database import (
        build_audit_report,
        build_comparison_report,
        build_trend_report,
    )
    from microtubulewidget.report.publish import (
        DEFAULT_DATABASE_TEMPLATE,
        base_path,
        write_report,
    )

    options = report_options(args)
    if not options.formats:
        options = type(options)(
            formats=frozenset({"html"}),
            page_size=options.page_size,
            template=options.template,
            branding=options.branding,
        )
    since = parse_time(args.since) if args.since else None
    until = parse_time(args.until) if args.until else None
    with ResultsStore(args.db, create=False) as store:
        if args.kind == "trend":
            fields, pairs = selected(store, args)
            report = build_trend_report(
                store,
                fields,
                pairs,
                profile=_profile(args),
                metrics=args.metrics or (),
                since=since,
                until=until,
                branding=options.branding,
            )
            instrument = args.instrument or (fields[0].instrument_id if fields else None)
        elif args.kind == "comparison":
            report = build_comparison_report(
                store, since=since, until=until, branding=options.branding
            )
            instrument = None
        else:
            report = build_audit_report(store, since=since, until=until, branding=options.branding)
            instrument = None
    base = base_path(
        Path(args.out),
        options.template or DEFAULT_DATABASE_TEMPLATE,
        instrument=instrument,
        objective=None,
        acquired=until,
        file_stem=Path(args.db).stem,
        series=0,
        session=None,
        kind=args.kind,
    )
    for path in write_report(report, base, options):
        print(f"wrote {path}")
    status = "" if report.status is None else f" ({report.status.value})"
    print(f"{report.title}{status}")
    return EXIT_OK


# ---------------------------------------------------------------- parsers


def _filters(command: argparse.ArgumentParser) -> None:
    command.add_argument("--instrument", help="instrument id")
    command.add_argument("--objective", help="objective id")
    command.add_argument("--channel", dest="channel_key", help="channel key (preset id)")


def _database(command: argparse.ArgumentParser) -> None:
    command.add_argument("--db", required=True, help="results database file (SQLite)")


def _user(command: argparse.ArgumentParser) -> None:
    command.add_argument("--user", help="name recorded in the audit log (default: login name)")


def add_parsers(commands: Any) -> None:
    """Add ``track`` and ``compare`` to the ``mtwidget`` parser."""
    track = commands.add_parser(
        "track",
        help="results database: status, charts, events, exclusions, export, backup, audit",
        description="Tracking over time, as psfwidget track (TRK-03 … TRK-06, QA-06).",
    )
    sub = track.add_subparsers(dest="track_command", metavar="subcommand", required=True)

    listing = sub.add_parser("list", help="list tracked configurations and pairs")
    _database(listing)
    listing.set_defaults(run=_run_list)

    status = sub.add_parser("status", help="latest result of each metric against its limits")
    _database(status)
    _filters(status)
    status.add_argument("--profile", help="microtubule profile with [tracking] and [spec]")
    status.add_argument("--metric", dest="metrics", action="append", help="metric to show")
    status.add_argument(
        "--fail-on-rejection",
        action="store_true",
        help=f"exit with {EXIT_REJECTION} if a latest result broke a rejection rule",
    )
    status.set_defaults(run=_run_status)

    chart = sub.add_parser("chart", help="draw Levey-Jennings charts")
    _database(chart)
    _filters(chart)
    chart.add_argument("--profile", help="microtubule profile with [tracking] and [spec]")
    chart.add_argument("--metric", dest="metrics", action="append", help="metric to chart")
    chart.add_argument("--out", default=".", metavar="DIR", help="output folder")
    chart.add_argument("--format", choices=("png", "svg", "pdf"), default="png")
    chart.set_defaults(run=_run_chart)

    event = sub.add_parser("event", help="record an event, optionally starting a new baseline")
    _database(event)
    event.add_argument("--instrument", required=True, help="instrument id")
    event.add_argument("--objective", help="only this objective (default: all)")
    event.add_argument("--channel", dest="channel_key", help="only this channel (default: all)")
    event.add_argument("--kind", required=True, choices=EVENT_KINDS)
    event.add_argument("--description", required=True)
    event.add_argument("--date", help="when it happened, ISO format (default: now)")
    event.add_argument("--rebaseline", action="store_true", help="start new control limits")
    event.add_argument("--baseline-sessions", type=int, help="sessions in the new baseline")
    event.add_argument(
        "--baseline-range", nargs=2, metavar=("START", "END"), help="baseline from a date range"
    )
    event.add_argument(
        "--target",
        dest="targets",
        action="append",
        metavar="METRIC=MEAN,SD",
        help="target mean and SD for a metric",
    )
    _user(event)
    event.set_defaults(run=_run_event)

    for name, excluded in (("exclude", True), ("include", False)):
        command = sub.add_parser(
            name, help=f"{name} a session or pair {'from' if excluded else 'in'} statistics"
        )
        _database(command)
        command.add_argument("--session", type=int, help="session id")
        command.add_argument("--pair", type=int, help="pair id")
        command.add_argument("--reason", required=True)
        _user(command)
        command.set_defaults(run=lambda a, e=excluded: _run_exclusion(a, e))

    export = sub.add_parser("export", help="write every session's and pair's metrics to CSV")
    _database(export)
    export.add_argument("--out", required=True, help="CSV file to write")
    export.set_defaults(run=_run_export)

    backup = sub.add_parser("backup", help="copy the database to a new file and verify it")
    _database(backup)
    backup.add_argument("--out", required=True, help="new database file")
    backup.set_defaults(run=_run_backup)

    merge = sub.add_parser("import", help="merge another MicrotubuleWidget database into this one")
    _database(merge)
    merge.add_argument("source", help="database to copy from")
    merge.add_argument("--dry-run", action="store_true", help="report what would be copied")
    _user(merge)
    merge.set_defaults(run=_run_import)

    audit = sub.add_parser("audit", help="print or export the audit log (QA-06)")
    _database(audit)
    audit.add_argument("--since", help="first date or time to include (ISO)")
    audit.add_argument("--until", help="last date or time to include (ISO)")
    audit.add_argument("--csv", metavar="FILE", help="write CSV instead of printing")
    audit.set_defaults(run=_run_audit)

    from microtubulewidget.cli import add_report_options

    report = commands.add_parser(
        "report",
        help="trend, comparison, or audit report from the results database",
        description=(
            "Reports from the results database: trend (REP-03), comparison (CMP-06), and "
            "audit review (QA-06). Field and pair reports come from analyze and pair --report."
        ),
    )
    report.add_argument("kind", choices=("trend", "comparison", "audit"))
    _database(report)
    _filters(report)
    report.add_argument("--profile", help="microtubule profile with [tracking] and [spec]")
    report.add_argument("--metric", dest="metrics", action="append", help="tracked metric")
    report.add_argument("--since", help="first date (ISO)")
    report.add_argument("--until", help="last date (ISO)")
    report.add_argument("--out", default=".", metavar="DIR", help="output folder")
    add_report_options(report, workbook=False)
    report.set_defaults(run=_run_report)

    compare = commands.add_parser(
        "compare",
        help="all configurations of a period side by side (CMP-06)",
        description=(
            "Measured, predicted, and bead-predicted widths of every configuration, and "
            "improvement factors of every pair configuration, in a period (CMP-06)."
        ),
    )
    _database(compare)
    compare.add_argument("--since", help="first date (ISO)")
    compare.add_argument("--until", help="last date (ISO)")
    compare.add_argument("--out", metavar="DIR", help="also write comparison_<time>.csv here")
    compare.set_defaults(run=_run_compare)


__all__ = [
    "COMPARISON_COLUMNS",
    "EXIT_REJECTION",
    "add_parsers",
    "comparison_rows",
    "parse_time",
    "selected",
]
