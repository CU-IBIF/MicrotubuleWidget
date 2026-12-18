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


@pytest.fixture(scope="module")
def pair_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """SYN-PAIR as files: a confocal and an Airyscan-like image, and a profile."""
    from microtubulewidget.synthetic import OpticsSpec, make_pair

    folder = tmp_path_factory.mktemp("pair")
    reference, enhanced = make_pair(
        np.random.default_rng(5),
        reference_optics=OpticsSpec((0.45, 0.18, 0.18)),
        enhanced_optics=OpticsSpec((0.40, 0.125, 0.125)),
        shift_um=(0.1, 0.27, -0.33),
        signal_kept=0.9,
        n_single=14,
        shape=(24, 256, 256),
    )
    for name, f in (("conf", reference), ("sr", enhanced)):
        vz, vy, vx = f.voxel_size_um
        tifffile.imwrite(
            folder / f"{name}.tif",
            f.data,
            imagej=True,
            resolution=(1 / vx, 1 / vy),
            metadata={"spacing": vz, "unit": "um", "axes": "ZYX"},
        )
    (folder / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    profile = PROFILE.replace("min_snr = 8", "min_segments = 5").replace(
        "lateral_width_nm_max = 260", "lateral_width_nm_max = 260\nimprovement_lateral_min = 1.3"
    )
    (folder / "mt.toml").write_text(profile, encoding="utf-8")
    return {p.stem: p for p in folder.iterdir()}


PAIR_METADATA = [
    "--set",
    "numerical_aperture=1.4",
    "--set",
    "immersion_ri=1.518",
    "--set",
    "channel.0.excitation_nm=488",
    "--set",
    "modality=confocal",
    "--set",
    "channel.0.pinhole_airy=1",
    "--reference-set",
    "acquired_utc=2026-11-11T10:00:00+00:00",
    "--enhanced-set",
    "resolution_enhancement=Airyscan",
    "--enhanced-set",
    "acquired_utc=2026-11-11T10:04:00+00:00",
]


@pytest.mark.req("AUT-01", "CMP-01", "CMP-02", "CMP-03", "CMP-04", "CMP-05", "CMP-07", "THE-04")
def test_pair_command(
    pair_files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [
        "pair",
        str(pair_files["conf"]),
        str(pair_files["sr"]),
        "--profile",
        str(pair_files["mt"]),
        *PAIR_METADATA,
        "--out",
        str(tmp_path),
        "--no-hash",
    ]
    assert main(args) == EXIT_OK
    out = capsys.readouterr().out
    assert (
        "pair (paired): conf.tif series 0 vs sr.tif series 0: EVALUATED; rule confocal-vs-sr"
        in out
    )
    assert "registration: shift (z, y, x)" in out
    assert "lateral improvement: 1.4" in out
    assert "spec: pass (improvement_lateral_min 1.4" in out
    assert "(reference first)" in out
    stem = "conf_s0_c0__sr_s0_c0"
    record = json.loads((tmp_path / f"{stem}_pair.json").read_text(encoding="utf-8"))
    pair = record["pair"]
    assert pair["rule"] == "confocal-vs-sr"
    assert pair["reference"]["processing"] == "raw"
    assert pair["enhanced"]["processing"] == "sr"
    assert pair["registration"]["shift_um"] == pytest.approx([0.1, 0.27, -0.33], abs=0.01)
    assert pair["improvement_lateral"]["factor"] == pytest.approx(1.405, rel=0.02)
    assert pair["predicted_improvement"]["lateral"] > 1.2
    assert record["inputs"]["enhanced"]["file"] == "sr.tif"
    with (tmp_path / f"{stem}_pair_segments.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == pair["matched_segments"] >= 5
    assert (tmp_path / "sr_s0_c0_run.json").exists()
    assert (tmp_path / "conf_s0_c0_field.csv").exists()
    # The SR image is analysed at its own (ISM) scale.
    sr_run = json.loads((tmp_path / "sr_s0_c0_run.json").read_text(encoding="utf-8"))
    assert sr_run["expected_fwhm_um"]["lateral"] < 0.14

    # Unpaired: field summaries only; the pair outputs are replaced.
    assert main([*args, "--unpaired", "--overwrite"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "pair (unpaired)" in out
    assert "lateral ratio (unpaired): 1.4" in out
    # Swapped: the files fit the rule the wrong way round, which is noted.
    swapped = [*args, "--rule", "confocal-vs-sr", "--overwrite"]
    swapped[1], swapped[2] = swapped[2], swapped[1]
    swapped = [
        a.replace("--reference-set", "--X").replace("--enhanced-set", "--reference-set")
        for a in swapped
    ]
    swapped = [a.replace("--X", "--enhanced-set") for a in swapped]
    assert main(swapped) == EXIT_OK
    out = capsys.readouterr().out
    assert "does not fit the reference side" in out
    assert "the reference image has the finer pixels" in out
    # Errors and an image that is not ready.
    assert main([*args, "--rule", "nope", "--overwrite"]) == EXIT_ERROR
    assert main([*args, "--match-tolerance", "0", "--overwrite"]) == EXIT_ERROR
    assert main([*args, "--psf-db", str(tmp_path / "none.sqlite")]) == EXIT_ERROR
    bare = ["pair", str(pair_files["conf"]), str(pair_files["sr"]), "--out", str(tmp_path)]
    assert main(bare) == EXIT_NOT_READY


@pytest.mark.req("TRK-01", "TRK-02", "TRK-04", "QA-01", "AUT-01")
def test_analyze_records_in_database(
    cells: dict[str, Path], tiff: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from microtubulewidget.tracking.store import ResultsStore

    db = tmp_path / "results.sqlite"
    args = [
        "analyze",
        str(cells["cells"]),
        "--profile",
        str(cells["mt"]),
        *CELL_METADATA,
        "--db",
        str(db),
        "--user",
        "qa",
        "--slide",
        "BPAE-1",
    ]
    assert main([*args, "--out", str(tmp_path / "a")]) == EXIT_OK
    out = capsys.readouterr().out
    assert "recorded session 1 (scope" in out
    # The same file is not recorded twice unless asked; a new slide adds an event.
    assert main([*args, "--out", str(tmp_path / "b")]) == EXIT_OK
    assert "already recorded as session 1" in capsys.readouterr().out
    again = [*args[:-1], "BPAE-2", "--record-again", "--out", str(tmp_path / "c")]
    assert main(again) == EXIT_OK
    out = capsys.readouterr().out
    assert "recorded session 2" in out
    assert "event: slide changed from BPAE-1 to BPAE-2" in out
    with ResultsStore(db) as store:
        session = store.session(2)
        assert session["recorded_by"] == "qa"
        assert session["slide_id"] == "BPAE-2"
        assert len(session["file_sha256"]) == 64
        assert (store.session_metrics(1)["lateral_width_mean"].n or 0) > 0
        (configuration,) = store.configurations()
        assert configuration.instrument_id == "scope"
        assert configuration.processing == "raw"
    # Without an instrument id the field cannot be filed; nothing is written.
    bare = ["analyze", str(tiff), *METADATA, "--no-hash", "--db", str(db)]
    assert main([*bare, "--out", str(tmp_path / "d")]) == EXIT_ERROR
    assert "instrument id" in capsys.readouterr().err
    assert not (tmp_path / "d").exists()
    # A PSFWidget database is refused as the results database.
    from psfwidget.tracking.store import ResultsDatabase

    psf = tmp_path / "psf.sqlite"
    ResultsDatabase(psf).close()
    assert main([*args, "--out", str(tmp_path / "e"), "--db", str(psf)]) == EXIT_ERROR
    assert "PSFWidget" in capsys.readouterr().err
    # --fail-on-spec: a strict limit fails the field (exit 3).
    strict = (
        cells["mt"]
        .read_text(encoding="utf-8")
        .replace("lateral_width_nm_max = 260", "lateral_width_nm_max = 50")
    )
    (tmp_path / "strict.toml").write_text(strict, encoding="utf-8")
    (tmp_path / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    spec = [
        "analyze",
        str(cells["cells"]),
        "--profile",
        str(tmp_path / "strict.toml"),
        *CELL_METADATA,
        "--no-hash",
        "--out",
        str(tmp_path / "f"),
    ]
    assert main(spec) == EXIT_OK
    assert main([*spec, "--overwrite", "--fail-on-spec"]) == 3


@pytest.mark.req("TRK-01", "CMP-06")
def test_pair_records_in_database(
    pair_files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from microtubulewidget.tracking.store import ResultsStore

    db = tmp_path / "results.sqlite"
    args = [
        "pair",
        str(pair_files["conf"]),
        str(pair_files["sr"]),
        "--profile",
        str(pair_files["mt"]),
        *PAIR_METADATA,
        "--out",
        str(tmp_path),
        "--no-hash",
        "--db",
        str(db),
    ]
    assert main(args) == EXIT_OK
    out = capsys.readouterr().out
    assert "recorded session 1" in out
    assert "recorded session 2" in out
    assert "recorded pair 1" in out
    with ResultsStore(db) as store:
        (pc,) = store.pair_configurations()
        assert pc.enhanced.enhancement == "Airyscan"
        values = store.pair_metric_values(1)
        assert values["improvement_lateral"].value == pytest.approx(1.405, rel=0.02)
    assert main(["compare", "--db", str(db)]) == EXIT_OK
    assert "1 pairs; improvement lateral 1.4" in capsys.readouterr().out


@pytest.fixture(scope="module")
def one_file_pair(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A processed Airyscan file as ZEN writes it: confocal channel first, Airyscan second."""
    from microtubulewidget.synthetic import OpticsSpec, make_pair

    folder = tmp_path_factory.mktemp("one-file-pair")
    confocal, airyscan = make_pair(
        np.random.default_rng(5),
        reference_optics=OpticsSpec((0.45, 0.18, 0.18)),
        enhanced_optics=OpticsSpec((0.40, 0.125, 0.125)),
        enhanced_voxel_um=(0.13, 0.05, 0.05),  # one file: one pixel grid
        n_single=14,
        shape=(24, 256, 256),
    )
    vz, vy, vx = confocal.voxel_size_um
    path = folder / "airyscan-processed.tif"
    tifffile.imwrite(
        path,
        np.stack([confocal.data, airyscan.data], axis=1),  # ZCYX
        imagej=True,
        resolution=(1 / vx, 1 / vy),
        metadata={"spacing": vz, "unit": "um", "axes": "ZCYX"},
    )
    return path


ONE_FILE_METADATA = [
    "--set",
    "numerical_aperture=1.4",
    "--set",
    "immersion_ri=1.518",
    "--set",
    "modality=confocal",
    "--set",
    "channel.0.excitation_nm=488",
    "--set",
    "channel.1.excitation_nm=488",
    "--set",
    "channel.0.pinhole_airy=1",
    "--set",
    "channel.1.pinhole_airy=1",
    "--enhanced-set",
    "resolution_enhancement=Airyscan",
]


@pytest.mark.req("CMP-01", "CMP-02", "CMP-03", "IMP-03")
def test_pair_of_two_channels_of_one_file(
    one_file_pair: Path,
    pair_files: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = [
        "pair",
        str(one_file_pair),
        "--reference-tubulin",
        "0",
        "--enhanced-tubulin",
        "1",
        "--profile",
        str(pair_files["mt"]),
        *ONE_FILE_METADATA,
        "--out",
        str(tmp_path),
        "--no-hash",
    ]
    assert main(args) == EXIT_OK
    out = capsys.readouterr().out
    assert "airyscan-processed.tif series 0 vs airyscan-processed.tif series 0" in out
    stem = "airyscan-processed_s0_c0__airyscan-processed_s0_c1"
    record = json.loads((tmp_path / f"{stem}_pair.json").read_text(encoding="utf-8"))
    pair = record["pair"]
    assert pair["enhanced"]["processing"] == "sr"
    assert pair["registration"]["shift_um"] == pytest.approx([0.0, 0.0, 0.0], abs=0.02)
    assert pair["improvement_lateral"]["factor"] > 1.2
