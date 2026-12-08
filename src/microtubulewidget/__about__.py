"""The package version, derived from git when the package is built (QA-03).

As in PSFWidget: a tagged commit ``vX.Y.Z`` gives ``X.Y.Z``; any other
commit gives the next version's development release plus the commit, so
results record the exact code that produced them.
"""

from __future__ import annotations

try:
    from microtubulewidget._version import __version__
except ImportError:  # running from a source tree that was never built or installed
    from importlib.metadata import PackageNotFoundError, version

    try:
        __version__ = version("microtubulewidget")
    except PackageNotFoundError:
        __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
