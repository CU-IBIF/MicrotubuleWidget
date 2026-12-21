"""The state behind the dock widgets, without any Qt (UI-01, UI-02, SEG-12).

Everything the widgets do goes through :class:`FieldSession` and
:class:`PairSession`, so the same steps can be scripted and tested without a
display, and every step is the same code as ``mtwidget analyze`` and
``mtwidget pair``:

>>> session = FieldSession()
>>> session.open("cells.czi", profile="lsm980-mt.toml")          # doctest: +SKIP
>>> session.set_value("immersion_ri", "1.518")                  # doctest: +SKIP
>>> session.analyze()                                           # doctest: +SKIP
>>> session.decide(7, accept=False, reason="crosses another", reviewer="ab")  # doctest: +SKIP
>>> session.record("mt.sqlite", "ab")                           # doctest: +SKIP
>>> session.write_report("reports/", {"html", "pdf"})           # doctest: +SKIP
"""

from __future__ import annotations

import argparse
import getpass
import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray

from microtubulewidget.analysis import ACCEPTED, SegmentResult
from microtubulewidget.review import Decision, review
from microtubulewidget.settings import AnalysisSettings

ROLE_COLOURS = {"tubulin": "green", "nucleus": "blue", "actin": "magenta"}
REJECTED_COLOUR = "red"
ACCEPTED_COLOUR = "lime"
REVIEWED_COLOUR = "orange"
"""Colour of segments whose status a reviewer set."""


def default_user() -> str:
    """Return the login name, or an empty string if it cannot be found."""
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return ""


@dataclass(frozen=True)
class MetadataRow:
    """One line of the metadata table (as PSFWidget's, UI-06)."""

    key: str
    """Override key, e.g. ``numerical_aperture`` or ``channel.1.emission_nm``."""
    label: str
    value: str
    source: str
    """``file``, ``profile``, ``user``, or empty when missing."""
    note: str
    required: bool


@dataclass(frozen=True)
class ImageLayer:
    """What napari needs to show one channel."""

    name: str
    data: NDArray[Any]
    scale: tuple[float, float, float]
    colormap: str
    contrast_limits: tuple[float, float]
    translate: tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class SegmentPaths:
    """Centrelines as a napari shapes layer of paths, in pixels ``(z, y, x)`` at ``scale``."""

    name: str
    paths: list[NDArray[np.float64]]
    colours: list[str]
    features: dict[str, list[Any]] = field(default_factory=dict)
    translate: tuple[float, float, float] = (0.0, 0.0, 0.0)
    """In µm, as the image layers' translate."""
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    """Voxel size ``(z, y, x)`` in µm."""


def _contrast(data: NDArray[Any]) -> tuple[float, float]:
    sample = np.asarray(data)[:: max(1, data.shape[0] // 8)]
    low, high = (float(v) for v in np.percentile(sample, (0.5, 99.95)))
    return (low, high if high > low else low + 1.0)


def _fmt(value: float | None, digits: int = 0) -> str:
    return "—" if value is None or not math.isfinite(value) else f"{value:.{digits}f}"


def segment_colour(segment: SegmentResult) -> str:
    """Green accepted, red rejected, orange when a reviewer set the status."""
    if segment.review:
        return REVIEWED_COLOUR
    return ACCEPTED_COLOUR if segment.status == ACCEPTED else REJECTED_COLOUR


def _depth_um(segment: SegmentResult, step_um: NDArray[np.float64]) -> NDArray[np.float64]:
    """Depth of the centreline at ``step_um`` along it, from the measured station centres."""
    stations = [
        (st.s_um, st.centre_um[0])
        for st in segment.measurement.stations
        if math.isfinite(st.s_um) and math.isfinite(st.centre_um[0])
    ]
    s = np.asarray(step_um, dtype=np.float64)
    if stations:
        known = np.asarray(sorted(stations), dtype=np.float64)
        return np.interp(s, known[:, 0], known[:, 1])
    focus = segment.measurement.focus_um
    return np.full(len(s), focus if math.isfinite(focus) else 0.0)


def segment_paths(
    segments: Sequence[SegmentResult],
    name: str,
    *,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    step_um: float = 0.1,
    colour_of: Any = segment_colour,
) -> SegmentPaths:
    """Centrelines of segments, followed through the stack plane by plane.

    A napari path is drawn only on the plane it lies in, so each centreline is cut
    into one path per z plane, in pixels at ``scale``: on each plane, the part of
    the centreline whose measured depth is within half the segment's axial width
    (at least half a plane) of it. A segment is thus seen on every plane where the
    microtubule is, and a tilted one moves across the field as you step through z.
    """
    dz, dy, dx = scale
    paths, colours = [], []
    features: dict[str, list[Any]] = {
        "segment": [],
        "status": [],
        "lateral_nm": [],
        "axial_nm": [],
    }
    for segment in segments:
        curve = segment.measurement.centreline
        s = np.linspace(0.0, curve.length_um, max(2, math.ceil(curve.length_um / step_um) + 1))
        yx = np.asarray(curve.position(s), dtype=np.float64).reshape(-1, 2)
        z = _depth_um(segment, s) / dz
        axial = segment.measurement.axial_fwhm_nm
        reach = max(0.5, (axial / 2000.0) / dz if math.isfinite(axial) else 0.5)
        pixels = np.column_stack([yx[:, 0] / dy, yx[:, 1] / dx])
        for plane in range(math.ceil(z.min() - reach), math.floor(z.max() + reach) + 1):
            inside = np.abs(z - plane) <= reach
            # One path per run of consecutive points on this plane.
            edges = np.flatnonzero(np.diff(np.concatenate(([0], inside.astype(int), [0]))))
            for start, stop in zip(edges[::2], edges[1::2], strict=True):
                if stop - start < 2:
                    continue
                run = pixels[start:stop]
                paths.append(np.column_stack([np.full(len(run), float(plane)), run]))
                colours.append(colour_of(segment))
                features["segment"].append(segment.index)
                features["status"].append(segment.status)
                features["lateral_nm"].append(segment.measurement.lateral_fwhm_nm)
                features["axial_nm"].append(axial)
    return SegmentPaths(name, paths, colours, features, scale=scale)


def _parser_args(command: str, *positional: str, options: Sequence[str]) -> argparse.Namespace:
    from microtubulewidget.cli import build_parser

    return build_parser().parse_args([command, *positional, *options])


@dataclass
class Source:
    """One image to analyse: the file, series, and what the user set."""

    path: Path | None = None
    series: int = 0
    assignments: dict[str, str] = field(default_factory=dict)
    tubulin: int | None = None
    nucleus: int | None = None
    processing: str | None = None

    def options(self, prefix: str = "") -> list[str]:
        """Command-line options of this source (``--set`` or ``--reference-set``)."""
        flag = f"--{prefix}-set" if prefix else "--set"
        out = [part for k, v in self.assignments.items() for part in (flag, f"{k}={v}")]
        if not prefix:
            for name in ("tubulin", "nucleus"):
                value = getattr(self, name)
                if value is not None:
                    out += [f"--{name}", str(value)]
        if self.processing:
            out += [f"--{prefix}-processing" if prefix else "--processing", self.processing]
        return out


class FieldSession:
    """A field being analysed: its metadata, overrides, result, and review decisions."""

    def __init__(self) -> None:
        self.source = Source()
        self.series: list[Any] = []
        """The file's series (PSFWidget's ``SeriesInfo``)."""
        self.profile_path: Path | None = None
        self.raw: Path | None = None
        self.raw_series = 0
        self.psf_db: Path | None = None
        self.settings: dict[str, str] = {}
        """Analysis settings changed by the user (``--setting``)."""
        self.compute_hash = True
        self.opened: Any = None
        """The open field (:class:`microtubulewidget.cli.OpenedField`); ``None`` until
        the channel roles are known."""
        self.stack: Any = None
        """The open stack, also when its channel roles are not yet known."""
        self.role_error = ""
        """Why the channel roles could not be found (e.g. a missing excitation)."""
        self.automatic: Any = None
        """The analysed field before review (:class:`microtubulewidget.cli.Analysed`)."""
        self.done: Any = None
        """The analysed field after review: what is reported and recorded."""
        self.decisions: dict[int, Decision] = {}
        self.regions: list[list[list[float]]] = []
        """Polygons not to measure, with ``(y, x)`` pixel vertices (SEG-11)."""
        self.manual: list[list[list[float]]] = []
        """Centrelines drawn by hand, with ``(y, x)`` pixel vertices (SEG-16)."""
        self.settings_file: Path | None = None
        """Saved analysis settings applied on top of the profile (SEG-17)."""
        self.session_id: int | None = None
        self.reports: list[Path] = []
        """Report files written in this session, newest last."""
        self.report_sessions: dict[Path, int | None] = {}

    # ------------------------------------------------------------ loading

    @property
    def path(self) -> Path | None:
        """The open file."""
        return self.source.path

    def args(self, *extra: str) -> argparse.Namespace:
        """Return the ``mtwidget analyze`` arguments of the session."""
        if self.source.path is None:
            raise ValueError("no file is open")
        options = ["--series", str(self.source.series), *self.source.options()]
        if self.profile_path is not None:
            options += ["--profile", str(self.profile_path)]
        if self.raw is not None:
            options += ["--raw", str(self.raw), "--raw-series", str(self.raw_series)]
        if self.psf_db is not None:
            options += ["--psf-db", str(self.psf_db)]
        if self.settings_file is not None:
            options += ["--settings-file", str(self.settings_file)]
        options += [part for k, v in self.settings.items() for part in ("--setting", f"{k}={v}")]
        if not self.compute_hash:
            options.append("--no-hash")
        return _parser_args("analyze", str(self.source.path), options=[*options, *extra])

    def open(
        self,
        path: str | Path,
        *,
        series: int = 0,
        profile: str | Path | None = None,
        compute_hash: bool = True,
    ) -> Any:
        """Open a file (and optionally a profile), keeping any overrides already set."""
        from psfwidget.io import list_series

        self.source.path = Path(path)
        self.series = list_series(self.source.path)
        self.source.series = series
        self.raw = None
        self.regions = []
        self.manual = []
        if profile is not None:
            self.profile_path = Path(profile)
        self.compute_hash = compute_hash
        return self.reload()

    def base_settings(self) -> AnalysisSettings:
        """Return the settings before overrides: profile (or defaults), then settings file."""
        from microtubulewidget.cli import _load_profiles
        from microtubulewidget.settings import load_settings

        profile, _ = _load_profiles(None if self.profile_path is None else str(self.profile_path))
        base = AnalysisSettings() if profile is None else profile.settings
        if self.settings_file is not None:
            base = load_settings(self.settings_file, base)
        return base

    def load_settings(self, path: str | Path | None) -> AnalysisSettings:
        """Use (or, with ``None``, stop using) a saved settings file (SEG-17).

        Overrides made before are dropped: the file's settings apply as they are.
        Returns the settings before overrides.

        Raises
        ------
        ValueError
            If the file is not a valid settings file.
        """
        from microtubulewidget.settings import load_settings

        if path is not None:
            load_settings(path)  # check it first
        self.settings_file = None if path is None else Path(path)
        self.settings = {}
        return self.base_settings()

    def save_settings(self, path: str | Path) -> Path:
        """Save the settings an analysis would use now to a file (SEG-17)."""
        from microtubulewidget.settings import save_settings

        note = f"Saved from {self.path.name}." if self.path is not None else ""
        return save_settings(self.analysis_settings(), path, note=note)

    def set_profile(self, profile: str | Path | None) -> None:
        """Use (or, with ``None``, stop using) a microtubule or instrument profile."""
        from microtubulewidget.cli import _load_profiles

        _load_profiles(None if profile is None else str(profile))  # check it first
        self.profile_path = None if profile is None else Path(profile)
        if self.source.path is not None:
            self.reload()

    def reload(self) -> Any:
        """Read the stack again with the current series, profile, roles, and overrides."""
        from microtubulewidget.acquisition import ChannelRoleError
        from microtubulewidget.cli import _load_profiles, _read, open_field

        args = self.args()
        try:
            self.opened = open_field(args)
            self.stack, self.role_error = self.opened.stack, ""
        except ChannelRoleError as exc:
            # Keep the stack, so the user can see and complete its metadata.
            _, instrument = _load_profiles(args.profile)
            self.stack = _read(args.path, args.series, args, instrument)
            self.opened, self.role_error = None, str(exc)
        self.automatic = self.done = None
        self.decisions = {}
        self.session_id = None
        return self.opened

    # ------------------------------------------------------------ metadata

    def metadata_rows(self) -> list[MetadataRow]:
        """Return every metadata value with its origin, acquisition values first.

        The rows are PSFWidget's (its public ``AnalysisSession.metadata_rows``), less
        the bead values, and only the tubulin channel's optics are required; while
        the roles are unknown, every channel's excitation is, as it finds them.
        """
        if self.stack is None:
            return []
        from psfwidget.napari.session import AnalysisSession

        psf = AnalysisSession()
        psf.stack = self.stack
        tubulin = None if self.opened is None else self.opened.roles.tubulin.index
        rows = []
        for row in psf.metadata_rows():
            if row.key.startswith("bead_"):
                continue  # bead values are PSFWidget's, not used here
            required = row.required
            if row.key.startswith("channel."):
                _, index, name = row.key.split(".", 2)
                required = (tubulin in (None, int(index)) and required) or (
                    tubulin is None and name == "excitation_nm"
                )
            rows.append(MetadataRow(row.key, row.label, row.value, row.source, row.note, required))
        return rows

    def set_value(self, key: str, text: str) -> None:
        """Override a metadata value; an empty ``text`` removes the override.

        Raises
        ------
        psfwidget.io.InvalidMetadataError
            If the key is unknown or the value is invalid.
        """
        from psfwidget.io import parse_assignments

        text = text.strip()
        if not text:
            self.source.assignments.pop(key, None)
        else:
            parse_assignments([f"{key}={text}"])  # validate before keeping it
            self.source.assignments[key] = text
        if self.source.path is not None:
            self.reload()

    def set_role(self, role: str, channel: int | None) -> None:
        """Choose the tubulin or nucleus channel (``None``: by the profile) (IMP-03)."""
        if role not in ("tubulin", "nucleus"):
            raise ValueError(f"unknown role {role!r}")
        setattr(self.source, role, channel)
        if self.source.path is not None:
            self.reload()

    def problems(self) -> list[str]:
        """Return why the field cannot be analysed yet (empty when it can)."""
        if self.stack is None:
            return ["no file is open"]
        if self.opened is None:
            return [self.role_error]
        from microtubulewidget.acquisition import analysis_problems

        return analysis_problems(
            list(self.opened.stack.problems()), self.opened.roles.tubulin.index
        )

    # ------------------------------------------------------------ analysis

    def analyze(self) -> Any:
        """Analyse the field as ``mtwidget analyze`` does; return the analysed field.

        Raises
        ------
        ValueError
            If the field is not ready for analysis (the reasons are given).
        """
        from contextlib import redirect_stderr
        from io import StringIO

        from microtubulewidget.cli import analyse

        problems = self.problems()
        if problems:
            raise ValueError("not ready for analysis: " + "; ".join(problems))
        messages = StringIO()
        with redirect_stderr(messages):
            done = analyse(self.args(), self.regions, self.manual)
        if isinstance(done, int):
            raise ValueError(messages.getvalue().strip() or "not ready for analysis")
        self.opened, self.stack = done.opened, done.opened.stack
        self.automatic = self.done = done
        self.decisions = {}
        self.session_id = None
        return done

    def set_regions(self, polygons: Any) -> int:
        """Set the regions not to measure from shapes in pixels, ``(..., y, x)`` (SEG-11).

        Only the last two coordinates of each vertex are used: a region applies to
        every plane. Returns the number of regions kept (three vertices or more).
        """
        kept = []
        for polygon in polygons:
            vertices = np.asarray(polygon, dtype=np.float64)
            if vertices.ndim == 2 and vertices.shape[1] >= 2 and len(vertices) >= 3:
                kept.append(vertices[:, -2:].tolist())
        self.regions = kept
        return len(kept)

    def set_manual(self, paths: Any) -> int:
        """Set the centrelines drawn by hand from paths in pixels, ``(..., y, x)`` (SEG-16).

        Only the last two coordinates of each vertex are used. Returns the number of
        paths kept (two vertices or more).
        """
        kept = []
        for path in paths:
            vertices = np.asarray(path, dtype=np.float64)
            if vertices.ndim == 2 and vertices.shape[1] >= 2 and len(vertices) >= 2:
                kept.append(vertices[:, -2:].tolist())
        self.manual = kept
        return len(kept)

    def analysis_settings(self) -> AnalysisSettings:
        """Return the settings an analysis would use: profile, settings file, overrides."""
        from microtubulewidget.cli import parse_settings

        return parse_settings([f"{k}={v}" for k, v in self.settings.items()], self.base_settings())

    def expected_width_um(self) -> tuple[float, float]:
        """Return the expected width ``(axial, lateral)`` in µm the analysis would use."""
        from microtubulewidget.cli import channel_theory_of, parse_expected, theory_width_um
        from microtubulewidget.theory.tube import TubeModel

        if self.opened is None:
            raise ValueError(self.role_error or "open a file first")
        args = self.args()
        if args.expected:
            return parse_expected(args.expected)
        profile = self.opened.profile
        tube = profile.sample.tube if profile else TubeModel()
        theory = channel_theory_of(self.opened.stack, self.opened.roles.tubulin.index)
        return theory_width_um(theory, tube)

    def preview_segmentation(self, *, compare: bool = False) -> Any:
        """Preview the segmentation of the tubulin channel with the current settings (SEG-15).

        Returns a :class:`microtubulewidget.analysis.SegmentationPreview`, or with
        ``compare`` one per line detector, by name. Drawn regions are left out.

        Raises
        ------
        ValueError
            If the field is not ready (no tubulin channel, or values the expected
            width needs are missing).
        """
        from microtubulewidget.analysis import compare_detectors, preview_segmentation
        from microtubulewidget.segment.masks import region_mask

        problems = self.problems()
        if problems:
            raise ValueError("not ready: " + "; ".join(problems))
        assert self.opened is not None
        stack = self.opened.stack
        volume = np.asarray(stack.channel(self.opened.roles.tubulin.index))
        voxel = tuple(float(v) for v in stack.voxel_size_um)
        voxel3 = (voxel[0], voxel[1], voxel[2])
        expected = self.expected_width_um()
        settings = self.analysis_settings()
        exclude = region_mask(volume.shape[-2:], self.regions) if self.regions else None
        if compare:
            return compare_detectors(volume, voxel3, expected, settings, exclude=exclude)
        return preview_segmentation(volume, voxel3, expected, settings, exclude=exclude)

    def decide(self, segment: int, *, accept: bool, reason: str, reviewer: str) -> Any:
        """Include or exclude a segment by hand and recompute the field (SEG-12).

        Raises
        ------
        microtubulewidget.review.ReviewError
            If the decision is invalid.
        """
        from microtubulewidget.cli import reevaluate

        if self.automatic is None:
            raise ValueError("analyse the field first")
        decisions = dict(self.decisions)
        decisions[segment] = Decision(accept, reason, reviewer)
        reviewed = review(self.automatic.result, decisions)
        self.done = reevaluate(self.automatic, reviewed)
        self.decisions = decisions
        self.session_id = None
        return self.done

    def undo_decisions(self) -> None:
        """Return to the automatic result."""
        self.decisions = {}
        self.done = self.automatic
        self.session_id = None

    # ------------------------------------------------------------ display

    def display_scale(self) -> tuple[float, float, float]:
        """Voxel size ``(z, y, x)`` in µm for display, with 1 for an unknown axis."""
        if self.stack is None:
            return (1.0, 1.0, 1.0)
        meta = self.stack.metadata
        values = (meta.voxel_z_um, meta.voxel_y_um, meta.voxel_x_um)
        z, y, x = (1.0 if v is None else float(v.value) for v in values)
        return (z, y, x)

    def image_layers(self, prefix: str = "") -> list[ImageLayer]:
        """One image layer per channel, at physical scale, coloured by role."""
        if self.stack is None:
            return []
        stack = self.stack
        role_of = {}
        if self.opened is not None:
            roles = self.opened.roles
            role_of = {
                a.index: a.role
                for a in (roles.tubulin, roles.nucleus, roles.actin)
                if a is not None
            }
        stem = stack.provenance.path.name
        layers = []
        for index in range(stack.n_channels):
            data = stack.channel(index)
            name = (
                stack.metadata.channels[index].name
                if index < len(stack.metadata.channels)
                else None
            )
            label = name.value if name is not None else f"channel {index}"
            role = role_of.get(index)
            layers.append(
                ImageLayer(
                    name=f"{prefix}{stem} [{label}]" + (f" ({role})" if role else ""),
                    data=data,
                    scale=self.display_scale(),
                    colormap=ROLE_COLOURS.get(role or "", "gray"),
                    contrast_limits=_contrast(data),
                )
            )
        return layers

    def segment_layer(self, prefix: str = "") -> SegmentPaths | None:
        """Return the segments of the reviewed result, coloured by status."""
        if self.done is None:
            return None
        return segment_paths(
            self.done.result.segments, f"{prefix}segments", scale=self.display_scale()
        )

    def segment(self, index: int) -> SegmentResult:
        """Return a segment of the reviewed result."""
        if self.done is None:
            raise ValueError("analyse the field first")
        for segment in self.done.result.segments:
            if segment.index == index:
                return cast("SegmentResult", segment)
        raise IndexError(f"no segment {index}")

    def nearest_segment(self, y_um: float, x_um: float, within_um: float = 1.0) -> int | None:
        """Return the segment passing nearest a point, if within ``within_um``."""
        if self.done is None:
            return None
        best, best_distance = None, within_um
        for segment in self.done.result.segments:
            curve = segment.measurement.centreline
            s = np.linspace(0.0, curve.length_um, max(2, math.ceil(curve.length_um / 0.05) + 1))
            yx = np.asarray(curve.position(s), dtype=np.float64).reshape(-1, 2)
            distance = float(np.min(np.hypot(yx[:, 0] - y_um, yx[:, 1] - x_um)))
            if distance <= best_distance:
                best, best_distance = segment.index, distance
        return best

    def segment_rows(self) -> list[tuple[int, str, str, str, str, str]]:
        """Rows of (segment, status, lateral nm, axial nm, length µm, review)."""
        if self.done is None:
            return []
        return [
            (
                s.index,
                s.status,
                _fmt(s.measurement.lateral_fwhm_nm),
                _fmt(s.measurement.axial_fwhm_nm),
                _fmt(s.length_um, 1),
                s.review or ("drawn by hand" if s.manual else ""),
            )
            for s in self.done.result.segments
        ]

    def summary_text(self) -> str:
        """Return the text summary ``mtwidget analyze`` prints."""
        if self.done is None or self.source.path is None:
            return ""
        from microtubulewidget.cli import format_text

        return format_text(self.done.result, self.source.path.name, self.done.expectations)

    def segment_figure(self, index: int) -> bytes:
        """Cross-section and widths along one segment, as PNG."""
        from microtubulewidget.report.figures import segment_detail_png

        return segment_detail_png(self.segment(index))

    # ------------------------------------------------------------ outputs

    def record(self, database: str | Path, user: str, *, slide: str | None = None) -> int:
        """Record the reviewed field (unless recorded already); return the session id.

        Raises
        ------
        microtubulewidget.tracking.store.TrackingError
            If the database cannot be used or the field cannot be filed.
        """
        from microtubulewidget.tracking.record import configuration_of, field_record
        from microtubulewidget.tracking.store import ResultsStore

        done = self._require()
        assert self.source.path is not None
        configuration_of(done)  # needs an instrument id
        record = field_record(done, str(self.source.path), slide_id=slide)
        with ResultsStore(database) as store:
            found = (
                store.find_recorded(
                    record.file_sha256,
                    record.series,
                    record.timepoint,
                    record.tile,
                    record.channel_index,
                )
                if record.file_sha256 and not self.decisions
                else []
            )
            if found:
                self.session_id = int(found[-1])
            else:
                self.session_id = int(store.record_field(record, user=user or None).session_id)
        return self.session_id

    def write_report(
        self,
        folder: str | Path,
        formats: Collection[str],
        *,
        xlsx: bool = False,
        montage: Collection[str] = (),
        database: str | Path | None = None,
        operator: str | None = None,
        page_size: str = "letter",
    ) -> list[Path]:
        """Write the field report (and, with ``database``, its tracking status).

        ``montage`` asks for montage image files of the segments: ``png``, ``tif``.
        """
        from microtubulewidget.cli import _tracking_rows
        from microtubulewidget.report.publish import ReportOptions, publish_field
        from microtubulewidget.tracking.store import ResultsStore, user_name

        done = self._require()
        tracking: list[tuple[str, str, str]] = []
        severity = "none"
        if database is not None and self.session_id is not None:
            with ResultsStore(database, create=False) as store:
                tracking, severity = _tracking_rows(store, done)
        options = ReportOptions(
            formats=frozenset(formats),
            xlsx=xlsx,
            montage=frozenset(montage),
            page_size=page_size,
        )
        written = publish_field(
            done,
            Path(folder),
            options,
            session_id=self.session_id,
            operator=user_name(operator),
            tracking=tracking,
            tracking_severity=severity,
        )
        for path in written:
            self.reports.append(path)
            self.report_sessions[path] = self.session_id
        return written

    def approve(
        self,
        report: str | Path,
        database: str | Path,
        *,
        approved: bool,
        meaning: str,
        comment: str,
        reviewer: str,
    ) -> dict[str, Any]:
        """Sign a report as approved or rejected (QA-02); return the approval record."""
        from microtubulewidget.glp import approve
        from microtubulewidget.tracking.store import TrackingError

        if not reviewer.strip():
            raise TrackingError("an approval needs the reviewer's name")
        path = Path(report)
        session = self.report_sessions.get(path)
        record, _ = approve(
            database,
            path,
            approved=approved,
            meaning=meaning,
            comment=comment,
            user=reviewer.strip(),
            target=None if session is None else "session",
            target_id=session,
        )
        return record

    def _require(self) -> Any:
        if self.done is None:
            raise ValueError("analyse the field first")
        return self.done


class PairSession:
    """Two images of one field compared (UI-02): reference (e.g. confocal) and enhanced."""

    def __init__(self) -> None:
        self.reference = FieldSession()
        self.enhanced = FieldSession()
        self.rule: str | None = None
        self.unpaired = False
        self.run: Any = None
        """The comparison (:class:`microtubulewidget.cli.PairRun`)."""
        self.pair_id: int | None = None
        self.reports: list[Path] = []

    def sides(self) -> dict[str, FieldSession]:
        """Return the two sessions by side name."""
        return {"reference": self.reference, "enhanced": self.enhanced}

    def set_profile(self, profile: str | Path | None) -> None:
        """Use one profile for both images."""
        for side in self.sides().values():
            side.set_profile(profile)

    def one_file(self) -> bool:
        """Whether both images are channels of one file (and series)."""
        ref, enh = self.reference.source, self.enhanced.source
        return ref.path is not None and ref.path == enh.path and ref.series == enh.series

    def split_tubulin(self) -> tuple[int, int] | None:
        """Give each image of a one-file pair its own tubulin channel, where it is clear.

        When neither image has a tubulin channel yet and the file has two that look
        like tubulin (an Airyscan file with confocal channels first and the
        Airyscan-processed ones after), the first is the reference and the second
        the enhanced image. Returns the channels chosen, or ``None``.
        """
        from microtubulewidget.acquisition import tubulin_candidates

        ref, enh = self.reference, self.enhanced
        if not self.one_file() or ref.stack is None:
            return None
        if ref.source.tubulin is not None or enh.source.tubulin is not None:
            return None
        candidates = tubulin_candidates(ref.stack.metadata)
        if len(candidates) != 2:
            return None
        first, second = candidates
        ref.set_role("tubulin", first)
        enh.set_role("tubulin", second)
        return first, second

    def rules(self) -> list[str]:
        """Pair rules of the profile."""
        opened = self.reference.opened
        if opened is None or opened.profile is None:
            return []
        return [r.id for r in opened.profile.pairs]

    def suggested_rule(self) -> tuple[str | None, list[str]]:
        """Return the rule that fits the two images, and notes about the fit (CMP-01)."""
        from microtubulewidget.cli import member_of
        from microtubulewidget.compare.pairing import choose_rule

        ref, enh = self.reference.opened, self.enhanced.opened
        if ref is None or enh is None:
            return None, ["open both images"]
        profile = ref.profile
        rule, notes = choose_rule(
            profile.pairs if profile else (),
            member_of(ref, "reference"),
            member_of(enh, "enhanced"),
            None,
        )
        return (None if rule is None else rule.id), notes

    def args(self) -> argparse.Namespace:
        """Return the ``mtwidget pair`` arguments."""
        ref, enh = self.reference, self.enhanced
        if ref.path is None or enh.path is None:
            raise ValueError("open both images")
        options = [
            "--reference-series",
            str(ref.source.series),
            "--enhanced-series",
            str(enh.source.series),
            *ref.source.options("reference"),
            *enh.source.options("enhanced"),
        ]
        for side, session in (("reference", ref), ("enhanced", enh)):
            for name in ("tubulin", "nucleus"):
                value = getattr(session.source, name)
                if value is not None:
                    options += [f"--{side}-{name}", str(value)]
        if ref.profile_path is not None:
            options += ["--profile", str(ref.profile_path)]
        if ref.psf_db is not None:
            options += ["--psf-db", str(ref.psf_db)]
        if self.rule:
            options += ["--rule", self.rule]
        if self.unpaired:
            options.append("--unpaired")
        if not (ref.compute_hash and enh.compute_hash):
            options.append("--no-hash")
        return _parser_args("pair", str(ref.path), str(enh.path), options=options)

    def compare(self) -> Any:
        """Analyse both images (with any review decisions) and compare them (CMP-01 … CMP-05).

        Images already analysed in this session are not analysed again.
        """
        from microtubulewidget.cli import compare_pair

        for name, side in self.sides().items():
            if side.done is None:
                try:
                    side.analyze()
                except ValueError as exc:
                    raise ValueError(f"{name} image: {exc}") from None
        run = compare_pair(
            self.args(),
            {"reference": self.reference.done, "enhanced": self.enhanced.done},
        )
        assert not isinstance(run, int)
        self.run = run
        self.pair_id = None
        return run

    def summary_text(self) -> str:
        """Return the text summary ``mtwidget pair`` prints."""
        if self.run is None:
            return ""
        from microtubulewidget.cli import format_pair_text

        return format_pair_text(self.run.pair)

    def registered_layers(self) -> tuple[list[ImageLayer], list[SegmentPaths]]:
        """Both tubulin channels and their segments, the enhanced one shifted onto the reference.

        Matched segments are drawn in the colour of their side; unmatched ones grey.
        """
        if self.run is None:
            return [], []
        pair = self.run.pair
        shift = (0.0, 0.0, 0.0)
        if pair.registration is not None:
            dz, dy, dx = (float(v) for v in pair.registration.shift_um)
            shift = (dz, dy, dx)  # enhanced positions + shift = reference positions
        images, paths = [], []
        matched = {
            "reference": {m.reference_index for m in pair.matches},
            "enhanced": {m.enhanced_index for m in pair.matches},
        }
        for (name, side), colour, translate in zip(
            self.sides().items(),
            ("magenta", "green"),
            ((0.0, 0.0, 0.0), shift),
            strict=True,
        ):
            done = side.done
            channel = done.opened.roles.tubulin.index
            data = done.opened.stack.channel(channel)
            images.append(
                ImageLayer(
                    name=f"{name}: {side.path.name if side.path else ''}",
                    data=data,
                    scale=side.display_scale(),
                    colormap=colour,
                    contrast_limits=_contrast(data),
                    translate=translate,
                )
            )
            keep = matched[name]
            layer = segment_paths(
                done.result.accepted,
                f"{name} segments",
                scale=side.display_scale(),
                colour_of=lambda s, keep=keep, colour=colour: (
                    colour if s.index in keep else "gray"
                ),
            )
            paths.append(replace(layer, translate=translate))
        return images, paths

    def ratio_figure(self) -> bytes | None:
        """Per-segment improvement ratios (UI-02), as PNG."""
        from microtubulewidget.report.figures import ratio_png

        if self.run is None:
            return None
        return ratio_png(self.run.pair)

    def record(self, database: str | Path, user: str) -> int:
        """Record both fields and the pair; return the pair id (TRK-01)."""
        from microtubulewidget.tracking.record import pair_record
        from microtubulewidget.tracking.store import ResultsStore

        if self.run is None:
            raise ValueError("compare the images first")
        ids = [side.record(database, user) for side in self.sides().values()]
        with ResultsStore(database) as store:
            self.pair_id = int(
                store.record_pair(pair_record(self.run.pair, ids[0], ids[1]), user=user or None)
            )
        return self.pair_id

    def write_report(
        self,
        folder: str | Path,
        formats: Collection[str],
        *,
        xlsx: bool = False,
        operator: str | None = None,
        page_size: str = "letter",
    ) -> list[Path]:
        """Write the pair report (REP-02)."""
        from microtubulewidget.report.publish import ReportOptions, publish_pair
        from microtubulewidget.tracking.store import user_name

        if self.run is None:
            raise ValueError("compare the images first")
        written = publish_pair(
            self.run.pair,
            self.run.reference,
            self.run.enhanced,
            Path(folder),
            ReportOptions(formats=frozenset(formats), xlsx=xlsx, page_size=page_size),
            pair_id=self.pair_id,
            session_ids=(self.reference.session_id, self.enhanced.session_id),
            operator=user_name(operator),
        )
        self.reports += written
        return written


__all__ = [
    "FieldSession",
    "ImageLayer",
    "MetadataRow",
    "PairSession",
    "SegmentPaths",
    "Source",
    "default_user",
    "segment_colour",
    "segment_paths",
]
