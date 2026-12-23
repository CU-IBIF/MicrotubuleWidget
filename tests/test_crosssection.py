"""Tests for station sampling and fits (MET-01, MET-02, MET-06, SEG-06, SEG-07, SEG-11)."""

from __future__ import annotations

import numpy as np
import pytest

from helpers import EXPECTED, FOCUS_UM, VOXEL, line, stack
from microtubulewidget.measure.crosssection import (
    CROWDED,
    MASKED,
    OK,
    POOR_FIT,
    SamplingContext,
    measure_station,
    sampling_context,
    station_positions,
)
from microtubulewidget.segment import (
    SkeletonGraph,
    find_filaments,
    fit_centreline,
    skeleton_graph,
)
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.synthetic import OpticsSpec, ground_truth


def context_for_clean(
    volume: np.ndarray, noisy: np.ndarray
) -> tuple[SamplingContext, SkeletonGraph]:
    """Segment the noisy stack, measure the noise-free one."""
    settings = AnalysisSettings()
    ridge = find_filaments(noisy, VOXEL, EXPECTED, settings)
    graph = skeleton_graph(ridge.mask, 8, spur_px=8)
    context = sampling_context(
        volume, VOXEL, EXPECTED, graph.labels, ridge.focus_index, None, settings
    )
    return context, graph


def context_for(
    volume: np.ndarray,
    *,
    saturation: float | None = None,
    exclude: np.ndarray | None = None,
    settings: AnalysisSettings | None = None,
) -> tuple[SamplingContext, SkeletonGraph]:
    settings = settings or AnalysisSettings()
    ridge = find_filaments(volume, VOXEL, EXPECTED, settings)
    graph = skeleton_graph(ridge.mask, 8, spur_px=8)
    context = sampling_context(
        volume, VOXEL, EXPECTED, graph.labels, ridge.focus_index, saturation, settings, exclude
    )
    return context, graph


@pytest.mark.req("MET-01")
def test_station_positions_fit_inside_the_segment() -> None:
    settings = AnalysisSettings()
    s = station_positions(1.0, settings)
    assert s[0] >= 0.15 - 1e-9
    assert s[-1] <= 0.85 + 1e-9
    assert np.allclose(np.diff(s), 0.1)
    assert s[0] - 0.15 == pytest.approx(0.85 - s[-1])
    assert station_positions(0.2, settings).size == 0


@pytest.mark.req("MET-01", "MET-02", "MET-06")
@pytest.mark.parametrize("angle", [0.0, 17.0, 45.0])
def test_noise_free_widths_at_stations(angle: float) -> None:
    t = np.radians(angle)
    centre = np.array([2.5, 2.5])
    direction = np.array([np.sin(t), np.cos(t)])
    (y0, x0), (y1, x1) = (centre - 2 * direction).tolist(), (centre + 2 * direction).tolist()
    volume = stack([line((y0, x0), (y1, x1))], seed=None)
    context, graph = context_for(volume)
    assert len(graph.segments) == 1
    # A centreline on the true line: widths are those of the image, not of skeleton errors.
    points = (centre + np.outer(np.linspace(-1.5, 1.5, 31), direction)) / VOXEL[1]
    curve = fit_centreline(points, VOXEL[1], smoothing_px=0.01)
    truth = ground_truth(OpticsSpec((0.6, 0.2, 0.2)))
    for s in (0.5, 1.5, 2.5):
        station = measure_station(context, curve, s, 1)
        assert station.status == OK
        assert station.fitted
        assert station.lateral is not None
        assert station.axial is not None
        assert station.lateral.fwhm * 1000 == pytest.approx(truth.lateral_fwhm_nm, rel=0.005)
        assert station.axial.fwhm * 1000 == pytest.approx(truth.axial_fwhm_nm, rel=0.005)
        assert station.centre_um[0] == pytest.approx(FOCUS_UM, abs=0.005)
        assert station.lateral_x_um is not None
        assert np.all(np.diff(station.lateral_x_um) >= 0)
        assert not station.saturated


@pytest.mark.req("SEG-06")
def test_a_parallel_neighbour_within_the_isolation_distance_crowds_the_station() -> None:
    near = stack([line((2.0, 0.5), (2.0, 4.5)), line((2.4, 0.5), (2.4, 4.5))])
    context, graph = context_for(near)
    rows = [float(path[:, 0].mean()) * VOXEL[1] for path in graph.segments]
    assert len(rows) == 2
    assert sorted(rows) == pytest.approx([2.0, 2.4], abs=0.05)
    own = int(np.argmin(np.abs(np.array(rows) - 2.0))) + 1
    curve = fit_centreline(graph.segments[own - 1], VOXEL[1])
    station = measure_station(context, curve, curve.length_um / 2, own)
    assert station.status == CROWDED
    assert station.fitted  # crowded stations are still fitted, for the centreline

    far = stack([line((1.0, 0.5), (1.0, 4.5)), line((3.5, 0.5), (3.5, 4.5))])
    context, graph = context_for(far)
    curve = fit_centreline(graph.segments[0], VOXEL[1])
    assert measure_station(context, curve, curve.length_um / 2, 1).status == OK


@pytest.mark.req("SEG-07", "SEG-11")
def test_saturation_and_excluded_regions() -> None:
    volume = stack([line((2.5, 0.5), (2.5, 4.5))])
    level = float(volume.max())
    context, graph = context_for(volume, saturation=level)
    curve = fit_centreline(graph.segments[0], VOXEL[1])
    flagged = [
        measure_station(context, curve, s, 1).saturated
        for s in station_positions(curve.length_um, AnalysisSettings())
    ]
    assert any(flagged)
    assert not all(flagged)

    exclude = np.zeros(volume.shape[1:], dtype=bool)
    exclude[:, :50] = True
    context, graph = context_for(volume, exclude=exclude)
    curve = fit_centreline(graph.segments[0], VOXEL[1])
    statuses = {measure_station(context, curve, s, 1).status for s in (0.5, 3.5)}
    assert statuses == {MASKED, OK}


@pytest.mark.req("MET-06")
def test_profiles_cut_by_the_image_edge_are_poor_fits() -> None:
    volume = stack([line((0.06, 0.5), (0.06, 4.5))])
    context, _ = context_for(volume)
    points = np.column_stack([np.full(30, 0.06), np.linspace(0.5, 4.5, 30)]) / VOXEL[1]
    curve = fit_centreline(points, VOXEL[1])
    assert measure_station(context, curve, 2.0, 1).status == POOR_FIT
