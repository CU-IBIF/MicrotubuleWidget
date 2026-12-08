"""Tests for the command line (AUT-01): info and analyze."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest
import tifffile

from microtubulewidget.cli import (
    EXIT_ERROR,
    EXIT_NOT_READY,
    EXIT_OK,
    main,
    parse_expected,
    parse_settings,
)
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.synthetic import make_microtubule_field
from test_beadlink import make_bead_database
from test_profiles import INSTRUMENT, PROFILE

METADATA = [
    "--set",
    "numerical_aperture=1.4",
    "--set",
    "immersion_ri=1.518",
    "--set",
    "modality=confocal",
    "--set",
    "channel.0.excitation_nm=488",
    "--set",
    "channel.0.emission_nm=515",
    "--set",
    "channel.0.pinhole_airy=1",
]


@pytest.fixture(scope="module")
def tiff(tmp_path_factory: pytest.TempPathFactory) -> Path:
    field = make_microtubule_field(np.random.default_rng(3), n_single=10)
    path = tmp_path_factory.mktemp("data") / "cells.tif"
    tifffile.imwrite(
        path,
        field.data,
        imagej=True,
        resolution=(1 / 0.05, 1 / 0.05),
        metadata={"spacing": 0.13, "unit": "um", "axes": "ZYX"},
    )
    return path


@pytest.mark.req("AUT-01", "REP-04")
def test_analyze_writes_results(
    tiff: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(["analyze", str(tiff), *METADATA, "--out", str(tmp_path), "--no-hash"])
    assert status == EXIT_OK
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == sorted(
        f"cells_s0_c0_{n}"
        for n in (
            "segments.csv",
            "stations.csv",
            "field.csv",
            "centrelines.csv",
            "profiles.csv",
            "run.json",
        )
    )
    out = capsys.readouterr().out
    assert "lateral width" in out
    assert "expected" in out
    # Outputs are not overwritten unless asked.
    again = ["analyze", str(tiff), *METADATA, "--out", str(tmp_path), "--no-hash"]
    assert main(again) == EXIT_ERROR
    assert (
        main([*again, "--overwrite", "--expected", "0.6,0.204", "--setting", "min_snr=5"])
        == EXIT_OK
    )


@pytest.mark.req("AUT-01")
def test_exit_codes(tiff: Path, tmp_path: Path) -> None:
    assert main([]) == EXIT_OK
    assert main(["analyze", str(tiff), "--out", str(tmp_path), "--no-hash"]) == EXIT_NOT_READY
    assert main(["analyze", str(tmp_path / "missing.tif")]) == EXIT_ERROR
    assert main(["analyze", str(tiff), *METADATA, "--setting", "colour=red"]) == EXIT_ERROR
    assert main(["analyze", str(tiff), *METADATA, "--channel", "3", "--no-hash"]) == EXIT_ERROR
    with pytest.raises(SystemExit) as version:
        main(["--version"])
    assert version.value.code == 0


@pytest.mark.req("AUT-01")
def test_option_parsing() -> None:
    settings = parse_settings(
        ["min_snr=8", "lateral_slope=false", "ridge_scales=0.5,1", "threshold=none", "seed=3"]
    )
    assert settings == AnalysisSettings(
        min_snr=8.0, lateral_slope=False, ridge_scales=(0.5, 1.0), seed=3
    )
    for bad in ("min_snr", "=3", "lateral_slope=maybe", "seed=1.5", "min_snr=x"):
        with pytest.raises(ValueError, match=r"KEY=VALUE|invalid value"):
            parse_settings([bad])
    assert parse_expected("0.6, 0.2") == (0.6, 0.2)
    for bad in ("0.6", "a,b", "0,0.2"):
        with pytest.raises(ValueError, match=r"AXIAL,LATERAL|positive"):
            parse_expected(bad)


CELL_METADATA = [
    "--set",
    "numerical_aperture=1.4",
    "--set",
    "immersion_ri=1.518",
    "--set",
    "modality=confocal",
    "--set",
    "channel.0.excitation_nm=405",
    "--set",
    "channel.1.excitation_nm=488",
    "--set",
    "channel.1.pinhole_airy=1",
    "--set",
    "channel.2.excitation_nm=561",
]


def _write(path: Path, data: np.ndarray, axes: str) -> Path:
    tifffile.imwrite(
        path,
        data,
        imagej=True,
        resolution=(1 / 0.05, 1 / 0.05),
        metadata={"spacing": 0.13, "unit": "um", "axes": axes},
    )
    return path


@pytest.fixture(scope="module")
def cells(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Three-channel cells (nucleus, tubulin, actin), a processed copy and its raw image."""
    folder = tmp_path_factory.mktemp("cells")
    field = make_microtubule_field(np.random.default_rng(3), n_single=14)
    tubulin = field.data.astype(np.uint16)
    _, y, x = tubulin.shape
    yy, xx = np.mgrid[:y, :x]
    disc = (yy - 0.8 * y) ** 2 + (xx - 0.8 * x) ** 2 < (0.12 * x) ** 2
    nucleus = np.broadcast_to(np.where(disc, 3000, 200).astype(np.uint16), tubulin.shape)
    actin = np.random.default_rng(1).poisson(300, tubulin.shape).astype(np.uint16)
    _write(folder / "cells.tif", np.stack([nucleus, tubulin, actin], axis=1), "ZCYX")
    # "Processed" image: floating point, so it shows no saturation of its own.
    _write(folder / "sr.tif", tubulin.astype(np.float32), "ZYX")
    raw = tubulin.copy()
    raw[raw > np.percentile(raw, 99.5)] = np.iinfo(np.uint16).max
    _write(folder / "sr_raw.tif", raw, "ZYX")
    _write(folder / "small_raw.tif", raw[:, :100, :100], "ZYX")
    (folder / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    profile = PROFILE.replace("min_snr = 8", "min_segments = 5")
    (folder / "mt.toml").write_text(profile, encoding="utf-8")
    return {p.stem: p for p in folder.iterdir()}


@pytest.mark.req("AUT-01", "IMP-03", "IMP-05", "IMP-09", "SEG-11", "QA-03")
def test_analyze_with_profile(
    cells: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [str(cells["cells"]), "--profile", str(cells["mt"]), *CELL_METADATA, "--no-hash"]
    assert main(["info", *args]) == EXIT_OK
    out = capsys.readouterr().out
    assert "[tubulin, by profile]" in out
    assert "[nucleus, by profile]" in out
    assert "emission 515.0 (profile; tubulin dye" in out
    assert "processing: raw (profile)" in out
    assert "ready for analysis" in out
    assert main(["analyze", *args, "--out", str(tmp_path)]) == EXIT_OK
    record = json.loads((tmp_path / "cells_s0_c1_run.json").read_text(encoding="utf-8"))
    inputs = record["inputs"]
    assert inputs["roles"]["tubulin"] == {
        "channel": 1,
        "source": "profile",
        "note": "profile scope-mt",
    }
    assert inputs["roles"]["nucleus"]["channel"] == 0
    assert inputs["processing"]["id"] == "raw"
    assert inputs["profile"]["id"] == "scope-mt"
    assert len(inputs["profile"]["sha256"]) == 64
    assert inputs["instrument_profile"]["id"] == "scope"
    assert inputs["metadata"]["channels"][1]["emission_nm"]["source"] == "profile"
    assert record["settings"]["min_segments"] == 5
    assert record["counts"]["masked"] >= 1  # nucleus excluded (profile exclude_nucleus)
    # The user's channel choice overrides the profile's role.
    assert (
        main(["analyze", *args, "--out", str(tmp_path), "--overwrite", "--nucleus", "2"])
        == EXIT_OK
    )


@pytest.mark.req("IMP-07", "IMP-08", "SEG-07")
def test_raw_link(cells: dict[str, Path], tmp_path: Path) -> None:
    common = [
        "analyze",
        str(cells["sr"]),
        "--profile",
        str(cells["mt"]),
        "--set",
        "numerical_aperture=1.4",
        "--set",
        "immersion_ri=1.518",
        "--set",
        "modality=confocal",
        "--set",
        "resolution_enhancement=Airyscan",
        "--set",
        "channel.0.excitation_nm=488",
        "--set",
        "channel.0.pinhole_airy=1",
        "--out",
        str(tmp_path),
        "--overwrite",
    ]
    assert main(common) == EXIT_OK
    record = json.loads((tmp_path / "sr_s0_c0_run.json").read_text(encoding="utf-8"))
    assert record["inputs"]["processing"]["id"] == "sr"
    assert record["inputs"]["raw"] is None
    assert any("processed data" in w for w in record["warnings"])
    assert record["counts"]["saturated"] == 0
    assert main([*common, "--raw", str(cells["sr_raw"])]) == EXIT_OK
    record = json.loads((tmp_path / "sr_s0_c0_run.json").read_text(encoding="utf-8"))
    raw = record["inputs"]["raw"]
    assert raw["file"] == "sr_raw.tif"
    assert len(raw["sha256"]) == 64  # IMP-08: both files hashed
    assert len(record["inputs"]["sha256"]) == 64
    assert raw["saturation_level"] == 65535
    assert record["counts"]["saturated"] > 0
    assert not any("processed data" in w for w in record["warnings"])
    assert not any("floating-point" in w for w in record["warnings"])
    assert main([*common, "--raw", str(cells["small_raw"])]) == EXIT_ERROR


@pytest.mark.req("AUT-01", "IMP-03")
def test_role_and_profile_errors(cells: dict[str, Path], tmp_path: Path) -> None:
    args = ["info", str(cells["cells"]), *CELL_METADATA, "--no-hash"]
    args += ["--set", "channel.1.emission_nm=515"]
    assert main(args) == EXIT_OK  # tubulin by emission without a profile
    assert main([*args, "--tubulin", "7"]) == EXIT_ERROR
    assert main([*args[:2], "--no-hash"]) == EXIT_ERROR  # cannot tell the tubulin channel
    bad = tmp_path / "bad.toml"
    bad.write_text('[profile]\nid = "x"\npsf_profile = "none.toml"\n', encoding="utf-8")
    assert main([*args, "--profile", str(bad)]) == EXIT_ERROR
    scope = str(cells["scope"])  # a PSFWidget instrument profile works too
    assert main([*args, "--profile", scope]) == EXIT_OK
    not_ready = ["info", str(cells["cells"]), "--tubulin", "1", "--no-hash"]
    assert main(not_ready) == EXIT_NOT_READY


@pytest.mark.req("THE-01", "THE-02", "THE-03", "THE-04", "THE-05")
def test_analyze_with_predictions_and_beads(
    cells: dict[str, Path],
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database = make_bead_database(tmp_path_factory.mktemp("qc"))
    args = [
        "analyze",
        str(cells["cells"]),
        "--profile",
        str(cells["mt"]),
        *CELL_METADATA,
        "--set",
        "channel.1.preset_id=green",
        "--set",
        "objective_id=63x",
        "--set",
        "acquired_utc=2026-11-11T10:00:00+00:00",
        "--psf-db",
        str(database),
        "--out",
        str(tmp_path),
        "--no-hash",
    ]
    assert main(args) == EXIT_OK
    out = capsys.readouterr().out
    assert "predicted (scalar confocal" in out
    assert "from beads (session 2, scope / 63x / green / confocal)" in out
    assert "spec: pass (lateral_width_nm_max" in out
    record = json.loads((tmp_path / "cells_s0_c1_run.json").read_text(encoding="utf-8"))
    e = record["expectations"]
    assert e["prediction"]["model"].endswith("LSF ⊗ tube")
    assert e["bead"]["days_apart"] == pytest.approx(1 - 1 / 24)  # 11 Nov 10:00 to 12 Nov 09:00
    assert e["ratio_lateral"] > 0
    assert e["spec_status"] == "pass"
    with (tmp_path / "cells_s0_c1_field.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert float(rows[0]["predicted_nm"]) == pytest.approx(e["prediction"]["lateral_nm"])
    assert float(rows[1]["bead_predicted_nm"]) == pytest.approx(e["bead"]["predicted_axial_nm"])
    assert rows[0]["spec_status"] == "pass"
    with (tmp_path / "cells_s0_c1_profiles.csv").open(encoding="utf-8") as handle:
        sources = {r["source"] for r in csv.DictReader(handle)}
    assert sources == {"measured average", "measured fit", "predicted", "bead predicted"}
    # No bead configuration matches; then no instrument and no theory: still analysed.
    other = [a if a != "objective_id=63x" else "objective_id=40x" for a in args]
    assert main([*other, "--overwrite"]) == EXIT_OK
    assert "no bead results" in capsys.readouterr().out
    bare = [
        "analyze",
        str(cells["sr"]),
        "--expected",
        "0.6,0.2",
        # Ready for analysis, but with no excitation there is no theory.
        "--set",
        "numerical_aperture=1.4",
        "--set",
        "immersion_ri=1.518",
        "--set",
        "channel.0.emission_nm=515",
        "--psf-db",
        str(database),
        "--out",
        str(tmp_path),
        "--no-hash",
    ]
    assert main(bare) == EXIT_OK
    out = capsys.readouterr().out
    assert "note: no prediction" in out
    assert "no instrument_id" in out
    assert main([*bare, "--overwrite", "--psf-db", str(tmp_path / "none.sqlite")]) == EXIT_ERROR
