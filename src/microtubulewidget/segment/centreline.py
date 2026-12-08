"""Smooth centrelines of segments (SEG-02, SEG-05).

The ordered skeleton pixels are parametrised by chord length, and a
smoothing cubic spline is fitted to each coordinate (in micrometres). The
curve is re-parametrised by arc length, giving positions, unit tangents, and
curvature anywhere along the segment.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.interpolate import UnivariateSpline

_TABLE_PER_POINT = 4
_MIN_TABLE = 512


@dataclass(frozen=True)
class Centreline:
    """A 2D centreline ``(y, x)`` in micrometres, parametrised by arc length."""

    y: UnivariateSpline
    x: UnivariateSpline
    t_table: NDArray[np.float64]
    """Spline parameter (chord length) at the arc lengths of ``arc_table``."""
    arc_table: NDArray[np.float64]
    extend_um: float = 0.0
    """Straight extensions along the end tangents, added at both ends."""

    @property
    def length_um(self) -> float:
        """Arc length, extensions included."""
        return float(self.arc_table[-1]) + 2.0 * self.extend_um

    def _local(self, s: ArrayLike) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        """Return spline parameters and the distances beyond the spline ends."""
        local = np.atleast_1d(np.asarray(s, dtype=np.float64)) - self.extend_um
        clamped = np.clip(local, 0.0, self.arc_table[-1])
        return np.interp(clamped, self.arc_table, self.t_table), local - clamped

    def _tangent_at(self, t: NDArray[np.float64]) -> NDArray[np.float64]:
        d = np.column_stack([self.y(t, nu=1), self.x(t, nu=1)])
        return np.asarray(d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12))

    def position(self, s: ArrayLike) -> NDArray[np.float64]:
        """Return ``(n, 2)`` points ``(y, x)`` at arc lengths ``s``."""
        t, beyond = self._local(s)
        points = np.column_stack([self.y(t), self.x(t)])
        return np.asarray(points + beyond[:, None] * self._tangent_at(t), dtype=np.float64)

    def tangent(self, s: ArrayLike) -> NDArray[np.float64]:
        """Return ``(n, 2)`` unit tangents ``(ty, tx)`` at arc lengths ``s``."""
        return self._tangent_at(self._local(s)[0])

    def curvature(self, s: ArrayLike) -> NDArray[np.float64]:
        """Return the curvature (1/µm) at arc lengths ``s``; 0 on the extensions."""
        t, beyond = self._local(s)
        dy, dx = self.y(t, nu=1), self.x(t, nu=1)
        ddy, ddx = self.y(t, nu=2), self.x(t, nu=2)
        speed = np.maximum(np.hypot(dx, dy), 1e-12)
        curvature = np.abs(dx * ddy - dy * ddx) / speed**3
        return np.asarray(np.where(beyond == 0, curvature, 0.0), dtype=np.float64)

    def min_turning_radius_um(self, span_um: float = 1.0, samples_per_um: int = 100) -> float:
        """Return the smallest radius ``Δs / Δθ`` of the direction turn over ``span_um``.

        Directions are chords of ``±span_um / 4`` rather than spline tangents,
        which wiggle at pixel scale and at the spline ends (SEG-05). Only the
        fitted part counts, not the straight extensions. A segment too short
        for the span is judged over its whole length.
        """
        length = float(self.arc_table[-1])
        span = min(span_um, length)
        half = span / 4.0
        if span <= 0 or length < 2.0 * half:
            return math.inf
        centres = np.linspace(half, length - half, max(3, math.ceil(length * samples_per_um)))
        start = self.position(centres - half + self.extend_um)
        end = self.position(centres + half + self.extend_um)
        chord = end - start
        theta = np.unwrap(np.arctan2(chord[:, 0], chord[:, 1]))
        spacing = float(centres[1] - centres[0])
        gap = span - 2.0 * half  # distance between the chord midpoints compared
        step = min(len(centres) - 1, max(1, round(gap / spacing))) if spacing > 0 else 1
        turn = float(np.abs(theta[step:] - theta[:-step]).max())
        return step * spacing / turn if turn > 0 else math.inf


def fit_centreline(
    pixels: ArrayLike, pixel_um: float, *, smoothing_px: float = 0.5, extend_um: float = 0.0
) -> Centreline:
    """Fit a centreline through ordered points ``(y, x)`` in pixels (sub-pixel allowed).

    Parameters
    ----------
    pixels
        Ordered pixel coordinates, at least two distinct.
    pixel_um
        Lateral pixel size.
    smoothing_px
        Expected RMS deviation of the points from the true centre, in pixels.
    extend_um
        Length of straight extensions along the end tangents at both ends.
    """
    points = np.asarray(pixels, dtype=np.float64) * pixel_um
    if points.ndim != 2 or len(points) < 2:
        raise ValueError("a centreline needs at least two pixels")
    keep = np.concatenate([[True], np.any(np.diff(points, axis=0) != 0, axis=1)])
    points = points[keep]
    if len(points) < 2:
        raise ValueError("a centreline needs at least two distinct pixels")
    chord = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
    k: Literal[1, 2, 3] = 3 if len(points) > 3 else (2 if len(points) == 3 else 1)
    smoothing = len(points) * (smoothing_px * pixel_um) ** 2
    ys = UnivariateSpline(chord, points[:, 0], k=k, s=smoothing)
    xs = UnivariateSpline(chord, points[:, 1], k=k, s=smoothing)
    t = np.linspace(0.0, chord[-1], max(_MIN_TABLE, _TABLE_PER_POINT * len(points)))
    y, x = ys(t), xs(t)
    arc = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(y), np.diff(x)))])
    return Centreline(ys, xs, t, arc, extend_um)


__all__ = ["Centreline", "fit_centreline"]
