"""Tests for the PSFWidget compatibility check (NFR-13)."""

from __future__ import annotations

from importlib import metadata

import pytest

from microtubulewidget import compat


@pytest.mark.req("NFR-13")
def test_installed_psfwidget_is_supported() -> None:
    status = compat.check_psfwidget()
    assert status.installed == metadata.version("psfwidget")
    assert status.compatible, status.message
    assert compat.require_compatible_psfwidget() == status.installed


@pytest.mark.req("NFR-13")
@pytest.mark.parametrize(
    ("version", "ok"),
    [
        ("0.0.1.dev75+g9c0f285eb", True),
        ("0.0.1.dev72+g44e368997", False),  # cannot read raw Airyscan (H axis) files
        ("0.0.1.dev90", True),
        ("0.1.0", True),
        ("0.1.5", True),
        ("0.0.1.dev10", False),  # older than the pinned commit
        ("0.2.0", False),  # next minor release, not yet tested
        ("1.0.0", False),
        ("not a version", False),
    ],
)
def test_version_range(version: str, ok: bool) -> None:
    status = compat.check_psfwidget(version)
    assert status.compatible is ok
    if not ok:
        with pytest.raises(compat.IncompatiblePSFWidgetError):
            compat.require_compatible_psfwidget(version)


@pytest.mark.req("NFR-13")
def test_missing_psfwidget_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(name: str) -> str:
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr("importlib.metadata.version", missing)
    status = compat.check_psfwidget()
    assert not status.compatible
    assert status.installed is None
    assert "not installed" in status.message


USED_NOW = {
    "psfwidget.theory": ["scalar_width", "Theory"],
    "psfwidget.theory.model": ["channel_theory", "TheoryUnavailableError"],
    "psfwidget.theory.psf3d": ["theoretical_psf"],
    "psfwidget.tracking.store": [
        "ResultsDatabase",
        "configurations_matching",
        "Configuration",
        "SessionPoint",
        "Event",
        "EventKind",
        "channel_key",
    ],
    "psfwidget.tracking.schema": ["SchemaError"],
    "psfwidget.tracking.control": [
        "control_series",
        "ControlSeries",
        "SpecLine",
        "BaselineMethod",
    ],
    "psfwidget.tracking.settings": ["TrackingSettings"],
    "psfwidget.tracking.westgard": ["parse_rules", "ALL_RULES"],
    "psfwidget.tracking.chart": [
        "draw",
        "render",
        "ChartError",
        "metric_label",
        "SURFACE",
        "INK",
        "INK_MUTED",
        "GRID",
        "SERIES",
        "WARNING",
        "CRITICAL",
    ],
    "psfwidget.automation.backup": ["is_network_path", "lower_priority"],
    "psfwidget.automation.schedule": ["parse_schedule", "Schedule", "ScheduleError"],
    "psfwidget.report.document": [
        "Report",
        "Heading",
        "Paragraph",
        "KeyValues",
        "Table",
        "Figure",
        "StatusLine",
        "PageBreak",
        "Status",
        "Branding",
        "worst",
    ],
    "psfwidget.report.render_html": ["render_html"],
    "psfwidget.report.publish": ["write_report", "REPORT_FORMATS"],
    "psfwidget.report.paths": [
        "check_template",
        "token_values",
        "render",
        "unique",
        "TemplateError",
    ],
    "psfwidget.analysis": ["inferred_saturation", "saturation_level"],
    "psfwidget.io": [
        "read_stack",
        "list_series",
        "parse_assignments",
        "ImageStack",
        "AcquisitionMetadata",
        "ChannelMetadata",
        "Sourced",
        "Modality",
        "InvalidMetadataError",
        "UnsupportedFileError",
    ],
    "psfwidget.napari.session": ["AnalysisSession", "MetadataRow"],
    "psfwidget.profiles": ["load_profile", "InstrumentProfile", "ChannelPreset", "ProfileError"],
}
"""docs/PSFWIDGET_API.md, "Used now"."""


@pytest.mark.req("NFR-13")
def test_psfwidget_public_api_used_is_present() -> None:
    """Every PSFWidget name MicrotubuleWidget uses exists and is public."""
    import importlib

    import psfwidget.theory

    for module_name, names in USED_NOW.items():
        module = importlib.import_module(module_name)
        for name in names:
            assert not name.startswith("_")
            assert hasattr(module, name), f"{module_name}.{name} is gone"
    width = psfwidget.theory.scalar_width("confocal", 488.0, 515.0, 1.4, 1.518, 1.0)
    assert 0.15 < width.lateral_um < 0.20  # METHOD.md §3: 176 nm
    from psfwidget.io import ImageStack
    from psfwidget.profiles import ChannelPreset

    assert callable(ImageStack.with_metadata)
    assert callable(ChannelPreset.matches)
    from psfwidget.tracking.store import ResultsDatabase

    assert callable(ResultsDatabase.points)
