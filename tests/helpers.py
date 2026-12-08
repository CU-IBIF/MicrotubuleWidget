"""Shared builders for tests: small synthetic stacks."""

from __future__ import annotations

import numpy as np

from microtubulewidget.synthetic import (
    Filament,
    OpticsSpec,
    peak_photons_per_voxel,
    render_signal,
    straight_filament,
)
from microtubulewidget.theory import expected_width_um

VOXEL = (0.13, 0.05, 0.05)
OPTICS = OpticsSpec((0.6, 0.2, 0.2))
EXPECTED = expected_width_um(0.6, 0.2)
SHAPE = (24, 100, 100)
FOCUS_UM = 12 * VOXEL[0]


def brightness(peak_photons: float = 900.0) -> float:
    """Photons per µm giving a cross-section peak of ``peak_photons`` per voxel."""
    return peak_photons / peak_photons_per_voxel(1.0, OPTICS, VOXEL)


def line(
    start_yx: tuple[float, float], end_yx: tuple[float, float], peak: float = 900.0
) -> Filament:
    """A straight filament in the focal plane."""
    return straight_filament((FOCUS_UM, *start_yx), (FOCUS_UM, *end_yx), brightness(peak))


def stack(
    filaments: list[Filament],
    *,
    seed: int | None = 0,
    background: float = 10.0,
    shape: tuple[int, int, int] = SHAPE,
) -> np.ndarray:
    """Render filaments with background, with Poisson noise unless ``seed`` is None."""
    signal = render_signal(shape, VOXEL, filaments, OPTICS) + background
    if seed is None:
        return signal
    return np.random.default_rng(seed).poisson(signal).astype(np.float64)
