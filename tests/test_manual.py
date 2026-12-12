"""The user manual's command lines match the software (T8.1, UN-10)."""

from __future__ import annotations

import argparse
import shlex
from pathlib import Path

import pytest

from microtubulewidget.cli import build_parser

MANUAL = Path(__file__).resolve().parents[1] / "docs" / "manual" / "USER_MANUAL.md"


def _command_lines() -> list[str]:
    """Every ``mtwidget`` line of the manual's code blocks, continuations joined."""
    lines: list[str] = []
    inside, pending = False, ""
    for raw in MANUAL.read_text(encoding="utf-8").splitlines():
        if raw.startswith("```"):
            inside = not inside
            continue
        if not inside:
            continue
        line = pending + raw.split(" #", 1)[0].strip()
        if line.endswith("\\"):
            pending = line[:-1]
            continue
        pending = ""
        if line.startswith("mtwidget "):
            lines.append(line)
    return lines


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


@pytest.mark.req("UI-07")
def test_manual_commands_exist_with_their_options() -> None:
    lines = _command_lines()
    assert len(lines) > 20
    for line in lines:
        words = shlex.split(line.replace("...", "X").replace("…", "X"))[1:]
        parser = build_parser()
        while words and (choices := _subparsers(parser)) and words[0] in choices:
            parser = choices[words.pop(0)]
        assert not _subparsers(parser) or not words or words[0].startswith("-"), line
        known = {o for action in parser._actions for o in action.option_strings}
        for word in words:
            if word.startswith("--"):
                assert word.split("=", 1)[0] in known, f"{word} in: {line}"


def _all_options(parser: argparse.ArgumentParser) -> set[str]:
    options = {o for action in parser._actions for o in action.option_strings}
    for child in _subparsers(parser).values():
        options |= _all_options(child)
    return options


@pytest.mark.req("UI-07")
def test_every_option_in_the_manual_exists() -> None:
    import re

    known = _all_options(build_parser())
    text = MANUAL.read_text(encoding="utf-8")
    mentioned = set(re.findall(r"(?<![\w-])--[a-z][a-z0-9-]*", text))
    assert mentioned - known == set()
