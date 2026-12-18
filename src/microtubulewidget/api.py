"""The Python API of MicrotubuleWidget (UI-07).

Two functions analyse files in one call, as ``mtwidget analyze`` and
``mtwidget pair`` do; the session classes do the same step by step (open,
override metadata, analyse, review, record, report, approve), and are what
the napari widgets use. Every name here is part of the public API; so is
every name without a leading underscore in the modules the API reference
lists (``tools/build_api_docs.py``).

Example
-------
>>> from microtubulewidget.api import analyze_file, analyze_pair, ResultsStore
>>> field = analyze_file("cells_airyscan.czi", profile="lsm980-mt.toml")  # doctest: +SKIP
>>> field.result.lateral.mean  # lateral width in nm  # doctest: +SKIP
>>> pair = analyze_pair(
...     "cells_confocal.czi", "cells_airyscan.czi", profile="lsm980-mt.toml"
... )  # doctest: +SKIP
>>> pair.pair.lateral.factor  # lateral improvement  # doctest: +SKIP
>>> with ResultsStore("mt.sqlite") as store:  # doctest: +SKIP
...     ...

A file whose metadata lacks a value the analysis needs raises
:class:`NotReadyError` naming the missing values; give them in ``metadata``
with PSFWidget's override keys (e.g. ``{"numerical_aperture": 1.4,
"channel.1.excitation_nm": 488}``), as ``--set`` does.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from psfwidget.io import read_stack

from microtubulewidget.analysis import FieldResult, SegmentResult, analyze_volume
from microtubulewidget.cli import Analysed, PairRun
from microtubulewidget.napari.session import FieldSession, PairSession
from microtubulewidget.napari.tracking_session import TrackingSession
from microtubulewidget.profiles import MicrotubuleProfile, load_microtubule_profile
from microtubulewidget.review import Decision, ReviewError, review
from microtubulewidget.tracking.store import ResultsStore, TrackingError


class NotReadyError(ValueError):
    """A file cannot be analysed yet; the message says what is missing."""


def _prepare(
    session: FieldSession,
    *,
    metadata: Mapping[str, Any] | None,
    settings: Mapping[str, Any] | None,
    tubulin: int | None,
    nucleus: int | None,
) -> None:
    session.settings = {str(k): str(v) for k, v in (settings or {}).items()}
    if tubulin is not None:
        session.source.tubulin = tubulin
    if nucleus is not None:
        session.source.nucleus = nucleus
    for key, value in (metadata or {}).items():
        session.source.assignments[str(key)] = str(value)
    if session.path is not None:
        session.reload()


def analyze_file(
    path: str | Path,
    *,
    profile: str | Path | None = None,
    series: int = 0,
    metadata: Mapping[str, Any] | None = None,
    settings: Mapping[str, Any] | None = None,
    tubulin: int | None = None,
    nucleus: int | None = None,
    raw: str | Path | None = None,
    regions: Sequence[Sequence[Sequence[float]]] = (),
    compute_hash: bool = True,
) -> Analysed:
    """Segment the microtubules of one field and measure their widths.

    Parameters
    ----------
    path
        Microscope file (any format PSFWidget reads).
    profile
        Microtubule profile, or a PSFWidget instrument profile.
    series
        Series in a multi-series file.
    metadata
        Metadata overrides by PSFWidget's keys, as ``--set``.
    settings
        Analysis settings by name, as ``--setting``, on top of the profile's.
    tubulin, nucleus
        Channel of a role, instead of the profile's roles or the emission.
    raw
        Unprocessed acquisition of processed SR data; saturation is judged on it.
    regions
        Polygons not to measure, with ``(y, x)`` pixel vertices (SEG-11).
    compute_hash
        Whether to record the SHA-256 of the file.

    Returns
    -------
    microtubulewidget.cli.Analysed
        The result (``.result``), the predicted widths and spec checks
        (``.expectations``), and the inputs.

    Raises
    ------
    NotReadyError
        If values the analysis needs are missing.
    """
    session = FieldSession()
    session.compute_hash = compute_hash
    session.source.path = Path(path)
    session.source.series = series
    session.profile_path = None if profile is None else Path(profile)
    session.raw = None if raw is None else Path(raw)
    _prepare(session, metadata=metadata, settings=settings, tubulin=tubulin, nucleus=nucleus)
    session.set_regions(regions)
    try:
        return session.analyze()  # type: ignore[no-any-return]
    except ValueError as exc:
        if session.problems():
            raise NotReadyError(str(exc)) from None
        raise


def analyze_pair(
    reference: str | Path,
    enhanced: str | Path | None = None,
    *,
    profile: str | Path | None = None,
    reference_series: int = 0,
    enhanced_series: int = 0,
    reference_metadata: Mapping[str, Any] | None = None,
    enhanced_metadata: Mapping[str, Any] | None = None,
    reference_tubulin: int | None = None,
    enhanced_tubulin: int | None = None,
    settings: Mapping[str, Any] | None = None,
    rule: str | None = None,
    unpaired: bool = False,
    compute_hash: bool = True,
) -> PairRun:
    """Analyse two images of one field and compare them (CMP-01 … CMP-05).

    Parameters
    ----------
    reference, enhanced
        The reference (e.g. confocal) and enhanced (e.g. Airyscan) images. Without
        ``enhanced``, both are channels of the ``reference`` file, e.g. an Airyscan
        file with confocal and Airyscan-processed channels: give both tubulin channels.
    profile
        Microtubule profile with the pair rules.
    reference_series, enhanced_series
        Series in multi-series files.
    reference_metadata, enhanced_metadata
        Metadata overrides of each image, as ``--reference-set`` and
        ``--enhanced-set``.
    reference_tubulin, enhanced_tubulin
        Tubulin channel of each image; by default from the profile, emission, or name.
    settings
        Analysis settings for both images.
    rule
        Pair rule of the profile; by default the one that fits the images.
    unpaired
        Compare field means only, for images not of the same field (CMP-05).
    compute_hash
        Whether to record the SHA-256 of the files.

    Returns
    -------
    microtubulewidget.cli.PairRun
        Both analysed images and the comparison (``.pair``).

    Raises
    ------
    NotReadyError
        If an image lacks values the analysis needs.
    """
    session = PairSession()
    session.rule = rule
    session.unpaired = unpaired
    sides = (
        (session.reference, reference, reference_series, reference_metadata, reference_tubulin),
        (
            session.enhanced,
            reference if enhanced is None else enhanced,
            enhanced_series,
            enhanced_metadata,
            enhanced_tubulin,
        ),
    )
    for side, path, series, metadata, tubulin in sides:
        side.compute_hash = compute_hash
        side.source.path = Path(path)
        side.source.series = series
        side.profile_path = None if profile is None else Path(profile)
        _prepare(side, metadata=metadata, settings=settings, tubulin=tubulin, nucleus=None)
    try:
        return session.compare()  # type: ignore[no-any-return]
    except ValueError as exc:
        if any(side.problems() for side in session.sides().values()):
            raise NotReadyError(str(exc)) from None
        raise


__all__ = [
    "Analysed",
    "Decision",
    "FieldResult",
    "FieldSession",
    "MicrotubuleProfile",
    "NotReadyError",
    "PairRun",
    "PairSession",
    "ResultsStore",
    "ReviewError",
    "SegmentResult",
    "TrackingError",
    "TrackingSession",
    "analyze_file",
    "analyze_pair",
    "analyze_volume",
    "load_microtubule_profile",
    "read_stack",
    "review",
]
