"""The results database: record fields and pairs, events, and exclusions (TRK-01 … TRK-06).

Results are filed under a *configuration*: instrument → objective → channel →
modality → resolution enhancement → processing (TRK-02); pair results under
the pair of configurations. Everything written is append-only and audited
with user, host, and UTC time (NFR-08, QA-01). The database must be on the
local disk (NFR-12).

Series for control charts are returned as PSFWidget's
:class:`~psfwidget.tracking.store.SessionPoint` and
:class:`~psfwidget.tracking.store.Event`, so that PSFWidget's baselines,
Westgard rules, and charts work on them unchanged (TRK-03).
"""

from __future__ import annotations

import csv
import getpass
import hashlib
import json
import socket
import sqlite3
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psfwidget.tracking.store import Configuration, Event, SessionPoint

from microtubulewidget.acquisition import LIGHT_SETTINGS, light_values
from microtubulewidget.tracking import schema
from microtubulewidget.tracking.metrics import MetricValue

SLIDE_EVENT = "slide"
"""Kind of the event recorded automatically when the slide changes (TRK-04)."""


class TrackingError(ValueError):
    """Raised when a tracking request cannot be carried out."""


def now_utc() -> str:
    """Return the current UTC time in ISO format, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def user_name(user: str | None = None) -> str:
    """Return ``user`` or the login name (QA-01)."""
    if user:
        return user
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "unknown"


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text)


@dataclass(frozen=True)
class MTConfiguration:
    """What a field's results are tracked under (TRK-02)."""

    instrument_id: str
    objective_id: str | None
    channel_key: str
    modality: str | None
    enhancement: str | None
    processing: str

    @property
    def mode(self) -> str:
        """Modality, enhancement, and processing, e.g. ``confocal (Airyscan) / airyscan-3d``."""
        modality = self.modality or "unknown modality"
        if self.enhancement:
            modality += f" ({self.enhancement})"
        return f"{modality} / {self.processing}"

    @property
    def label(self) -> str:
        """Human-readable name, e.g. ``lsm980 / 63x / green / confocal / raw``."""
        return " / ".join(
            [self.instrument_id, self.objective_id or "any objective", self.channel_key, self.mode]
        )

    @property
    def slug(self) -> str:
        """File-name-safe form of the label."""
        parts = (
            self.instrument_id,
            self.objective_id,
            self.channel_key,
            self.modality,
            self.enhancement,
            self.processing,
        )
        text = "_".join(p for p in parts if p)
        return "".join(c if c.isalnum() or c in "-." else "_" for c in text)

    def to_psf(self) -> Configuration:
        """PSFWidget's configuration, for its control series and charts."""
        return Configuration(self.instrument_id, self.objective_id, self.channel_key, self.mode)

    def as_dict(self) -> dict[str, Any]:
        """Plain data."""
        return {
            "instrument_id": self.instrument_id,
            "objective_id": self.objective_id,
            "channel_key": self.channel_key,
            "modality": self.modality,
            "enhancement": self.enhancement,
            "processing": self.processing,
        }


@dataclass(frozen=True)
class PairConfiguration:
    """What a pair's results are tracked under: the two configurations (TRK-02)."""

    reference: MTConfiguration
    enhanced: MTConfiguration

    @property
    def label(self) -> str:
        """Human-readable name."""
        return f"{self.reference.label} vs {self.enhanced.mode}"

    @property
    def slug(self) -> str:
        """File-name-safe form of the label."""
        return f"{self.reference.slug}__vs__{self.enhanced.slug}"

    def to_psf(self) -> Configuration:
        """PSFWidget's configuration: the reference's, with both modes as its modality."""
        r = self.reference
        return Configuration(
            r.instrument_id, r.objective_id, r.channel_key, f"{r.mode} vs {self.enhanced.mode}"
        )


@dataclass(frozen=True)
class SegmentRow:
    """One segment as stored."""

    index: int
    status: str
    length_um: float | None
    lateral_nm: float | None
    axial_nm: float | None
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FieldRecord:
    """Everything stored about one analysed field (TRK-01, QA-01, QA-03, QA-04)."""

    configuration: MTConfiguration
    acquired_utc: datetime
    date_source: str
    channel_index: int
    file_name: str
    file_path: str
    file_sha256: str | None
    series: int
    timepoint: int
    tile: int
    status: str
    spec_status: str
    metrics: Mapping[str, MetricValue]
    segments: Sequence[SegmentRow] = ()
    raw_name: str | None = None
    raw_sha256: str | None = None
    slide_id: str | None = None
    slide_product: str | None = None
    slide_lot: str | None = None
    software: Mapping[str, Any] = field(default_factory=dict)
    settings: Mapping[str, Any] = field(default_factory=dict)
    inputs: Mapping[str, Any] = field(default_factory=dict)
    expectations: Mapping[str, Any] = field(default_factory=dict)
    warnings: Sequence[str] = ()
    profile_sha256: str | None = None
    psf_profile_sha256: str | None = None
    config_sha256: str | None = None


@dataclass(frozen=True)
class PairRecord:
    """Everything stored about one compared pair."""

    reference_session_id: int
    enhanced_session_id: int
    kind: str
    rule_id: str | None
    status: str
    spec_status: str
    metrics: Mapping[str, MetricValue]
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Recorded:
    """What :meth:`ResultsStore.record_field` did."""

    session_id: int
    notes: tuple[str, ...] = ()


def is_network_path(path: Path) -> bool:
    """Whether ``path`` is on a network share (PSFWidget's test)."""
    from psfwidget.automation.backup import is_network_path as psf_is_network_path

    return bool(psf_is_network_path(path))


class ResultsStore:
    """A MicrotubuleWidget results database in one SQLite file.

    Raises
    ------
    TrackingError
        If the file is on a network share (NFR-12), or does not exist and
        ``create`` is false.
    schema.SchemaError
        If the file is not a MicrotubuleWidget database.
    """

    def __init__(
        self, path: str | Path, *, allow_network: bool = False, create: bool = True
    ) -> None:
        self.path = Path(path)
        if not create and not self.path.is_file():
            raise TrackingError(f"no results database at {self.path}")
        if not allow_network and is_network_path(self.path.parent.resolve()):
            raise TrackingError(
                f"{self.path} is on a network share; keep the results database on the local "
                "disk and back it up to the network (NFR-12)"
            )
        if create:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise TrackingError(f"cannot create the folder of {self.path}: {exc}") from None
        try:
            self._db = sqlite3.connect(self.path)
        except sqlite3.OperationalError as exc:
            raise TrackingError(f"cannot open {self.path}: {exc}") from None
        self._db.execute("PRAGMA foreign_keys = ON")
        try:
            schema.check(self._db)
        except (schema.SchemaError, sqlite3.DatabaseError):
            self._db.close()
            raise

    def close(self) -> None:
        """Close the database."""
        self._db.close()

    def __enter__(self) -> ResultsStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._db:
            yield self._db

    def _rows(self, query: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        self._db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in self._db.execute(query, tuple(params))]
        finally:
            self._db.row_factory = None

    def _audit(self, db: sqlite3.Connection, user: str, action: str, details: Any) -> None:
        db.execute(
            "INSERT INTO audit_log (utc, user, host, action, details_json) VALUES (?, ?, ?, ?, ?)",
            (now_utc(), user, socket.gethostname(), action, _dumps(details)),
        )

    @staticmethod
    def _insert(db: sqlite3.Connection, table: str, values: Mapping[str, Any]) -> int:
        cursor = db.execute(
            f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
            tuple(values.values()),
        )
        return int(cursor.lastrowid or 0)

    # ------------------------------------------------------------------ record

    def find_recorded(
        self, sha256: str, series: int, timepoint: int, tile: int, channel: int
    ) -> list[int]:
        """Return the ids of sessions already recorded from the same file, image, and channel."""
        rows = self._db.execute(
            "SELECT id FROM sessions WHERE file_sha256 = ? AND series_index = ? AND timepoint = ? "
            "AND tile = ? AND channel_index = ? ORDER BY id",
            (sha256, series, timepoint, tile, channel),
        ).fetchall()
        return [int(r[0]) for r in rows]

    def _previous_slide(self, instrument_id: str, before: datetime) -> str | None:
        row = self._db.execute(
            "SELECT slide_id FROM sessions WHERE instrument_id = ? AND slide_id IS NOT NULL "
            "AND acquired_utc <= ? ORDER BY acquired_utc DESC, id DESC LIMIT 1",
            (instrument_id, before.astimezone(UTC).isoformat()),
        ).fetchone()
        return None if row is None else str(row[0])

    def record_field(self, record: FieldRecord, user: str | None = None) -> Recorded:
        """Store an analysed field; a slide change adds an event (TRK-01, TRK-04).

        Raises
        ------
        TrackingError
            If the acquisition time has no time zone.
        """
        if record.acquired_utc.tzinfo is None:
            raise TrackingError("the acquisition time needs a time zone")
        who = user_name(user)
        c = record.configuration
        acquired = record.acquired_utc.astimezone(UTC)
        notes: list[str] = []
        previous = self._previous_slide(c.instrument_id, acquired) if record.slide_id else None
        with self._transaction() as db:
            session_id = self._insert(
                db,
                "sessions",
                {
                    "uuid": str(uuid.uuid4()),
                    "recorded_utc": now_utc(),
                    "recorded_by": who,
                    "host": socket.gethostname(),
                    "acquired_utc": acquired.isoformat(),
                    "date_source": record.date_source,
                    **c.as_dict(),
                    "channel_index": record.channel_index,
                    "file_name": record.file_name,
                    "file_path": record.file_path,
                    "file_sha256": record.file_sha256,
                    "series_index": record.series,
                    "timepoint": record.timepoint,
                    "tile": record.tile,
                    "raw_name": record.raw_name,
                    "raw_sha256": record.raw_sha256,
                    "slide_id": record.slide_id,
                    "slide_product": record.slide_product,
                    "slide_lot": record.slide_lot,
                    "status": record.status,
                    "spec_status": record.spec_status,
                    "software_json": _dumps(record.software),
                    "settings_json": _dumps(record.settings),
                    "inputs_json": _dumps(record.inputs),
                    "expectations_json": _dumps(record.expectations),
                    "warnings_json": _dumps(list(record.warnings)),
                    "profile_sha256": record.profile_sha256,
                    "psf_profile_sha256": record.psf_profile_sha256,
                    "config_sha256": record.config_sha256,
                },
            )
            for metric, value in record.metrics.items():
                self._insert(
                    db,
                    "field_metrics",
                    {
                        "session_id": session_id,
                        "metric": metric,
                        "value": value.value,
                        "ci_low": value.ci_low,
                        "ci_high": value.ci_high,
                        "n": value.n,
                    },
                )
            for s in record.segments:
                self._insert(
                    db,
                    "segments",
                    {
                        "session_id": session_id,
                        "segment_index": s.index,
                        "status": s.status,
                        "length_um": s.length_um,
                        "lateral_nm": s.lateral_nm,
                        "axial_nm": s.axial_nm,
                        "data_json": _dumps(dict(s.data)),
                    },
                )
            self._audit(
                db,
                who,
                "record session",
                {"session_id": session_id, "file": record.file_name, "configuration": c.label},
            )
            if previous is not None and previous != record.slide_id:
                description = (
                    f"slide changed from {previous} to {record.slide_id}: widths and signal "
                    "may shift; consider a new baseline (TRK-04)"
                )
                self._add_event(
                    db,
                    occurred=acquired,
                    instrument_id=c.instrument_id,
                    kind=SLIDE_EVENT,
                    description=description,
                    user=who,
                )
                notes.append(description)
        return Recorded(session_id, tuple(notes))

    def record_pair(self, record: PairRecord, user: str | None = None) -> int:
        """Store a compared pair (TRK-01).

        Raises
        ------
        TrackingError
            If either session does not exist.
        """
        reference = self.session(record.reference_session_id)
        enhanced = self.session(record.enhanced_session_id)
        who = user_name(user)
        acquired = max(reference["acquired_utc"], enhanced["acquired_utc"])
        with self._transaction() as db:
            pair_id = self._insert(
                db,
                "pairs",
                {
                    "uuid": str(uuid.uuid4()),
                    "recorded_utc": now_utc(),
                    "recorded_by": who,
                    "host": socket.gethostname(),
                    "acquired_utc": acquired,
                    "reference_session_id": record.reference_session_id,
                    "enhanced_session_id": record.enhanced_session_id,
                    "kind": record.kind,
                    "rule_id": record.rule_id,
                    "status": record.status,
                    "spec_status": record.spec_status,
                    "data_json": _dumps(dict(record.data)),
                },
            )
            for metric, value in record.metrics.items():
                self._insert(
                    db,
                    "pair_metrics",
                    {
                        "pair_id": pair_id,
                        "metric": metric,
                        "value": value.value,
                        "ci_low": value.ci_low,
                        "ci_high": value.ci_high,
                        "n": value.n,
                    },
                )
            self._audit(
                db,
                who,
                "record pair",
                {
                    "pair_id": pair_id,
                    "reference_session_id": record.reference_session_id,
                    "enhanced_session_id": record.enhanced_session_id,
                    "kind": record.kind,
                },
            )
        return pair_id

    # ------------------------------------------------------------------ read

    def session(self, session_id: int) -> dict[str, Any]:
        """Return a session's stored fields.

        Raises
        ------
        TrackingError
            If there is no such session.
        """
        rows = self._rows("SELECT * FROM sessions WHERE id = ?", (session_id,))
        if not rows:
            raise TrackingError(f"no session {session_id}")
        return rows[0]

    def pair(self, pair_id: int) -> dict[str, Any]:
        """Return a pair's stored fields.

        Raises
        ------
        TrackingError
            If there is no such pair.
        """
        rows = self._rows("SELECT * FROM pairs WHERE id = ?", (pair_id,))
        if not rows:
            raise TrackingError(f"no pair {pair_id}")
        return rows[0]

    def session_metrics(self, session_id: int) -> dict[str, MetricValue]:
        """Return a session's metrics."""
        return {
            r["metric"]: MetricValue(r["value"], r["ci_low"], r["ci_high"], r["n"])
            for r in self._rows("SELECT * FROM field_metrics WHERE session_id = ?", (session_id,))
        }

    def pair_metric_values(self, pair_id: int) -> dict[str, MetricValue]:
        """Return a pair's metrics."""
        return {
            r["metric"]: MetricValue(r["value"], r["ci_low"], r["ci_high"], r["n"])
            for r in self._rows("SELECT * FROM pair_metrics WHERE pair_id = ?", (pair_id,))
        }

    @staticmethod
    def _configuration(row: Mapping[str, Any], prefix: str = "") -> MTConfiguration:
        return MTConfiguration(
            row[f"{prefix}instrument_id"],
            row[f"{prefix}objective_id"],
            row[f"{prefix}channel_key"],
            row[f"{prefix}modality"],
            row[f"{prefix}enhancement"],
            row[f"{prefix}processing"],
        )

    def configurations(self) -> list[MTConfiguration]:
        """Return every configuration with results, sorted by label."""
        rows = self._rows(
            "SELECT DISTINCT instrument_id, objective_id, channel_key, modality, enhancement, "
            "processing FROM sessions"
        )
        return sorted({self._configuration(r) for r in rows}, key=lambda c: c.label)

    def pair_configurations(self) -> list[PairConfiguration]:
        """Return every pair configuration with results, sorted by label."""
        columns = (
            "instrument_id",
            "objective_id",
            "channel_key",
            "modality",
            "enhancement",
            "processing",
        )
        select = ", ".join(
            [f"r.{c} AS r_{c}" for c in columns] + [f"e.{c} AS e_{c}" for c in columns]
        )
        rows = self._rows(
            f"SELECT DISTINCT {select} FROM pairs p "
            "JOIN sessions r ON r.id = p.reference_session_id "
            "JOIN sessions e ON e.id = p.enhanced_session_id"
        )
        found = {
            PairConfiguration(self._configuration(r, "r_"), self._configuration(r, "e_"))
            for r in rows
        }
        return sorted(found, key=lambda c: c.label)

    def exclusions(self, target: str) -> dict[int, str]:
        """Return the current exclusion reason per target id; the latest action wins."""
        state: dict[int, str | None] = {}
        for row in self._db.execute(
            "SELECT target_id, action, reason FROM exclusions WHERE target = ? ORDER BY id",
            (target,),
        ):
            state[int(row[0])] = row[2] if row[1] == "exclude" else None
        return {k: v for k, v in state.items() if v is not None}

    def sessions_of(self, configuration: MTConfiguration) -> list[dict[str, Any]]:
        """Return the sessions of a configuration, oldest first."""
        clauses, params = [], []
        for key, value in configuration.as_dict().items():
            clauses.append(f"{key} IS ?")
            params.append(value)
        return self._rows(
            f"SELECT * FROM sessions WHERE {' AND '.join(clauses)} ORDER BY acquired_utc, id",
            params,
        )

    def pairs_of(self, configuration: PairConfiguration) -> list[dict[str, Any]]:
        """Return the pairs of a pair configuration, oldest first."""
        out = []
        reference = {s["id"] for s in self.sessions_of(configuration.reference)}
        enhanced = {s["id"] for s in self.sessions_of(configuration.enhanced)}
        for row in self._rows("SELECT * FROM pairs ORDER BY acquired_utc, id"):
            if row["reference_session_id"] in reference and row["enhanced_session_id"] in enhanced:
                out.append(row)
        return out

    def points(self, configuration: MTConfiguration, metric: str) -> list[SessionPoint]:
        """Return one metric of every session of a configuration, for control charts."""
        excluded = self.exclusions("session")
        points = []
        for row in self.sessions_of(configuration):
            value = self._db.execute(
                "SELECT value, n FROM field_metrics WHERE session_id = ? AND metric = ?",
                (row["id"], metric),
            ).fetchone()
            reason = excluded.get(row["id"])
            points.append(
                SessionPoint(
                    session_id=row["id"],
                    channel_index=row["channel_index"],
                    acquired_utc=_time(row["acquired_utc"]),
                    date_source=row["date_source"],
                    file_name=row["file_name"],
                    value=None if value is None or value[0] is None else float(value[0]),
                    n_beads=0 if value is None or value[1] is None else int(value[1]),
                    excluded=reason is not None,
                    exclusion_reason=reason,
                )
            )
        return points

    def pair_points(self, configuration: PairConfiguration, metric: str) -> list[SessionPoint]:
        """Return one metric of every pair of a pair configuration, for control charts."""
        excluded = self.exclusions("pair")
        points = []
        for row in self.pairs_of(configuration):
            value = self._db.execute(
                "SELECT value, n FROM pair_metrics WHERE pair_id = ? AND metric = ?",
                (row["id"], metric),
            ).fetchone()
            reason = excluded.get(row["id"])
            name = self.session(row["enhanced_session_id"])["file_name"]
            points.append(
                SessionPoint(
                    session_id=row["id"],
                    channel_index=0,
                    acquired_utc=_time(row["acquired_utc"]),
                    date_source="pair",
                    file_name=name,
                    value=None if value is None or value[0] is None else float(value[0]),
                    n_beads=0 if value is None or value[1] is None else int(value[1]),
                    excluded=reason is not None,
                    exclusion_reason=reason,
                )
            )
        return points

    def events(
        self, configuration: MTConfiguration | PairConfiguration | None = None
    ) -> list[Event]:
        """Return events, oldest first; with a configuration, those that apply to it."""
        events = [
            Event(
                id=r["id"],
                occurred_utc=_time(r["occurred_utc"]),
                instrument_id=r["instrument_id"],
                objective_id=r["objective_id"],
                channel_key=r["channel_key"],
                kind=r["kind"],
                description=r["description"],
                rebaseline=bool(r["rebaseline"]),
                baseline=None if r["baseline_json"] is None else json.loads(r["baseline_json"]),
                created_utc=_time(r["created_utc"]),
                created_by=r["created_by"],
            )
            for r in self._rows("SELECT * FROM events ORDER BY occurred_utc, id")
        ]
        if configuration is None:
            return events
        psf = configuration.to_psf()
        return [e for e in events if e.applies_to(psf)]

    # ------------------------------------------------------------------ history

    def _add_event(
        self,
        db: sqlite3.Connection,
        *,
        occurred: datetime,
        instrument_id: str,
        kind: str,
        description: str,
        user: str,
        objective_id: str | None = None,
        channel_key: str | None = None,
        rebaseline: bool = False,
        baseline: Mapping[str, Any] | None = None,
    ) -> int:
        event_id = self._insert(
            db,
            "events",
            {
                "uuid": str(uuid.uuid4()),
                "occurred_utc": occurred.astimezone(UTC).isoformat(),
                "instrument_id": instrument_id,
                "objective_id": objective_id,
                "channel_key": channel_key,
                "kind": kind,
                "description": description.strip(),
                "rebaseline": int(rebaseline),
                "baseline_json": None if baseline is None else _dumps(dict(baseline)),
                "created_utc": now_utc(),
                "created_by": user,
            },
        )
        self._audit(
            db,
            user,
            "event",
            {
                "event_id": event_id,
                "kind": kind,
                "description": description,
                "instrument_id": instrument_id,
                "objective_id": objective_id,
                "channel_key": channel_key,
                "rebaseline": rebaseline,
                "baseline": baseline,
            },
        )
        return event_id

    def add_event(
        self,
        *,
        occurred: datetime,
        instrument_id: str,
        kind: str,
        description: str,
        objective_id: str | None = None,
        channel_key: str | None = None,
        rebaseline: bool = False,
        baseline: Mapping[str, Any] | None = None,
        user: str | None = None,
    ) -> int:
        """Record an event (TRK-03); with ``rebaseline`` it starts new control limits.

        Raises
        ------
        TrackingError
            If the description is empty, the time has no time zone, or a
            baseline method is given without ``rebaseline``.
        """
        if not description.strip():
            raise TrackingError("an event needs a description")
        if occurred.tzinfo is None:
            raise TrackingError("the event time needs a time zone")
        if baseline is not None and not rebaseline:
            raise TrackingError("a baseline method only applies to a rebaselining event")
        with self._transaction() as db:
            return self._add_event(
                db,
                occurred=occurred,
                instrument_id=instrument_id,
                kind=kind,
                description=description,
                user=user_name(user),
                objective_id=objective_id,
                channel_key=channel_key,
                rebaseline=rebaseline,
                baseline=baseline,
            )

    def set_excluded(
        self, target: str, target_id: int, excluded: bool, reason: str, user: str | None = None
    ) -> None:
        """Exclude a session or pair from statistics, or include it again (TRK-03).

        Raises
        ------
        TrackingError
            If the target does not exist or no reason is given.
        """
        if not reason.strip():
            raise TrackingError("a reason is required")
        if target == "session":
            self.session(target_id)
        elif target == "pair":
            self.pair(target_id)
        else:
            raise TrackingError(f"cannot exclude a {target!r}; use session or pair")
        who = user_name(user)
        action = "exclude" if excluded else "include"
        with self._transaction() as db:
            self._insert(
                db,
                "exclusions",
                {
                    "target": target,
                    "target_id": target_id,
                    "action": action,
                    "reason": reason.strip(),
                    "created_utc": now_utc(),
                    "created_by": who,
                },
            )
            self._audit(db, who, action, {"target": target, "id": target_id, "reason": reason})

    # ------------------------------------------------------------------ approvals

    def approve(
        self,
        report: str | Path,
        *,
        approved: bool,
        meaning: str,
        comment: str = "",
        user: str | None = None,
        target: str | None = None,
        target_id: int | None = None,
    ) -> dict[str, Any]:
        """Record a reviewer's signature on a report file (QA-02).

        The signature is tied to the report's SHA-256, so a later change to
        the file shows in :meth:`approvals_for`. Approvals are append-only; a
        second review of the same report, or of a re-issued report for the
        same session or pair, gets the next revision number.

        Raises
        ------
        TrackingError
            If the meaning is empty, the report does not exist, or the
            session or pair does not exist.
        """
        path = Path(report)
        if not meaning.strip():
            raise TrackingError("an approval needs the meaning of the signature")
        if not path.is_file():
            raise TrackingError(f"no report file {path}")
        if (target is None) != (target_id is None):
            raise TrackingError("give both the target (session or pair) and its id, or neither")
        if target == "session":
            self.session(int(target_id))  # type: ignore[arg-type]
        elif target == "pair":
            self.pair(int(target_id))  # type: ignore[arg-type]
        elif target is not None:
            raise TrackingError(f"cannot approve a report for a {target!r}; use session or pair")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        who = user_name(user)
        with self._transaction() as db:
            if target is not None:
                (count,) = db.execute(
                    "SELECT COUNT(*) FROM approvals WHERE target = ? AND target_id = ?",
                    (target, target_id),
                ).fetchone()
            else:
                (count,) = db.execute(
                    "SELECT COUNT(*) FROM approvals WHERE report_name = ?", (path.name,)
                ).fetchone()
            record: dict[str, Any] = {
                "utc": now_utc(),
                "user": who,
                "host": socket.gethostname(),
                "target": target,
                "target_id": target_id,
                "report_name": path.name,
                "report_sha256": digest,
                "decision": "approved" if approved else "rejected",
                "meaning": meaning.strip(),
                "comment": comment.strip(),
                "revision": int(count) + 1,
            }
            record = {"id": self._insert(db, "approvals", record), **record}
            self._audit(db, who, f"report {record['decision']}", record)
        return record

    def approvals(self) -> list[dict[str, Any]]:
        """Return every approval, oldest first."""
        return self._rows("SELECT * FROM approvals ORDER BY id")

    def approvals_for(self, report: str | Path) -> list[dict[str, Any]]:
        """Return the approvals that match a report file's current content."""
        digest = hashlib.sha256(Path(report).read_bytes()).hexdigest()
        return [a for a in self.approvals() if a["report_sha256"] == digest]

    # ------------------------------------------------------------------ audit

    def audit_log(
        self, since: datetime | None = None, until: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Return audit entries, oldest first, in a period; bounds inclusive (QA-06)."""
        entries = []
        for row in self._rows("SELECT * FROM audit_log ORDER BY id"):
            moment = _time(row["utc"])
            if (since is None or moment >= since) and (until is None or moment <= until):
                entries.append({**row, "details": json.loads(row.pop("details_json"))})
        return entries

    def export_audit_csv(
        self, path: str | Path, since: datetime | None = None, until: datetime | None = None
    ) -> int:
        """Write audit entries of a period to CSV; return the number written (QA-06)."""
        entries = self.audit_log(since, until)
        with Path(path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(["id", "utc", "user", "host", "action", "details"])
            for e in entries:
                writer.writerow(
                    [e["id"], e["utc"], e["user"], e["host"], e["action"], _dumps(e["details"])]
                )
        return len(entries)

    # ------------------------------------------------------------------ export

    def export_csv(self, path: str | Path) -> int:
        """Write every session's and pair's metrics as a long CSV table (TRK-06)."""
        excluded = {"session": self.exclusions("session"), "pair": self.exclusions("pair")}
        header = (
            "kind",
            "id",
            "acquired_utc",
            "configuration",
            "instrument_id",
            "objective_id",
            "channel_key",
            "modality",
            "enhancement",
            "processing",
            "file_name",
            "series_index",
            "status",
            "spec_status",
            "metric",
            "value",
            "ci_low",
            "ci_high",
            "n",
            "excluded",
            "exclusion_reason",
            *LIGHT_SETTINGS,
        )
        count = 0
        with Path(path).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            for s in self._rows("SELECT * FROM sessions ORDER BY acquired_utc, id"):
                c = self._configuration(s)
                reason = excluded["session"].get(s["id"])
                light = light_values(json.loads(s["inputs_json"]))
                for metric, v in sorted(self.session_metrics(s["id"]).items()):
                    writer.writerow(
                        [
                            "session",
                            s["id"],
                            s["acquired_utc"],
                            c.label,
                            *c.as_dict().values(),
                            s["file_name"],
                            s["series_index"],
                            s["status"],
                            s["spec_status"],
                            metric,
                            v.value,
                            v.ci_low,
                            v.ci_high,
                            v.n,
                            reason is not None,
                            reason or "",
                            *light,
                        ]
                    )
                    count += 1
            for p in self._rows("SELECT * FROM pairs ORDER BY acquired_utc, id"):
                r = self.session(p["reference_session_id"])
                e = self.session(p["enhanced_session_id"])
                pc = PairConfiguration(self._configuration(r), self._configuration(e))
                reason = excluded["pair"].get(p["id"])
                sides = zip(
                    *(light_values(json.loads(side["inputs_json"])) for side in (r, e)),
                    strict=True,
                )
                light = tuple(
                    None if a is None and b is None else f"{_text(a)} | {_text(b)}"
                    for a, b in sides
                )
                for metric, v in sorted(self.pair_metric_values(p["id"]).items()):
                    writer.writerow(
                        [
                            "pair",
                            p["id"],
                            p["acquired_utc"],
                            pc.label,
                            *self._configuration(r).as_dict().values(),
                            f"{r['file_name']} | {e['file_name']}",
                            f"{r['series_index']} | {e['series_index']}",
                            p["status"],
                            p["spec_status"],
                            metric,
                            v.value,
                            v.ci_low,
                            v.ci_high,
                            v.n,
                            reason is not None,
                            reason or "",
                            *light,
                        ]
                    )
                    count += 1
        return count

    def backup(self, path: str | Path) -> str:
        """Copy the database to a new file and verify the copy; return its SHA-256 (TRK-06).

        Raises
        ------
        TrackingError
            If ``path`` exists or the copy does not verify.
        """
        target = Path(path)
        if target.exists():
            raise TrackingError(f"{target} exists; choose a new file for the backup")
        destination = sqlite3.connect(target)
        try:
            self._db.backup(destination)
            (check,) = destination.execute("PRAGMA integrity_check").fetchone()
            counts = [
                destination.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in schema.APPEND_ONLY_TABLES
            ]
        finally:
            destination.close()
        expected = [
            self._db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in schema.APPEND_ONLY_TABLES
        ]
        if check != "ok" or counts != expected:
            raise TrackingError(f"the backup {target} does not verify ({check})")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        with self._transaction() as db:
            self._audit(db, user_name(), "backup", {"file": target.name, "sha256": digest})
        return digest

    # ------------------------------------------------------------------ merge

    def merge(
        self, other: str | Path, *, dry_run: bool = False, user: str | None = None
    ) -> dict[str, int]:
        """Copy sessions, pairs, events, exclusions, and approvals of another database (TRK-06).

        Rows are matched by UUID (sessions, pairs, events) or by their content
        (exclusions, approvals), so merging twice copies nothing new. Returns
        the number of rows copied (or that would be copied) per table.

        Raises
        ------
        TrackingError
            If the other file is this database.
        """
        source_path = Path(other)
        if source_path.resolve() == self.path.resolve():
            raise TrackingError("cannot merge a database into itself")
        source = ResultsStore(source_path, allow_network=True, create=False)
        counts = {"sessions": 0, "pairs": 0, "events": 0, "exclusions": 0, "approvals": 0}
        try:
            known_sessions = {
                r[0]: r[1] for r in self._db.execute("SELECT uuid, id FROM sessions")
            }
            known_pairs = {r[0]: r[1] for r in self._db.execute("SELECT uuid, id FROM pairs")}
            known_events = {r[0] for r in self._db.execute("SELECT uuid FROM events")}
            session_map: dict[int, int] = {}
            pair_map: dict[int, int] = {}
            with self._transaction() as db:
                for row in source._rows("SELECT * FROM sessions ORDER BY id"):
                    old = row.pop("id")
                    if row["uuid"] in known_sessions:
                        session_map[old] = known_sessions[row["uuid"]]
                        continue
                    counts["sessions"] += 1
                    if dry_run:
                        continue
                    new = self._insert(db, "sessions", row)
                    session_map[old] = new
                    for table in ("field_metrics", "segments"):
                        for item in source._rows(
                            f"SELECT * FROM {table} WHERE session_id = ?", (old,)
                        ):
                            item.pop("id", None)
                            self._insert(db, table, {**item, "session_id": new})
                for row in source._rows("SELECT * FROM pairs ORDER BY id"):
                    old = row.pop("id")
                    if row["uuid"] in known_pairs:
                        pair_map[old] = known_pairs[row["uuid"]]
                        continue
                    counts["pairs"] += 1
                    if dry_run:
                        continue
                    row["reference_session_id"] = session_map[row["reference_session_id"]]
                    row["enhanced_session_id"] = session_map[row["enhanced_session_id"]]
                    new = self._insert(db, "pairs", row)
                    pair_map[old] = new
                    for item in source._rows(
                        "SELECT * FROM pair_metrics WHERE pair_id = ?", (old,)
                    ):
                        item.pop("id", None)
                        self._insert(db, "pair_metrics", {**item, "pair_id": new})
                for row in source._rows("SELECT * FROM events ORDER BY id"):
                    row.pop("id")
                    if row["uuid"] in known_events:
                        continue
                    counts["events"] += 1
                    if not dry_run:
                        self._insert(db, "events", row)
                maps = {"session": session_map, "pair": pair_map}
                existing = {
                    tuple(r)
                    for r in self._db.execute(
                        "SELECT target, target_id, action, reason, created_utc, created_by "
                        "FROM exclusions"
                    )
                }
                for row in source._rows("SELECT * FROM exclusions ORDER BY id"):
                    row.pop("id")
                    target_id = maps[row["target"]].get(row["target_id"])
                    if target_id is None:
                        continue
                    row["target_id"] = target_id
                    key = tuple(
                        row[k]
                        for k in (
                            "target",
                            "target_id",
                            "action",
                            "reason",
                            "created_utc",
                            "created_by",
                        )
                    )
                    if key in existing:
                        continue
                    counts["exclusions"] += 1
                    if not dry_run:
                        self._insert(db, "exclusions", row)
                approved = {
                    (r[0], r[1], r[2])
                    for r in self._db.execute("SELECT report_sha256, utc, user FROM approvals")
                }
                for row in source._rows("SELECT * FROM approvals ORDER BY id"):
                    row.pop("id")
                    if (row["report_sha256"], row["utc"], row["user"]) in approved:
                        continue
                    if row["target_id"] is not None and row["target"] in maps:
                        row["target_id"] = maps[row["target"]].get(row["target_id"])
                    counts["approvals"] += 1
                    if not dry_run:
                        self._insert(db, "approvals", row)
                if not dry_run:
                    self._audit(
                        db, user_name(user), "merge", {"source": source_path.name, **counts}
                    )
        finally:
            source.close()
        return counts


__all__ = [
    "SLIDE_EVENT",
    "FieldRecord",
    "MTConfiguration",
    "PairConfiguration",
    "PairRecord",
    "Recorded",
    "ResultsStore",
    "SegmentRow",
    "TrackingError",
    "is_network_path",
    "now_utc",
    "user_name",
]
