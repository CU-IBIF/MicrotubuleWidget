"""Tests for ridge filtering of the focus projection (SEG-01)."""

from __future__ import annotations

import numpy as np
import pytest

from helpers import EXPECTED, VOXEL, line, stack
from microtubulewidget.segment import find_filaments
from microtubulewidget.segment.ridge import ridge_response, robust_threshold
from microtubulewidget.settings import AnalysisSettings


@pytest.mark.req("SEG-01")
def test_a_filament_is_found_and_background_is_not() -> None:
    volume = stack([line((2.5, 0.5), (2.5, 4.5))])
    result = find_filaments(volume, VOXEL, EXPECTED)
    row = round(2.5 / VOXEL[1])
    assert result.mask[row, 20:80].all()
    # Thin along the line; the ends flare (the Hessian sees a blob) to about 0.5 µm.
    assert not result.mask[: row - 11].any()
    assert not result.mask[row + 12 :].any()
    assert result.mask[:, 50].sum() <= 9
    assert result.projection.shape == volume.shape[1:]
    assert np.median(result.focus_index[row, 20:80]) == 12
    assert result.threshold == pytest.approx(
        robust_threshold(result.response, AnalysisSettings().threshold_k)
    )


@pytest.mark.req("SEG-01")
def test_ridge_response_peaks_on_lines_at_any_angle() -> None:
    yy, xx = np.mgrid[0:64, 0:64].astype(float)
    for angle in (0.0, 30.0, 45.0, 80.0):
        t = np.radians(angle)
        distance = (yy - 32) * np.cos(t) - (xx - 32) * np.sin(t)
        image = np.exp(-0.5 * (distance / 1.7) ** 2)
        response = ridge_response(image, (1.7,))
        assert response[32, 32] > 10 * np.abs(response[np.abs(distance) > 8]).max()


@pytest.mark.req("SEG-01")
def test_threshold_options() -> None:
    volume = stack([line((2.5, 0.5), (2.5, 4.5))])
    strict = find_filaments(volume, VOXEL, EXPECTED, AnalysisSettings(threshold=1e9))
    assert not strict.mask.any()
    # Noise-free data: the MAD is zero, the standard deviation stands in.
    clean = stack([line((2.5, 0.5), (2.5, 4.5))], seed=None)
    assert robust_threshold(np.zeros(10), 4.0) == 0.0
    result = find_filaments(clean, VOXEL, EXPECTED)
    assert result.threshold > 0
    assert result.mask.any()
    flat = find_filaments(clean, VOXEL, EXPECTED, AnalysisSettings(background_sigma_um=0))
    assert flat.mask.any()


@pytest.mark.req("SEG-01")
def test_bad_input_is_refused() -> None:
    with pytest.raises(ValueError, match="3D"):
        find_filaments(np.zeros((10, 10)), VOXEL, EXPECTED)
    with pytest.raises(ValueError, match="equal"):
        find_filaments(np.zeros((4, 10, 10)), (0.1, 0.05, 0.06), EXPECTED)
