"""Bead results from a PSFWidget database, read-only (THE-03).

The bead session of the same instrument, objective, channel, and modality
closest in time to the cell image (within a window, default 30 days) gives
the measured PSF: the median bead FWHM laterally (x and y averaged) and
axially. The width a microtubule should have with that PSF is the bead LSF
(a Gaussian of the bead FWHM) convolved with the labelled tube.

PSFWidget's ``ResultsDatabase`` opens its file read-write and may migrate the
schema. So the database is never opened directly: a snapshot is copied from
a read-only SQLite connection (``mode=ro``) into a temporary file, and that
copy is opened and queried. The facility's database is not written, locked
for writing, or migrated (PSFWIDGET_API.md, upstream request 1).
"""

from __future__ import annotations

import math
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from microtubulewidget.theory import TubeModel
from microtubulewidget.theory.predict import Prediction, gaussian_prediction

DEFAULT_WINDOW_DAYS = 30.0
METRICS = ("fwhm_x_um", "fwhm_y_um", "fwhm_z_um")


class BeadLinkError(ValueError):
    """The PSFWidget database cannot be read."""


@dataclass(frozen=True)
class BeadReference:
    """The bead session used for a cell image, and the width it predicts."""

    session_id: int
    configuration: str
    file_name: str
    acquired_utc: datetime
    days_apart: float | None
    """Days between the bead and the cell image; ``None`` when the cell's date is unknown."""
    lateral_um: float
    axial_um: float
    n_beads: int
    prediction: Prediction

    def as_dict(self) -> dict[str, Any]:
        """Plain data for the run record."""
        return {
            "session_id": self.session_id,
            "configuration": self.configuration,
            "file": self.file_name,
            "acquired_utc": self.acquired_utc.isoformat(),
            "days_apart": self.days_apart,
            "bead_lateral_nm": 1000.0 * self.lateral_um,
            "bead_axial_nm": 1000.0 * self.axial_um,
            "n_beads": self.n_beads,
            "predicted_lateral_nm": self.prediction.lateral_nm,
            "predicted_axial_nm": self.prediction.axial_nm,
            "model": self.prediction.model,
        }


@dataclass(frozen=True)
class CellConfiguration:
    """What a cell image is compared under: as PSFWidget files bead results (TRK-02)."""

    instrument_id: str
    objective_id: str | None
    channel_key: str
    modality: str | None
    """PSFWidget's label: the modality, with the enhancement in brackets if any."""


def modality_label(modality: str | None, enhancement: str | None) -> str | None:
    """Return the modality as PSFWidget labels configurations, e.g. ``confocal (Airyscan)``."""
    if modality is None:
        return None
    return f"{modality} ({enhancement})" if enhancement else modality


def cell_configuration(metadata: Any, channel: int) -> CellConfiguration | None:
    """Return the configuration of a channel of a stack, or ``None`` without an instrument."""
    if metadata.instrument_id is None:
        return None
    meta = metadata.channels[channel]

    def value(item: Any) -> Any:
        return None if item is None else getattr(item.value, "value", item.value)

    if meta.preset_id is not None:
        key = str(meta.preset_id.value)
    elif meta.name is not None:
        key = str(meta.name.value)
    else:
        excitation = "?" if meta.excitation_nm is None else f"{meta.excitation_nm.value:g}"
        emission = "?" if meta.emission_nm is None else f"{meta.emission_nm.value:g}"
        key = f"ex{excitation}-em{emission}"
    return CellConfiguration(
        instrument_id=str(metadata.instrument_id.value),
        objective_id=value(metadata.objective_id),
        channel_key=key,
        modality=modality_label(value(metadata.modality), value(metadata.resolution_enhancement)),
    )


def snapshot(path: str | Path, folder: str | Path) -> Path:
    """Copy a database through a read-only connection into ``folder``; return the copy.

    Raises
    ------
    BeadLinkError
        If the file does not exist or is not an SQLite database.
    """
    source = Path(path)
    if not source.is_file():
        raise BeadLinkError(f"PSFWidget database not found: {source}")
    target = Path(folder) / "psfwidget-snapshot.sqlite"
    try:
        reader = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        try:
            writer = sqlite3.connect(target)
            try:
                reader.backup(writer)
            finally:
                writer.close()
        finally:
            reader.close()
    except sqlite3.DatabaseError as exc:
        raise BeadLinkError(f"{source.name} is not a readable database: {exc}") from exc
    return target


def find_bead_reference(
    database: str | Path,
    configuration: CellConfiguration,
    acquired_utc: datetime | None,
    *,
    window_days: float = DEFAULT_WINDOW_DAYS,
    tube: TubeModel | None = None,
) -> tuple[BeadReference | None, list[str]]:
    """Find the bead session for a cell image (THE-03).

    Returns the reference, or ``None`` with the reason in the notes.

    Raises
    ------
    BeadLinkError
        If the database cannot be read.
    """
    from psfwidget.tracking.schema import SchemaError
    from psfwidget.tracking.store import ResultsDatabase, configurations_matching

    notes: list[str] = []
    with tempfile.TemporaryDirectory(prefix="mtwidget-") as folder:
        copy = snapshot(database, folder)
        try:
            db = ResultsDatabase(copy)
        except (SchemaError, sqlite3.DatabaseError) as exc:
            raise BeadLinkError(f"{Path(database).name}: {exc}") from exc
        try:
            candidates = [
                c
                for c in configurations_matching(
                    db.configurations(),
                    instrument=configuration.instrument_id,
                    objective=configuration.objective_id,
                    channel=configuration.channel_key,
                )
                if c.modality == configuration.modality
            ]
            if not candidates:
                notes.append(
                    "no bead results for "
                    f"{configuration.instrument_id} / {configuration.objective_id} / "
                    f"{configuration.channel_key} / {configuration.modality} (THE-03)"
                )
                return None, notes
            series = {metric: db.points(candidates[0], metric) for metric in METRICS}
            label = candidates[0].label
        finally:
            db.close()

    by_session: dict[int, dict[str, Any]] = {}
    for metric, points in series.items():
        for point in points:
            if point.excluded or point.value is None:
                continue
            entry = by_session.setdefault(
                point.session_id,
                {"acquired": point.acquired_utc, "file": point.file_name, "n": point.n_beads},
            )
            entry[metric] = point.value
    usable = {k: v for k, v in by_session.items() if all(m in v for m in METRICS)}
    if not usable:
        notes.append(f"no usable bead session for {label} (THE-03)")
        return None, notes

    def days(entry: dict[str, Any]) -> float | None:
        if acquired_utc is None:
            return None
        when = acquired_utc if acquired_utc.tzinfo else acquired_utc.replace(tzinfo=UTC)
        return float(abs((entry["acquired"] - when).total_seconds())) / 86400.0

    if acquired_utc is None:
        session_id = max(usable, key=lambda k: (usable[k]["acquired"], k))
        notes.append("the cell image has no acquisition date: the latest bead session is used")
    else:
        session_id = min(usable, key=lambda k: (days(usable[k]), -k))
        apart = days(usable[session_id])
        assert apart is not None
        if apart > window_days:
            notes.append(
                f"the closest bead session ({label}) is {apart:.0f} days from the cell image, "
                f"beyond the {window_days:g}-day window (THE-03)"
            )
            return None, notes
    entry = usable[session_id]
    lateral = 0.5 * (entry["fwhm_x_um"] + entry["fwhm_y_um"])
    axial = entry["fwhm_z_um"]
    if not (math.isfinite(lateral) and math.isfinite(axial)) or lateral <= 0 or axial <= 0:
        notes.append(f"bead session {session_id} has no valid widths (THE-03)")
        return None, notes
    prediction = gaussian_prediction(axial, lateral, tube, model="bead FWHM (Gaussian LSF) ⊗ tube")
    return (
        BeadReference(
            session_id=session_id,
            configuration=label,
            file_name=entry["file"],
            acquired_utc=entry["acquired"],
            days_apart=days(entry),
            lateral_um=lateral,
            axial_um=axial,
            n_beads=int(entry["n"]),
            prediction=prediction,
        ),
        notes,
    )


__all__ = [
    "DEFAULT_WINDOW_DAYS",
    "BeadLinkError",
    "BeadReference",
    "CellConfiguration",
    "cell_configuration",
    "find_bead_reference",
    "modality_label",
    "snapshot",
]
