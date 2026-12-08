"""Analysis settings (PLAN §3.2–3.3; METHOD.md §4).

One frozen, serialisable object holds every parameter that affects a
result, so that a result can be reproduced from its stored settings (NFR-04),
as in PSFWidget. Lengths are in micrometres unless the name says otherwise;
"factor" settings multiply the expected lateral width of the channel.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any


@dataclass(frozen=True)
class AnalysisSettings:
    """Settings of the segmentation, selection, and width measurement."""

    # Segmentation (SEG-01, SEG-02)
    background_sigma_um: float = 2.0
    """Gaussian scale of the background removed before ridge filtering; 0 for none."""
    ridge_scales: tuple[float, ...] = (0.75, 1.0)
    """Ridge-filter scales as multiples of the expected lateral sigma."""
    threshold_k: float = 4.0
    """Automatic threshold: median + k × robust SD of the ridge response."""
    threshold: float | None = None
    """Absolute ridge threshold; overrides ``threshold_k`` when set."""
    relative_threshold: float = 0.25
    """Least fraction of the local ridge maximum (within one width) a mask pixel needs."""
    min_object_length_um: float = 0.5
    """Mask objects whose skeleton is shorter than this are dropped."""

    spur_factor: float = 1.0
    """End branches up to the junction trim length are pruned from the skeleton graph;
    those longer than this (× lateral width) are taken for the ends of other filaments
    and still count as neighbours (SEG-06); shorter ones are artefacts of the mask."""

    # Selection (SEG-03 … SEG-10, SEG-14)
    junction_trim_factor: float = 2.0
    min_length_um: float = 1.0
    min_curvature_radius_um: float = 2.0
    isolation_factor: float = 3.0
    max_tilt_deg: float = 10.0
    min_snr: float = 10.0
    min_sbr: float = 1.5
    camera_offset: float = 0.0
    """Detector offset in counts, removed from the background before the SBR."""
    bundle_factor: float = 1.6
    outlier_mad: float = 4.0
    saturation_level: float | None = None
    """Counts at or above this are saturated; by default from the data type and plateau."""
    min_segments: int = 15
    min_length_total_um: float = 20.0

    # Measurement (MET-01 … MET-06)
    station_spacing_um: float = 0.1
    window_um: float = 0.3
    """Profiles are averaged over this length along the segment."""
    profile_half_width_factor: float = 4.0
    refine_passes: int = 1
    """Re-fit the centreline through the measured station centres this many times."""
    lateral_slope: bool = True
    """Fit a linear background slope to lateral profiles (MET-01)."""
    min_r_squared: float = 0.8
    max_relative_se: float = 0.25
    min_station_fraction: float = 0.5
    """Fraction of stations that must pass for a segment to be measured."""

    # Summaries (MET-05)
    length_weighted: bool = True
    bootstrap_draws: int = 2000
    seed: int = 0

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, tuple):
                if not value or any(v <= 0 for v in value):
                    raise ValueError(f"{item.name} must be non-empty and positive, got {value}")
            elif value < 0:
                raise ValueError(f"{item.name} must not be negative, got {value}")
        if self.station_spacing_um <= 0 or self.window_um <= 0:
            raise ValueError("station_spacing_um and window_um must be positive")
        if not 0 < self.min_station_fraction <= 1:
            raise ValueError("min_station_fraction must be in (0, 1]")

    def to_dict(self) -> dict[str, Any]:
        """Return the settings as plain data (lists for tuples)."""
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AnalysisSettings:
        """Return settings from :meth:`to_dict` output; unknown keys are an error."""
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown analysis setting(s): {unknown}")
        values: dict[str, Any] = {
            k: tuple(v) if isinstance(v, list) else v for k, v in data.items()
        }
        return cls(**values)


__all__ = ["AnalysisSettings"]
