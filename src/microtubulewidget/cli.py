"""Command line: ``mtwidget`` (AUT-01; M2 provides ``analyze``).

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
from pathlib import Path
from typing import Any

import numpy as np

from microtubulewidget.__about__ import __version__
from microtubulewidget.analysis import FieldResult, analyze_volume
from microtubulewidget.compat import IncompatiblePSFWidgetError, require_compatible_psfwidget
from microtubulewidget.export import write_outputs
from microtubulewidget.settings import AnalysisSettings
from microtubulewidget.theory import expected_width_um

EXIT_OK = 0
EXIT_NOT_READY = 1
EXIT_ERROR = 2

GREEN_BAND_NM = (490.0, 545.0)
"""Emission range taken for the tubulin channel (BODIPY FL) when none is given."""


class NotReadyError(Exception):
    """Raised when a stack lacks what the analysis needs."""


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="mtwidget",
        description="Microtubule width measurement for resolution QC, alongside PSFWidget.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")
    run = commands.add_parser(
        "analyze",
        help="segment microtubules in a file, measure widths, and write CSV results",
        description=(
            "Segment microtubules in the tubulin channel, measure lateral and axial widths, "
            "and write <name>_segments.csv, _stations.csv, _field.csv, _centrelines.csv, and "
            "_run.json to the output folder."
        ),
    )
    run.add_argument("path", help="an .nd2, .lif, .czi, .tif, or .tiff file")
    run.add_argument("--series", type=int, default=0, help="series index (default: 0)")
    run.add_argument("--timepoint", type=int, default=0, help="timepoint index (default: 0)")
    run.add_argument("--tile", type=int, default=0, help="mosaic tile index (default: 0)")
    run.add_argument("--profile", help="PSFWidget instrument profile (TOML file)")
    run.add_argument("--objective", help="id of the profile objective to use")
    run.add_argument(
        "--set",
        dest="assignments",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override a metadata value, as in psfwidget; may be repeated",
    )
    run.add_argument(
        "--channel",
        type=int,
        help="tubulin channel index (default: the only channel, or the green one)",
    )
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
    run.add_argument("--out", default=".", help="output folder (default: current folder)")
    run.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    run.add_argument("--no-hash", action="store_true", help="skip the SHA-256 hash")
    run.set_defaults(run=_run_analyze)
    return parser


def parse_settings(assignments: Sequence[str]) -> AnalysisSettings:
    """Build analysis settings from ``key=value`` strings.

    Raises
    ------
    ValueError
        If an assignment is malformed, a key unknown, or a value invalid.
    """
    defaults = AnalysisSettings()
    current = defaults.to_dict()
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


def tubulin_channel(stack: Any, requested: int | None) -> int:
    """Return the tubulin channel: the requested one, the only one, or the green one."""
    count = stack.n_channels
    if requested is not None:
        if not 0 <= requested < count:
            raise ValueError(f"channel {requested} does not exist ({count} channels)")
        return requested
    if count == 1:
        return 0
    green = [
        index
        for index, channel in enumerate(stack.metadata.channels)
        if channel.emission_nm.value is not None
        and GREEN_BAND_NM[0] <= float(channel.emission_nm.value) <= GREEN_BAND_NM[1]
    ]
    if len(green) == 1:
        return green[0]
    raise ValueError(f"cannot tell the tubulin channel among {count} channels; give --channel")


def theoretical_expected(stack: Any, channel: int) -> tuple[float, float]:
    """Return the expected width ``(axial, lateral)`` in µm from PSFWidget's theory.

    Raises
    ------
    NotReadyError
        If the theory lacks a value it needs.
    """
    from psfwidget.theory.model import TheoryUnavailableError, channel_theory

    try:
        theory = channel_theory(stack.metadata.channels[channel], stack.metadata)
    except TheoryUnavailableError as exc:
        raise NotReadyError(
            f"no theoretical width: {exc}; give --expected or the metadata"
        ) from exc
    return expected_width_um(theory.axial_um, theory.lateral_um)


def _open(args: argparse.Namespace) -> Any:
    from psfwidget.io import parse_assignments, read_stack
    from psfwidget.profiles import load_profile

    profile = load_profile(args.profile) if args.profile else None
    overrides = parse_assignments(args.assignments) if args.assignments else None
    return read_stack(
        args.path,
        series=args.series,
        timepoint=args.timepoint,
        tile=args.tile,
        profile=profile,
        objective_id=args.objective,
        overrides=overrides,
        compute_hash=not args.no_hash,
    )


def format_text(result: FieldResult, name: str) -> str:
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
    lines += [f"  warning: {w}" for w in result.warnings]
    return "\n".join(lines)


def _run_analyze(args: argparse.Namespace) -> int:
    settings = parse_settings(args.settings)
    expected = parse_expected(args.expected) if args.expected else None
    stack = _open(args)
    problems = list(stack.problems())
    if problems:
        print(f"mtwidget: {Path(args.path).name} is not ready for analysis:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print(
            "Run 'psfwidget info' to see the metadata, then supply the missing values "
            "with --profile or --set.",
            file=sys.stderr,
        )
        return EXIT_NOT_READY
    channel = tubulin_channel(stack, args.channel)
    try:
        expected = expected or theoretical_expected(stack, channel)
    except NotReadyError as exc:
        print(f"mtwidget: {exc}", file=sys.stderr)
        return EXIT_NOT_READY
    volume = np.asarray(stack.channel(channel))
    voxel = tuple(float(v) for v in stack.voxel_size_um)
    from psfwidget.analysis import saturation_level

    result = analyze_volume(
        volume,
        (voxel[0], voxel[1], voxel[2]),
        expected,
        settings,
        nominal_saturation=saturation_level(stack),
    )
    provenance = stack.provenance
    inputs = {
        "file": Path(args.path).name,
        "sha256": getattr(provenance, "sha256", None),
        "series": args.series,
        "timepoint": args.timepoint,
        "tile": args.tile,
        "channel": channel,
        "expected_source": "user" if args.expected else "theory",
    }
    stem = f"{Path(args.path).stem}_s{args.series}_c{channel}"
    written = write_outputs(result, args.out, stem, inputs=inputs, overwrite=args.overwrite)
    print(format_text(result, Path(args.path).name))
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
        IndexError,
        InvalidMetadataError,
        ProfileError,
        UnsupportedFileError,
        ValueError,
    ) as exc:
        print(f"mtwidget: error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
