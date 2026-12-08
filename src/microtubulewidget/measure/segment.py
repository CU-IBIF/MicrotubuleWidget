"""Measurement of one segment (MET-01, MET-02, MET-04, MET-06, MET-07).

The skeleton centreline is only pixel-accurate, and its tangent can be off by
tens of degrees where the skeleton steps, which widens profiles taken along
the wrong normal. The segment is therefore measured in passes: stations are
measured on the current centreline, a new centreline is fitted through the
sub-pixel centres of the stations whose fits passed, crowded or not
(extended by half a window at each
end), and the stations are measured again.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.measure.crosssection import (
    CROWDED,
    MASKED,
    OUTLIER,
    SamplingContext,
    Station,
    measure_station,
    station_positions,
)
from microtubulewidget.measure.fit import FitError, ProfileFit, fit_profile
from microtubulewidget.segment.centreline import Centreline, fit_centreline

_REFINED_SMOOTHING_PX = 0.2
_MIN_REFINE_STATIONS = 4
_MIN_OUTLIER_STATIONS = 5
_SPREAD_FLOOR = 0.02


@dataclass(frozen=True)
class SegmentMeasurement:
    """Stations and per-segment values of one segment; lengths in µm, widths in nm."""

    label: int
    centreline: Centreline
    stations: tuple[Station, ...]
    lateral_fwhm_nm: float
    """Median station lateral FWHM (MET-04)."""
    lateral_fwhm_se_nm: float
    """Standard error of the median (1.2533 × SD / √n)."""
    axial_fwhm_nm: float
    axial_fwhm_se_nm: float
    profile_fwhm_nm: float
    """FWHM of the aligned average lateral profile (MET-04)."""
    profile_fwhm_se_nm: float
    focus_um: float
    """Median axial centre of the good stations."""
    tilt_deg: float
    """Inclination to the focal plane: line fit of focus against arc length over the
    stations whose fits passed (crowded ones included)."""
    min_radius_um: float
    peak: float
    """Median fitted amplitude (counts)."""
    background: float
    """Median fitted offset (counts)."""
    snr: float
    """Median peak SNR per pixel: lateral amplitude / residual SD of the pixel fit."""
    integral: float
    measured_length_um: float
    """Length the good stations represent: one station spacing each, plus one
    window less one spacing (the segment length when all stations are good)."""
    """Median area of the lateral Gaussian (counts · µm), proportional to labels per length."""

    @property
    def good(self) -> tuple[Station, ...]:
        """Stations that passed."""
        return tuple(s for s in self.stations if s.ok)

    @property
    def n_ok(self) -> int:
        """Number of good stations."""
        return sum(1 for s in self.stations if s.ok)

    @property
    def usable(self) -> tuple[Station, ...]:
        """Stations neither crowded, masked, nor outliers: the part that can be measured."""
        return tuple(s for s in self.stations if s.status not in (CROWDED, MASKED, OUTLIER))

    @property
    def saturated(self) -> bool:
        """Whether any usable station touches saturated voxels (SEG-07)."""
        return any(s.saturated for s in self.usable)

    def sbr(self, camera_offset: float) -> float:
        """Peak-to-background ratio above the camera offset."""
        base = self.background - camera_offset
        return (self.peak + base) / base if base > 0 else math.inf


def _measure_all(
    context: SamplingContext, centreline: Centreline, label: int
) -> tuple[Station, ...]:
    return tuple(
        measure_station(context, centreline, float(s), label)
        for s in station_positions(centreline.length_um, context.settings)
    )


def _median_se(values: NDArray[np.float64]) -> float:
    if values.size < 2:
        return math.nan
    return float(1.2533 * values.std(ddof=1) / math.sqrt(values.size))


def aligned_profile_fit(stations: tuple[Station, ...], fwhm_guess_um: float) -> ProfileFit | None:
    """Fit the good stations' lateral profiles together, aligned on their centres (MET-04).

    Each profile has its fitted background removed and is divided by its
    amplitude; the points of all profiles, shifted by their fitted centres,
    are pooled and fitted with one Gaussian. Pooling avoids resampling the
    profiles, which would widen them by interpolation.
    """
    xs_all: list[NDArray[np.float64]] = []
    ys_all: list[NDArray[np.float64]] = []
    for station in stations:
        fit, xs, ys = station.lateral, station.lateral_x_um, station.lateral_y
        if not station.ok or fit is None or xs is None or ys is None:
            continue
        background = fit.offset + fit.slope * (xs - xs.mean())
        xs_all.append(xs - fit.centre)
        ys_all.append((ys - background) / fit.amplitude)
    if not xs_all:
        return None
    x = np.concatenate(xs_all)
    y = np.concatenate(ys_all)
    order = np.argsort(x, kind="stable")
    try:
        return fit_profile(x[order], y[order], fwhm_guess=fwhm_guess_um, slope=False)
    except FitError:
        return None


def flag_outliers(
    stations: tuple[Station, ...], bundle_factor: float, outlier_mad: float
) -> tuple[Station, ...]:
    """Mark good stations that disagree with the rest of the segment as outliers.

    A station whose integrated intensity exceeds ``bundle_factor`` × the
    segment median, or whose lateral FWHM lies more than ``outlier_mad``
    robust SDs (at least 2% of the median) from the median, most likely
    holds a second filament the skeleton did not separate, such as one
    crossing at a shallow angle (SEG-06, SEG-09).
    """
    good = [s for s in stations if s.ok and s.lateral is not None]
    if len(good) < _MIN_OUTLIER_STATIONS:
        return stations
    integral = np.array([s.lateral.integral for s in good if s.lateral is not None])
    width = np.array([s.lateral.fwhm for s in good if s.lateral is not None])
    centre = float(np.median(width))
    spread = max(1.4826 * float(np.median(np.abs(width - centre))), _SPREAD_FLOOR * centre)
    bright = integral > bundle_factor * float(np.median(integral))
    odd = np.abs(width - centre) > outlier_mad * spread
    flagged = {id(s) for s, b, o in zip(good, bright, odd, strict=True) if b or o}
    return tuple(replace(s, status=OUTLIER) if id(s) in flagged else s for s in stations)


def measure_segment(
    context: SamplingContext, pixels: NDArray[np.int64], label: int
) -> SegmentMeasurement:
    """Measure one segment from its ordered skeleton pixels."""
    settings = context.settings
    pixel = context.voxel_size_um[1]
    centreline = fit_centreline(pixels, pixel)
    stations = _measure_all(context, centreline, label)
    for _ in range(settings.refine_passes):
        good = [s for s in stations if s.fitted]
        if len(good) < _MIN_REFINE_STATIONS:
            break
        points = np.array([s.centre_um[1:] for s in good]) / pixel
        centreline = fit_centreline(
            points,
            pixel,
            smoothing_px=_REFINED_SMOOTHING_PX,
            extend_um=settings.window_um / 2.0,
        )
        stations = _measure_all(context, centreline, label)
    stations = flag_outliers(stations, settings.bundle_factor, settings.outlier_mad)

    good = [s for s in stations if s.ok and s.lateral is not None and s.axial is not None]
    lateral = np.array([s.lateral.fwhm for s in good if s.lateral is not None]) * 1000.0
    axial = np.array([s.axial.fwhm for s in good if s.axial is not None]) * 1000.0
    nan = math.nan
    tilt = nan
    # Tilt from every station whose fits passed, crowded ones included: a tilted
    # filament's out-of-focus part often crowds its own stations (SEG-10).
    fitted = [s for s in stations if s.fitted] or good
    if len(fitted) >= 2:
        s_values = np.array([s.s_um for s in fitted])
        z_values = np.array([s.centre_um[0] for s in fitted])
        if np.ptp(s_values) > 0:
            slope = float(np.polyfit(s_values, z_values, 1)[0])
            tilt = math.degrees(math.atan(abs(slope)))
    profile = aligned_profile_fit(tuple(good), context.expected_fwhm_um[1])

    def median(values: list[float]) -> float:
        return float(np.median(values)) if values else nan

    lateral_fits = [s.lateral for s in good if s.lateral is not None]
    return SegmentMeasurement(
        label=label,
        centreline=centreline,
        stations=stations,
        lateral_fwhm_nm=float(np.median(lateral)) if lateral.size else nan,
        lateral_fwhm_se_nm=_median_se(lateral),
        axial_fwhm_nm=float(np.median(axial)) if axial.size else nan,
        axial_fwhm_se_nm=_median_se(axial),
        profile_fwhm_nm=profile.fwhm * 1000.0 if profile else nan,
        profile_fwhm_se_nm=profile.fwhm_se * 1000.0 if profile else nan,
        focus_um=median([s.centre_um[0] for s in good]),
        tilt_deg=tilt,
        min_radius_um=centreline.min_turning_radius_um(),
        peak=median([f.amplitude for f in lateral_fits]),
        background=median([f.offset for f in lateral_fits]),
        snr=median(
            [f.amplitude / f.residual_sd if f.residual_sd > 0 else math.inf for f in lateral_fits]
        ),
        integral=median([f.integral for f in lateral_fits]),
        measured_length_um=(
            len(good) * settings.station_spacing_um
            + settings.window_um
            - settings.station_spacing_um
            if good
            else 0.0
        ),
    )


__all__ = ["SegmentMeasurement", "aligned_profile_fit", "flag_outliers", "measure_segment"]
