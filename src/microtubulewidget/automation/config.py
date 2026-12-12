"""The automation configuration file (AUT-02, AUT-03).

A TOML file kept under version control; relative paths are relative to the
file. Example::

    [database]
    path = "C:/QC/mt.sqlite"            # local disk (NFR-12)
    psf_database = "C:/QC/qc.sqlite"    # PSFWidget results, read-only (THE-03)

    [output]
    root = "//server/qc/mt-reports"
    folder_template = "{instrument}/{yyyy}"
    report_template = "{date}_{file_stem}_s{series}"
    reports = ["html", "pdf"]
    xlsx = true
    page_size = "letter"                # or "a4"

    [branding]
    facility = "Light Microscopy Core"
    logo = "logo.png"
    footer = "Internal quality control"

    [[watch]]
    folder = "D:/QC/LSM980-MT"
    profile = "profiles/lsm980-mt.toml" # microtubule profile
    patterns = ["*.czi"]
    recursive = true
    series = "all"                      # or a list, e.g. [0, 2]
    settle_seconds = 120                # unchanged this long before use
    pair_wait = "2 hours"               # a lone pair member waits this long (AUT-03)
    set = ["immersion_ri=1.518"]        # metadata overrides for every file, as --set
    set_by_pattern = { "*_sr*" = ["resolution_enhancement=Airyscan"] }   # for some files

    [schedule]
    ingest = "every 30 minutes"
    trend_report = "weekly monday 07:30"
    trend_days = 90
    low_priority = true

    [alerts]
    status_file = "STATUS.json"         # in the output root
    alert_file = "ALERT.txt"

    [backup]
    folder = "//server/qc/backups/mt"
    schedule = "daily 22:00"
    keep = 30

Schedules are PSFWidget's: plain words (``every 30 minutes``, ``daily 22:00``,
``weekly monday 07:30``, ``monthly 1 06:00``, ``off``) or ``cron ...``.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from psfwidget.automation.schedule import Schedule, ScheduleError, parse_schedule
from psfwidget.report.document import Branding
from psfwidget.report.paths import TemplateError, check_template

from microtubulewidget.profiles import (
    MicrotubuleProfile,
    MicrotubuleProfileError,
    load_microtubule_profile,
)
from microtubulewidget.report.publish import PAGE_SIZES

_SECTIONS: dict[str, set[str]] = {
    "database": {"path", "psf_database"},
    "output": {
        "root",
        "folder_template",
        "report_template",
        "reports",
        "xlsx",
        "page_size",
    },
    "branding": {"facility", "logo", "footer"},
    "schedule": {"ingest", "trend_report", "trend_days", "low_priority"},
    "alerts": {"status_file", "alert_file"},
    "backup": {"folder", "schedule", "keep"},
}
_WATCH_KEYS = {
    "folder",
    "profile",
    "patterns",
    "recursive",
    "series",
    "settle_seconds",
    "pair_wait",
    "set",
    "set_by_pattern",
}
_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(second|minute|hour|day)s?\s*$")
DEFAULT_FOLDER_TEMPLATE = "{instrument}/{yyyy}"
DEFAULT_REPORT_TEMPLATE = "{date}_{file_stem}_s{series}"
DEFAULT_PAIR_WAIT = timedelta(hours=2)


class ConfigError(ValueError):
    """Raised when the configuration file is invalid."""


@dataclass(frozen=True)
class WatchFolder:
    """A folder whose new files are analysed with one microtubule profile (AUT-02)."""

    folder: Path
    profile_path: Path
    profile: MicrotubuleProfile
    patterns: tuple[str, ...]
    recursive: bool
    series: tuple[int, ...] | None
    """``None``: every series of each file."""
    settle_seconds: float
    pair_wait: timedelta
    """How long a member of a pair waits for its partner (AUT-03)."""
    assignments: tuple[str, ...] = ()
    """Metadata overrides (``KEY=VALUE``, as ``--set``) for every file."""
    pattern_assignments: tuple[tuple[str, tuple[str, ...]], ...] = ()
    """Overrides for files whose name matches a pattern, in order."""

    def assignments_for(self, name: str) -> list[str]:
        """Return the metadata overrides of a file, recorded as entered by the user."""
        import fnmatch

        chosen = list(self.assignments)
        for pattern, values in self.pattern_assignments:
            if fnmatch.fnmatch(name.lower(), pattern.lower()):
                chosen += values
        return chosen


@dataclass(frozen=True)
class AutomationConfig:
    """Everything a scheduled run needs."""

    path: Path
    database: Path
    psf_database: Path | None
    root: Path
    folder_template: str
    report_template: str
    reports: frozenset[str]
    xlsx: bool
    page_size: str
    branding: Branding
    watches: tuple[WatchFolder, ...]
    ingest: Schedule
    trend_report: Schedule
    trend_days: int
    status_file: Path
    alert_file: Path
    backup_folder: Path | None = None
    backup: Schedule = field(default_factory=lambda: parse_schedule("off"))
    backup_keep: int = 30
    low_priority: bool = True
    sha256: str = ""
    """SHA-256 of the configuration file (QA-03)."""

    @property
    def state_dir(self) -> Path:
        """Folder of the run state, lock, logs, and run summaries."""
        return self.root / "_mtwidget"


def parse_duration(text: str | float | int) -> timedelta:
    """Parse ``"2 hours"``, ``"30 minutes"``, or a number of minutes.

    Raises
    ------
    ConfigError
        If the text is not a duration.
    """
    if isinstance(text, int | float) and not isinstance(text, bool):
        minutes = float(text)
    else:
        match = _DURATION.match(str(text).lower())
        if match is None:
            raise ConfigError(f"not a duration: {text!r} (e.g. '2 hours' or '30 minutes')")
        number, unit = float(match[1]), match[2]
        minutes = number * {"second": 1 / 60, "minute": 1, "hour": 60, "day": 1440}[unit]
    if minutes < 0:
        raise ConfigError(f"a duration cannot be negative: {text!r}")
    return timedelta(minutes=minutes)


def _table(data: Mapping[str, Any], name: str) -> dict[str, Any]:
    table = data.get(name, {})
    if not isinstance(table, dict):
        raise ConfigError(f"[{name}] must be a table")
    unknown = sorted(set(table) - _SECTIONS[name])
    if unknown:
        raise ConfigError(f"unknown key(s) in [{name}]: {', '.join(unknown)}")
    return table


def _path(base: Path, text: Any, where: str) -> Path:
    if not isinstance(text, str) or not text.strip():
        raise ConfigError(f"{where} must be a path")
    path = Path(text).expanduser()
    return path if path.is_absolute() or text.startswith(("//", "\\\\")) else base / path


def _schedule(text: Any, where: str, default: str) -> Schedule:
    try:
        return parse_schedule(str(text if text is not None else default))
    except ScheduleError as exc:
        raise ConfigError(f"{where}: {exc}") from None


def _watch(entry: Any, number: int, base: Path) -> WatchFolder:
    where = f"[[watch]] {number}"
    if not isinstance(entry, dict):
        raise ConfigError(f"{where} must be a table")
    unknown = sorted(set(entry) - _WATCH_KEYS)
    if unknown:
        raise ConfigError(f"unknown key(s) in {where}: {', '.join(unknown)}")
    for key in ("folder", "profile"):
        if key not in entry:
            raise ConfigError(f"{where} needs {key}")
    profile_path = _path(base, entry["profile"], f"{where} profile")
    try:
        profile = load_microtubule_profile(profile_path)
    except (MicrotubuleProfileError, OSError, ValueError) as exc:
        raise ConfigError(f"{where} profile: {exc}") from None
    patterns = entry.get("patterns", ["*.czi", "*.nd2", "*.lif", "*.tif", "*.tiff"])
    if isinstance(patterns, str):
        patterns = [patterns]
    if not patterns or not all(isinstance(p, str) for p in patterns):
        raise ConfigError(f"{where} patterns must be a list of file patterns")
    series = entry.get("series", "all")
    if series == "all":
        chosen = None
    elif isinstance(series, list) and all(isinstance(s, int) and s >= 0 for s in series):
        chosen = tuple(series)
    else:
        raise ConfigError(f'{where} series must be "all" or a list of indices')
    assignments = _assignments(entry.get("set", []), f"{where} set")
    by_pattern = entry.get("set_by_pattern", {})
    if not isinstance(by_pattern, dict):
        raise ConfigError(f"{where} set_by_pattern must be a table of pattern = [KEY=VALUE, ...]")
    pattern_assignments = tuple(
        (str(k), _assignments(v, f"{where} set_by_pattern {k!r}")) for k, v in by_pattern.items()
    )
    settle = entry.get("settle_seconds", 120)
    if not isinstance(settle, int | float) or settle < 0:
        raise ConfigError(f"{where} settle_seconds must be a number ≥ 0")
    return WatchFolder(
        folder=_path(base, entry["folder"], f"{where} folder"),
        profile_path=profile_path,
        profile=profile,
        patterns=tuple(patterns),
        recursive=bool(entry.get("recursive", False)),
        series=chosen,
        settle_seconds=float(settle),
        pair_wait=parse_duration(entry.get("pair_wait", "2 hours")),
        assignments=assignments,
        pattern_assignments=pattern_assignments,
    )


def _assignments(value: Any, where: str) -> tuple[str, ...]:
    from psfwidget.io import parse_assignments

    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not all(isinstance(v, str) for v in items):
        raise ConfigError(f"{where} must be a list of KEY=VALUE")
    try:
        parse_assignments(list(items))
    except ValueError as exc:
        raise ConfigError(f"{where}: {exc}") from None
    return tuple(items)


def parse_config(data: Mapping[str, Any], path: Path, sha256: str = "") -> AutomationConfig:
    """Check and convert a parsed configuration file.

    Raises
    ------
    ConfigError
        If anything is missing, unknown, or invalid.
    """
    base = path.parent
    unknown = sorted(set(data) - set(_SECTIONS) - {"watch"})
    if unknown:
        raise ConfigError(f"unknown section(s): {', '.join(unknown)}")
    database = _table(data, "database")
    output = _table(data, "output")
    branding = _table(data, "branding")
    schedule = _table(data, "schedule")
    alerts = _table(data, "alerts")
    backup = _table(data, "backup")
    if "path" not in database:
        raise ConfigError("[database] needs path")
    if "root" not in output:
        raise ConfigError("[output] needs root")
    root = _path(base, output["root"], "[output] root")
    templates = {}
    for key, default in (
        ("folder_template", DEFAULT_FOLDER_TEMPLATE),
        ("report_template", DEFAULT_REPORT_TEMPLATE),
    ):
        templates[key] = str(output.get(key, default))
        try:
            check_template(templates[key])
        except TemplateError as exc:
            raise ConfigError(f"[output] {key}: {exc}") from None
    reports = output.get("reports", ["html", "pdf"])
    if not isinstance(reports, list) or not set(reports) <= {"html", "pdf"}:
        raise ConfigError('[output] reports must be a list of "html" and "pdf"')
    page_size = output.get("page_size", "letter")
    if page_size not in PAGE_SIZES:
        raise ConfigError(f"[output] page_size must be one of {', '.join(PAGE_SIZES)}")
    logo = None if "logo" not in branding else _path(base, branding["logo"], "[branding] logo")
    if logo is not None and not logo.is_file():
        raise ConfigError(f"[branding] logo not found: {logo}")
    watches = data.get("watch", [])
    if not isinstance(watches, list):
        raise ConfigError("[[watch]] must be an array of tables")
    trend_days = schedule.get("trend_days", 90)
    if not isinstance(trend_days, int) or trend_days < 1:
        raise ConfigError("[schedule] trend_days must be a whole number ≥ 1")
    keep = backup.get("keep", 30)
    if not isinstance(keep, int) or keep < 1:
        raise ConfigError("[backup] keep must be a whole number ≥ 1")
    backup_schedule = _schedule(backup.get("schedule"), "[backup] schedule", "off")
    if "folder" not in backup and backup_schedule.kind != "off":
        raise ConfigError("[backup] schedule needs a folder")
    return AutomationConfig(
        path=path,
        database=_path(base, database["path"], "[database] path"),
        psf_database=None
        if "psf_database" not in database
        else _path(base, database["psf_database"], "[database] psf_database"),
        root=root,
        folder_template=templates["folder_template"],
        report_template=templates["report_template"],
        reports=frozenset(reports),
        xlsx=bool(output.get("xlsx", False)),
        page_size=str(page_size),
        branding=Branding(
            facility=str(branding.get("facility", "")),
            logo=logo,
            footer=str(branding.get("footer", "")),
        ),
        watches=tuple(_watch(e, i + 1, base) for i, e in enumerate(watches)),
        ingest=_schedule(schedule.get("ingest"), "[schedule] ingest", "every 30 minutes"),
        trend_report=_schedule(schedule.get("trend_report"), "[schedule] trend_report", "off"),
        trend_days=trend_days,
        status_file=root / str(alerts.get("status_file", "STATUS.json")),
        alert_file=root / str(alerts.get("alert_file", "ALERT.txt")),
        backup_folder=None
        if "folder" not in backup
        else _path(base, backup["folder"], "[backup] folder"),
        backup=backup_schedule,
        backup_keep=keep,
        low_priority=bool(schedule.get("low_priority", True)),
        sha256=sha256,
    )


def load_config(path: str | Path) -> AutomationConfig:
    """Read and check a configuration file.

    Raises
    ------
    ConfigError
        If the file cannot be read or is invalid.
    """
    file = Path(path)
    try:
        raw = file.read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {file}: {exc}") from None
    return parse_config(data, file.resolve(), hashlib.sha256(raw).hexdigest())


__all__ = [
    "DEFAULT_FOLDER_TEMPLATE",
    "DEFAULT_PAIR_WAIT",
    "DEFAULT_REPORT_TEMPLATE",
    "AutomationConfig",
    "ConfigError",
    "WatchFolder",
    "load_config",
    "parse_config",
    "parse_duration",
]
