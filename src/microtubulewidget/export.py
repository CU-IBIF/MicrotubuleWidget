"""CSV and JSON export of a field result (REP-04, M2 subset).

Files written for an output stem ``<stem>``:

``<stem>_segments.csv``
    One row per segment: decision, lengths, widths with standard errors,
    signal metrics, and geometry.
``<stem>_stations.csv``
    One row per station: status, position, lateral and axial fits.
``<stem>_field.csv``
    One row per quantity (lateral, axial) with the field summary.
``<stem>_centrelines.csv``
    Points along each segment's centreline every 50 nm, for other tools.
``<stem>_profiles.csv``
    Measured and expected profiles for the comparison plot (THE-05).
``<stem>_run.json``
    Settings, versions, inputs, counts, checks, warnings, and expectations.

Numbers are written with ``repr`` precision, so a re-read file gives the
same values (NFR-04); missing values are empty cells.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from microtubulewidget.__about__ import __version__
from microtubulewidget.acquisition import LIGHT_SETTINGS, light_values
from microtubulewidget.analysis import FieldResult
from microtubulewidget.compare.pair import PairResult
from microtubulewidget.expectations import Expectations, profile_rows
from microtubulewidget.measure.fit import ProfileFit
from microtubulewidget.measure.stats import Summary

CENTRELINE_STEP_UM = 0.05

SEGMENT_COLUMNS = (
    "segment",
    "status",
    "length_um",
    "measured_length_um",
    "stations",
    "stations_ok",
    "lateral_fwhm_nm",
    "lateral_fwhm_se_nm",
    "profile_fwhm_nm",
    "profile_fwhm_se_nm",
    "axial_fwhm_nm",
    "axial_fwhm_se_nm",
    "peak",
    "background",
    "snr",
    "sbr",
    "integral",
    "focus_um",
    "tilt_deg",
    "min_radius_um",
    "saturated",
    "centre_y_um",
    "centre_x_um",
    "manual",
)
STATION_COLUMNS = (
    "segment",
    "station",
    "s_um",
    "status",
    "saturated",
    "z_um",
    "y_um",
    "x_um",
    "tangent_y",
    "tangent_x",
    "lateral_fwhm_nm",
    "lateral_fwhm_se_nm",
    "lateral_r_squared",
    "lateral_amplitude",
    "lateral_offset",
    "lateral_slope",
    "axial_fwhm_nm",
    "axial_fwhm_se_nm",
    "axial_r_squared",
    "pixels",
)
FIELD_COLUMNS = (
    "quantity",
    "status",
    "segments",
    "length_um",
    "mean_nm",
    "ci95_low_nm",
    "ci95_high_nm",
    "sd_nm",
    "median_nm",
    "q1_nm",
    "q3_nm",
    "expected_nm",
    "corrected_nm",
    "predicted_nm",
    "ratio_predicted",
    "bead_predicted_nm",
    "ratio_bead",
    "spec_status",
    *LIGHT_SETTINGS,
)
PROFILE_COLUMNS = ("quantity", "source", "position_um", "value")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool | np.bool_):
        return "true" if value else "false"
    if isinstance(value, float | np.floating):
        number = float(value)
        return "" if math.isnan(number) else repr(number)
    return str(value)


def _write(path: Path, columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_cell(v) for v in row])
    return path


def _fit(fit: ProfileFit | None, scale: float = 1000.0) -> tuple[Any, ...]:
    if fit is None:
        return (None, None, None)
    return (fit.fwhm * scale, fit.fwhm_se * scale, fit.r_squared)


def segment_rows(result: FieldResult) -> list[tuple[Any, ...]]:
    """Return the rows of the segment table."""
    rows = []
    for segment in result.segments:
        m = segment.measurement
        middle = m.centreline.position([m.centreline.length_um / 2.0])[0]
        rows.append(
            (
                segment.index,
                segment.status,
                m.centreline.length_um,
                m.measured_length_um,
                len(m.stations),
                m.n_ok,
                m.lateral_fwhm_nm,
                m.lateral_fwhm_se_nm,
                m.profile_fwhm_nm,
                m.profile_fwhm_se_nm,
                m.axial_fwhm_nm,
                m.axial_fwhm_se_nm,
                m.peak,
                m.background,
                m.snr,
                segment.sbr,
                m.integral,
                m.focus_um,
                m.tilt_deg,
                m.min_radius_um,
                m.saturated,
                float(middle[0]),
                float(middle[1]),
                segment.manual,
            )
        )
    return rows


def station_rows(result: FieldResult) -> list[tuple[Any, ...]]:
    """Return the rows of the station table."""
    rows = []
    for segment in result.segments:
        for number, s in enumerate(segment.measurement.stations, start=1):
            lateral = s.lateral
            rows.append(
                (
                    segment.index,
                    number,
                    s.s_um,
                    s.status,
                    s.saturated,
                    *s.centre_um,
                    *s.tangent,
                    *_fit(lateral),
                    lateral.amplitude if lateral else None,
                    lateral.offset if lateral else None,
                    lateral.slope if lateral else None,
                    *_fit(s.axial),
                    s.n_pixels,
                )
            )
    return rows


def _summary_row(
    name: str,
    result: FieldResult,
    summary: Summary | None,
    expected_nm: float,
    corrected: float,
    theory: tuple[Any, ...],
) -> tuple[Any, ...]:
    values: tuple[Any, ...] = (None,) * 7
    if summary is not None:
        values = (
            summary.mean,
            summary.ci95_low,
            summary.ci95_high,
            summary.sd,
            summary.median,
            summary.q1,
            summary.q3,
        )
    return (
        name,
        result.status,
        len(result.accepted),
        result.accepted_length_um,
        *values,
        expected_nm,
        corrected,
        *theory,
    )


def field_rows(
    result: FieldResult,
    expectations: Expectations | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> list[tuple[Any, ...]]:
    """Return the rows of the field table (lateral, axial).

    ``expected_nm`` is the width that set the analysis scales;
    ``predicted_nm`` the theoretical prediction (THE-01) and
    ``bead_predicted_nm`` the bead-based one (THE-03), with measured /
    expected ratios (THE-02) and the spec status (THE-04). The last columns
    are the measured channel's exposure and laser settings from ``inputs``,
    empty where they are not known (IMP-12).
    """
    axial, lateral = result.expected_fwhm_um
    e = expectations
    theory: dict[str, tuple[Any, ...]] = {"lateral": (None,) * 5, "axial": (None,) * 5}
    if e is not None:
        for quantity, ratio, bead_ratio in (
            ("lateral", e.ratio_lateral, e.bead_ratio_lateral),
            ("axial", e.ratio_axial, e.bead_ratio_axial),
        ):
            predicted = getattr(e.prediction, f"{quantity}_nm") if e.prediction else None
            bead = getattr(e.bead.prediction, f"{quantity}_nm") if e.bead else None
            theory[quantity] = (predicted, ratio, bead, bead_ratio, e.spec_status)
    light = light_values(inputs or {})
    return [
        (
            *_summary_row(
                "lateral",
                result,
                result.lateral,
                lateral * 1000.0,
                result.lateral_corrected_nm,
                theory["lateral"],
            ),
            *light,
        ),
        (
            *_summary_row(
                "axial", result, result.axial, axial * 1000.0, math.nan, theory["axial"]
            ),
            *light,
        ),
    ]


def centreline_rows(result: FieldResult) -> list[tuple[Any, ...]]:
    """Return points along every centreline, every :data:`CENTRELINE_STEP_UM`."""
    rows = []
    for segment in result.segments:
        curve = segment.measurement.centreline
        count = max(2, math.ceil(curve.length_um / CENTRELINE_STEP_UM) + 1)
        s_values = np.linspace(0.0, curve.length_um, count)
        for s, (y, x) in zip(s_values, curve.position(s_values), strict=True):
            rows.append((segment.index, segment.status, float(s), float(y), float(x)))
    return rows


def software_versions() -> dict[str, str | None]:
    """Return the versions of MicrotubuleWidget and PSFWidget (QA-03)."""
    try:
        from importlib.metadata import version

        psfwidget_version: str | None = version("psfwidget")
    except Exception:  # pragma: no cover - psfwidget is a dependency
        psfwidget_version = None
    return {"microtubulewidget": __version__, "psfwidget": psfwidget_version}


def run_record(
    result: FieldResult,
    inputs: dict[str, Any] | None = None,
    expectations: Expectations | None = None,
) -> dict[str, Any]:
    """Return the run record: versions, inputs, settings, checks, counts, and expectations."""
    return {
        "software": software_versions(),
        "inputs": inputs or {},
        "voxel_size_um": list(result.voxel_size_um),
        "expected_fwhm_um": {
            "axial": result.expected_fwhm_um[0],
            "lateral": result.expected_fwhm_um[1],
        },
        "tube": {"inner_nm": result.tube.inner_nm, "outer_nm": result.tube.outer_nm},
        "settings": result.settings.to_dict(),
        "status": result.status,
        "counts": result.counts(),
        "accepted_length_um": result.accepted_length_um,
        "saturation_level": result.saturation_level,
        "saturated_fraction": result.saturated_fraction,
        "warnings": list(result.warnings),
        "expectations": None if expectations is None else expectations.as_dict(),
    }


PAIR_SEGMENT_COLUMNS = (
    "reference_segment",
    "enhanced_segment",
    "coverage",
    "common_length_um",
    "reference_lateral_nm",
    "enhanced_lateral_nm",
    "ratio_lateral",
    "reference_axial_nm",
    "enhanced_axial_nm",
    "ratio_axial",
    "reference_stations",
    "enhanced_stations",
    "reference_peak",
    "enhanced_peak",
    "reference_integral",
    "enhanced_integral",
)
"""Columns of ``<pair>_pair_segments.csv`` (CMP-03)."""


def write_pair_outputs(
    pair: PairResult,
    directory: str | Path,
    stem: str,
    *,
    inputs: dict[str, Any] | None = None,
    overwrite: bool = False,
) -> list[Path]:
    """Write the matched segments and the pair record; return the paths written.

    Raises
    ------
    FileExistsError
        If an output exists and ``overwrite`` is false.
    """
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    segments, record = out / f"{stem}_pair_segments.csv", out / f"{stem}_pair.json"
    if not overwrite:
        existing = [str(p) for p in (segments, record) if p.exists()]
        if existing:
            raise FileExistsError(f"output exists (use --overwrite): {', '.join(existing)}")
    rows = [tuple(m.as_row()[c] for c in PAIR_SEGMENT_COLUMNS) for m in pair.matches]
    _write(segments, PAIR_SEGMENT_COLUMNS, rows)
    data = {"software": software_versions(), "inputs": inputs or {}, "pair": pair.as_dict()}
    record.write_text(
        json.dumps(_finite(data), indent=2, sort_keys=True, allow_nan=False, default=_json_default)
        + "\n",
        encoding="utf-8",
    )
    return [segments, record]


def _finite(value: Any) -> Any:
    """Replace NaN and infinities by ``None``, for strict JSON."""
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_finite(v) for v in value]
    if isinstance(value, float | np.floating) and not math.isfinite(float(value)):
        return None
    return value


def write_outputs(
    result: FieldResult,
    directory: str | Path,
    stem: str,
    *,
    inputs: dict[str, Any] | None = None,
    expectations: Expectations | None = None,
    overwrite: bool = False,
) -> list[Path]:
    """Write the CSV tables and the run record; return the paths written.

    Raises
    ------
    FileExistsError
        If an output exists and ``overwrite`` is false.
    """
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    targets = {
        name: out / f"{stem}_{name}"
        for name in (
            "segments.csv",
            "stations.csv",
            "field.csv",
            "centrelines.csv",
            "profiles.csv",
            "run.json",
        )
    }
    if not overwrite:
        existing = [str(p) for p in targets.values() if p.exists()]
        if existing:
            raise FileExistsError(f"output exists (use --overwrite): {', '.join(existing)}")
    written = [
        _write(targets["segments.csv"], SEGMENT_COLUMNS, segment_rows(result)),
        _write(targets["stations.csv"], STATION_COLUMNS, station_rows(result)),
        _write(targets["field.csv"], FIELD_COLUMNS, field_rows(result, expectations, inputs)),
        _write(
            targets["centrelines.csv"],
            ("segment", "status", "s_um", "y_um", "x_um"),
            centreline_rows(result),
        ),
        _write(
            targets["profiles.csv"],
            PROFILE_COLUMNS,
            [tuple(r[c] for c in PROFILE_COLUMNS) for r in profile_rows(result, expectations)],
        ),
    ]
    record = run_record(result, inputs, expectations)
    targets["run.json"].write_text(
        json.dumps(record, indent=2, sort_keys=True, allow_nan=False, default=_json_default)
        + "\n",
        encoding="utf-8",
    )
    written.append(targets["run.json"])
    return written


def _json_default(value: Any) -> Any:
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


__all__ = [
    "CENTRELINE_STEP_UM",
    "FIELD_COLUMNS",
    "PAIR_SEGMENT_COLUMNS",
    "PROFILE_COLUMNS",
    "SEGMENT_COLUMNS",
    "STATION_COLUMNS",
    "centreline_rows",
    "field_rows",
    "run_record",
    "segment_rows",
    "software_versions",
    "station_rows",
    "write_outputs",
    "write_pair_outputs",
]
