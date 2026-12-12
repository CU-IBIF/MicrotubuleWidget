"""Tests for microtubule profiles (IMP-09)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest

from microtubulewidget.profiles import (
    MicrotubuleProfileError,
    is_microtubule_profile,
    load_microtubule_profile,
    parse_profile,
)
from microtubulewidget.settings import AnalysisSettings

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "profiles"
INSTRUMENT = """
[instrument]
id = "scope"

[[objective]]
id = "63x"
match = "63x"

[[channel]]
id = "blue"
match = { excitation_nm = 405 }
emission_nm = 430

[[channel]]
id = "green"
match = { excitation_nm = 488 }
emission_nm = 515

[[channel]]
id = "orange"
match = { excitation_nm = 561 }
emission_nm = 580
"""
PROFILE = """
[profile]
id = "scope-mt"
psf_profile = "scope.toml"

[sample]
product = "BPAE slide"
mountant_ri = 1.46
tube_inner_nm = 12.5
tube_outer_nm = 30

[roles]
tubulin = { channel = "green", emission_nm = 515 }
nucleus = { channel = "blue" }

[[processing]]
id = "raw"
match = { enhancement = "none" }

[[processing]]
id = "sr"
match = { enhancement = "Airyscan", modality = "confocal" }
description = "Airyscan 3D"
raw_required = true

[[pair]]
id = "confocal-vs-sr"
reference = { modality = "confocal", processing = "raw", pinhole_airy = 1.0 }
enhanced = { enhancement = "Airyscan", processing = "sr" }
max_time_min = 10

[analysis]
min_snr = 8
ridge_scales = [0.75, 1.0]
exclude_nucleus = true
nucleus_margin_um = 2

[spec]
lateral_width_nm_max = 260

[tracking]
baseline_sessions = 10
"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    (tmp_path / "mt.toml").write_text(PROFILE, encoding="utf-8")
    return tmp_path


def _parse(folder: Path, change: dict[str, Any]) -> None:
    data = tomllib.loads(PROFILE)
    for key, value in change.items():
        section, _, name = key.partition(".")
        if name:
            data.setdefault(section, {})[name] = value
        else:
            data[section] = value
    parse_profile(data, folder)


@pytest.mark.req("IMP-09")
def test_profile_loads(folder: Path) -> None:
    profile = load_microtubule_profile(folder / "mt.toml")
    assert profile.id == "scope-mt"
    assert profile.instrument.instrument_id == "scope"
    assert profile.psf_profile_path == (folder / "scope.toml").resolve()
    assert profile.sample.tube.outer_nm == 30.0
    assert profile.sample.mountant_ri == 1.46
    assert profile.roles["tubulin"].channel == "green"
    assert profile.roles["tubulin"].emission_nm == 515.0
    assert "actin" not in profile.roles
    assert [r.id for r in profile.processing] == ["raw", "sr"]
    assert profile.processing_rule("sr").raw_required
    assert profile.match_processing(None, "confocal").id == "raw"  # type: ignore[union-attr]
    assert profile.match_processing("airyscan", "confocal").id == "sr"  # type: ignore[union-attr]
    assert profile.match_processing("Airyscan", "spinning_disk") is None
    assert profile.match_processing("NSPARC", None) is None
    assert profile.pairs[0].max_time_min == 10.0
    assert profile.pairs[0].max_stage_distance_um == 5.0
    assert profile.settings == AnalysisSettings(min_snr=8.0, ridge_scales=(0.75, 1.0))
    assert profile.exclude_nucleus
    assert profile.nucleus_margin_um == 2.0
    assert profile.spec == {"lateral_width_nm_max": 260.0}
    assert profile.baseline_sessions == 10
    assert profile.sha256 is not None
    assert len(profile.sha256) == 64
    assert is_microtubule_profile(folder / "mt.toml")
    assert not is_microtubule_profile(folder / "scope.toml")
    assert not is_microtubule_profile(folder / "missing.toml")
    with pytest.raises(MicrotubuleProfileError, match="no processing 'x'"):
        profile.processing_rule("x")


@pytest.mark.req("IMP-09")
@pytest.mark.parametrize("name", ["lsm980-airyscan", "axr-nsparc", "csu-livesr"])
def test_example_profiles_are_valid(folder: Path, name: str) -> None:
    """The shipped examples follow the schema (their instrument profile replaced)."""
    data = tomllib.loads((EXAMPLES / f"{name}.toml").read_text(encoding="utf-8"))
    data["profile"]["psf_profile"] = "scope.toml"
    profile = parse_profile(data, folder, name)
    assert profile.roles["tubulin"].emission_nm == 515.0
    assert profile.pairs


@pytest.mark.req("IMP-09")
@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"extra": {}}, "unknown key"),
        ({"sample.colour": "red"}, "unknown key"),
        ({"sample.tube_inner_nm": 40}, "inner < outer"),
        ({"sample.mountant_ri": 3}, "1–2"),
        ({"sample.lot": ""}, "non-empty string"),
        ({"roles": {"tubulin": {"channel": "purple"}}}, "not a channel"),
        ({"roles": {"tubulin": {"emission_nm": 515}}}, "channel, index, or name"),
        ({"roles": {"tubulin": {"index": -1}}}, "non-negative"),
        ({"roles": {"dna": {"index": 0}}}, "unknown key"),
        ({"roles": {"tubulin": "green"}}, "must be a table"),
        ({"processing": [{"id": "a"}, {"id": "a"}]}, "duplicate"),
        ({"processing": [{"id": "a", "match": {"pinhole": "1"}}]}, "unknown key"),
        ({"processing": [{"id": "a", "raw_required": "yes"}]}, "true or false"),
        ({"processing": {"id": "a"}}, "array of tables"),
        (
            {
                "pair": [
                    {"id": "p", "reference": {"processing": "x"}, "enhanced": {"modality": "c"}}
                ]
            },
            "not a processing id",
        ),
        (
            {"pair": [{"id": "p", "reference": {}, "enhanced": {"modality": "c"}}]},
            "non-empty table",
        ),
        (
            {"pair": [{"id": "p", "reference": {"x": 1}, "enhanced": {"modality": "c"}}]},
            "unknown key",
        ),
        ({"analysis.min_snrr": 3}, "unknown analysis setting"),
        ({"analysis.min_snr": -3}, r"\[analysis\]"),
        ({"analysis.exclude_nucleus": 1}, "true or false"),
        ({"analysis.nucleus_margin_um": -1}, "not be negative"),
        ({"spec.width_max": 3}, "unknown key"),
        ({"spec.lateral_width_nm_max": "260"}, "must be a number"),
        ({"tracking.baseline_sessions": 1}, "≥ 5"),
        ({"profile.id": ""}, "non-empty string"),
        ({"profile.psf_profile": "missing.toml"}, "not found"),
        ({"sample": 3}, "must be a table"),
    ],
)
def test_invalid_profiles(folder: Path, change: dict[str, Any], message: str) -> None:
    with pytest.raises(MicrotubuleProfileError, match=message):
        _parse(folder, change)


@pytest.mark.req("IMP-09")
def test_bad_files(folder: Path) -> None:
    (folder / "bad.toml").write_text("[profile\n", encoding="utf-8")
    with pytest.raises(MicrotubuleProfileError, match="not valid TOML"):
        load_microtubule_profile(folder / "bad.toml")
    (folder / "bad_scope.toml").write_text("[instrument]\n", encoding="utf-8")
    (folder / "mt2.toml").write_text(
        PROFILE.replace('"scope.toml"', '"bad_scope.toml"'), encoding="utf-8"
    )
    with pytest.raises(MicrotubuleProfileError, match="instrument profile"):
        load_microtubule_profile(folder / "mt2.toml")
    with pytest.raises(FileNotFoundError):
        load_microtubule_profile(folder / "none.toml")
