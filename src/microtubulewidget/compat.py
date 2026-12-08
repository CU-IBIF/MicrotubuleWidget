"""Compatibility with the installed PSFWidget (NFR-13).

MicrotubuleWidget uses PSFWidget's public API (docs/PLAN.md D-01). This
module states which PSFWidget versions are supported and checks the
installed one, so that a separately upgraded or downgraded PSFWidget is
reported clearly (by ``mtwidget selftest`` once it exists, and by
:func:`require_compatible_psfwidget`) instead of failing obscurely.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import metadata

from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

PSFWIDGET_SUPPORTED = SpecifierSet(">=0.0.1.dev72,<0.2", prereleases=True)
"""PSFWidget versions this release is tested with.

The lower bound is the commit pinned in ``pyproject.toml`` (PSFWidget has no
release yet, so its versions are development versions); the upper bound
excludes the next minor release until it has been tested (VV_PLAN §2.5).
"""


class IncompatiblePSFWidgetError(RuntimeError):
    """The installed PSFWidget is missing or outside :data:`PSFWIDGET_SUPPORTED`."""


@dataclass(frozen=True)
class PSFWidgetStatus:
    """The installed PSFWidget and whether it is supported."""

    installed: str | None
    """Installed version, or ``None`` if PSFWidget is not installed."""
    supported: str
    """The supported version range."""
    compatible: bool
    message: str


def check_psfwidget(installed: str | None = None) -> PSFWidgetStatus:
    """Return whether a PSFWidget version is supported.

    Parameters
    ----------
    installed
        Version to check; by default the installed distribution's version.
        The local part (``+g1b89b85``) is ignored, so any build of a
        supported version passes.
    """
    supported = str(PSFWIDGET_SUPPORTED)
    if installed is None:
        try:
            installed = metadata.version("psfwidget")
        except metadata.PackageNotFoundError:
            return PSFWidgetStatus(None, supported, False, "PSFWidget is not installed")
    try:
        public = Version(Version(installed).public)
    except InvalidVersion:
        return PSFWidgetStatus(
            installed, supported, False, f"PSFWidget version {installed!r} is not a valid version"
        )
    if public in PSFWIDGET_SUPPORTED:
        return PSFWidgetStatus(installed, supported, True, f"PSFWidget {installed} is supported")
    return PSFWidgetStatus(
        installed,
        supported,
        False,
        f"PSFWidget {installed} is not supported; install a version in {supported}",
    )


def require_compatible_psfwidget(installed: str | None = None) -> str:
    """Return the installed PSFWidget version, or raise if it is not supported.

    Raises
    ------
    IncompatiblePSFWidgetError
        If PSFWidget is missing or its version is outside the supported range.
    """
    status = check_psfwidget(installed)
    if not status.compatible:
        raise IncompatiblePSFWidgetError(status.message)
    assert status.installed is not None
    return status.installed


__all__ = [
    "PSFWIDGET_SUPPORTED",
    "IncompatiblePSFWidgetError",
    "PSFWidgetStatus",
    "check_psfwidget",
    "require_compatible_psfwidget",
]
