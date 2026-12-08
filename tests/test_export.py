"""Tests for CSV and JSON export (REP-04, NFR-04)."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np
import pytest

from microtubulewidget.analysis import FieldResult, analyze_volume
from microtubulewidget.export import (
    FIELD_COLUMNS,
    SEGMENT_COLUMNS,
    STATION_COLUMNS,
    write_outputs,
)
from microtubulewidget.synthetic import make_microtubule_field
from microtubulewidget.theory import expected_width_um


@pytest.fixture(scope="module")
def result() -> FieldResult:
    field = make_microtubule_field(np.random.default_rng(2), n_single=8, n_bundles=1)
    return analyze_volume(
        field.data, field.voxel_size_um, expected_width_um(*field.optics.fwhm_um[:2])
    )


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@pytest.mark.req("REP-04")
def test_tables_hold_every_segment_and_station(result: FieldResult, tmp_path: Path) -> None:
    written = write_outputs(result, tmp_path, "field", inputs={"file": "x.tif"})
    assert [p.name for p in written] == [
        "field_segments.csv",
        "field_stations.csv",
        "field_field.csv",
        "field_centrelines.csv",
        "field_profiles.csv",
        "field_run.json",
    ]
    segments = read(tmp_path / "field_segments.csv")
    assert list(segments[0]) == list(SEGMENT_COLUMNS)
    assert len(segments) == len(result.segments)
    for row, segment in zip(segments, result.segments, strict=True):
        assert row["status"] == segment.status
        width = segment.measurement.lateral_fwhm_nm
        if math.isnan(width):
            assert row["lateral_fwhm_nm"] == ""
        else:
            assert float(row["lateral_fwhm_nm"]) == width  # full precision
    stations = read(tmp_path / "field_stations.csv")
    assert list(stations[0]) == list(STATION_COLUMNS)
    assert len(stations) == sum(len(s.measurement.stations) for s in result.segments)
    field = read(tmp_path / "field_field.csv")
    assert list(field[0]) == list(FIELD_COLUMNS)
    assert [r["quantity"] for r in field] == ["lateral", "axial"]
    assert field[0]["status"] == result.status
    centrelines = read(tmp_path / "field_centrelines.csv")
    assert {int(r["segment"]) for r in centrelines} == {s.index for s in result.segments}
    record = json.loads((tmp_path / "field_run.json").read_text(encoding="utf-8"))
    assert record["inputs"] == {"file": "x.tif"}
    assert record["counts"] == result.counts()
    assert record["settings"] == result.settings.to_dict()
    assert record["software"]["microtubulewidget"]


@pytest.mark.req("NFR-04", "REP-04")
def test_outputs_are_reproducible_and_not_overwritten(result: FieldResult, tmp_path: Path) -> None:
    first = write_outputs(result, tmp_path / "a", "f")
    second = write_outputs(result, tmp_path / "b", "f")
    for a, b in zip(first, second, strict=True):
        assert a.read_bytes() == b.read_bytes()
    with pytest.raises(FileExistsError, match="overwrite"):
        write_outputs(result, tmp_path / "a", "f")
    assert write_outputs(result, tmp_path / "a", "f", overwrite=True)
