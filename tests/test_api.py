"""Tests for the Python API (UI-07)."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from microtubulewidget import api
from microtubulewidget.analysis import EVALUATED
from test_cli import cells, pair_files  # noqa: F401 - fixtures
from test_review_session import CELL_SETS

COMMON = {
    "numerical_aperture": 1.4,
    "immersion_ri": 1.518,
    "channel.0.excitation_nm": 488,
    "modality": "confocal",
    "channel.0.pinhole_airy": 1,
}


@pytest.mark.req("UI-07", "SEG-11")
def test_analyze_file(cells: dict[str, Path]) -> None:  # noqa: F811
    with pytest.raises(api.NotReadyError, match="tubulin role"):
        api.analyze_file(cells["cells"], profile=cells["mt"], compute_hash=False)
    field = api.analyze_file(
        cells["cells"],
        profile=cells["mt"],
        metadata=CELL_SETS,
        settings={"min_segments": 3},
        tubulin=1,
        compute_hash=False,
    )
    assert field.result.status == EVALUATED
    assert field.result.lateral is not None
    assert field.inputs["roles"]["tubulin"]["channel"] == 1
    assert field.result.settings.min_segments == 3
    whole = [[0, 0], [0, 4000], [4000, 4000], [4000, 0]]
    masked = api.analyze_file(
        cells["cells"],
        profile=cells["mt"],
        metadata=CELL_SETS,
        regions=[whole],
        compute_hash=False,
    )
    assert not masked.result.accepted
    assert masked.inputs["excluded_regions_yx_px"] == [whole]
    with pytest.raises(ValueError, match="unknown"):
        api.analyze_file(
            cells["cells"],
            profile=cells["mt"],
            metadata=CELL_SETS,
            settings={"nonsense": 1},
            compute_hash=False,
        )


@pytest.mark.req("UI-07", "CMP-01")
def test_analyze_pair(pair_files: dict[str, Path]) -> None:  # noqa: F811
    with pytest.raises(api.NotReadyError, match="reference image"):
        api.analyze_pair(pair_files["conf"], pair_files["sr"], compute_hash=False)
    run = api.analyze_pair(
        pair_files["conf"],
        pair_files["sr"],
        profile=pair_files["mt"],
        reference_metadata={**COMMON, "acquired_utc": "2026-11-11T10:00:00+00:00"},
        enhanced_metadata={
            **COMMON,
            "resolution_enhancement": "Airyscan",
            "acquired_utc": "2026-11-11T10:04:00+00:00",
        },
        compute_hash=False,
    )
    assert run.pair.rule_id == "confocal-vs-sr"
    assert run.pair.lateral is not None
    assert run.pair.lateral.factor > 1


@pytest.mark.req("UI-07")
def test_every_public_name_is_documented() -> None:
    import inspect

    from build_api_docs import PUBLIC_MODULES

    assert "microtubulewidget.api" in PUBLIC_MODULES
    for name in api.__all__:
        assert hasattr(api, name), name
    for module_name in PUBLIC_MODULES:
        module = importlib.import_module(module_name)
        assert inspect.getdoc(module), module_name
        for name in getattr(module, "__all__", []):
            value = getattr(module, name)
            if inspect.isfunction(value) or inspect.isclass(value):
                assert inspect.getdoc(value), f"{module_name}.{name}"


@pytest.mark.req("UI-07")
def test_manual_session_example(cells: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    """The step-by-step example of USER_MANUAL §13, on a synthetic field."""
    session = api.FieldSession()
    session.compute_hash = False
    session.open(cells["cells"], profile=cells["mt"])
    for key, value in CELL_SETS.items():
        session.set_value(key, value)
    assert session.problems() == []
    done = session.analyze()
    target = done.result.accepted[0].index
    session.decide(target, accept=False, reason="crosses another filament", reviewer="AB")
    db = tmp_path / "mt.sqlite"
    assert session.record(db, user="AB") >= 1
    (report,) = session.write_report(tmp_path / "reports", formats=("html",), database=db)
    signature = session.approve(
        report, db, approved=True, meaning="reviewed and approved", comment="", reviewer="AB"
    )
    assert signature
