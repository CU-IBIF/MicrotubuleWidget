"""Line detectors, segmentation preview, drawn segments, and settings files (SEG-15 … SEG-17)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest
from scipy import ndimage

from microtubulewidget.analysis import (
    analyze_volume,
    compare_detectors,
    preview_segmentation,
)
from microtubulewidget.cli import EXIT_OK, main
from microtubulewidget.review import Decision, review
from microtubulewidget.segment.detectors import DETECTORS, line_response, oriented_kernel
from microtubulewidget.settings import (
    AnalysisSettings,
    load_settings,
    save_settings,
    settings_changes,
)
from microtubulewidget.synthetic import OpticsSpec, make_microtubule_field
from test_cli import CELL_METADATA, cells  # noqa: F401 - fixture

VOXEL = (0.13, 0.05, 0.05)
EXPECTED = (0.6, 0.18)
DIM_ROW = slice(145, 156)


def _bright_and_dim(dim: float = 0.06, background: float = 100.0) -> np.ndarray:
    """A bright and a dim straight microtubule (rows 50 and 150) in Poisson noise."""
    image = np.zeros((9, 200, 200))
    image[4, 50, 20:180] = 1.0
    image[4, 150, 20:180] = dim
    image = ndimage.gaussian_filter(image, (2.0, 1.5, 1.5))
    image = image / image.max() * 200 + background
    return np.random.default_rng(0).poisson(image).astype(np.float64)


def _dim_found(settings: AnalysisSettings) -> int:
    preview = preview_segmentation(_bright_and_dim(), VOXEL, EXPECTED, settings)
    return int((preview.graph.labels[DIM_ROW, 20:180] > 0).sum())


@pytest.mark.req("SEG-01", "SEG-15")
@pytest.mark.parametrize("detector", sorted(DETECTORS))
def test_every_detector_responds_to_a_line(detector: str) -> None:
    image = np.zeros((64, 64))
    image[32, 8:56] = 1.0
    image = ndimage.gaussian_filter(image, 1.5)
    response = line_response(image, detector, (1.5,), width_px=3.5)
    assert response.shape == image.shape
    on_line = response[32, 20:44].mean()
    off_line = np.median(response[:16])
    assert on_line > off_line + 0.5 * (response.max() - off_line)


@pytest.mark.req("SEG-15")
def test_oriented_kernel_is_zero_mean_and_normalised() -> None:
    kernel = oriented_kernel(1.5, 3.0, np.pi / 6)
    assert abs(kernel.sum()) < 1e-9
    assert np.abs(kernel).sum() == pytest.approx(1.0)
    with pytest.raises(ValueError, match="unknown line detector"):
        line_response(np.zeros((8, 8)), "canny", (1.0,), width_px=2.0)


@pytest.mark.req("SEG-15")
def test_dim_microtubules_need_more_than_the_default() -> None:
    """The default misses a dim filament; a lower threshold, hysteresis, or oriented filters
    find it, which is what the segmentation test is for."""
    assert _dim_found(AnalysisSettings()) == 0
    assert _dim_found(AnalysisSettings(threshold_k=2.5)) > 100
    assert _dim_found(AnalysisSettings(hysteresis_k=1.5)) > 100
    assert _dim_found(AnalysisSettings(line_detector="oriented")) > 100


@pytest.mark.req("SEG-15")
def test_settings_check_detector_and_hysteresis() -> None:
    with pytest.raises(ValueError, match="line_detector must be one of"):
        AnalysisSettings(line_detector="canny")
    with pytest.raises(ValueError, match="hysteresis_k must be below threshold_k"):
        AnalysisSettings(threshold_k=3.0, hysteresis_k=3.0)
    assert AnalysisSettings.from_dict({"line_detector": "sato"}).line_detector == "sato"


@pytest.mark.req("SEG-13", "SEG-15")
def test_preview_and_comparison_count_candidates() -> None:
    field = make_microtubule_field(
        np.random.default_rng(1),
        optics=OpticsSpec((0.45, 0.18, 0.18)),
        shape=(16, 192, 192),
        n_single=8,
    )
    preview = preview_segmentation(field.data, VOXEL, (0.6, 0.25))
    assert preview.detector == "hessian"
    assert preview.n_segments > 3
    assert preview.total_length_um > preview.n_segments * preview.min_length_um
    assert 0 < preview.coverage < 0.5
    assert preview.n_objects >= 1
    previews = compare_detectors(field.data, VOXEL, (0.6, 0.25))
    assert list(previews) == list(DETECTORS)
    assert all(p.detector == name for name, p in previews.items())
    assert previews["hessian"].total_length_um == pytest.approx(preview.total_length_um)
    # Excluded regions are left out of the mask.
    everywhere = np.ones(field.data.shape[1:], dtype=np.bool_)
    empty = preview_segmentation(field.data, VOXEL, (0.6, 0.25), exclude=everywhere)
    assert empty.n_segments == 0


@pytest.mark.req("SEG-16")
def test_drawn_segments_are_measured_marked_and_warned_of(tmp_path: Path) -> None:
    field = make_microtubule_field(
        np.random.default_rng(1),
        optics=OpticsSpec((0.45, 0.18, 0.18)),
        shape=(16, 256, 256),
    )
    found = analyze_volume(field.data, VOXEL, (0.6, 0.25))
    assert not any(s.manual for s in found.segments)
    assert not any("SEG-16" in w for w in found.warnings)
    target = next(s for s in found.segments if s.accepted)
    curve = target.measurement.centreline
    traced = np.asarray(curve.position(np.linspace(0, curve.length_um, 8))) / VOXEL[1]
    missed = np.array([[5.0, 5.0], [5.0, 60.0]])  # a stretch of background
    result = analyze_volume(field.data, VOXEL, (0.6, 0.25), manual_paths=[traced, missed])
    drawn = [s for s in result.segments if s.manual]
    # The traced segment replaces the found one: no filament is measured twice.
    assert len(result.segments) == len(found.segments) + 1
    assert [s.index for s in drawn] == [len(result.segments) - 1, len(result.segments)]
    assert drawn[0].accepted
    assert drawn[0].measurement.lateral_fwhm_nm == pytest.approx(
        target.measurement.lateral_fwhm_nm, rel=0.03
    )
    assert not drawn[1].accepted  # nothing there to measure
    warning = next(w for w in result.warnings if w.endswith("(SEG-16)"))
    assert "2 segment(s) drawn by hand" in warning
    assert "1 accepted" in warning
    # A review keeps the warning, with the accepted count brought up to date.
    reviewed = review(result, {drawn[0].index: Decision(False, "traced badly", "tester")})
    warnings = [w for w in reviewed.warnings if w.endswith("(SEG-16)")]
    assert len(warnings) == 1
    assert "0 accepted" in warnings[0]
    assert next(s for s in reviewed.segments if s.index == drawn[0].index).manual


@pytest.mark.req("SEG-17")
def test_settings_file_round_trip(tmp_path: Path) -> None:
    settings = AnalysisSettings(
        line_detector="oriented",
        hysteresis_k=2.0,
        ridge_scales=(0.5, 1.0),
        min_length_total_um=8.0,
        min_curvature_radius_um=0.0,
    )
    path = save_settings(settings, tmp_path / "mt-settings.toml", note="from a test")
    text = path.read_text(encoding="utf-8")
    assert "[analysis]" in text
    assert 'line_detector = "oriented"' in text
    assert "\nthreshold =" not in text  # unset values are left out
    assert load_settings(path) == settings
    # On top of a base: the file's values win, the others stay.
    base = AnalysisSettings(min_snr=5.0, min_length_total_um=50.0)
    loaded = load_settings(path, base)
    assert loaded.min_length_total_um == 8.0
    assert loaded.min_snr == 10.0  # written in the file (every setting is)
    assert settings_changes(settings, AnalysisSettings()) == {
        "line_detector": "oriented",
        "ridge_scales": "0.5,1",
        "hysteresis_k": "2.0",
        "min_curvature_radius_um": "0.0",
        "min_length_total_um": "8.0",
    }
    # A profile's [analysis] table loads too; its profile-only keys are ignored.
    profile = tmp_path / "profile.toml"
    profile.write_text("[analysis]\nexclude_nucleus = true\nthreshold_k = 3.0\n", encoding="utf-8")
    assert load_settings(profile).threshold_k == 3.0
    bad = tmp_path / "bad.toml"
    bad.write_text("[analysis]\nnonsense = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown analysis setting"):
        load_settings(bad)
    bad.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no \\[analysis\\] table"):
        load_settings(bad)


@pytest.mark.req("SEG-16", "SEG-17", "AUT-01")
def test_cli_settings_file_and_drawn_segments(
    cells: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    settings = tmp_path / "mt-settings.toml"
    save_settings(AnalysisSettings(line_detector="sato", min_segments=3), settings)
    drawn = tmp_path / "drawn.json"
    drawn.write_text(json.dumps([[[10, 10], [10, 80]]]), encoding="utf-8")
    args = [
        "analyze",
        str(cells["cells"]),
        "--profile",
        str(cells["mt"]),
        *CELL_METADATA,
        "--no-hash",
        "--settings-file",
        str(settings),
        "--setting",
        "min_snr=6",
        "--manual-segments",
        str(drawn),
        "--out",
        str(tmp_path),
    ]
    assert main(args) == EXIT_OK
    record = json.loads((tmp_path / "cells_s0_c1_run.json").read_text(encoding="utf-8"))
    assert record["settings"]["line_detector"] == "sato"  # from the file
    assert record["settings"]["min_segments"] == 3  # the file wins over the profile
    assert record["settings"]["min_snr"] == 6  # --setting wins over the file
    assert record["inputs"]["settings_file"]["file"] == "mt-settings.toml"
    assert len(record["inputs"]["settings_file"]["sha256"]) == 64
    assert record["inputs"]["manual_segments_yx_px"] == [[[10.0, 10.0], [10.0, 80.0]]]
    assert any(w.endswith("(SEG-16)") for w in record["warnings"])
    with (tmp_path / "cells_s0_c1_segments.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["manual"] for r in rows].count("true") == 1
    # The record's inputs reproduce the drawn segments.
    again = tmp_path / "again"
    assert (
        main([*args[:-1], str(again), "--manual-segments", str(tmp_path / "cells_s0_c1_run.json")])
        == EXIT_OK
    )
    redo = json.loads((again / "cells_s0_c1_run.json").read_text(encoding="utf-8"))
    assert redo["inputs"]["manual_segments_yx_px"] == record["inputs"]["manual_segments_yx_px"]


@pytest.mark.req("REP-01", "SEG-13")
def test_montage_figure() -> None:
    pytest.importorskip("matplotlib")
    from microtubulewidget.report import figures

    field = make_microtubule_field(
        np.random.default_rng(1),
        optics=OpticsSpec((0.45, 0.18, 0.18)),
        shape=(16, 192, 192),
        n_single=8,
    )
    result = analyze_volume(field.data, VOXEL, (0.6, 0.25))
    order = figures.montage_order(result)
    accepted = [s.accepted for s in order]
    assert accepted == sorted(accepted, reverse=True)  # accepted first
    png = figures.montage_png(field.data, result)
    assert png.startswith(b"\x89PNG")
    image = figures.montage_image(field.data, result, dpi=100)
    assert image.shape[2] == 3
    assert image.dtype == np.uint8
    assert figures.montage_left_out(result, 2) == len(result.segments) - 2
    assert figures.montage_left_out(result, None) == 0
    assert figures.montage_png(field.data, result, max_tiles=2).startswith(b"\x89PNG")


@pytest.mark.req("REP-01", "REP-04", "AUT-01")
def test_cli_montage_files_and_report(
    cells: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    pytest.importorskip("matplotlib")
    import tifffile

    from microtubulewidget.report.publish import ReportError, parse_montage

    assert parse_montage("png, TIFF") == {"png", "tif"}
    with pytest.raises(ReportError, match="unknown montage format"):
        parse_montage("gif")
    args = [
        "analyze",
        str(cells["cells"]),
        "--profile",
        str(cells["mt"]),
        *CELL_METADATA,
        "--no-hash",
        "--out",
        str(tmp_path),
        "--report",
        "html",
        "--montage",
        "png,tif",
    ]
    assert main(args) == EXIT_OK
    pngs = list(tmp_path.glob("*_montage.png"))
    tifs = list(tmp_path.glob("*_montage.tif"))
    assert len(pngs) == 1
    assert len(tifs) == 1
    assert pngs[0].read_bytes().startswith(b"\x89PNG")
    image = tifffile.imread(tifs[0])
    assert image.shape[-1] == 3
    html = next(tmp_path.glob("*.html")).read_text(encoding="utf-8")
    assert "Segment montage" in html
