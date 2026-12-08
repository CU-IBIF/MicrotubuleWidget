"""Tests for the skeleton graph and junction trimming (SEG-02, SEG-03, SEG-06)."""

from __future__ import annotations

import itertools

import numpy as np
import pytest
from scipy import ndimage

from microtubulewidget.segment import skeleton_graph
from microtubulewidget.segment.graph import JUNCTION, crossing_number, prune_spurs


def draw(shape: tuple[int, int], *paths: list[tuple[int, int]]) -> np.ndarray:
    image = np.zeros(shape, dtype=bool)
    for path in paths:
        for (y0, x0), (y1, x1) in itertools.pairwise(path):
            n = max(abs(y1 - y0), abs(x1 - x0)) + 1
            image[
                np.rint(np.linspace(y0, y1, n)).astype(int),
                np.rint(np.linspace(x0, x1, n)).astype(int),
            ] = True
    return image


@pytest.mark.req("SEG-02")
def test_crossing_number_counts_branches() -> None:
    skeleton = draw((9, 9), [(4, 0), (4, 8)], [(0, 4), (4, 4)])
    cn = crossing_number(skeleton)
    assert cn[4, 0] == 1
    assert cn[4, 2] == 2
    assert cn[4, 4] == 3
    staircase = draw((6, 6), [(0, 0), (0, 2), (2, 2), (2, 4)])
    assert crossing_number(staircase)[0, 2] == 2


@pytest.mark.req("SEG-02", "SEG-03")
def test_a_crossing_gives_four_trimmed_segments() -> None:
    mask = draw((61, 61), [(30, 0), (30, 60)], [(0, 30), (60, 30)])
    mask = np.asarray(ndimage.binary_dilation(mask), dtype=bool)
    graph = skeleton_graph(mask, trim_radius_px=6)
    assert len(graph.segments) == 4
    assert graph.junctions.any()
    junction = np.argwhere(graph.junctions).mean(axis=0)
    for path in graph.segments:
        distance = np.hypot(*(path - junction).T)
        assert distance.min() > 6 - 1
        steps = np.abs(np.diff(path, axis=0)).max(axis=1)
        assert steps.max() == 1  # ordered, connected
    # Junctions keep the junction label; zone pixels on a segment's branch get its label.
    assert (graph.labels[graph.junctions] == JUNCTION).all()
    for index, path in enumerate(graph.segments, start=1):
        assert (graph.labels[path[:, 0], path[:, 1]] == index).all()
    assert set(np.unique(graph.labels)) == {JUNCTION, 0, 1, 2, 3, 4}


@pytest.mark.req("SEG-02", "SEG-06")
def test_spurs_are_pruned_and_long_stubs_still_mark_a_filament() -> None:
    long_line = [(20, 0), (20, 60)]
    short_spur = [(20, 15), (17, 15)]
    stub = [(20, 40), (11, 40)]
    skeleton = draw((41, 61), long_line, short_spur, stub)
    pruned = prune_spurs(skeleton, spur_px=10)
    assert not pruned[17, 15]
    assert not pruned[12, 40]
    assert pruned[20, 0:60].all()
    graph = skeleton_graph(skeleton, trim_radius_px=0, spur_px=10, stub_px=4)
    assert len(graph.segments) == 1
    assert graph.labels[17, 15] == 0  # an artefact: dropped
    assert graph.labels[12, 40] == JUNCTION  # another filament's end: kept as a marker
    isolated = draw((10, 10), [(5, 1), (5, 3)])
    assert prune_spurs(isolated, spur_px=10).sum() == 3


@pytest.mark.req("SEG-02")
def test_short_pieces_and_empty_masks() -> None:
    graph = skeleton_graph(np.zeros((10, 10), dtype=bool), 2.0)
    assert graph.segments == ()
    assert not graph.labels.any()
    dot = np.zeros((10, 10), dtype=bool)
    dot[5, 5] = True
    graph = skeleton_graph(dot, 2.0, min_pixels=2)
    assert graph.segments == ()
    assert graph.labels[5, 5] == JUNCTION
