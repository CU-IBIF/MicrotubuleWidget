"""The field (session) report and the pair report (REP-01, REP-02, REP-06).

Reports are built from PSFWidget's report blocks
(:mod:`psfwidget.report.document`), so HTML and PDF have the same content
and PSFWidget's styling and branding (REP-07).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from psfwidget.report import document as doc

from microtubulewidget.acquisition import LIGHT_SETTINGS, light_settings
from microtubulewidget.analysis import ACCEPTED, EVALUATED
from microtubulewidget.expectations import FAIL, profile_rows
from microtubulewidget.export import software_versions
from microtubulewidget.report import figures

if TYPE_CHECKING:
    from microtubulewidget.analysis import FieldResult
    from microtubulewidget.cli import Analysed
    from microtubulewidget.compare.pair import PairResult
    from microtubulewidget.expectations import Expectations

SEGMENT_SAMPLE = 25
"""Segments listed in the report's segment table; all are in the CSV export."""
SEVERITY_STATUS = {
    "rejection": doc.Status.FAIL,
    "warning": doc.Status.WARNING,
    "ok": doc.Status.PASS,
    "none": doc.Status.NOT_EVALUATED,
}


def fmt(value: Any, digits: int = 0, unit: str = "") -> str:
    """Format a number for a table; "–" for none or not finite."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "–"
    if isinstance(value, float):
        return f"{value:.{digits}f}{unit}"
    return f"{value}{unit}"


def _sourced(item: Any) -> tuple[str, str]:
    if item is None:
        return "–", "missing"
    if isinstance(item, Mapping) and "value" in item:
        note = f" ({item['note']})" if item.get("note") else ""
        return str(item["value"]), f"{item.get('source', '')}{note}"
    return str(item), ""


def metadata_table(metadata: Mapping[str, Any]) -> doc.Table:
    """Acquisition metadata with the origin of every value (IMP-06)."""
    rows: list[tuple[str, ...]] = []
    for key in sorted(metadata):
        value = metadata[key]
        if key == "channels":
            continue
        if key == "voxel_um" and isinstance(value, list):
            text = " × ".join(_sourced(v)[0] for v in value)
            rows.append(("voxel (z, y, x) µm", text, _sourced(value[0])[1] if value else ""))
            continue
        rows.append((key.replace("_", " "), *_sourced(value)))
    for channel in metadata.get("channels") or []:
        for key in ("excitation_nm", "emission_nm", "pinhole_airy", *LIGHT_SETTINGS):
            if channel.get(key) is not None:
                rows.append((f"channel {channel['index']} {key}", *_sourced(channel[key])))
    return doc.Table(("Item", "Value", "Origin"), tuple(rows), caption="Acquisition metadata.")


def light_table(images: Mapping[str, Mapping[str, Any]]) -> doc.Table:
    """Exposure and laser settings of the measured channel of each image (IMP-12).

    ``images`` maps an image's heading to its inputs. Exposure and laser power
    are always listed; the other settings where an image has them.
    """
    settings = {name: light_settings(inputs) for name, inputs in images.items()}
    rows = []
    for key, (label, unit) in LIGHT_SETTINGS.items():
        items = [s[key] for s in settings.values()]
        if key not in ("exposure_ms", "laser_power") and not any(items):
            continue
        cells: list[str] = []
        for item in items:
            value, origin = ("not recorded", "–") if item is None else _sourced(item)
            cells += [f"{value} {unit}".strip() if item is not None else value, origin]
        rows.append((label, *cells))
    header = ["Setting"]
    for name in settings:
        header += [name, "Origin"]
    return doc.Table(
        tuple(header),
        tuple(rows),
        caption=(
            "Light settings of the tubulin channel. Signal levels compare only at the same "
            "settings; laser power is the instrument's setting, not power at the sample (IMP-12)."
        ),
    )


def field_status(done: Analysed, tracking: str = "none") -> doc.Status:
    """Overall status of a field: NOT EVALUATED, FAIL, WARNING, or PASS (REP-06)."""
    result, expectations = done.result, done.expectations
    if result.status != EVALUATED:
        return doc.Status.NOT_EVALUATED
    statuses = [doc.Status.PASS, SEVERITY_STATUS.get(tracking, doc.Status.NOT_EVALUATED)]
    if expectations.spec_status == FAIL:
        statuses.append(doc.Status.FAIL)
    if result.warnings:
        statuses.append(doc.Status.WARNING)
    return doc.worst(statuses)


def _summary_table(done: Analysed) -> doc.Table:
    result, e = done.result, done.expectations
    rows = []
    for quantity, summary in (("lateral", result.lateral), ("axial", result.axial)):
        predicted = None if e.prediction is None else getattr(e.prediction, f"{quantity}_nm")
        bead = None if e.bead is None else getattr(e.bead.prediction, f"{quantity}_nm")
        rows.append(
            (
                f"{quantity} width",
                "–" if summary is None else str(summary.n),
                fmt(None if summary is None else summary.mean),
                "–" if summary is None else f"{summary.ci95_low:.0f} – {summary.ci95_high:.0f}",
                fmt(None if summary is None else summary.median),
                fmt(None if summary is None else summary.sd),
                fmt(predicted),
                fmt(getattr(e, f"ratio_{quantity}"), 2),
                fmt(bead),
                fmt(getattr(e, f"bead_ratio_{quantity}"), 2),
            )
        )
    return doc.Table(
        (
            "Metric",
            "Segments",
            "Mean (nm)",
            "95% CI",
            "Median",
            "SD",
            "Predicted",
            "Ratio",
            "Bead pred.",
            "Ratio (bead)",
        ),
        tuple(rows),
        frozenset(range(1, 10)),
        caption=(
            "Widths over the accepted segments. Ratio: measured / predicted (THE-02); "
            f"line-spread width estimate {fmt(result.lateral_corrected_nm)} nm (MET-08)."
        ),
    )


def _counts_table(done: Analysed) -> doc.Table:
    counts = done.result.counts()
    total = sum(counts.values())
    rows = tuple(
        (k.replace("_", " "), str(n), f"{100 * n / total:.0f}%" if total else "–")
        for k, n in counts.items()
        if n or k == ACCEPTED
    )
    return doc.Table(
        ("Status", "Segments", "Share"),
        rows,
        frozenset({1, 2}),
        caption=f"{total} segments; accepted length {done.result.accepted_length_um:.1f} µm.",
    )


def _checks_table(done: Analysed) -> doc.Table:
    result = done.result
    vz, vy, _ = result.voxel_size_um
    axial, lateral = result.expected_fwhm_um
    rows = [
        (
            "lateral sampling",
            f"{lateral / vy:.1f} pixels per expected FWHM",
            "ok" if lateral / vy >= 2.3 else "under-sampled",
        ),
        (
            "axial sampling",
            f"{axial / vz:.1f} planes per expected FWHM",
            "ok" if axial / vz >= 2.3 else "under-sampled",
        ),
        (
            "saturation",
            f"{100 * result.saturated_fraction:.3f}% of voxels at the level "
            f"{fmt(result.saturation_level)}",
            "ok" if result.saturated_fraction < 0.001 else "check",
        ),
    ]
    return doc.Table(
        ("Check", "Value", "Result"), tuple(rows), caption="Sampling and saturation checks."
    )


def spec_table(checks: Sequence[Any]) -> doc.Table | None:
    """Spec limits and their result (THE-04)."""
    if not checks:
        return None
    return doc.Table(
        ("Limit", "Value", "Limit value", "Result"),
        tuple(
            (
                c.name,
                fmt(float(c.value), 2),
                fmt(float(c.limit), 2),
                doc.Status.PASS if c.passed else doc.Status.FAIL,
            )
            for c in checks
        ),
        frozenset({1, 2}),
        status_column=3,
        caption="Facility spec limits from the microtubule profile.",
    )


def _segment_table(done: Analysed) -> doc.Table:
    segments = sorted(done.result.segments, key=lambda s: (not s.accepted, s.index))
    rows = tuple(
        (
            str(s.index),
            s.status.replace("_", " "),
            fmt(s.length_um, 1),
            fmt(s.measurement.lateral_fwhm_nm),
            fmt(s.measurement.axial_fwhm_nm),
            fmt(s.measurement.focus_um, 2),
            fmt(s.measurement.tilt_deg, 1),
            fmt(s.measurement.snr, 1),
        )
        for s in segments[:SEGMENT_SAMPLE]
    )
    shown = min(len(segments), SEGMENT_SAMPLE)
    return doc.Table(
        ("Segment", "Status", "Length µm", "Lateral nm", "Axial nm", "Focus µm", "Tilt °", "SNR"),
        rows,
        frozenset(range(2, 8)),
        caption=f"{shown} of {len(segments)} segments, accepted first; all in the CSV export.",
    )


def provenance(
    done: Analysed,
    *,
    session_id: int | None,
    operator: str | None,
    extra: Sequence[tuple[str, str]] = (),
) -> doc.KeyValues:
    """Versions, sources and hashes, profiles, operator, and time (REP-06, QA-03, QA-04)."""
    inputs = done.inputs
    raw = inputs.get("raw") or {}
    profile = inputs.get("profile") or {}
    instrument = inputs.get("instrument_profile") or {}
    processing = inputs.get("processing") or {}
    versions = ", ".join(f"{k} {v}" for k, v in software_versions().items() if v)
    rows = [
        ("Source", f"{inputs.get('file', '')}, series {inputs.get('series', 0)}"),
        ("Source SHA-256", str(inputs.get("sha256") or "not computed")),
        ("Raw file", f"{raw.get('file')} ({raw.get('sha256')})" if raw else "none"),
        (
            "Processing",
            f"{processing.get('id', '–')} ({processing.get('source', '')})"
            + (f", {processing['enhancement']}" if processing.get("enhancement") else ""),
        ),
        ("Microtubule profile", f"{profile.get('id', 'none')} {profile.get('sha256', '')}"),
        (
            "Instrument profile",
            f"{instrument.get('id', 'none')} {instrument.get('sha256', '')}",
        ),
        ("Tubulin channel", str(inputs.get("channel", "–"))),
        ("Settings", ", ".join(f"{k}={v}" for k, v in done.result.settings.to_dict().items())),
        ("Software", versions),
        ("Results database session", "not recorded" if session_id is None else str(session_id)),
        ("Operator", operator or "–"),
        *extra,
    ]
    return doc.KeyValues(tuple((k, v) for k, v in rows))


def _montage_caption(result: FieldResult) -> str:
    left_out = figures.montage_left_out(result, figures.MONTAGE_REPORT_TILES)
    caption = (
        "Every segment cropped from the maximum projection on one grey scale, accepted "
        "first: centreline coloured by status, with the segment number and its width or "
        "the reason it was rejected; '(drawn)' marks segments drawn by hand."
    )
    if left_out:
        caption += (
            f" The last {left_out} segment(s) are left out here; the montage files "
            "(--montage) show every segment."
        )
    return caption


def _figure(png: bytes | None, caption: str) -> list[doc.Block]:
    return [] if png is None else [doc.Figure(png, caption)]


def build_field_report(
    done: Analysed,
    *,
    session_id: int | None = None,
    operator: str | None = None,
    tracking: Sequence[tuple[str, str, str]] = (),
    tracking_severity: str = "none",
    branding: doc.Branding | None = None,
) -> doc.Report:
    """Build the report of one analysed field (REP-01).

    ``tracking`` rows are (metric, latest value, status text) from the
    results database, and ``tracking_severity`` the worst Westgard severity
    of the latest session; both are empty when the field is not recorded.
    """
    result = done.result
    status = field_status(done, tracking_severity)
    blocks: list[doc.Block] = [
        doc.StatusLine(status, _status_text(done, status)),
        doc.Heading("Summary"),
        _summary_table(done),
        _counts_table(done),
    ]
    spec = spec_table(done.expectations.checks)
    if spec is not None:
        blocks.append(spec)
    if tracking:
        blocks.append(
            doc.Table(
                ("Tracked metric", "Value", "Control status"),
                tuple(tracking),
                frozenset({1}),
                caption="Latest session against its control limits (Westgard rules).",
            )
        )
    for note in (*result.warnings, *done.expectations.notes):
        blocks.append(doc.Paragraph(note, muted=True))
    field_size = (
        done.volume.shape[-2] * result.voxel_size_um[1],
        done.volume.shape[-1] * result.voxel_size_um[2],
    )
    blocks += [
        doc.Heading("Overview"),
        doc.Figure(
            figures.overview_png(done.volume, result),
            "Maximum projection of the tubulin channel; accepted segments green, rejected "
            "segments coloured by reason.",
        ),
        *_figure(
            figures.histogram_png(result, done.expectations),
            "Widths of the accepted segments, with the predicted and bead-predicted widths.",
        ),
        doc.Heading("Segment montage"),
        doc.Figure(
            figures.montage_png(done.volume, result, max_tiles=figures.MONTAGE_REPORT_TILES),
            _montage_caption(result),
        ),
        doc.Heading("Profiles"),
        *_figure(
            figures.cross_sections_png(result),
            "Example cross-sections (narrowest, median, and widest accepted segment) with "
            "their fits.",
        ),
        *_figure(
            figures.profiles_png(profile_rows(result, done.expectations)),
            "Aligned average profile and fit against the predicted and bead-predicted "
            "profiles (THE-05).",
        ),
        *_figure(
            figures.field_dependence_png(result, field_size),
            "Field dependence: lateral width against focus depth and distance from the "
            "field centre.",
        ),
        doc.Heading("Checks"),
        _checks_table(done),
        doc.Heading("Exposure and laser power"),
        light_table({"Value": done.inputs}),
        doc.PageBreak(),
        doc.Heading("Segments"),
        _segment_table(done),
        doc.Heading("Metadata"),
        metadata_table(done.inputs.get("metadata") or {}),
        doc.Heading("Provenance"),
        provenance(done, session_id=session_id, operator=operator),
    ]
    return doc.Report(
        title="Microtubule resolution: field report",
        subtitle=f"{done.inputs.get('file', '')} · series {done.inputs.get('series', 0)}",
        status=status,
        generated_utc=datetime.now(UTC).replace(microsecond=0),
        blocks=tuple(blocks),
        branding=branding or doc.Branding(),
    )


def _status_text(done: Analysed, status: doc.Status) -> str:
    result = done.result
    if status is doc.Status.NOT_EVALUATED:
        return f"{len(result.accepted)} accepted segments: too few for a field result (SEG-14)."
    if status is doc.Status.FAIL:
        return "a spec limit or a Westgard rejection rule failed"
    if status is doc.Status.WARNING:
        return "evaluated, with warnings (see below)"
    return f"evaluated on {len(result.accepted)} segments; all limits met"


# ---------------------------------------------------------------- pair (REP-02)


def pair_status(pair: PairResult) -> doc.Status:
    """Overall status of a pair (REP-06)."""
    if pair.status != EVALUATED:
        return doc.Status.NOT_EVALUATED
    statuses = [doc.Status.PASS]
    if pair.spec_status == FAIL:
        statuses.append(doc.Status.FAIL)
    if pair.warnings or (pair.signal is not None and pair.signal.warning):
        statuses.append(doc.Status.WARNING)
    return doc.worst(statuses)


def _improvement_rows(pair: PairResult) -> tuple[tuple[str, ...], ...]:
    rows = []
    for quantity, imp, unp, predicted in (
        ("lateral", pair.lateral, pair.unpaired_lateral, pair.predicted_lateral),
        ("axial", pair.axial, pair.unpaired_axial, pair.predicted_axial),
    ):
        if imp is not None:
            rows.append(
                (
                    f"{quantity} (paired)",
                    fmt(imp.factor, 2),
                    f"{imp.ci_low:.2f} – {imp.ci_high:.2f}",
                    str(imp.n),
                    fmt(imp.p_value, 4),
                    fmt(imp.field_ratio, 2),
                    fmt(predicted, 2),
                )
            )
        if unp is not None:
            rows.append(
                (
                    f"{quantity} (unpaired)",
                    fmt(unp.ratio, 2),
                    f"{unp.ci_low:.2f} – {unp.ci_high:.2f}",
                    f"{unp.n_reference} / {unp.n_enhanced}",
                    fmt(unp.p_value, 4),
                    "–",
                    fmt(predicted, 2),
                )
            )
    return tuple(rows)


def _expected_rows(sides: Mapping[str, Expectations]) -> tuple[tuple[str, ...], ...]:
    rows = []
    for side, e in sides.items():
        p = e.prediction
        rows.append(
            (
                side,
                "–" if p is None else p.model,
                fmt(None if p is None else p.lateral_nm),
                fmt(None if p is None else p.axial_nm),
                fmt(e.ratio_lateral, 2),
                fmt(e.ratio_axial, 2),
            )
        )
    return tuple(rows)


def build_pair_report(
    pair: PairResult,
    reference: Analysed,
    enhanced: Analysed,
    *,
    pair_id: int | None = None,
    session_ids: tuple[int | None, int | None] = (None, None),
    operator: str | None = None,
    branding: doc.Branding | None = None,
) -> doc.Report:
    """Build the report of a compared pair (REP-02)."""
    status = pair_status(pair)
    reg = pair.registration
    blocks: list[doc.Block] = [
        doc.StatusLine(
            status,
            f"{pair.kind} comparison, rule {pair.rule_id or 'none'}; "
            f"{len(pair.matches)} matched segments",
        ),
        doc.Heading("Improvement"),
        doc.Table(
            ("Metric", "Factor", "95% CI", "n", "p", "Field ratio", "Predicted"),
            _improvement_rows(pair),
            frozenset(range(1, 7)),
            caption=(
                "Improvement: reference width / enhanced width. Paired: median of the "
                "matched segments' ratios, bootstrap CI, Wilcoxon signed-rank p; unpaired: "
                "ratio of field means, Mann-Whitney p (CMP-04, CMP-05)."
            ),
        ),
    ]
    spec = spec_table(pair.checks)
    if spec is not None:
        blocks.append(spec)
    for note in (*pair.warnings, *pair.notes):
        blocks.append(doc.Paragraph(note, muted=True))
    if reg is not None:
        blocks += [
            doc.Heading("Registration"),
            doc.KeyValues(
                (
                    ("Shift (z, y, x)", " , ".join(f"{v:+.3f}" for v in reg.shift_um) + " µm"),
                    ("Scale (z, y, x)", " , ".join(f"{v:.3f}" for v in reg.scale)),
                    ("Correlation", f"{reg.correlation:.3f}"),
                    ("Overlap", f"{100 * reg.overlap:.0f}%"),
                    ("Error", f"{reg.error:.3f}"),
                )
            ),
        ]
    blocks.append(
        doc.Figure(
            figures.pair_overview_png(
                reference.volume, reference.result, enhanced.volume, enhanced.result, pair
            ),
            "Both images: accepted segments, matched ones green.",
        )
    )
    blocks += _figure(
        figures.ratio_png(pair),
        "Per-segment widths: reference against enhanced, with the measured and predicted "
        "improvement.",
    )
    if pair.signal is not None:
        s = pair.signal
        blocks += [
            doc.Heading("Bleaching check"),
            doc.KeyValues(
                (
                    ("Acquired first", s.first or "unknown"),
                    ("Signal per µm, second / first", fmt(s.integral_ratio, 2)),
                    ("Peak, second / first", fmt(s.peak_ratio, 2)),
                    ("Drop", f"{100 * s.drop:.0f}%"),
                )
            ),
        ]
        if s.warning:
            blocks.append(doc.StatusLine(doc.Status.WARNING, s.warning))
    blocks += [
        doc.Heading("Exposure and laser power"),
        light_table({"Reference": reference.inputs, "Enhanced": enhanced.inputs}),
        doc.Heading("Theory"),
        doc.Table(
            (
                "Image",
                "Model",
                "Predicted lateral nm",
                "Predicted axial nm",
                "Ratio lat.",
                "Ratio ax.",
            ),
            _expected_rows(
                {"reference": reference.expectations, "enhanced": enhanced.expectations}
            ),
            frozenset({2, 3, 4, 5}),
            caption="Predicted widths of each image and measured / predicted ratios.",
        ),
        doc.PageBreak(),
        doc.Heading("Matched segments"),
        doc.Table(
            (
                "Ref.",
                "Enh.",
                "Coverage",
                "Length µm",
                "Ref. lat.",
                "Enh. lat.",
                "Ratio",
                "Ref. ax.",
                "Enh. ax.",
            ),
            tuple(
                (
                    str(m.reference_index),
                    str(m.enhanced_index),
                    f"{100 * m.coverage:.0f}%",
                    fmt(m.common_length_um, 1),
                    fmt(m.reference_lateral_nm),
                    fmt(m.enhanced_lateral_nm),
                    fmt(m.ratio_lateral, 2),
                    fmt(m.reference_axial_nm),
                    fmt(m.enhanced_axial_nm),
                )
                for m in pair.matches[:SEGMENT_SAMPLE]
            ),
            frozenset(range(2, 9)),
            caption=(
                f"{min(len(pair.matches), SEGMENT_SAMPLE)} of {len(pair.matches)} matched "
                "segments; all in the pair CSV export."
            ),
        ),
        doc.Heading("Provenance"),
        provenance(
            reference,
            session_id=session_ids[0],
            operator=operator,
            extra=(
                (
                    "Enhanced source",
                    f"{enhanced.inputs.get('file', '')}, series "
                    f"{enhanced.inputs.get('series', 0)}",
                ),
                ("Enhanced SHA-256", str(enhanced.inputs.get("sha256") or "not computed")),
                (
                    "Enhanced session",
                    "not recorded" if session_ids[1] is None else str(session_ids[1]),
                ),
                ("Results database pair", "not recorded" if pair_id is None else str(pair_id)),
            ),
        ),
    ]
    return doc.Report(
        title="Microtubule resolution: pair report",
        subtitle=f"{pair.reference.name} vs {pair.enhanced.name}",
        status=status,
        generated_utc=datetime.now(UTC).replace(microsecond=0),
        blocks=tuple(blocks),
        branding=branding or doc.Branding(),
    )


__all__ = [
    "SEGMENT_SAMPLE",
    "build_field_report",
    "build_pair_report",
    "field_status",
    "fmt",
    "light_table",
    "metadata_table",
    "pair_status",
    "provenance",
    "spec_table",
]
