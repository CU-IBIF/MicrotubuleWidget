"""SQLite schema of the MicrotubuleWidget results database (TRK-01, TRK-02, NFR-08).

As in PSFWidget, every table that holds results or history is append-only:
triggers abort any UPDATE or DELETE. Corrections are made by adding rows (an
exclusion, an inclusion, an event), never by changing old ones.
"""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 1
APPLICATION = "microtubulewidget"

APPEND_ONLY_TABLES: tuple[str, ...] = (
    "sessions",
    "field_metrics",
    "segments",
    "pairs",
    "pair_metrics",
    "events",
    "exclusions",
    "audit_log",
    "approvals",
)

_TABLES = """
CREATE TABLE schema_version (
    version INTEGER NOT NULL,
    application TEXT NOT NULL
);

CREATE TABLE sessions (
    id INTEGER PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    recorded_utc TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    host TEXT NOT NULL,
    acquired_utc TEXT NOT NULL,
    date_source TEXT NOT NULL,          -- 'metadata' or 'file-system'
    instrument_id TEXT NOT NULL,
    objective_id TEXT,
    channel_key TEXT NOT NULL,
    modality TEXT,
    enhancement TEXT,
    processing TEXT NOT NULL,
    channel_index INTEGER NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_sha256 TEXT,
    series_index INTEGER NOT NULL,
    timepoint INTEGER NOT NULL,
    tile INTEGER NOT NULL,
    raw_name TEXT,
    raw_sha256 TEXT,
    slide_id TEXT,
    slide_product TEXT,
    slide_lot TEXT,
    status TEXT NOT NULL,
    spec_status TEXT NOT NULL,
    software_json TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    inputs_json TEXT NOT NULL,
    expectations_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL,
    profile_sha256 TEXT,
    psf_profile_sha256 TEXT,
    config_sha256 TEXT
);
CREATE INDEX sessions_file ON sessions (file_sha256, series_index, timepoint, tile, channel_index);
CREATE INDEX sessions_configuration ON sessions (instrument_id, objective_id, channel_key);

CREATE TABLE field_metrics (
    session_id INTEGER NOT NULL REFERENCES sessions (id),
    metric TEXT NOT NULL,
    value REAL,
    ci_low REAL,
    ci_high REAL,
    n INTEGER,
    PRIMARY KEY (session_id, metric)
);

CREATE TABLE segments (
    session_id INTEGER NOT NULL REFERENCES sessions (id),
    segment_index INTEGER NOT NULL,
    status TEXT NOT NULL,
    length_um REAL,
    lateral_nm REAL,
    axial_nm REAL,
    data_json TEXT NOT NULL,
    PRIMARY KEY (session_id, segment_index)
);

CREATE TABLE pairs (
    id INTEGER PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    recorded_utc TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    host TEXT NOT NULL,
    acquired_utc TEXT NOT NULL,
    reference_session_id INTEGER NOT NULL REFERENCES sessions (id),
    enhanced_session_id INTEGER NOT NULL REFERENCES sessions (id),
    kind TEXT NOT NULL,                 -- 'paired' or 'unpaired'
    rule_id TEXT,
    status TEXT NOT NULL,
    spec_status TEXT NOT NULL,
    data_json TEXT NOT NULL
);

CREATE TABLE pair_metrics (
    pair_id INTEGER NOT NULL REFERENCES pairs (id),
    metric TEXT NOT NULL,
    value REAL,
    ci_low REAL,
    ci_high REAL,
    n INTEGER,
    PRIMARY KEY (pair_id, metric)
);

CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    uuid TEXT NOT NULL UNIQUE,
    occurred_utc TEXT NOT NULL,
    instrument_id TEXT NOT NULL,
    objective_id TEXT,                  -- NULL: every objective
    channel_key TEXT,                   -- NULL: every channel
    kind TEXT NOT NULL,
    description TEXT NOT NULL,
    rebaseline INTEGER NOT NULL,
    baseline_json TEXT,
    created_utc TEXT NOT NULL,
    created_by TEXT NOT NULL
);

CREATE TABLE exclusions (
    id INTEGER PRIMARY KEY,
    target TEXT NOT NULL CHECK (target IN ('session', 'pair')),
    target_id INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('exclude', 'include')),
    reason TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    created_by TEXT NOT NULL
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    utc TEXT NOT NULL,
    user TEXT NOT NULL,
    host TEXT NOT NULL,
    action TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE TABLE approvals (
    id INTEGER PRIMARY KEY,
    utc TEXT NOT NULL,
    user TEXT NOT NULL,
    host TEXT NOT NULL,
    target TEXT,                        -- 'session', 'pair', or NULL
    target_id INTEGER,
    report_name TEXT NOT NULL,
    report_sha256 TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    meaning TEXT NOT NULL,
    comment TEXT NOT NULL,
    revision INTEGER NOT NULL
);
"""


def _append_only_triggers(tables: tuple[str, ...] = APPEND_ONLY_TABLES) -> str:
    statements = []
    for table in tables:
        for operation in ("UPDATE", "DELETE"):
            statements.append(
                f"CREATE TRIGGER {table}_no_{operation.lower()} BEFORE {operation} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;"
            )
    return "\n".join(statements)


class SchemaError(RuntimeError):
    """Raised when a file is not a MicrotubuleWidget database or has another version."""


def create(connection: sqlite3.Connection) -> None:
    """Create the schema in an empty database."""
    with connection:
        connection.executescript(_TABLES + _append_only_triggers())
        connection.execute(
            "INSERT INTO schema_version (version, application) VALUES (?, ?)",
            (SCHEMA_VERSION, APPLICATION),
        )


def check(connection: sqlite3.Connection) -> None:
    """Create the schema if the database is empty, or check that it is current.

    Raises
    ------
    SchemaError
        If the database is not a MicrotubuleWidget database (a PSFWidget bead
        database, for example) or has a different version.
    """
    tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if not tables:
        create(connection)
        return
    if "schema_version" not in tables:
        raise SchemaError("not a MicrotubuleWidget results database (no schema_version table)")
    columns = {row[1] for row in connection.execute("PRAGMA table_info(schema_version)")}
    if "application" not in columns:
        raise SchemaError(
            "this is not a MicrotubuleWidget results database (a PSFWidget bead database?); "
            "use --psf-db to read bead results"
        )
    version, application = connection.execute(
        "SELECT MAX(version), application FROM schema_version"
    ).fetchone()
    if application != APPLICATION:
        raise SchemaError(f"not a MicrotubuleWidget results database ({application})")
    if version != SCHEMA_VERSION:
        raise SchemaError(
            f"database schema version {version} is not supported by this version of "
            f"MicrotubuleWidget (expects {SCHEMA_VERSION})"
        )


__all__ = ["APPEND_ONLY_TABLES", "SCHEMA_VERSION", "SchemaError", "check", "create"]
