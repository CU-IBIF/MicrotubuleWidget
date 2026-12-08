"""Command line: ``mtwidget`` (AUT-01; ``info`` and ``analyze`` so far).

Files are read with PSFWidget's readers and instrument profiles, so metadata,
profiles, and ``--set`` overrides work as in ``psfwidget``. The expected
microtubule width comes from PSFWidget's theoretical PSF for the channel,
convolved with the labelled-microtubule model, unless ``--expected`` gives it.
Exit codes follow PSFWidget: 0 success, 1 not ready (missing metadata),
2 error.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from microtubulewidget.__about__ import __version__
from microtubulewidget.acquisition import (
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
from microtubulewidget.compat import IncompatiblePSFWidgetError, require_compatible_psfwidget
from microtubulewidget.expectations import Expectations, evaluate
from microtubulewidget.export import write_outputs
from microtubulewidget.profiles import (
    MicrotubuleProfile,
    MicrotubuleProfileError,
    is_microtubule_profile,
    load_microtubule_profile,
)
from microtubulewidget.segment.masks import nucleus_mask
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.theory import TubeModel, expected_width_um
from microtubulewidget.theory.predict import predict_width

EXIT_OK = 0
EXIT_NOT_READY = 1
EXIT_ERROR = 2


class NotReadyError(Exception):
    """Raised when a stack lacks what the analysis needs."""


def _add_input_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("path", help="an .nd2, .lif, .czi, .tif, or .tiff file")
    command.add_argument("--series", type=int, default=0, help="series index (default: 0)")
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
    command.add_argument(
        "--processing",
        help="processing of the image: a profile processing id, 'raw', or a description",
    )
    command.add_argument("--no-hash", action="store_true", help="skip the SHA-256 hash")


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
    run.add_argument(
        "--setting",
        dest="settings",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="change an analysis setting, e.g. --setting min_snr=8; may be repeated",
    )
    run.add_argument(
        "--psf-db",
        help="PSFWidget results database, read-only, for bead-predicted widths (THE-03)",
    )
    run.add_argument(
        "--bead-window",
        type=float,
        default=DEFAULT_WINDOW_DAYS,
        metavar="DAYS",
        help=f"largest time from the bead session (default: {DEFAULT_WINDOW_DAYS:g} days)",
    )
    run.add_argument("--out", default=".", help="output folder (default: current folder)")
    run.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    run.set_defaults(run=_run_analyze)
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
    theory = channel_theory_of(stack, channel)
    return expected_width_um(theory.axial_um, theory.lateral_um, tube or TubeModel())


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
    state, warnings = processing_state(stack.metadata, profile, args.processing)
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


def _run_analyze(args: argparse.Namespace) -> int:
    expected = parse_expected(args.expected) if args.expected else None
    if args.psf_db and not Path(args.psf_db).is_file():
        raise BeadLinkError(f"PSFWidget database not found: {args.psf_db}")
    opened = open_field(args)
    settings = parse_settings(args.settings, opened.profile.settings if opened.profile else None)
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
            print(f"mtwidget: {exc}", file=sys.stderr)
            return EXIT_NOT_READY
        theory = None
        theory_notes.append(f"no prediction: {exc} (THE-01)")
    if expected is None:
        expected = expected_width_um(theory.axial_um, theory.lateral_um, tube)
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
    result = analyze_volume(
        volume,
        (voxel[0], voxel[1], voxel[2]),
        expected,
        settings,
        exclude=exclude,
        tube=tube,
        nominal_saturation=saturation_level(stack),
        saturated_voxels=raw_voxels,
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
    stem = f"{Path(args.path).stem}_s{args.series}_c{channel}"
    expectations = _expectations(args, opened, result, theory, tube, theory_notes)
    written = write_outputs(
        result, args.out, stem, inputs=inputs, expectations=expectations, overwrite=args.overwrite
    )
    print(format_text(result, Path(args.path).name, expectations))
    for path in written:
        print(f"  wrote {path}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    from psfwidget.io import InvalidMetadataError, UnsupportedFileError
    from psfwidget.profiles import ProfileError

    try:
        require_compatible_psfwidget()
        return int(args.run(args))
    except (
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
