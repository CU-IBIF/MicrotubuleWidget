"""Tests for the command line (AUT-01, M2 subset)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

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
    tubulin_channel,
)
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.synthetic import make_microtubule_field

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
        for n in ("segments.csv", "stations.csv", "field.csv", "centrelines.csv", "run.json")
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


@pytest.mark.req("AUT-01")
def test_tubulin_channel_choice() -> None:
    def channel(emission: float | None) -> SimpleNamespace:
        return SimpleNamespace(emission_nm=SimpleNamespace(value=emission))

    def stack(*emissions: float | None) -> SimpleNamespace:
        return SimpleNamespace(
            n_channels=len(emissions),
            metadata=SimpleNamespace(channels=[channel(e) for e in emissions]),
        )

    assert tubulin_channel(stack(615.0), None) == 0
    assert tubulin_channel(stack(461.0, 515.0, 615.0), None) == 1
    assert tubulin_channel(stack(461.0, 515.0), 0) == 0
    with pytest.raises(ValueError, match="--channel"):
        tubulin_channel(stack(461.0, None), None)
    with pytest.raises(ValueError, match="does not exist"):
        tubulin_channel(stack(515.0), 2)
