"""GUI tests: comparison, tracking, profile editor, reader, sample data (UI-02 … UI-06).

Skipped without napari, pytest-qt, or a display (see tests/test_gui_analysis.py).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

napari = pytest.importorskip("napari")
pytest.importorskip("pytestqt")
if sys.platform.startswith("linux") and not (
    os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
):
    pytest.skip("the napari viewer needs a display (xvfb-run)", allow_module_level=True)

from microtubulewidget.napari.comparison_widget import ComparisonWidget  # noqa: E402
from microtubulewidget.napari.profile_editor import ProfileEditor  # noqa: E402
from microtubulewidget.napari.tracking_widget import TrackingWidget  # noqa: E402
from test_cli import (  # noqa: E402
    ONE_FILE_METADATA,
    PAIR_METADATA,
    one_file_pair,  # noqa: F401 - fixture
    pair_files,  # noqa: F401 - fixture
)
from test_profiles import INSTRUMENT, PROFILE  # noqa: E402


def _wait(qtbot: Any, widget: Any, condition: Any) -> None:
    qtbot.waitUntil(lambda: widget.progress.maximum() == 1 and condition(), timeout=180_000)


@pytest.mark.req("UI-02", "UI-05", "CMP-01", "CMP-02", "CMP-03")
def test_comparison_widget(
    make_napari_viewer: Any,
    qtbot: Any,
    pair_files: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    viewer = make_napari_viewer()
    widget = ComparisonWidget(viewer)
    viewer.window.add_dock_widget(widget)
    tabs = [
        [panel.tabText(i) for i in range(panel.count())]
        for panel in (widget.top_tabs, widget.bottom_tabs)
    ]
    assert tabs == [
        ["1. Images of one field", "2. Metadata", "3. Compare"],
        ["4. Results", "5. Record and report"],
    ]
    widget.open_files()
    assert "both images" in widget.message_label.text()
    widget.reference_edit.setText(str(pair_files["conf"]))
    widget.enhanced_edit.setText(str(pair_files["sr"]))
    widget.profile_edit.setText(str(pair_files["mt"]))
    widget.open_files()
    _wait(qtbot, widget, lambda: widget.session.enhanced.stack is not None)
    assert widget.top_tabs.currentIndex() == 1  # metadata next
    assert len(viewer.layers) == 2
    assert not widget.compare_button.isEnabled()
    assert "Not ready" in widget.problems_label.text()
    sides = {"--set": ("reference", "enhanced"), "--reference-set": ("reference",)}
    sides["--enhanced-set"] = ("enhanced",)
    for flag, assignment in zip(PAIR_METADATA[::2], PAIR_METADATA[1::2], strict=True):
        key, _, value = assignment.partition("=")
        for side in sides[flag]:
            widget.set_value(side, key, value)
    with pytest.raises(KeyError):
        widget.set_value("reference", "nonsense", "1")
    assert "Both images are ready" in widget.problems_label.text()
    assert "Fits rule confocal-vs-sr" in widget.rule_label.text()
    assert widget.rule_combo.count() == 2
    assert widget.compare_button.isEnabled()

    widget.compare()
    _wait(qtbot, widget, lambda: widget.session.run is not None)
    assert "Compared: EVALUATED" in widget.message_label.text()
    assert "lateral improvement" in widget.summary_text.toPlainText()
    assert widget.ratio_label.pixmap() is not None
    assert set(widget.layers.segments) == {"reference", "enhanced"}
    overlaid = widget.layers.images[1].translate[-1]
    widget.side_by_side.setChecked(True)
    assert widget.layers.images[1].translate[-1] > overlaid + 10

    widget.record()
    assert "database first" in widget.message_label.text()
    widget.database_edit.setText(str(tmp_path / "mt.sqlite"))
    widget.record()
    _wait(qtbot, widget, lambda: "Recorded as pair 1" in widget.message_label.text())
    widget.write_report()
    assert "report folder" in widget.message_label.text()
    widget.report_edit.setText(str(tmp_path))
    widget.write_report()
    _wait(qtbot, widget, lambda: "Wrote" in widget.message_label.text())
    assert any(tmp_path.glob("*_pair_report.html"))


@pytest.mark.req("UI-02", "CMP-01", "IMP-03")
def test_comparison_of_two_channels_of_one_file(
    make_napari_viewer: Any,
    qtbot: Any,
    one_file_pair: Path,  # noqa: F811
    pair_files: dict[str, Path],  # noqa: F811
) -> None:
    viewer = make_napari_viewer()
    widget = ComparisonWidget(viewer)
    widget.reference_edit.setText(str(one_file_pair))  # no enhanced file: one file holds both
    widget.profile_edit.setText(str(pair_files["mt"]))
    widget.open_files()
    _wait(qtbot, widget, lambda: widget.session.enhanced.stack is not None)
    assert widget.session.one_file()
    assert "choose each image's tubulin channel" in widget.message_label.text()
    assert len(viewer.layers) == 2  # the file's two channels, once

    for side, channel in (("reference", 0), ("enhanced", 1)):
        widget.side_combo.setCurrentIndex(("reference", "enhanced").index(side))
        widget.tubulin_combo.setCurrentIndex(widget.tubulin_combo.findData(channel))
        widget._tubulin_chosen()
    assert widget.session.reference.opened.roles.tubulin.index == 0
    assert widget.session.enhanced.opened.roles.tubulin.index == 1
    args = widget.session.args()
    assert (args.reference_tubulin, args.enhanced_tubulin) == (0, 1)
    assert args.reference == args.enhanced

    sides = {"--set": ("reference", "enhanced"), "--enhanced-set": ("enhanced",)}
    for flag, assignment in zip(ONE_FILE_METADATA[::2], ONE_FILE_METADATA[1::2], strict=True):
        key, _, value = assignment.partition("=")
        if key.startswith("channel."):
            index = int(key.split(".")[1])
            side_list = [("reference", "enhanced")[index]]
        else:
            side_list = list(sides[flag])
        for side in side_list:
            widget.set_value(side, key, value)
    assert "Both images are ready" in widget.problems_label.text()
    widget.compare()
    _wait(qtbot, widget, lambda: widget.session.run is not None)
    assert "Compared: EVALUATED" in widget.message_label.text()
    lateral = widget.session.run.pair.lateral
    assert lateral is not None
    assert lateral.factor > 1.2


@pytest.mark.req("UI-03", "TRK-03", "TRK-05")
def test_tracking_widget(qtbot: Any, tmp_path: Path) -> None:
    from microtubulewidget.tracking.store import ResultsStore
    from test_tracking import _pair, field

    db = tmp_path / "mt.sqlite"
    with ResultsStore(db) as store:
        for day in range(8):
            store.record_field(field(day, 200 + day % 3))
        _pair(store, 30, 1.4)
    widget = TrackingWidget()
    qtbot.addWidget(widget)
    widget.load()
    assert "database first" in widget.message_label.text()
    widget.database_edit.setText(str(tmp_path / "none.sqlite"))
    widget.load()
    assert "no results database" in widget.message_label.text()
    widget.database_edit.setText(str(db))
    widget.load()
    assert widget.configuration_list.count() == 3  # two field configurations and a pair
    assert "pair:" in widget.configuration_list.item(2).text()
    labels = [widget.configuration_list.item(i).text() for i in range(3)]
    confocal = next(i for i, text in enumerate(labels) if "9 sessions" in text)
    widget.configuration_list.setCurrentRow(confocal)
    assert widget.metric_combo.count() > 0
    assert widget.series is not None
    assert len(widget.points) == 9  # eight fields and the reference of the pair

    # Hover and click on a point, as the canvas would report them.
    point = widget.points[3]
    from matplotlib.dates import date2num

    when = date2num(point.session.acquired_utc)  # type: ignore[no-untyped-call]
    x, y = widget._axes.transData.transform((when, point.session.value))

    class Event:
        inaxes = widget._axes

    event = Event()
    event.x, event.y = x, y  # type: ignore[attr-defined]
    widget._hover(event)
    assert f"Session {point.session.session_id}" in widget.info_label.text()
    widget._click(event)
    assert widget.selected is point
    widget.set_excluded(True)
    assert "reason" in widget.message_label.text()
    widget.reason_edit.setText("smudge on the slide")
    widget.set_excluded(True)
    assert f"Excluded field result {point.session.session_id}" in widget.message_label.text()
    assert any(p.session.excluded for p in widget.points)
    widget.select(None)
    widget.set_excluded(False)
    assert "Click a point" in widget.message_label.text()

    widget.reason_edit.setText("laser service")
    widget.event_kind.setCurrentIndex(widget.event_kind.findData("service"))
    widget.rebaseline_box.setChecked(True)
    widget.add_event()
    assert "Event (service) recorded" in widget.message_label.text()
    with ResultsStore(db, create=False) as store:
        confocal_configuration = next(c for c in store.configurations() if c.enhancement is None)
        assert len(store.events(confocal_configuration)) == 1
    widget.configuration_list.setCurrentRow(2)
    assert widget.metric_combo.currentData() == "improvement_lateral"
    assert "Pair" in __import__(
        "microtubulewidget.napari.tracking_session", fromlist=["describe_point"]
    ).describe_point(widget.points[0], "improvement_lateral", "pair")


@pytest.mark.req("UI-04")
def test_profile_editor(qtbot: Any, tmp_path: Path) -> None:
    (tmp_path / "scope.toml").write_text(INSTRUMENT, encoding="utf-8")
    path = tmp_path / "mt.toml"
    path.write_text(PROFILE, encoding="utf-8")
    editor = ProfileEditor()
    qtbot.addWidget(editor)
    editor.open(path)
    assert "Valid: profile scope-mt for instrument scope" in editor.message_label.text()
    assert "1 pair rule" in editor.message_label.text()
    editor.text.setPlainText(PROFILE.replace("min_snr = 8", "min_snr = -1"))
    assert not editor.save()
    assert "Not valid" in editor.message_label.text()
    assert path.read_text(encoding="utf-8") == PROFILE  # not saved
    editor.text.setPlainText(PROFILE.replace("[sample", "[[sample"))
    assert not editor.check()
    editor.new()
    assert not editor.save()
    assert "Save as" in editor.message_label.text()
    assert not editor.check()  # the template's instrument profile does not exist here
    editor.text.setPlainText(PROFILE.replace('id = "scope-mt"', 'id = "copy"'))
    assert editor.save(tmp_path / "copy.toml")
    assert "Saved" in editor.message_label.text()
    assert 'id = "copy"' in (tmp_path / "copy.toml").read_text(encoding="utf-8")
    editor.open(tmp_path / "missing.toml")
    assert "No such file" in editor.message_label.text()


@pytest.mark.req("UI-06", "IMP-10")
def test_reader_and_sample(make_napari_viewer: Any, qtbot: Any, tmp_path: Path) -> None:
    from microtubulewidget.napari import reader
    from microtubulewidget.napari.sample import microtubule_field

    (layer,) = microtubule_field()
    data, meta, kind = layer
    assert kind == "image"
    assert data.ndim == 3
    assert meta["scale"] == pytest.approx((0.13, 0.05, 0.05))

    import numpy as np
    import tifffile

    path = tmp_path / "field.tif"
    tifffile.imwrite(
        path,
        data.astype(np.uint16),
        imagej=True,
        resolution=(20, 20),
        metadata={"axes": "ZYX", "spacing": 0.13, "unit": "um"},
    )
    viewer = make_napari_viewer()
    assert reader.read(str(path)) == [(None,)]
    widget = viewer.window.dock_widgets["Microtubule analysis (microtubulewidget)"]
    _wait(qtbot, widget, lambda: "Opened field.tif" in widget.message_label.text())
    assert widget.path_edit.text() == str(path)
