"""Write reports and workbooks: file names, formats, and no overwriting (REP-04, REP-05).

Report files are named from a template relative to the output folder, with
PSFWidget's tokens (``{instrument}``, ``{objective}``, ``{date}``,
``{yyyy}``, ``{mm}``, ``{dd}``, ``{file_stem}``, ``{series}``,
``{session}``, ``{kind}``). An existing file is never replaced: ``_2``,
``_3``, … is added (QA-04).
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from psfwidget.report import document as doc
from psfwidget.report import paths
from psfwidget.report.publish import REPORT_FORMATS
from psfwidget.report.publish import write_report as _psf_write_report

from microtubulewidget.expectations import profile_rows
from microtubulewidget.export import (
    FIELD_COLUMNS,
    PAIR_SEGMENT_COLUMNS,
    PROFILE_COLUMNS,
    SEGMENT_COLUMNS,
    STATION_COLUMNS,
    field_rows,
    segment_rows,
    software_versions,
    station_rows,
)

if TYPE_CHECKING:
    from microtubulewidget.cli import Analysed
    from microtubulewidget.compare.pair import PairResult

PAGE_SIZES = ("letter", "a4")
DEFAULT_FIELD_TEMPLATE = "{file_stem}_s{series}_report"
DEFAULT_PAIR_TEMPLATE = "{file_stem}_pair_report"
DEFAULT_DATABASE_TEMPLATE = "{kind}_{date}"


class ReportError(ValueError):
    """Raised for invalid report options."""


@dataclass(frozen=True)
class ReportOptions:
    """Which reports to write, and how (REP-04, REP-05, REP-07)."""

    formats: frozenset[str] = frozenset()
    xlsx: bool = False
    montage: frozenset[str] = frozenset()
    """Image files of the segment montage: ``png``, ``tif`` (REP-01)."""
    page_size: str = "letter"
    template: str | None = None
    branding: doc.Branding = field(default_factory=doc.Branding)

    def __post_init__(self) -> None:
        if not self.formats <= REPORT_FORMATS:
            raise ReportError(f"report formats must be among {sorted(REPORT_FORMATS)}")
        if not self.montage <= MONTAGE_FORMATS:
            raise ReportError(f"montage formats must be among {sorted(MONTAGE_FORMATS)}")
        if self.page_size not in PAGE_SIZES:
            raise ReportError(f"page size must be one of {', '.join(PAGE_SIZES)}")
        if self.template is not None:
            try:
                paths.check_template(self.template)
            except paths.TemplateError as exc:
                raise ReportError(str(exc)) from None
        if self.branding.logo is not None and not self.branding.logo.is_file():
            raise ReportError(f"logo not found: {self.branding.logo}")

    @property
    def wanted(self) -> bool:
        """Whether any report, workbook, or montage is asked for."""
        return bool(self.formats) or self.xlsx or bool(self.montage)


MONTAGE_FORMATS = frozenset({"png", "tif"})


def parse_montage(text: str | None) -> frozenset[str]:
    """Parse ``png,tif`` (``tiff`` is taken for ``tif``).

    Raises
    ------
    ReportError
        If a format is unknown.
    """
    if not text:
        return frozenset()
    formats = frozenset(
        "tif" if part == "tiff" else part
        for part in (p.strip().lower() for p in text.split(","))
        if part
    )
    unknown = sorted(formats - MONTAGE_FORMATS)
    if unknown:
        raise ReportError(f"unknown montage format(s) {unknown}; use png, tif, or png,tif")
    return formats


def write_montage(done: Analysed, base: Path, formats: Iterable[str]) -> list[Path]:
    """Write the montage of every segment as PNG and/or TIFF beside the report (REP-01)."""
    from microtubulewidget.report import figures

    written = []
    for fmt in sorted(formats):
        target = base.with_name(base.name + f"_montage.{fmt}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "png":
            target.write_bytes(figures.montage_png(done.volume, done.result, dpi=200))
        else:
            import tifffile

            image = figures.montage_image(done.volume, done.result, dpi=200)
            tifffile.imwrite(target, image, photometric="rgb", compression="zlib")
        written.append(target)
    return written


def parse_formats(text: str | None) -> frozenset[str]:
    """Parse ``html,pdf``.

    Raises
    ------
    ReportError
        If a format is unknown.
    """
    if not text:
        return frozenset()
    formats = frozenset(part.strip().lower() for part in text.split(",") if part.strip())
    unknown = sorted(formats - REPORT_FORMATS)
    if unknown:
        raise ReportError(f"unknown report format(s) {unknown}; use html and/or pdf")
    return formats


def base_path(
    out: Path,
    template: str,
    *,
    instrument: str | None,
    objective: str | None,
    acquired: datetime | None,
    file_stem: str,
    series: int,
    session: int | None,
    kind: str,
) -> Path:
    """Return the path of a report without extension, from a template (REP-05)."""
    values = paths.token_values(
        instrument=instrument or "unknown",
        objective=objective,
        acquired=acquired or datetime.now(UTC),
        file_stem=file_stem,
        series=series,
        session=session,
        kind=kind,
    )
    return paths.render(template, out, values)


def _field_tokens(done: Analysed) -> dict[str, Any]:
    metadata = done.opened.stack.metadata
    acquired = metadata.acquired_utc
    return {
        "instrument": None
        if metadata.instrument_id is None
        else str(metadata.instrument_id.value),
        "objective": None if metadata.objective_id is None else str(metadata.objective_id.value),
        "acquired": None if acquired is None else acquired.value,
        "file_stem": Path(str(done.inputs.get("file", done.stem))).stem.removesuffix(".ome"),
        "series": int(done.inputs.get("series", 0)),
    }


def write_report(report: doc.Report, base: Path, options: ReportOptions) -> list[Path]:
    """Write a report in each format asked for, never overwriting.

    PSFWidget's renderers sign the footer "by PSFWidget"; the footer is
    prefixed with MicrotubuleWidget and its version so the report names the
    program that made it (REP-06).
    """
    from microtubulewidget import __version__

    own = f"MicrotubuleWidget {__version__}"
    footer = " · ".join(p for p in (report.branding.footer, own) if p)
    report = replace(report, branding=replace(report.branding, footer=footer))
    base.parent.mkdir(parents=True, exist_ok=True)
    return _psf_write_report(report, base, options.formats, options.page_size)


def _plain(value: Any) -> Any:
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, list | tuple | dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return value


def write_workbook(
    path: Path, sheets: Sequence[tuple[str, Sequence[str], Iterable[Sequence[Any]]]]
) -> Path:
    """Write sheets of rows as an Excel workbook, never overwriting (REP-04).

    Raises
    ------
    ReportError
        If openpyxl is not installed.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ReportError(
            'XLSX export needs openpyxl: pip install "microtubulewidget[reports]"'
        ) from exc
    workbook = Workbook()
    for number, (title, columns, rows) in enumerate(sheets):
        sheet = workbook.active if number == 0 else workbook.create_sheet()
        assert sheet is not None
        sheet.title = title[:31]
        sheet.append(list(columns))
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append([_plain(v) for v in row])
        sheet.freeze_panes = "A2"
    target = paths.unique(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(target)
    return target


def _key_values(data: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    rows: list[tuple[str, Any]] = []
    for key, value in sorted(data.items()):
        name = f"{prefix}{key}"
        if isinstance(value, dict) and value and "value" not in value:
            rows += _key_values(value, f"{name}.")
        else:
            rows.append((name, value))
    return rows


def field_sheets(done: Analysed) -> list[tuple[str, Sequence[str], list[Sequence[Any]]]]:
    """Sheets of a field's workbook: field, segments, stations, profiles, inputs."""
    result = done.result
    return [
        ("Field", FIELD_COLUMNS, list(field_rows(result, done.expectations, done.inputs))),
        ("Segments", SEGMENT_COLUMNS, list(segment_rows(result))),
        ("Stations", STATION_COLUMNS, list(station_rows(result))),
        (
            "Profiles",
            PROFILE_COLUMNS,
            [
                tuple(r[c] for c in PROFILE_COLUMNS)
                for r in profile_rows(result, done.expectations)
            ],
        ),
        (
            "Inputs",
            ("item", "value"),
            [
                *_key_values(done.inputs),
                *_key_values({"software": software_versions()}),
                *_key_values({"settings": result.settings.to_dict()}),
            ],
        ),
    ]


def publish_field(
    done: Analysed,
    out: str | Path,
    options: ReportOptions,
    *,
    session_id: int | None = None,
    operator: str | None = None,
    tracking: Sequence[tuple[str, str, str]] = (),
    tracking_severity: str = "none",
) -> list[Path]:
    """Write a field's report (HTML, PDF) and workbook (REP-01, REP-04)."""
    from microtubulewidget.report.field import build_field_report

    base = base_path(
        Path(out),
        options.template or DEFAULT_FIELD_TEMPLATE,
        session=session_id,
        kind="session",
        **_field_tokens(done),
    )
    written: list[Path] = []
    if options.formats:
        report = build_field_report(
            done,
            session_id=session_id,
            operator=operator,
            tracking=tracking,
            tracking_severity=tracking_severity,
            branding=options.branding,
        )
        written += write_report(report, base, options)
    if options.xlsx:
        written.append(write_workbook(base.with_name(base.name + ".xlsx"), field_sheets(done)))
    if options.montage:
        written += write_montage(done, base, options.montage)
    return written


def publish_pair(
    pair: PairResult,
    reference: Analysed,
    enhanced: Analysed,
    out: str | Path,
    options: ReportOptions,
    *,
    pair_id: int | None = None,
    session_ids: tuple[int | None, int | None] = (None, None),
    operator: str | None = None,
) -> list[Path]:
    """Write a pair's report and workbook (REP-02, REP-04)."""
    from microtubulewidget.report.field import build_pair_report

    tokens = _field_tokens(reference)
    tokens["file_stem"] = f"{tokens['file_stem']}__{_field_tokens(enhanced)['file_stem']}"
    base = base_path(
        Path(out),
        options.template or DEFAULT_PAIR_TEMPLATE,
        session=pair_id,
        kind="pair",
        **tokens,
    )
    written: list[Path] = []
    if options.formats:
        report = build_pair_report(
            pair,
            reference,
            enhanced,
            pair_id=pair_id,
            session_ids=session_ids,
            operator=operator,
            branding=options.branding,
        )
        written += write_report(report, base, options)
    if options.xlsx:
        sheets: list[tuple[str, Sequence[str], Iterable[Sequence[Any]]]] = [
            (
                "Pair",
                PAIR_SEGMENT_COLUMNS,
                [tuple(m.as_row()[c] for c in PAIR_SEGMENT_COLUMNS) for m in pair.matches],
            ),
            ("Summary", ("item", "value"), _key_values(pair.as_dict())),
        ]
        for side, done in (("Reference", reference), ("Enhanced", enhanced)):
            sheets.append((f"{side} segments", SEGMENT_COLUMNS, list(segment_rows(done.result))))
        written.append(write_workbook(base.with_name(base.name + ".xlsx"), sheets))
    if options.montage:
        for side, done in (("reference", reference), ("enhanced", enhanced)):
            written += write_montage(done, base.with_name(f"{base.name}_{side}"), options.montage)
    return written


__all__ = [
    "DEFAULT_DATABASE_TEMPLATE",
    "DEFAULT_FIELD_TEMPLATE",
    "DEFAULT_PAIR_TEMPLATE",
    "PAGE_SIZES",
    "ReportError",
    "ReportOptions",
    "base_path",
    "field_sheets",
    "parse_formats",
    "publish_field",
    "publish_pair",
    "write_report",
    "write_workbook",
]
