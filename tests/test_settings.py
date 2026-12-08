"""Tests for the analysis settings (NFR-04)."""

from __future__ import annotations

import json

import pytest

from microtubulewidget.settings import AnalysisSettings


@pytest.mark.req("NFR-04")
def test_settings_round_trip_through_json() -> None:
    settings = AnalysisSettings(ridge_scales=(1.0, 2.0), min_snr=8.0, threshold=12.5)
    data = json.loads(json.dumps(settings.to_dict()))
    assert data["ridge_scales"] == [1.0, 2.0]
    assert AnalysisSettings.from_dict(data) == settings


@pytest.mark.req("NFR-04")
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"min_snr": -1.0}, "negative"),
        ({"ridge_scales": ()}, "non-empty"),
        ({"ridge_scales": (1.0, 0.0)}, "positive"),
        ({"station_spacing_um": 0.0}, "positive"),
        ({"min_station_fraction": 0.0}, r"\(0, 1\]"),
    ],
)
def test_invalid_settings_are_refused(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        AnalysisSettings(**changes)  # type: ignore[arg-type]


@pytest.mark.req("NFR-04")
def test_unknown_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="unknown analysis setting"):
        AnalysisSettings.from_dict({"min_snr": 5.0, "colour": "red"})
