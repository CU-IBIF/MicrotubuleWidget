"""The state behind the tracking widget, without any Qt (UI-03, TRK-03 … TRK-05).

Configurations (fields and pairs) of a results database with the state of
their latest result, the control series of a metric, and the changes the
widget makes: exclusions and events, all through the append-only database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from microtubulewidget.tracking.metrics import FIELD_METRICS, PAIR_METRICS

SEVERITY_TEXT = {"rejection": "FAIL", "warning": "WARNING", "ok": "OK", "none": "no limits yet"}
SEVERITY_ORDER = {"none": 0, "ok": 1, "warning": 2, "rejection": 3}
HOVER_PIXELS = 8.0


@dataclass(frozen=True)
class Tracked:
    """A field or pair configuration with the worst state of its latest result."""

    configuration: Any
    kind: str
    """``field`` or ``pair``."""
    count: int
    severity: str

    @property
    def label(self) -> str:
        """Text for the list of configurations."""
        what = "sessions" if self.kind == "field" else "pairs"
        prefix = "" if self.kind == "field" else "pair: "
        return (
            f"{prefix}{self.configuration.label}  ·  {self.count} {what}  ·  "
            f"{SEVERITY_TEXT[self.severity]}"
        )


def describe_point(point: Any, metric: str, kind: str = "field") -> str:
    """Return a few lines describing one result on a chart."""
    from psfwidget.tracking.chart import metric_label

    session = point.session
    what = "Session" if kind == "field" else "Pair"
    lines = [
        f"{what} {session.session_id}: {session.file_name}",
        f"{session.acquired_utc:%Y-%m-%d %H:%M} UTC ({session.date_source} date)",
        f"{metric_label(metric)}: {session.value:.4g}"
        + ("" if point.z is None else f"  (z {point.z:+.2f})"),
        SEVERITY_TEXT[point.severity]
        + (
            f": {', '.join(sorted(r.value for r in point.violations))}" if point.violations else ""
        ),
    ]
    if session.excluded:
        lines.append(f"Excluded: {session.exclusion_reason}")
    return "\n".join(lines)


def nearest_point(axes: Any, points: list[Any], x_pixel: float, y_pixel: float) -> Any:
    """Return the plotted point within :data:`HOVER_PIXELS` of a display position."""
    from matplotlib.dates import date2num

    best, distance = None, HOVER_PIXELS
    for point in points:
        x, y = axes.transData.transform(
            (date2num(point.session.acquired_utc), point.session.value)  # type: ignore[no-untyped-call]
        )
        found = float(((x - x_pixel) ** 2 + (y - y_pixel) ** 2) ** 0.5)
        if found <= distance:
            best, distance = point, found
    return best


class TrackingSession:
    """A results database seen through a microtubule profile's tracking settings."""

    def __init__(self) -> None:
        self.database: Path | None = None
        self.profile: Any = None
        self.tracked: list[Tracked] = []

    def settings(self) -> Any:
        """PSFWidget tracking settings of the profile (defaults without one)."""
        from microtubulewidget.tracking.control import tracking_settings

        return tracking_settings(self.profile)

    def metrics(self, kind: str) -> list[str]:
        """Tracked metrics of a kind of configuration."""
        from microtubulewidget.tracking.control import PAIR_TRACKED_BY_DEFAULT

        chosen = self.settings().metrics
        if kind == "field":
            return [m for m in chosen if m in FIELD_METRICS]
        return [m for m in chosen if m in PAIR_METRICS] or list(PAIR_TRACKED_BY_DEFAULT)

    def load(self, database: str | Path, profile: str | Path | None = None) -> list[Tracked]:
        """Read the configurations of a database and the state of each.

        Raises
        ------
        microtubulewidget.tracking.store.TrackingError
            If there is no database.
        """
        from microtubulewidget.profiles import load_microtubule_profile
        from microtubulewidget.tracking.store import ResultsStore

        self.profile = None if not profile else load_microtubule_profile(profile)
        self.database = Path(database)
        tracked = []
        with ResultsStore(self.database, create=False) as store:
            for c in store.configurations():
                tracked.append(
                    Tracked(c, "field", len(store.sessions_of(c)), self._worst(store, c, "field"))
                )
            for p in store.pair_configurations():
                tracked.append(
                    Tracked(p, "pair", len(store.pairs_of(p)), self._worst(store, p, "pair"))
                )
        self.tracked = tracked
        return tracked

    def _worst(self, store: Any, configuration: Any, kind: str) -> str:
        worst = "none"
        for metric in self.metrics(kind):
            latest = self._series(store, configuration, kind, metric).latest
            if latest is not None and SEVERITY_ORDER[latest.severity] > SEVERITY_ORDER[worst]:
                worst = latest.severity
        return worst

    def _series(self, store: Any, configuration: Any, kind: str, metric: str) -> Any:
        from microtubulewidget.tracking.control import field_series, pair_series

        spec = self.profile.spec if self.profile else None
        series_of = field_series if kind == "field" else pair_series
        return series_of(store, configuration, metric, self.settings(), spec)

    def series(self, index: int, metric: str) -> Any:
        """Control series of one metric of the configuration at ``index`` (TRK-03)."""
        from microtubulewidget.tracking.store import ResultsStore

        item = self.tracked[index]
        with ResultsStore(self._database(), create=False) as store:
            return self._series(store, item.configuration, item.kind, metric)

    def set_excluded(
        self, index: int, result_id: int, excluded: bool, reason: str, user: str
    ) -> None:
        """Exclude a result from (or include it again in) the control limits (TRK-05)."""
        from microtubulewidget.tracking.store import ResultsStore, TrackingError

        if not reason.strip() or not user.strip():
            raise TrackingError("give a reason and your name")
        target = "session" if self.tracked[index].kind == "field" else "pair"
        with ResultsStore(self._database(), create=False) as store:
            store.set_excluded(target, result_id, excluded, reason, user=user)

    def add_event(
        self,
        index: int,
        kind: str,
        description: str,
        user: str,
        *,
        rebaseline: bool = False,
        occurred: datetime | None = None,
    ) -> int:
        """Record an event for the instrument of a configuration (TRK-03, TRK-04)."""
        from microtubulewidget.tracking.store import ResultsStore, TrackingError

        if not user.strip():
            raise TrackingError("give your name")
        item = self.tracked[index]
        configuration = item.configuration
        if item.kind == "pair":
            configuration = configuration.reference
        with ResultsStore(self._database(), create=False) as store:
            return store.add_event(
                occurred=occurred or datetime.now(UTC).replace(microsecond=0),
                instrument_id=configuration.instrument_id,
                kind=kind,
                description=description,
                rebaseline=rebaseline,
                user=user,
            )

    def _database(self) -> Path:
        if self.database is None:
            raise ValueError("load a database first")
        return self.database


__all__ = [
    "SEVERITY_TEXT",
    "Tracked",
    "TrackingSession",
    "describe_point",
    "nearest_point",
]
