"""Smoke tests for the package skeleton."""

from __future__ import annotations

import re

from packaging.version import Version

import microtubulewidget
from microtubulewidget import compat, synthetic, theory


def test_version_is_pep440_from_git() -> None:
    assert re.fullmatch(
        r"\d+\.\d+\.\d+((a|b|rc)\d+)?(\.dev\d+)?(\+[0-9a-z.]+)?", microtubulewidget.__version__
    )
    Version(microtubulewidget.__version__)


def test_public_names_are_documented() -> None:
    for module in (compat, synthetic, theory):
        for name in module.__all__:
            obj = getattr(module, name)
            if callable(obj):
                assert obj.__doc__, f"{module.__name__}.{name} has no docstring"
