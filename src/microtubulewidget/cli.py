"""Command line: ``mtwidget`` (AUT-01; ``info``, ``analyze``, ``pair``, ``track``, ``compare``).

Files are read with PSFWidget's readers and instrument profiles, so metadata,
profiles, and ``--set`` overrides work as in ``psfwidget``. The expected
microtubule width comes from PSFWidget's theoretical PSF for the channel,
convolved with the labelled-microtubule model, unless ``--expected`` gives it.
Exit codes follow PSFWidget: 0 success, 1 not ready (missing metadata),
2 error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.__about__ import __version__
from microtubulewidget.acquisition import (
    LIGHT_SETTINGS,
    ChannelRoleError,
    ChannelRoles,
    ProcessingState,
    analysis_problems,
    apply_role_emission,
    assign_roles,
    metadata_summary,
    processing_state,
    raw_saturated_voxels,
    saturation_note,
)
from microtubulewidget.analysis import FieldResult, analyze_volume, detector_saturation
from microtubulewidget.beadlink import (
    DEFAULT_WINDOW_DAYS,
    BeadLinkError,
    cell_configuration,
    find_bead_reference,
)
from microtubulewidget.compare.matching import DEFAULT_MIN_COVERAGE, DEFAULT_TOLERANCE_UM
from microtubulewidget.compare.pair import PairResult, compare_fields
from microtubulewidget.compare.pairing import PairMember, check_pair, choose_rule
from microtubulewidget.compare.statistics import DEFAULT_MAX_SIGNAL_DROP
from microtubulewidget.compat import IncompatiblePSFWidgetError, require_compatible_psfwidget
from microtubulewidget.expectations import Expectations, evaluate
from microtubulewidget.export import write_outputs, write_pair_outputs
from microtubulewidget.light import with_light
from microtubulewidget.profiles import (
    MicrotubuleProfile,
    MicrotubuleProfileError,
    is_microtubule_profile,
    load_microtubule_profile,
)
from microtubulewidget.segment.masks import nucleus_mask, region_mask
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.theory import TubeModel, expected_width_um
from microtubulewidget.theory.predict import predict_width

EXIT_OK = 0
EXIT_NOT_READY = 1
EXIT_ERROR = 2
EXIT_SPEC_FAIL = 3


class NotReadyError(Exception):
    """Raised when a stack lacks what the analysis needs."""


def _add_input_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("path", help="an .nd2, .lif, .czi, .tif, or .tiff file")
    command.add_argument("--series", type=int, default=0, help="series index (default: 0)")
    _add_source_options(command)
    command.add_argument(
        "--processing",
        help="processing of the image: a profile processing id, 'raw', or a description",
    )


def _add_source_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--timepoint", type=int, default=0, help="timepoint (default: 0)")
    command.add_argument("--tile", type=int, default=0, help="mosaic tile index (default: 0)")
    command.add_argument(
        "--profile",
        help="microtubule profile, or a PSFWidget instrument profile (TOML file)",
    )
    command.add_argument("--objective", help="id of the profile objective to use")
    command.add_argument(
        "--set",
        dest="assignments",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override a metadata value, as in psfwidget; may be repeated",
    )
    command.add_argument(
        "--tubulin",
        "--channel",
        dest="tubulin",
        type=int,
        help="tubulin channel index (default: by profile role, emission, or name)",
    )
    command.add_argument("--nucleus", type=int, help="nucleus (DAPI) channel index")
    command.add_argument("--actin", type=int, help="actin (phalloidin) channel index")
    command.add_argument("--no-hash", action="store_true", help="skip the SHA-256 hash")


def _add_analysis_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--setting",
        dest="settings",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="change an analysis setting, e.g. --setting min_snr=8; may be repeated",
    )
    command.add_argument(
        "--settings-file",
        metavar="FILE",
        help="analysis settings saved by the analysis widget (or a profile's [analysis]), "
        "applied on top of the profile; --setting still changes them (SEG-17)",
    )
    command.add_argument(
        "--manual-segments",
        metavar="FILE",
        help="JSON list of microtubule centrelines drawn by hand, each a list of [y, x] "
        "pixel vertices, measured as segments and marked in the result (SEG-16)",
    )
    command.add_argument(
        "--psf-db",
        help="PSFWidget results database, read-only, for bead-predicted widths (THE-03)",
    )
    command.add_argument(
        "--bead-window",
        type=float,
        default=DEFAULT_WINDOW_DAYS,
        metavar="DAYS",
        help=f"largest time from the bead session (default: {DEFAULT_WINDOW_DAYS:g} days)",
    )
    command.add_argument("--out", default=".", help="output folder (default: current folder)")
    command.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    command.add_argument(
        "--db", help="results database (SQLite) to record the results in (TRK-01)"
    )
    command.add_argument("--slide", help="slide id, instead of the profile's (TRK-04)")
    command.add_argument("--config-sha256", help=argparse.SUPPRESS)  # set by mtwidget run
    command.add_argument("--user", help="name recorded with the results (default: login name)")
    command.add_argument(
        "--record-again",
        action="store_true",
        help="record a file that is already in the database",
    )
    command.add_argument(
        "--fail-on-spec",
        action="store_true",
        help=f"exit with {EXIT_SPEC_FAIL} if a spec limit failed",
    )
    add_report_options(command)


def add_report_options(command: argparse.ArgumentParser, *, workbook: bool = True) -> None:
    """Options of the reports: formats, workbook, page, file names, branding (REP-04 … REP-07)."""
    command.add_argument(
        "--report", metavar="FORMATS", help="write the report: html, pdf, or html,pdf"
    )
    if workbook:
        command.add_argument("--xlsx", action="store_true", help="also write an Excel workbook")
        command.add_argument(
            "--montage",
            metavar="FORMATS",
            help="also write a montage image of the segmented microtubules: png, tif, or "
            "png,tif (REP-01)",
        )
    command.add_argument(
        "--report-template",
        metavar="TEMPLATE",
        help="report file name below --out, with {instrument}, {date}, {file_stem}, ... tokens",
    )
    command.add_argument("--page-size", choices=("letter", "a4"), default="letter")
    command.add_argument("--facility", help="facility name on the report")
    command.add_argument("--logo", help="logo (PNG or JPEG) on the report")
    command.add_argument("--footer", help="footer text on every page")


def report_options(args: argparse.Namespace) -> Any:
    """Return the report options of the command line."""
    from psfwidget.report.document import Branding

    from microtubulewidget.report.publish import ReportOptions, parse_formats, parse_montage

    return ReportOptions(
        formats=parse_formats(args.report),
        xlsx=bool(getattr(args, "xlsx", False)),
        montage=parse_montage(getattr(args, "montage", None)),
        page_size=args.page_size,
        template=args.report_template,
        branding=Branding(
            facility=args.facility or "",
            logo=None if args.logo is None else Path(args.logo),
            footer=args.footer or "",
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="mtwidget",
        description="Microtubule width measurement for resolution QC, alongside PSFWidget.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")
    info = commands.add_parser(
        "info",
        help="show a file's series, metadata with sources, channel roles, and processing",
        description=(
            "Show the series in a file and, for the chosen series, the metadata the "
            "analysis uses with where each value came from, the channel roles, and the "
            "processing state."
        ),
    )
    _add_input_options(info)
    info.set_defaults(run=_run_info)

    run = commands.add_parser(
        "analyze",
        help="segment microtubules in a file, measure widths, and write CSV results",
        description=(
            "Segment microtubules in the tubulin channel, measure lateral and axial widths, "
            "and write <name>_segments.csv, _stations.csv, _field.csv, _centrelines.csv, and "
            "_run.json to the output folder."
        ),
    )
    _add_input_options(run)
    run.add_argument(
        "--raw",
        help="raw (unprocessed) acquisition of the same field, for the saturation check",
    )
    run.add_argument("--raw-series", type=int, default=0, help="series of the raw file")
    run.add_argument(
        "--expected",
        metavar="AXIAL,LATERAL",
        help="expected microtubule FWHM in µm, instead of the theoretical value",
    )
    _add_analysis_options(run)
    run.set_defaults(run=_run_analyze)

    pair = commands.add_parser(
        "pair",
        help="compare a reference and an enhanced (SR) image of the same field",
        description=(
            "Analyse a reference (e.g. confocal) and an enhanced (SR) image, register them, "
            "match segments, and report improvement factors with 95%% CIs, a paired test, "
            "and a bleaching check (CMP-01 … CMP-07). Both images may be series of one "
            "file. With --unpaired, images of different fields are compared by their field "
            "summaries only. Writes each image's outputs and <pair>_pair_segments.csv and "
            "_pair.json."
        ),
    )
    pair.add_argument("reference", help="reference image file (e.g. confocal)")
    pair.add_argument(
        "enhanced",
        nargs="?",
        help="enhanced image file (e.g. Airyscan, NSPARC, Live-SR); leave out when one file "
        "holds both, e.g. confocal and Airyscan-processed channels, and give "
        "--reference-tubulin and --enhanced-tubulin",
    )
    for side in ("reference", "enhanced"):
        pair.add_argument(
            f"--{side}-series", type=int, default=0, help=f"series of the {side} image"
        )
        pair.add_argument(
            f"--{side}-set",
            dest=f"{side}_assignments",
            action="append",
            default=[],
            metavar="KEY=VALUE",
            help=f"metadata override for the {side} image only; may be repeated",
        )
        pair.add_argument(f"--{side}-processing", help=f"processing of the {side} image")
        for role in ("tubulin", "nucleus"):
            pair.add_argument(
                f"--{side}-{role}",
                type=int,
                metavar="INDEX",
                help=f"{role} channel of the {side} image (default: --{role}); with one "
                "file for both images, e.g. its confocal and Airyscan channels",
            )
    _add_source_options(pair)
    _add_analysis_options(pair)
    pair.add_argument("--rule", help="pair rule id of the profile (default: the one that fits)")
    pair.add_argument(
        "--unpaired",
        action="store_true",
        help="the images show different fields: compare field summaries only (CMP-05)",
    )
    pair.add_argument(
        "--match-tolerance",
        type=float,
        default=1000.0 * DEFAULT_TOLERANCE_UM,
        metavar="NM",
        help="largest centreline distance of matched segments (default: %(default)g nm)",
    )
    pair.add_argument(
        "--match-coverage",
        type=float,
        default=DEFAULT_MIN_COVERAGE,
        metavar="FRACTION",
        help="least matched fraction of the shorter segment (default: %(default)g)",
    )
    pair.add_argument(
        "--max-signal-drop",
        type=float,
        default=DEFAULT_MAX_SIGNAL_DROP,
        metavar="FRACTION",
        help="signal drop between the images that warns of bleaching (default: %(default)g)",
    )
    pair.set_defaults(run=_run_pair)
    from microtubulewidget.automation.commands import add_parsers as add_automation_parsers
    from microtubulewidget.glp import add_parsers as add_glp_parsers
    from microtubulewidget.tracking.commands import add_parsers

    add_parsers(commands)
    add_glp_parsers(commands)
    add_automation_parsers(commands)
    return parser


def parse_settings(
    assignments: Sequence[str], base: AnalysisSettings | None = None
) -> AnalysisSettings:
    """Build analysis settings from ``key=value`` strings, on top of ``base``.

    Raises
    ------
    ValueError
        If an assignment is malformed, a key unknown, or a value invalid.
    """
    current = (base or AnalysisSettings()).to_dict()
    values: dict[str, Any] = {}
    for item in assignments:
        key, sep, text = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"setting must be KEY=VALUE, got {item!r}")
        if key not in current:
            raise ValueError(f"unknown analysis setting {key!r}")
        values[key] = _convert(key, text.strip(), current[key])
    return AnalysisSettings.from_dict({**current, **values})


def _file_record(path: str) -> dict[str, str]:
    data = Path(path).read_bytes()
    return {"file": Path(path).name, "sha256": hashlib.sha256(data).hexdigest()}


def read_manual_segments(path: str | None) -> list[list[list[float]]]:
    """Read centrelines drawn by hand from a JSON file (SEG-16).

    The file holds a list of paths, each a list of ``[y, x]`` pixel vertices, as
    recorded in a result's inputs (``manual_segments_yx_px``); a JSON object with
    that key (a result's ``inputs``) also works.
    """
    if not path:
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get(
            "manual_segments_yx_px", data.get("inputs", {}).get("manual_segments_yx_px")
        )
    if not isinstance(data, list) or not all(
        isinstance(p, list) and len(p) >= 2 and all(len(v) >= 2 for v in p) for p in data
    ):
        raise ValueError(f"{Path(path).name}: expected a list of paths of [y, x] vertices")
    return [[[float(v[-2]), float(v[-1])] for v in p] for p in data]


def settings_of(args: argparse.Namespace, profile: MicrotubuleProfile | None) -> AnalysisSettings:
    """Return the analysis settings: the profile's, then a settings file's, then --setting."""
    from microtubulewidget.settings import load_settings

    base = profile.settings if profile else None
    path = getattr(args, "settings_file", None)
    if path:
        base = load_settings(path, base)
    return parse_settings(args.settings, base)


def _convert(key: str, text: str, default: Any) -> Any:
    try:
        if isinstance(default, bool):
            if text.lower() not in {"true", "false", "1", "0", "yes", "no"}:
                raise ValueError(text)
            return text.lower() in {"true", "1", "yes"}
        if isinstance(default, int):
            return int(text)
        if isinstance(default, list):
            return [float(v) for v in text.split(",") if v.strip()]
        if isinstance(default, str):
            return text
        if text.lower() in {"none", ""}:
            return None
        return float(text)
    except ValueError as exc:
        raise ValueError(f"invalid value for {key}: {text!r}") from exc


def parse_expected(text: str) -> tuple[float, float]:
    """Parse ``AXIAL,LATERAL`` (µm)."""
    parts = [p.strip() for p in text.split(",")]
    try:
        axial, lateral = (float(p) for p in parts)
    except ValueError as exc:
        raise ValueError(f"--expected must be AXIAL,LATERAL in µm, got {text!r}") from exc
    if axial <= 0 or lateral <= 0:
        raise ValueError(f"expected widths must be positive, got {text!r}")
    return (axial, lateral)


def channel_theory_of(stack: Any, channel: int) -> Any:
    """Return PSFWidget's theory for a channel of a stack.

    Raises
    ------
    NotReadyError
        If the theory lacks a value it needs.
    """
    from psfwidget.theory.model import TheoryUnavailableError, channel_theory

    try:
        return channel_theory(stack.metadata.channels[channel], stack.metadata)
    except TheoryUnavailableError as exc:
        raise NotReadyError(
            f"no theoretical width: {exc}; give --expected or the metadata"
        ) from exc


def theoretical_expected(
    stack: Any, channel: int, tube: TubeModel | None = None
) -> tuple[float, float]:
    """Return the expected width ``(axial, lateral)`` in µm from PSFWidget's theory.

    This Gaussian estimate sets the analysis scales; the reported prediction
    (THE-01) is :func:`~microtubulewidget.theory.predict.predict_width`.

    Raises
    ------
    NotReadyError
        If the theory lacks a value it needs.
    """
    return theory_width_um(channel_theory_of(stack, channel), tube)


def theory_width_um(theory: Any, tube: TubeModel | None = None) -> tuple[float, float]:
    """Return the Gaussian expected width ``(axial, lateral)`` in µm of a PSFWidget theory.

    Image-scanning modes use the ISM widths, so an SR image's scales fit its
    resolution.
    """
    lateral = theory.ism_lateral_um if theory.ism_lateral_um is not None else theory.lateral_um
    axial = theory.ism_axial_um if theory.ism_axial_um is not None else theory.axial_um
    return expected_width_um(axial, lateral, tube or TubeModel())


def format_text(result: FieldResult, name: str, expectations: Expectations | None = None) -> str:
    """Return a short text summary of a result."""
    counts = ", ".join(f"{k} {v}" for k, v in result.counts().items() if v)
    lines = [
        f"{name}: {result.status}",
        f"  segments: {counts or 'none'}; accepted length {result.accepted_length_um:.1f} µm",
    ]
    axial, lateral = result.expected_fwhm_um
    for label, summary, expected in (
        ("lateral", result.lateral, lateral),
        ("axial", result.axial, axial),
    ):
        if summary is not None:
            lines.append(
                f"  {label} width: {summary.mean:.1f} nm "
                f"(95% CI {summary.ci95_low:.1f}–{summary.ci95_high:.1f}, SD {summary.sd:.1f}, "
                f"n {summary.n}); expected {1000 * expected:.1f} nm"
            )
    e = expectations
    if e is not None:
        if e.prediction is not None:
            lines.append(
                f"  predicted ({e.prediction.model}): lateral {e.prediction.lateral_nm:.1f} nm, "
                f"axial {e.prediction.axial_nm:.1f} nm; measured/predicted "
                f"{e.ratio_lateral:.2f}, {e.ratio_axial:.2f}"
            )
        if e.bead is not None:
            bead = e.bead.prediction
            lines.append(
                f"  from beads (session {e.bead.session_id}, {e.bead.configuration}): lateral "
                f"{bead.lateral_nm:.1f} nm, axial {bead.axial_nm:.1f} nm; "
                f"measured/bead-predicted {e.bead_ratio_lateral:.2f}, {e.bead_ratio_axial:.2f}"
            )
        checks = ", ".join(
            f"{c.name} {c.value:.3g} ≤ {c.limit:g} {'pass' if c.passed else 'FAIL'}"
            for c in e.checks
        )
        lines.append(f"  spec: {e.spec_status}" + (f" ({checks})" if checks else ""))
        lines += [f"  note: {n}" for n in e.notes]
    lines += [f"  warning: {w}" for w in result.warnings]
    return "\n".join(lines)


@dataclass
class OpenedField:
    """A stack with its profile, channel roles, and processing state."""

    stack: Any
    profile: MicrotubuleProfile | None
    instrument: Any
    roles: ChannelRoles
    processing: ProcessingState
    warnings: list[str]


def _load_profiles(path: str | None) -> tuple[MicrotubuleProfile | None, Any]:
    if not path:
        return None, None
    if is_microtubule_profile(path):
        profile = load_microtubule_profile(path)
        return profile, profile.instrument
    from psfwidget.profiles import load_profile

    return None, load_profile(path)


def _read(path: str, series: int, args: argparse.Namespace, instrument: Any) -> Any:
    from psfwidget.io import parse_assignments, read_stack

    overrides = parse_assignments(args.assignments) if args.assignments else None
    return read_stack(
        path,
        series=series,
        timepoint=args.timepoint,
        tile=args.tile,
        profile=instrument,
        objective_id=args.objective,
        overrides=overrides,
        compute_hash=not args.no_hash,
    )


def _with_sample(stack: Any, profile: MicrotubuleProfile | None) -> Any:
    """Take the sample (mountant) RI from the profile unless the user set one."""
    from psfwidget.io import Sourced

    ri = None if profile is None else profile.sample.mountant_ri
    current = stack.metadata.sample_ri
    if ri is None or (current is not None and current.source == "user"):
        return stack
    value = Sourced(ri, "profile", f"mountant of microtubule profile {profile.id}")  # type: ignore[union-attr]
    return stack.with_metadata(replace(stack.metadata, sample_ri=value))


def open_field(args: argparse.Namespace) -> OpenedField:
    """Read a file and identify its channel roles and processing (IMP-03 … IMP-06)."""
    profile, instrument = _load_profiles(args.profile)
    stack = _read(args.path, args.series, args, instrument)
    roles = assign_roles(
        stack.metadata, profile, tubulin=args.tubulin, nucleus=args.nucleus, actin=args.actin
    )
    stack = stack.with_metadata(apply_role_emission(stack.metadata, roles, profile))
    stack = _with_sample(stack, profile)
    stack, unread = with_light(stack)
    state, warnings = processing_state(stack.metadata, profile, args.processing)
    warnings = [*warnings, *unread]
    return OpenedField(stack, profile, instrument, roles, state, warnings)


def _report_not_ready(path: str, problems: list[str]) -> None:
    print(f"mtwidget: {Path(path).name} is not ready for analysis:", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    print(
        "Run 'mtwidget info' to see the metadata, then supply the missing values "
        "with --profile or --set.",
        file=sys.stderr,
    )


def _format_item(item: Any) -> str:
    if item is None:
        return "—"
    note = f"; {item['note']}" if item.get("note") else ""
    return f"{item['value']} ({item['source']}{note})"


def _run_info(args: argparse.Namespace) -> int:
    from psfwidget.io import list_series

    series = list_series(args.path)
    print(f"{Path(args.path).name}: {len(series)} series")
    for info in series:
        sizes = " ".join(f"{k}={v}" for k, v in info.sizes.items())
        marker = "*" if info.index == args.series else " "
        print(f" {marker}{info.index}: {info.name or '(unnamed)'}  {sizes}  {info.dtype}")
    opened = open_field(args)
    summary = metadata_summary(opened.stack.metadata)
    print(f"series {args.series}:")
    print("  voxel (z, y, x) µm: " + ", ".join(_format_item(v) for v in summary["voxel_um"]))
    for key in ("numerical_aperture", "immersion_ri", "modality", "resolution_enhancement"):
        print(f"  {key}: {_format_item(summary[key])}")
    role_of = {
        a.index: a for a in (opened.roles.tubulin, opened.roles.nucleus, opened.roles.actin) if a
    }
    for channel in summary["channels"]:
        role = role_of.get(channel["index"])
        tag = f"  [{role.role}, by {role.source}]" if role else ""
        print(
            f"  channel {channel['index']}: name {_format_item(channel['name'])}, "
            f"emission {_format_item(channel['emission_nm'])}, "
            f"pinhole {_format_item(channel['pinhole_airy'])}{tag}"
        )
        for key, (label, unit) in LIGHT_SETTINGS.items():
            if channel[key] is not None or key in ("exposure_ms", "laser_power"):
                name = f"{label.lower()}{f' ({unit})' if unit else ''}"
                print(f"    {name}: {_format_item(channel[key])}")
    state = opened.processing
    print(f"  processing: {state.id} ({state.source}): {state.description}")
    for warning in opened.warnings:
        print(f"  warning: {warning}")
    problems = analysis_problems(list(opened.stack.problems()), opened.roles.tubulin.index)
    if problems:
        _report_not_ready(args.path, problems)
        return EXIT_NOT_READY
    print("  ready for analysis")
    return EXIT_OK


def _raw_saturation(
    args: argparse.Namespace,
    opened: OpenedField,
    shape: tuple[int, ...],
    settings: AnalysisSettings,
) -> tuple[Any, dict[str, Any]]:
    from psfwidget.analysis import saturation_level

    raw = _read(args.raw, args.raw_series, args, opened.instrument)
    raw_roles = assign_roles(raw.metadata, opened.profile, tubulin=args.tubulin)
    volume = np.asarray(raw.channel(raw_roles.tubulin.index))
    level = detector_saturation(volume, settings.saturation_level, saturation_level(raw))
    voxels = raw_saturated_voxels(volume, shape, level)
    record = {
        "file": Path(args.raw).name,
        "sha256": getattr(raw.provenance, "sha256", None),
        "series": args.raw_series,
        "channel": raw_roles.tubulin.index,
        "saturation_level": level,
    }
    return voxels, record


def _expectations(
    args: argparse.Namespace,
    opened: OpenedField,
    result: FieldResult,
    theory: Any,
    tube: TubeModel,
    notes: list[str],
) -> Expectations:
    """Prediction, bead reference, and spec checks for a field (THE-01 … THE-04)."""
    prediction = predict_width(theory, tube) if theory is not None else None
    bead = None
    if args.psf_db:
        configuration = cell_configuration(opened.stack.metadata, opened.roles.tubulin.index)
        if configuration is None:
            notes.append("no instrument_id: bead results cannot be matched (THE-03)")
        else:
            acquired = opened.stack.metadata.acquired_utc
            bead, found = find_bead_reference(
                args.psf_db,
                configuration,
                None if acquired is None else acquired.value,
                window_days=args.bead_window,
                tube=tube,
            )
            notes.extend(found)
    return evaluate(
        result,
        prediction,
        bead,
        opened.profile.spec if opened.profile else None,
        processed=not opened.processing.is_raw,
        notes=notes,
    )


@dataclass
class Analysed:
    """A field analysed by :func:`analyse`, with what the outputs need."""

    opened: OpenedField
    result: FieldResult
    expectations: Expectations
    inputs: dict[str, Any]
    stem: str
    volume: NDArray[Any]
    args: argparse.Namespace | None = None
    theory: Any = None
    theory_notes: tuple[str, ...] = ()
    """Notes of the prediction before the bead link, to evaluate a reviewed result again."""


def analyse(
    args: argparse.Namespace,
    regions: Sequence[Sequence[Sequence[float]]] = (),
    manual: Sequence[Sequence[Sequence[float]]] = (),
) -> Analysed | int:
    """Open, check, and analyse one field; an exit code if it is not ready.

    ``regions`` are polygons with ``(y, x)`` pixel vertices not to measure, as drawn
    in the GUI (SEG-11); ``manual`` are centrelines of microtubules drawn by hand,
    with ``(y, x)`` pixel vertices (SEG-16), added to those of ``--manual-segments``.
    Both are recorded with the inputs.
    """
    expected = parse_expected(args.expected) if args.expected else None
    manual = [*read_manual_segments(getattr(args, "manual_segments", None)), *manual]
    opened = open_field(args)
    settings = settings_of(args, opened.profile)
    stack = opened.stack
    problems = analysis_problems(list(stack.problems()), opened.roles.tubulin.index)
    if problems:
        _report_not_ready(args.path, problems)
        return EXIT_NOT_READY
    channel = opened.roles.tubulin.index
    tube = opened.profile.sample.tube if opened.profile else TubeModel()
    theory_notes: list[str] = []
    try:
        theory = channel_theory_of(stack, channel)
    except NotReadyError as exc:
        if expected is None:
            print(f"mtwidget: {Path(args.path).name}: {exc}", file=sys.stderr)
            return EXIT_NOT_READY
        theory = None
        theory_notes.append(f"no prediction: {exc} (THE-01)")
    if expected is None:
        expected = theory_width_um(theory, tube)
    volume = np.asarray(stack.channel(channel))
    voxel = tuple(float(v) for v in stack.voxel_size_um)
    from psfwidget.analysis import saturation_level

    raw_voxels, raw_record = (
        _raw_saturation(args, opened, volume.shape, settings) if args.raw else (None, None)
    )
    exclude = None
    if opened.profile is not None and opened.profile.exclude_nucleus:
        if opened.roles.nucleus is None:
            opened.warnings.append(
                "the profile asks to exclude nuclei, but no nucleus channel was found (SEG-11)"
            )
        else:
            exclude = nucleus_mask(
                np.asarray(stack.channel(opened.roles.nucleus.index)),
                voxel[1],
                opened.profile.nucleus_margin_um,
            )
    if regions:
        drawn = region_mask((volume.shape[-2], volume.shape[-1]), regions)
        exclude = drawn if exclude is None else exclude | drawn
    result = analyze_volume(
        volume,
        (voxel[0], voxel[1], voxel[2]),
        expected,
        settings,
        exclude=exclude,
        tube=tube,
        nominal_saturation=saturation_level(stack),
        saturated_voxels=raw_voxels,
        manual_paths=[np.asarray(path, dtype=np.float64) for path in manual],
    )
    note = saturation_note(opened.processing, raw_voxels is not None)
    extra = [*opened.warnings, *([note] if note else [])]
    if extra:
        result = replace(result, warnings=(*result.warnings, *extra))
    provenance = stack.provenance
    profile = opened.profile
    inputs = {
        "file": Path(args.path).name,
        "sha256": getattr(provenance, "sha256", None),
        "series": args.series,
        "timepoint": args.timepoint,
        "tile": args.tile,
        "channel": channel,
        "roles": opened.roles.as_dict(),
        "processing": opened.processing.as_dict(),
        "raw": raw_record,
        "expected_source": "user" if args.expected else "theory",
        "profile": None if profile is None else {"id": profile.id, "sha256": profile.sha256},
        "instrument_profile": None
        if opened.instrument is None
        else {
            "id": opened.instrument.instrument_id,
            "sha256": getattr(opened.instrument, "sha256", None),
        },
        "metadata": metadata_summary(stack.metadata),
    }
    if regions:
        inputs["excluded_regions_yx_px"] = [
            [[round(float(v), 2) for v in vertex] for vertex in polygon] for polygon in regions
        ]
    if manual:
        inputs["manual_segments_yx_px"] = [
            [[round(float(v), 2) for v in vertex] for vertex in path] for path in manual
        ]
    if getattr(args, "settings_file", None):
        inputs["settings_file"] = _file_record(args.settings_file)
    stem = f"{Path(args.path).stem}_s{args.series}_c{channel}"
    notes = tuple(theory_notes)
    expectations = _expectations(args, opened, result, theory, tube, theory_notes)
    return Analysed(opened, result, expectations, inputs, stem, volume, args, theory, notes)


def reevaluate(done: Analysed, result: FieldResult) -> Analysed:
    """Return an analysed field with a changed (reviewed) result and its expectations (SEG-12)."""
    if done.args is None:
        raise ValueError("this field was not analysed by analyse()")
    tube = done.opened.profile.sample.tube if done.opened.profile else TubeModel()
    expectations = _expectations(
        done.args, done.opened, result, done.theory, tube, list(done.theory_notes)
    )
    return replace(done, result=result, expectations=expectations)


def _write_field(args: argparse.Namespace, done: Analysed) -> None:
    written = write_outputs(
        done.result,
        args.out,
        done.stem,
        inputs=done.inputs,
        expectations=done.expectations,
        overwrite=args.overwrite,
    )
    print(format_text(done.result, Path(args.path).name, done.expectations))
    for path in written:
        print(f"  wrote {path}")


def _record_field(args: argparse.Namespace, store: Any, done: Analysed) -> int | None:
    """Record a field in the database unless it is there already; return its session id."""
    from microtubulewidget.tracking.record import field_record

    record = field_record(
        done, args.path, slide_id=args.slide, config_sha256=getattr(args, "config_sha256", None)
    )
    if record.file_sha256 and not args.record_again:
        found = store.find_recorded(
            record.file_sha256, record.series, record.timepoint, record.tile, record.channel_index
        )
        if found:
            print(
                f"  {record.file_name} is already recorded as session {found[-1]}; not recorded "
                "again (use --record-again)"
            )
            return int(found[-1])
    recorded = store.record_field(record, user=args.user)
    print(f"  recorded session {recorded.session_id} ({record.configuration.label})")
    for note in recorded.notes:
        print(f"  event: {note}")
    return int(recorded.session_id)


STATE_TEXT = {"none": "no control limits yet", "ok": "ok"}


def _tracking_rows(store: Any, done: Analysed) -> tuple[list[tuple[str, str, str]], str]:
    """Latest control status of each tracked metric of the field's configuration (REP-01)."""
    from microtubulewidget.tracking.control import (
        SEVERITY_ORDER,
        field_series,
        tracking_settings,
    )
    from microtubulewidget.tracking.metrics import PAIR_METRICS
    from microtubulewidget.tracking.record import configuration_of

    profile = done.opened.profile
    settings = tracking_settings(profile)
    spec = profile.spec if profile else None
    configuration = configuration_of(done)
    rows, worst = [], "none"
    for metric in settings.metrics:
        if metric in PAIR_METRICS:
            continue
        latest = field_series(store, configuration, metric, settings, spec).latest
        if latest is None or latest.session.value is None:
            continue
        rules = ", ".join(sorted(r.value for r in latest.violations))
        z = "" if latest.z is None else f" (z {latest.z:+.2f})"
        rows.append(
            (
                metric,
                f"{latest.session.value:.4g}",
                f"{STATE_TEXT.get(latest.severity, latest.severity)}{z}"
                f"{f'; {rules}' if rules else ''}",
            )
        )
        if SEVERITY_ORDER[latest.severity] > SEVERITY_ORDER[worst]:
            worst = latest.severity
    return rows, worst


def _open_store(args: argparse.Namespace) -> Any:
    from microtubulewidget.tracking.store import ResultsStore

    return ResultsStore(args.db)


def _check_inputs(args: argparse.Namespace) -> None:
    if args.psf_db and not Path(args.psf_db).is_file():
        raise BeadLinkError(f"PSFWidget database not found: {args.psf_db}")
    report_options(args)  # invalid report options fail before the analysis
    if args.db:  # fail before a long analysis if the database cannot be used
        _open_store(args).close()


def _run_analyze(args: argparse.Namespace) -> int:
    _check_inputs(args)
    done = analyse(args)
    if isinstance(done, int):
        return done
    if args.db:  # fail before writing if the field cannot be filed (no instrument id)
        from microtubulewidget.tracking.record import configuration_of

        configuration_of(done)
    _write_field(args, done)
    session_id: int | None = None
    tracking: list[tuple[str, str, str]] = []
    severity = "none"
    if args.db:
        with _open_store(args) as store:
            session_id = _record_field(args, store, done)
            tracking, severity = _tracking_rows(store, done)
    options = report_options(args)
    if options.wanted:
        from microtubulewidget.report.publish import publish_field
        from microtubulewidget.tracking.store import user_name

        for path in publish_field(
            done,
            args.out,
            options,
            session_id=session_id,
            operator=user_name(args.user),
            tracking=tracking,
            tracking_severity=severity,
        ):
            print(f"  wrote {path}")
    failed = done.expectations.spec_status == "fail"
    return EXIT_SPEC_FAIL if args.fail_on_spec and failed else EXIT_OK


def _first(*values: int | None) -> int | None:
    return next((v for v in values if v is not None), None)


def _side_args(args: argparse.Namespace, side: str) -> argparse.Namespace:
    values = dict(vars(args))
    values.update(
        path=getattr(args, side) or args.reference,
        series=getattr(args, f"{side}_series"),
        assignments=[*args.assignments, *getattr(args, f"{side}_assignments")],
        processing=getattr(args, f"{side}_processing"),
        tubulin=_first(getattr(args, f"{side}_tubulin", None), args.tubulin),
        nucleus=_first(getattr(args, f"{side}_nucleus", None), args.nucleus),
        raw=None,
        raw_series=0,
        expected=None,
    )
    return argparse.Namespace(**values)


def pair_member(done: Analysed, name: str) -> PairMember:
    """Return what pairing needs to know of an analysed image (CMP-01)."""
    return member_of(done.opened, name)


def member_of(opened: OpenedField, name: str) -> PairMember:
    """Return what pairing needs to know of an opened image (CMP-01, AUT-03)."""
    metadata = opened.stack.metadata
    modality = None if metadata.modality is None else metadata.modality.value
    channel = metadata.channels[opened.roles.tubulin.index]
    pinhole = channel.pinhole_airy
    acquired = metadata.acquired_utc
    return PairMember(
        name=name,
        modality=None if modality is None else str(getattr(modality, "value", modality)),
        enhancement=opened.processing.enhancement,
        processing=opened.processing.id,
        pinhole_airy=None if pinhole is None else float(pinhole.value),
        acquired_utc=None if acquired is None else acquired.value,
    )


def format_pair_text(pair: PairResult) -> str:
    """Return a short text summary of a pair."""
    lines = [
        f"pair ({pair.kind}): {pair.reference.name} vs {pair.enhanced.name}: {pair.status}"
        + (f"; rule {pair.rule_id}" if pair.rule_id else "")
    ]
    if pair.registration is not None:
        r = pair.registration
        shift = ", ".join(f"{1000 * v:.0f}" for v in r.shift_um)
        lines.append(
            f"  registration: shift (z, y, x) {shift} nm; correlation {r.correlation:.2f}; "
            f"overlap {100 * r.overlap:.0f}%; matched segments {len(pair.matches)}"
        )
    predicted = {"lateral": pair.predicted_lateral, "axial": pair.predicted_axial}
    for metric, paired, unpaired_ in (
        ("lateral", pair.lateral, pair.unpaired_lateral),
        ("axial", pair.axial, pair.unpaired_axial),
    ):
        expected = predicted[metric]
        tail = f"; predicted {expected:.2f}" if expected is not None else ""
        if paired is not None:
            p = "—" if paired.p_value is None else f"{paired.p_value:.2g}"
            lines.append(
                f"  {metric} improvement: {paired.factor:.2f} (95% CI {paired.ci_low:.2f}–"
                f"{paired.ci_high:.2f}, n {paired.n}, Wilcoxon p {p}); ratio of field means "
                + ("—" if paired.field_ratio is None else f"{paired.field_ratio:.2f}")
                + tail
            )
        elif unpaired_ is not None:
            lines.append(
                f"  {metric} ratio (unpaired): {unpaired_.ratio:.2f} (95% CI "
                f"{unpaired_.ci_low:.2f}–{unpaired_.ci_high:.2f}, n {unpaired_.n_reference} / "
                f"{unpaired_.n_enhanced})" + tail
            )
    if pair.signal is not None:
        s = pair.signal
        order = f"{s.first} first" if s.first else "order unknown"
        lines.append(
            f"  signal per µm: second / first {s.integral_ratio:.2f} ({order}); "
            f"peak {s.peak_ratio:.2f}"
        )
    checks = "; ".join(
        f"{c.name} {c.value:.2f} ({'≥' if c.passed else '<'} {c.limit:g})" for c in pair.checks
    )
    lines.append(f"  spec: {pair.spec_status}" + (f" ({checks})" if checks else ""))
    lines += [f"  note: {n}" for n in pair.notes]
    lines += [f"  warning: {w}" for w in pair.warnings]
    return "\n".join(lines)


@dataclass
class PairRun:
    """Both sides of a pair, analysed, and their comparison."""

    reference: Analysed
    enhanced: Analysed
    side_args: dict[str, argparse.Namespace]
    pair: PairResult


def compare_pair(
    args: argparse.Namespace,
    sides: dict[str, Analysed] | None = None,
) -> PairRun | int:
    """Analyse both images of a pair (unless given) and compare them (CMP-01 … CMP-05).

    Returns an exit code if an image is not ready for analysis.
    """
    if args.match_tolerance <= 0 or not 0 < args.match_coverage <= 1:
        raise ValueError("--match-tolerance must be positive and --match-coverage in (0, 1]")
    side_args = {side: _side_args(args, side) for side in ("reference", "enhanced")}
    if sides is None:
        sides = {}
        for side in ("reference", "enhanced"):
            done = analyse(side_args[side])
            if isinstance(done, int):
                return done
            sides[side] = done
    ref, enh = sides["reference"], sides["enhanced"]
    names = {side: f"{Path(a.path).name} series {a.series}" for side, a in side_args.items()}
    ref_member = pair_member(ref, names["reference"])
    enh_member = pair_member(enh, names["enhanced"])
    profile = ref.opened.profile
    rule, notes = choose_rule(profile.pairs if profile else (), ref_member, enh_member, args.rule)
    if not args.unpaired:
        notes += check_pair(rule, ref_member, enh_member)
    if ref.result.voxel_size_um[1] < enh.result.voxel_size_um[1]:
        notes.append(
            "the reference image has the finer pixels: the enhanced image is usually the "
            "finer one; check the order of the files (CMP-02)"
        )
    pair = compare_fields(
        ref.result,
        enh.result,
        ref.volume,
        enh.volume,
        ref_member,
        enh_member,
        paired=not args.unpaired,
        rule_id=None if rule is None else rule.id,
        predictions=(ref.expectations.prediction, enh.expectations.prediction),
        spec=profile.spec if profile else None,
        tolerance_um=args.match_tolerance / 1000.0,
        min_coverage=args.match_coverage,
        max_signal_drop=args.max_signal_drop,
        notes=notes,
    )
    return PairRun(ref, enh, side_args, pair)


def _run_pair(args: argparse.Namespace) -> int:
    _check_inputs(args)
    if args.match_tolerance <= 0 or not 0 < args.match_coverage <= 1:
        raise ValueError("--match-tolerance must be positive and --match-coverage in (0, 1]")
    run = compare_pair(args)
    if isinstance(run, int):
        return run
    ref, enh, side_args, pair = run.reference, run.enhanced, run.side_args, run.pair
    sides = {"reference": ref, "enhanced": enh}
    if args.db:
        from microtubulewidget.tracking.record import configuration_of

        configuration_of(ref)
        configuration_of(enh)
    for side in ("reference", "enhanced"):
        _write_field(side_args[side], sides[side])
    stem = f"{ref.stem}__{enh.stem}"
    written = write_pair_outputs(
        pair,
        args.out,
        stem,
        inputs={"reference": ref.inputs, "enhanced": enh.inputs},
        overwrite=args.overwrite,
    )
    print(format_pair_text(pair))
    for path in written:
        print(f"  wrote {path}")
    ids: list[int | None] = [None, None]
    pair_id: int | None = None
    if args.db:
        from microtubulewidget.tracking.record import pair_record

        with _open_store(args) as store:
            ids = [_record_field(side_args[s], store, sides[s]) for s in ("reference", "enhanced")]
            pair_id = store.record_pair(pair_record(pair, ids[0], ids[1]), user=args.user)  # type: ignore[arg-type]
        print(f"  recorded pair {pair_id}")
    options = report_options(args)
    if options.wanted:
        from microtubulewidget.report.publish import publish_pair
        from microtubulewidget.tracking.store import user_name

        for path in publish_pair(
            pair,
            ref,
            enh,
            args.out,
            options,
            pair_id=pair_id,
            session_ids=(ids[0], ids[1]),
            operator=user_name(args.user),
        ):
            print(f"  wrote {path}")
    failed = "fail" in (
        pair.spec_status,
        ref.expectations.spec_status,
        enh.expectations.spec_status,
    )
    return EXIT_SPEC_FAIL if args.fail_on_spec and failed else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    from psfwidget.io import InvalidMetadataError, UnsupportedFileError
    from psfwidget.profiles import ProfileError

    from microtubulewidget.report.figures import FigureError
    from microtubulewidget.tracking.schema import SchemaError
    from microtubulewidget.tracking.store import TrackingError

    try:
        require_compatible_psfwidget()
        return int(args.run(args))
    except (
        FigureError,
        TrackingError,
        SchemaError,
        FileExistsError,
        FileNotFoundError,
        IncompatiblePSFWidgetError,
        BeadLinkError,
        ChannelRoleError,
        IndexError,
        InvalidMetadataError,
        MicrotubuleProfileError,
        ProfileError,
        UnsupportedFileError,
        ValueError,
    ) as exc:
        print(f"mtwidget: error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
