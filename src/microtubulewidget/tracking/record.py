"""Build database records from an analysed field or pair (TRK-01, TRK-02, QA-01, QA-03, QA-04)."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from microtubulewidget.compare.pair import PairResult
from microtubulewidget.tracking.metrics import field_metrics, pair_metrics
from microtubulewidget.tracking.store import (
    FieldRecord,
    MTConfiguration,
    PairRecord,
    SegmentRow,
    TrackingError,
)

if TYPE_CHECKING:
    from microtubulewidget.cli import Analysed


def _finite(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def configuration_of(done: Analysed) -> MTConfiguration:
    """Return the configuration a field's results are filed under (TRK-02).

    Raises
    ------
    TrackingError
        If the image has no instrument id.
    """
    from psfwidget.tracking.store import channel_key

    metadata = done.opened.stack.metadata
    if metadata.instrument_id is None:
        raise TrackingError(
            "recording needs the instrument id: use a profile or --set instrument_id=..."
        )
    channel = metadata.channels[done.opened.roles.tubulin.index]
    modality = None if metadata.modality is None else metadata.modality.value
    return MTConfiguration(
        instrument_id=str(metadata.instrument_id.value),
        objective_id=None if metadata.objective_id is None else str(metadata.objective_id.value),
        channel_key=channel_key(channel),
        modality=None if modality is None else str(getattr(modality, "value", modality)),
        enhancement=done.opened.processing.enhancement,
        processing=done.opened.processing.id,
    )


def acquisition_time(done: Analysed, path: str) -> tuple[datetime, str]:
    """Return the acquisition time from the metadata, or else the file's modification time."""
    acquired = done.opened.stack.metadata.acquired_utc
    if acquired is not None and acquired.value.tzinfo is not None:
        return acquired.value, "metadata"
    return datetime.fromtimestamp(Path(path).stat().st_mtime, tz=UTC), "file-system"


def field_record(
    done: Analysed,
    path: str,
    *,
    slide_id: str | None = None,
    config_sha256: str | None = None,
) -> FieldRecord:
    """Everything the database keeps about an analysed field."""
    from microtubulewidget.export import software_versions

    result, inputs = done.result, done.inputs
    acquired, source = acquisition_time(done, path)
    profile = done.opened.profile
    sample = profile.sample if profile else None
    raw = inputs.get("raw") or {}
    segments = [
        SegmentRow(
            index=s.index,
            status=s.status,
            length_um=_finite(s.length_um),
            lateral_nm=_finite(s.measurement.lateral_fwhm_nm),
            axial_nm=_finite(s.measurement.axial_fwhm_nm),
            data={
                "profile_fwhm_nm": _finite(s.measurement.profile_fwhm_nm),
                "focus_um": _finite(s.measurement.focus_um),
                "tilt_deg": _finite(s.measurement.tilt_deg),
                "snr": _finite(s.measurement.snr),
                "sbr": _finite(s.sbr),
                "peak": _finite(s.measurement.peak),
            },
        )
        for s in result.segments
    ]
    profile_record: dict[str, Any] = inputs.get("profile") or {}
    instrument_record: dict[str, Any] = inputs.get("instrument_profile") or {}
    return FieldRecord(
        configuration=configuration_of(done),
        acquired_utc=acquired,
        date_source=source,
        channel_index=done.opened.roles.tubulin.index,
        file_name=Path(path).name,
        file_path=str(Path(path).resolve()),
        file_sha256=inputs.get("sha256"),
        series=int(inputs.get("series", 0)),
        timepoint=int(inputs.get("timepoint", 0)),
        tile=int(inputs.get("tile", 0)),
        status=result.status,
        spec_status=done.expectations.spec_status,
        metrics=field_metrics(result, done.expectations),
        segments=segments,
        raw_name=raw.get("file"),
        raw_sha256=raw.get("sha256"),
        slide_id=slide_id or (sample.slide_id if sample else None),
        slide_product=sample.product if sample else None,
        slide_lot=sample.lot if sample else None,
        software=software_versions(),
        settings=result.settings.to_dict(),
        inputs=inputs,
        expectations=done.expectations.as_dict(),
        warnings=list(result.warnings),
        profile_sha256=profile_record.get("sha256"),
        psf_profile_sha256=instrument_record.get("sha256"),
        config_sha256=config_sha256,
    )


def pair_record(pair: PairResult, reference_id: int, enhanced_id: int) -> PairRecord:
    """Everything the database keeps about a compared pair."""
    return PairRecord(
        reference_session_id=reference_id,
        enhanced_session_id=enhanced_id,
        kind=pair.kind,
        rule_id=pair.rule_id,
        status=pair.status,
        spec_status=pair.spec_status,
        metrics=pair_metrics(pair),
        data=pair.as_dict(),
    )


__all__ = ["acquisition_time", "configuration_of", "field_record", "pair_record"]
