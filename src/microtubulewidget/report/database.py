"""Reports from the results database: trend, comparison, and audit review.

* Trend report (REP-03): per configuration and pair configuration in a
  period, the latest status of each tracked metric, every Westgard warning
  and rejection, events, and Levey-Jennings charts.
* Comparison report (REP-03, CMP-06): all configurations of a period side by
  side with predicted and bead-predicted widths, and pair improvements.
* Audit review report (QA-06).
"""

from __future__ import annotations

import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psfwidget.report import document as doc
from psfwidget.tracking.chart import ChartError, draw, metric_label
from psfwidget.tracking.control import ControlSeries

from microtubulewidget import __version__
from microtubulewidget.profiles import MicrotubuleProfile
from microtubulewidget.report import figures
from microtubulewidget.report.field import SEVERITY_STATUS, fmt
from microtubulewidget.tracking.commands import comparison_rows
from microtubulewidget.tracking.control import (
    DEFAULT_SIGNAL_FRACTION,
    PAIR_TRACKED_BY_DEFAULT,
    field_series,
    pair_series,
    signal_warning,
    tracking_settings,
)
from microtubulewidget.tracking.metrics import PAIR_METRICS, SIGNAL_METRIC, UNITS
from microtubulewidget.tracking.store import MTConfiguration, PairConfiguration, ResultsStore


def _period(since: datetime | None, until: datetime | None) -> str:
    return (
        f"{since.date().isoformat() if since else 'start'} to "
        f"{until.date().isoformat() if until else 'now'}"
    )


def _in_period(
    series: ControlSeries, since: datetime | None, until: datetime | None
) -> ControlSeries:
    """Keep the sessions and events of the period; limits still use all history."""

    def inside(moment: datetime) -> bool:
        return (since is None or moment >= since) and (until is None or moment <= until)

    return replace(
        series,
        points=tuple(p for p in series.points if inside(p.session.acquired_utc)),
        events=tuple(e for e in series.events if inside(e.occurred_utc)),
    )


def _label(metric: str) -> str:
    unit = UNITS.get(metric)
    return f"{metric.replace('_', ' ')}" + (f" ({unit})" if unit else "")


def chart_png(series: ControlSeries) -> bytes | None:
    """Return a Levey-Jennings chart as PNG bytes, or ``None`` if it cannot be drawn."""
    with tempfile.TemporaryDirectory() as folder:
        try:
            return draw(series, Path(folder) / "chart.png", dpi=110).read_bytes()
        except ChartError:
            return None


def _latest_table(all_series: Sequence[ControlSeries]) -> tuple[doc.Table, doc.Status]:
    rows, statuses = [], []
    for series in all_series:
        latest = series.latest
        if latest is None or latest.session.value is None:
            continue
        status = SEVERITY_STATUS[latest.severity]
        statuses.append(status)
        spec = series.spec
        spec_text = "–"
        if spec is not None:
            value = latest.session.value
            ok = value <= spec.value if spec.kind == "max" else value >= spec.value
            spec_text = f"{spec.label}: {'pass' if ok else 'FAIL'}"
            if not ok:
                statuses.append(doc.Status.FAIL)
        rows.append(
            (
                _label(series.metric),
                fmt(latest.session.value, 3 if abs(latest.session.value) < 10 else 0),
                "–" if latest.z is None else f"{latest.z:+.2f}",
                status,
                ", ".join(sorted(r.value for r in latest.violations)) or "–",
                series.segments[latest.segment].status,
                spec_text,
            )
        )
    table = doc.Table(
        ("Metric", "Latest", "z", "Status", "Rules broken", "Control limits", "Spec"),
        tuple(rows),
        frozenset({1, 2}),
        status_column=3,
        caption="Most recent included result of each tracked metric.",
    )
    return table, doc.worst(statuses)


def _violations_table(all_series: Sequence[ControlSeries]) -> doc.Table | None:
    rows = []
    for series in all_series:
        for point in series.points:
            if point.severity not in ("warning", "rejection"):
                continue
            rows.append(
                (
                    point.session.acquired_utc.strftime("%Y-%m-%d"),
                    str(point.session.session_id),
                    point.session.file_name,
                    series.metric,
                    fmt(point.session.value, 3),
                    "–" if point.z is None else f"{point.z:+.2f}",
                    SEVERITY_STATUS[point.severity],
                    ", ".join(sorted(r.value for r in point.violations)),
                )
            )
    if not rows:
        return None
    rows.sort()
    return doc.Table(
        ("Date", "Id", "File", "Metric", "Value", "z", "Status", "Rules"),
        tuple(rows),
        frozenset({1, 4, 5}),
        status_column=6,
        caption="Every Westgard warning and rejection in the period.",
    )


def _events_table(series: ControlSeries) -> doc.Table | None:
    if not series.events:
        return None
    return doc.Table(
        ("Date", "Kind", "Description", "New baseline", "Recorded by"),
        tuple(
            (
                e.occurred_utc.strftime("%Y-%m-%d"),
                e.kind,
                e.description,
                "yes" if e.rebaseline else "no",
                e.created_by,
            )
            for e in series.events
        ),
        caption="Events in the period (slide changes included).",
    )


def _sessions_text(series: ControlSeries, noun: str) -> str:
    points = series.points
    if not points:
        return f"No {noun}s in the period."
    excluded = [p for p in points if p.session.excluded]
    first = points[0].session.acquired_utc.strftime("%Y-%m-%d")
    last = points[-1].session.acquired_utc.strftime("%Y-%m-%d")
    text = f"{len(points)} {noun}s from {first} to {last}"
    if excluded:
        reasons = sorted({p.session.exclusion_reason or "" for p in excluded} - {""})
        text += f"; {len(excluded)} excluded ({'; '.join(reasons)})"
    return text + "."


def _section(
    blocks: list[doc.Block],
    title: str,
    all_series: Sequence[ControlSeries],
    noun: str,
    warning: str | None = None,
) -> doc.Status:
    blocks.append(doc.Heading(title))
    blocks.append(doc.Paragraph(_sessions_text(all_series[0], noun)))
    table, status = _latest_table(all_series)
    if warning:
        status = doc.worst([status, doc.Status.WARNING])
    blocks.append(doc.StatusLine(status, f"status of the most recent {noun}"))
    blocks.append(table)
    if warning:
        blocks.append(doc.Paragraph(warning, muted=True))
    for extra in (_violations_table(all_series), _events_table(all_series[0])):
        if extra is not None:
            blocks.append(extra)
    for series in all_series:
        if any(p.session.value is not None for p in series.points):
            png = chart_png(series)
            if png is not None:
                blocks.append(
                    doc.Figure(png, f"{metric_label(series.metric)}: Levey-Jennings chart.")
                )
    return status


def build_trend_report(
    store: ResultsStore,
    configurations: Sequence[MTConfiguration],
    pair_configurations: Sequence[PairConfiguration] = (),
    *,
    profile: MicrotubuleProfile | None = None,
    metrics: Sequence[str] = (),
    since: datetime | None = None,
    until: datetime | None = None,
    branding: doc.Branding | None = None,
) -> doc.Report:
    """Build the trend report of configurations and pairs over a period (REP-03)."""
    settings = tracking_settings(profile, metrics=metrics)
    spec = profile.spec if profile else None
    fraction = profile.signal_warning_fraction if profile else DEFAULT_SIGNAL_FRACTION
    blocks: list[doc.Block] = []
    statuses: list[doc.Status] = []
    field_metrics = [m for m in settings.metrics if m not in PAIR_METRICS]
    for index, c in enumerate(configurations):
        if index:
            blocks.append(doc.PageBreak())
        all_series = [
            _in_period(field_series(store, c, m, settings, spec), since, until)
            for m in field_metrics
        ]
        signal = field_series(store, c, SIGNAL_METRIC, settings)
        statuses.append(
            _section(blocks, c.label, all_series, "session", signal_warning(signal, fraction))
        )
    pair_metrics = [m for m in settings.metrics if m in PAIR_METRICS] or list(
        PAIR_TRACKED_BY_DEFAULT
    )
    for p in pair_configurations:
        blocks.append(doc.PageBreak())
        all_series = [
            _in_period(pair_series(store, p, m, settings, spec), since, until)
            for m in pair_metrics
        ]
        statuses.append(_section(blocks, p.label, all_series, "pair"))
    if not configurations and not pair_configurations:
        blocks.append(doc.Paragraph("No recorded results match this report."))
    instruments = sorted(
        {c.instrument_id for c in configurations}
        | {p.reference.instrument_id for p in pair_configurations}
    )
    return doc.Report(
        title="Microtubule resolution: trend report",
        subtitle=f"{', '.join(instruments) or 'no instruments'} · {_period(since, until)}",
        status=doc.worst(statuses),
        generated_utc=datetime.now(UTC).replace(microsecond=0),
        blocks=tuple(blocks),
        branding=branding or doc.Branding(),
    )


def build_comparison_report(
    store: ResultsStore,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    branding: doc.Branding | None = None,
) -> doc.Report:
    """Build the comparison report of every configuration in a period (CMP-06)."""
    rows = comparison_rows(store, since, until)
    fields = [r for r in rows if r["kind"] == "field"]
    pairs = [r for r in rows if r["kind"] == "pair"]
    blocks: list[doc.Block] = []
    if fields:
        blocks += [
            doc.Heading("Configurations"),
            doc.Table(
                (
                    "Configuration",
                    "Sessions",
                    "Lateral nm",
                    "Predicted",
                    "Bead pred.",
                    "Axial nm",
                    "Predicted",
                    "Bead pred.",
                ),
                tuple(
                    (
                        r["configuration"],
                        str(r["results"]),
                        fmt(r["lateral_width_nm"]),
                        fmt(r["predicted_lateral_nm"]),
                        fmt(r["bead_predicted_lateral_nm"]),
                        fmt(r["axial_width_nm"]),
                        fmt(r["predicted_axial_nm"]),
                        fmt(r["bead_predicted_axial_nm"]),
                    )
                    for r in fields
                ),
                frozenset(range(1, 8)),
                caption="Means over the included sessions of the period.",
            ),
        ]
        for quantity in ("lateral", "axial"):
            png = figures.bar_png(
                [r["configuration"] for r in fields],
                [
                    (
                        r[f"{quantity}_width_nm"],
                        r[f"predicted_{quantity}_nm"],
                        r[f"bead_predicted_{quantity}_nm"],
                    )
                    for r in fields
                ],
                ("measured", "predicted", "bead predicted"),
                f"{quantity} width (nm)",
            )
            if png is not None:
                blocks.append(
                    doc.Figure(png, f"{quantity.capitalize()} width of each configuration.")
                )
    if pairs:
        blocks += [
            doc.Heading("Pairs"),
            doc.Table(
                ("Pair configuration", "Pairs", "Lateral improvement", "Axial improvement"),
                tuple(
                    (
                        r["configuration"],
                        str(r["results"]),
                        fmt(r["improvement_lateral"], 2),
                        fmt(r["improvement_axial"], 2),
                    )
                    for r in pairs
                ),
                frozenset({1, 2, 3}),
                caption="Mean improvement factors over the included pairs of the period.",
            ),
        ]
    if not rows:
        blocks.append(doc.Paragraph("No results in the period."))
    return doc.Report(
        title="Microtubule resolution: comparison report",
        subtitle=_period(since, until),
        status=None,
        generated_utc=datetime.now(UTC).replace(microsecond=0),
        blocks=tuple(blocks),
        branding=branding or doc.Branding(),
    )


AUDIT_SECTIONS = (
    ("Exclusions and inclusions", ("exclude", "include")),
    ("Events", ("event",)),
    ("Report approvals and rejections", ("report approved", "report rejected")),
    ("Imports and backups", ("merge", "backup")),
)
DETAIL_LIMIT = 160


def _details(details: Mapping[str, Any]) -> str:
    text = ", ".join(f"{k}={v}" for k, v in details.items() if v not in (None, [], ""))
    return text if len(text) <= DETAIL_LIMIT else text[: DETAIL_LIMIT - 1] + "…"


def _audit_table(entries: Sequence[Mapping[str, Any]], caption: str) -> doc.Table:
    return doc.Table(
        ("Time (UTC)", "User @ computer", "Action", "Details"),
        tuple(
            (e["utc"], f"{e['user']} @ {e['host']}", e["action"], _details(e["details"]))
            for e in entries
        ),
        caption=caption,
    )


def build_audit_report(
    store: ResultsStore,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    branding: doc.Branding | None = None,
) -> doc.Report:
    """Build the audit review report of a period (QA-06)."""
    entries = store.audit_log(since, until)
    period = _period(since, until)
    blocks: list[doc.Block] = [
        doc.Heading("Summary"),
        doc.KeyValues(
            (
                ("Database", str(store.path.resolve())),
                ("Period", period),
                ("Entries", str(len(entries))),
                ("Users", ", ".join(sorted({e["user"] for e in entries})) or "–"),
                ("Computers", ", ".join(sorted({e["host"] for e in entries})) or "–"),
            )
        ),
    ]
    if entries:
        for name, key in (("Action", "action"), ("User", "user")):
            counts = Counter(e[key] for e in entries)
            blocks.append(
                doc.Table(
                    (name, "Entries"),
                    tuple((k, str(n)) for k, n in sorted(counts.items())),
                    frozenset({1}),
                    caption=f"Entries by {key}.",
                )
            )
    for title, actions in AUDIT_SECTIONS:
        chosen = [e for e in entries if e["action"] in actions]
        blocks.append(doc.Heading(title))
        blocks.append(
            _audit_table(chosen, f"{len(chosen)} entries.")
            if chosen
            else doc.Paragraph("None in this period.", muted=True)
        )
    blocks += [
        doc.PageBreak(),
        doc.Heading("All entries"),
        _audit_table(entries, "Every audit entry in the period, oldest first.")
        if entries
        else doc.Paragraph("No audit entries in this period.", muted=True),
        doc.Heading("Review"),
        doc.Paragraph(
            "Review the entries above, in particular every exclusion (with its reason), "
            "event, and approval, then sign this report: mtwidget approve <this file> "
            f'--db {store.path.name} --meaning "audit trail reviewed". '
            f"Generated by MicrotubuleWidget {__version__}."
        ),
    ]
    return doc.Report(
        title="Audit trail review",
        subtitle=f"{store.path.name}, {period}",
        status=None,
        generated_utc=datetime.now(UTC).replace(microsecond=0),
        blocks=tuple(blocks),
        branding=branding or doc.Branding(),
    )


__all__ = [
    "build_audit_report",
    "build_comparison_report",
    "build_trend_report",
    "chart_png",
]
