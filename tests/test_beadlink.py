"""Tests for the read-only PSFWidget bead link (THE-03)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import tifffile
from psfwidget import synthetic
from psfwidget.analysis import analyze_stack
from psfwidget.io import (
    AcquisitionMetadata,
    ChannelMetadata,
    Modality,
    Sourced,
    parse_assignments,
    read_stack,
)
from psfwidget.tracking.store import ResultsDatabase

from microtubulewidget.beadlink import (
    BeadLinkError,
    CellConfiguration,
    cell_configuration,
    find_bead_reference,
    modality_label,
    snapshot,
)
from microtubulewidget.theory import convolved_fwhm_nm

T0 = datetime(2026, 11, 2, 9, tzinfo=UTC)
BEAD_OPTICS = [
    "numerical_aperture=1.4",
    "immersion_ri=1.518",
    "modality=confocal",
    "channel.0.emission_nm=515",
    "channel.0.excitation_nm=488",
    "channel.0.pinhole_airy=1.0",
    "channel.0.preset_id=green",
    "objective_id=63x",
    "instrument_id=scope",
]
CELL = CellConfiguration("scope", "63x", "green", "confocal")


def make_bead_database(folder: Path) -> Path:
    """Write a PSFWidget database with bead sessions on days 0, 10 (wider), and 60."""
    spec = synthetic.FieldSpec(
        shape=(25, 96, 96),
        voxel_size_um=(0.15, 0.05, 0.05),
        background_photons=20,
        offset=100,
        read_noise=2,
        bit_depth=12,
    )
    path = folder / "qc.sqlite"
    db = ResultsDatabase(path)
    rng = np.random.default_rng(7)
    for i, (day, lateral) in enumerate(((0, 0.22), (10, 0.26), (60, 0.22))):
        field = synthetic.make_bead_field(
            spec, 3, (0.6, lateral, lateral), 4e4, rng, margin_fwhm=2.0, min_separation_fwhm=4.5
        )
        tif = folder / f"beads{i}.tif"
        tifffile.imwrite(
            tif,
            field.data,
            imagej=True,
            resolution=(20, 20),
            metadata={"axes": "ZYX", "spacing": 0.15, "unit": "um"},
        )
        values = [*BEAD_OPTICS, f"acquired_utc={(T0 + timedelta(days=day)).isoformat()}"]
        stack = read_stack(tif, overrides=parse_assignments(values))
        db.record(analyze_stack(stack))
    db.close()
    return path


@pytest.fixture(scope="module")
def database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_bead_database(tmp_path_factory.mktemp("beads"))


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.req("THE-03")
def test_closest_session_in_window(database: Path) -> None:
    before = (_digest(database), database.stat().st_mtime_ns)
    reference, notes = find_bead_reference(database, CELL, T0 + timedelta(days=8))
    assert notes == []
    assert reference is not None
    assert reference.days_apart == pytest.approx(2.0)
    assert reference.acquired_utc == T0 + timedelta(days=10)
    assert reference.lateral_um == pytest.approx(0.26, rel=0.08)
    assert reference.axial_um == pytest.approx(0.6, rel=0.08)
    assert reference.n_beads >= 1
    assert reference.configuration == "scope / 63x / green / confocal"
    predicted = reference.prediction
    assert predicted.lateral_nm == pytest.approx(convolved_fwhm_nm(1000 * reference.lateral_um))
    assert "bead" in predicted.model
    assert reference.as_dict()["file"] == "beads1.tif"
    # Read-only: the database file is unchanged.
    assert (_digest(database), database.stat().st_mtime_ns) == before
    earlier, _ = find_bead_reference(database, CELL, T0 + timedelta(days=3))
    assert earlier is not None
    assert earlier.session_id != reference.session_id


@pytest.mark.req("THE-03")
def test_no_match(database: Path) -> None:
    far, notes = find_bead_reference(database, CELL, T0 + timedelta(days=200))
    assert far is None
    assert "beyond the 30-day window" in notes[0]
    wide, _ = find_bead_reference(database, CELL, T0 + timedelta(days=200), window_days=365)
    assert wide is not None
    assert wide.acquired_utc == T0 + timedelta(days=60)
    for other in (
        CellConfiguration("scope", "63x", "green", "confocal (Airyscan)"),
        CellConfiguration("scope", "63x", "orange", "confocal"),
        CellConfiguration("other", "63x", "green", "confocal"),
    ):
        none, notes = find_bead_reference(database, other, T0)
        assert none is None
        assert "no bead results" in notes[0]
    latest, notes = find_bead_reference(database, CELL, None)
    assert latest is not None
    assert latest.acquired_utc == T0 + timedelta(days=60)
    assert latest.days_apart is None
    assert "latest bead session" in notes[0]
    naive, _ = find_bead_reference(database, CELL, (T0 + timedelta(days=1)).replace(tzinfo=None))
    assert naive is not None
    assert naive.acquired_utc == T0


@pytest.mark.req("THE-03")
def test_read_only_file_and_errors(database: Path, tmp_path: Path) -> None:
    locked = tmp_path / "locked.sqlite"
    locked.write_bytes(database.read_bytes())
    os.chmod(locked, stat.S_IREAD)
    try:
        reference, _ = find_bead_reference(locked, CELL, T0)
        assert reference is not None
    finally:
        os.chmod(locked, stat.S_IREAD | stat.S_IWRITE)
    with pytest.raises(BeadLinkError, match="not found"):
        find_bead_reference(tmp_path / "missing.sqlite", CELL, T0)
    junk = tmp_path / "junk.sqlite"
    junk.write_bytes(b"not a database" * 100)
    with pytest.raises(BeadLinkError, match="not a readable database"):
        snapshot(junk, tmp_path)
    other = tmp_path / "other.sqlite"
    with sqlite3.connect(other) as connection:
        connection.execute("CREATE TABLE t (x)")
    connection.close()
    with pytest.raises(BeadLinkError, match="not a PSFWidget results database"):
        find_bead_reference(other, CELL, T0)


@pytest.mark.req("THE-03")
def test_cell_configuration() -> None:
    def metadata(**channel: object) -> AcquisitionMetadata:
        return AcquisitionMetadata(
            instrument_id=Sourced("scope"),
            objective_id=Sourced("63x"),
            modality=Sourced(Modality.CONFOCAL),
            resolution_enhancement=Sourced("Airyscan"),
            channels=(ChannelMetadata(0, **channel),),  # type: ignore[arg-type]
        )

    found = cell_configuration(metadata(preset_id=Sourced("green")), 0)
    assert found == CellConfiguration("scope", "63x", "green", "confocal (Airyscan)")
    assert cell_configuration(metadata(name=Sourced("EGFP")), 0).channel_key == "EGFP"  # type: ignore[union-attr]
    keyed = cell_configuration(metadata(excitation_nm=Sourced(488.0)), 0)
    assert keyed is not None
    assert keyed.channel_key == "ex488-em?"
    assert cell_configuration(AcquisitionMetadata(channels=(ChannelMetadata(0),)), 0) is None
    assert modality_label(None, "x") is None
    assert modality_label("confocal", None) == "confocal"
