"""GUI tests for the analysis dock widget in a headless napari viewer (UI-01, UI-05, SEG-12).

Skipped when napari and a Qt binding are not installed (``pip install
"microtubulewidget[napari]"``) or there is no display; on a headless Linux machine run
``QT_QPA_PLATFORM=xcb xvfb-run -a python -m pytest tests/test_gui_analysis.py``.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

napari = pytest.importorskip("napari")
pytest.importorskip("pytestqt")
if sys.platform.startswith("linux") and not (
    os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
):
    pytest.skip("the napari viewer needs a display (xvfb-run)", allow_module_level=True)

from microtubulewidget.napari.analysis_widget import AnalysisWidget  # noqa: E402
from microtubulewidget.napari.session import REVIEWED_COLOUR  # noqa: E402
from test_cli import cells  # noqa: E402, F401 - fixture
from test_review_session import CELL_SETS  # noqa: E402


def _wait(qtbot: Any, widget: Any, condition: Callable[[], bool]) -> None:
    qtbot.waitUntil(lambda: widget.progress.maximum() == 1 and condition(), timeout=120_000)


def _set(widget: AnalysisWidget, key: str, value: str) -> None:
    table = widget.metadata_table
    for number in range(table.rowCount()):
        if table.item(number, 0).data(256) == key:  # Qt.UserRole
            table.item(number, 1).setText(value)
            return
    raise KeyError(key)


@pytest.mark.req("UI-01", "UI-05", "SEG-11", "SEG-12", "IMP-03")
def test_analysis_widget_end_to_end(
    make_napari_viewer: Any,
    qtbot: Any,
    cells: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    viewer = make_napari_viewer()
    widget = AnalysisWidget(viewer)
    viewer.window.add_dock_widget(widget)
    assert not widget.analyze_button.isEnabled()
    widget.open_file()
    assert "Choose a file" in widget.message_label.text()

    widget.profile_edit.setText(str(cells["mt"]))
    widget.path_edit.setText(str(cells["cells"]))
    widget.open_file()
    _wait(qtbot, widget, lambda: widget.session.stack is not None)
    assert "Opened cells.tif" in widget.message_label.text()
    assert len(viewer.layers) == 4  # three channels and the exclusion regions
    assert viewer.layers[-1].name == "exclusion regions"
    # Roles are unknown until the excitations are given; the metadata shows what is missing.
    assert "tubulin role" in widget.problems_label.text()
    for key, value in CELL_SETS.items():
        _set(widget, key, value)
    assert "Ready for analysis" in widget.problems_label.text()
    assert widget.analyze_button.isEnabled()
    assert "(tubulin)" in viewer.layers[1].name
    assert widget.tubulin_combo.itemText(0) == "by profile (1)"

    widget.settings_edit.setText("nonsense")
    widget.analyze()
    assert "Settings" in widget.message_label.text()
    widget.settings_edit.setText("")
    widget.analyze()
    _wait(qtbot, widget, lambda: widget.session.done is not None)
    assert "segments accepted (EVALUATED)" in widget.message_label.text()
    assert "lateral width" in widget.summary_text.toPlainText()
    segments = widget.layers.segments["segments"]
    assert segments in viewer.layers
    assert widget.segment_table.rowCount() == len(widget.session.done.result.segments)

    # Review: nothing selected, then a clicked segment.
    widget.review_selected(accept=False)
    assert "Select segments" in widget.message_label.text()
    target = widget.session.done.result.accepted[0]
    y, x = target.measurement.centreline.position([0.5])[0]

    class Click:
        position = (target.measurement.focus_um, float(y), float(x))

    widget._clicked(segments, Click())
    assert widget.selected_segments() == [target.index]
    assert widget.detail_label.pixmap() is not None
    widget.reason_edit.setText("")
    widget.review_selected(accept=False)
    assert "reason" in widget.message_label.text()
    widget.reason_edit.setText("crosses another")
    widget.review_selected(accept=False)
    assert "Excluded 1 segment" in widget.message_label.text()
    assert widget.session.segment(target.index).status == "excluded_by_reviewer"
    assert REVIEWED_COLOUR in widget.session.segment_layer().colours  # type: ignore[union-attr]
    assert widget.selected_segments() == [target.index]

    # Record, report, approve, verify.
    widget.record()
    assert "database first" in widget.message_label.text()
    db = tmp_path / "mt.sqlite"
    widget.database_edit.setText(str(db))
    widget.record()
    _wait(qtbot, widget, lambda: "Recorded" in widget.message_label.text())
    widget.report_edit.setText(str(tmp_path / "reports"))
    widget.pdf_box.setChecked(False)
    widget.xlsx_box.setChecked(True)
    widget.write_report()
    _wait(qtbot, widget, lambda: "Wrote" in widget.message_label.text())
    assert widget.report_combo.count() == 1
    widget.check_signature()
    assert "has not been signed" in widget.message_label.text()
    widget.approve_report(approved=True)
    assert "approved by" in widget.message_label.text()
    widget.check_signature()
    assert "approved by" in widget.message_label.text()

    widget.undo_review()
    assert widget.session.done is widget.session.automatic

    # A drawn region is not measured (SEG-11) and is recorded with the inputs.
    _, dy, dx = widget.session.display_scale()
    py, px = float(y) / dy, float(x) / dx
    line = target.measurement.centreline.position(np.linspace(0, 1, 20)) / (dy, dx)
    (y0, x0), (y1, x1) = line.min(axis=0) - 4, line.max(axis=0) + 4
    box = [[0, y0, x0], [0, y0, x1], [0, y1, x1], [0, y1, x0]]
    widget.layers.regions.add_rectangles([box])
    widget.analyze()
    _wait(
        qtbot,
        widget,
        lambda: (
            widget.session.done is not widget.session.automatic
            or ("excluded_regions_yx_px" in widget.session.done.inputs)
        ),
    )
    _wait(qtbot, widget, lambda: "segments accepted" in widget.message_label.text())
    assert len(widget.session.done.inputs["excluded_regions_yx_px"]) == 1
    for segment in widget.session.done.result.accepted:
        sy, sx = segment.measurement.centreline.position([0.5])[0]
        assert not (abs(sy / dy - py) < 5 and abs(sx / dx - px) < 5)
    widget.view_3d.setChecked(True)
    assert viewer.dims.ndisplay == 3


def test_series_choice(make_napari_viewer: Any, tmp_path: Path) -> None:
    import numpy as np
    import tifffile

    viewer = make_napari_viewer()
    widget = AnalysisWidget(viewer)
    path = tmp_path / "two.ome.tif"
    with tifffile.TiffWriter(path, ome=True) as tif:
        for _ in range(2):
            tif.write(np.zeros((3, 32, 32), np.uint16), metadata={"axes": "ZYX"})
    calls: list[int] = []

    def chooser(name: str, series: list[Any], current: int, parent: Any) -> int | None:
        calls.append(current)
        return None if len(calls) == 1 else 1

    widget.series_chooser = chooser
    assert not widget.select_file(path)
    assert "No series chosen" in widget.message_label.text()
    assert widget.select_file(path)
    assert widget.series_index == 1
    assert widget.change_series_button.isEnabled()
    widget.change_series()
    assert not widget.select_file(tmp_path / "missing.tif")
    assert "Cannot read" in widget.message_label.text()


@pytest.mark.req("UI-05")
def test_failed_work_is_reported_once(make_napari_viewer: Any, qtbot: Any) -> None:
    """A task that fails shows its error, and nothing else raises (napari 0.10 bug)."""
    viewer = make_napari_viewer()
    widget = AnalysisWidget(viewer)
    viewer.window.add_dock_widget(widget)

    def fails() -> None:
        raise ValueError("unsupported image axes ['H'] with sizes {'H': 4}")

    widget.runner.run(fails, lambda _: None, "Opening")
    _wait(qtbot, widget, lambda: "Opening failed" in widget.message_label.text())
    assert "axes ['H']" in widget.message_label.text()
    qtbot.wait(100)  # pytest-qt fails the test if a slot raised meanwhile


@pytest.mark.req("UI-01", "SEG-03", "SEG-04", "SEG-14")
def test_analysis_tabs_and_selection_controls(
    make_napari_viewer: Any,
    cells: dict[str, Path],  # noqa: F811
) -> None:
    viewer = make_napari_viewer()
    widget = AnalysisWidget(viewer)
    top = [widget.top_tabs.tabText(i) for i in range(widget.top_tabs.count())]
    bottom = [widget.bottom_tabs.tabText(i) for i in range(widget.bottom_tabs.count())]
    assert top == ["1. File", "2. Metadata and channels", "3. Segmentation", "4. Analyse"]
    assert bottom == ["5. Results and review", "6. Record and report", "7. Review and approval"]

    # Controls left at the defaults change nothing.
    assert widget.selection_settings() == {}
    widget.min_length_spin.setValue(3.0)
    widget.min_total_spin.setValue(5.0)
    widget.min_segments_spin.setValue(4)
    assert widget.selection_settings() == {
        "min_length_um": "3.0",
        "min_length_total_um": "5.0",
        "min_segments": "4",
    }
    widget.include_curved_box.setChecked(True)
    assert not widget.min_radius_spin.isEnabled()
    assert widget.selection_settings()["min_curvature_radius_um"] == "0.0"

    # A profile's settings are shown when it is opened, and are the base.
    widget.session.profile_path = cells["mt"]
    widget._show_selection_settings()
    base = widget.session.base_settings()
    assert widget.min_length_spin.value() == pytest.approx(base.min_length_um)
    assert widget.min_total_spin.value() == pytest.approx(base.min_length_total_um)
    assert widget.selection_settings() == {}


@pytest.mark.req("UI-01")
def test_segment_table_sorts_by_value(make_napari_viewer: Any) -> None:
    from qtpy.QtCore import Qt

    from microtubulewidget.napari.analysis_widget import _SortItem

    widget = AnalysisWidget(make_napari_viewer())
    table = widget.segment_table
    assert table.isSortingEnabled()
    rows = [("2", "accepted", "250"), ("10", "short", "–"), ("1", "accepted", "95")]
    table.setSortingEnabled(False)  # as when the widget fills it
    table.setRowCount(len(rows))
    for number, values in enumerate(rows):
        for c, value in enumerate(values):
            table.setItem(number, c, _SortItem(value))

    def column(c: int) -> list[str]:
        return [table.item(r, c).text() for r in range(table.rowCount())]

    table.sortItems(0, Qt.SortOrder.AscendingOrder)
    assert column(0) == ["1", "2", "10"]  # by value, not "1", "10", "2"
    table.sortItems(0, Qt.SortOrder.DescendingOrder)
    assert column(0) == ["10", "2", "1"]
    table.sortItems(2, Qt.SortOrder.AscendingOrder)
    assert column(2) == ["95", "250", "–"]  # missing values last
    table.selectRow(0)
    assert widget.selected_segments() == [1]  # selection follows the sorted rows


@pytest.mark.req("UI-01", "UI-05", "SEG-15", "SEG-16", "SEG-17")
def test_segmentation_tab(
    make_napari_viewer: Any,
    qtbot: Any,
    cells: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    from microtubulewidget.napari.analysis_widget import MANUAL_NAME, PREVIEW_MASK_NAME
    from microtubulewidget.segment.detectors import DETECTORS
    from microtubulewidget.settings import load_settings

    viewer = make_napari_viewer()
    widget = AnalysisWidget(viewer)
    assert not widget.preview_button.isEnabled()
    widget.profile_edit.setText(str(cells["mt"]))
    widget.path_edit.setText(str(cells["cells"]))
    widget.open_file()
    _wait(qtbot, widget, lambda: widget.session.stack is not None)
    for key, value in CELL_SETS.items():
        _set(widget, key, value)
    assert widget.preview_button.isEnabled()

    # Segmentation controls are settings; the oriented filter's length only applies to it.
    assert not widget.elongation_spin.isEnabled()
    widget.detector_combo.setCurrentIndex(widget.detector_combo.findData("oriented"))
    assert widget.elongation_spin.isEnabled()
    widget.hysteresis_box.setChecked(True)
    widget.threshold_spin.setValue(3.0)
    changes = widget.selection_settings()
    assert changes["line_detector"] == "oriented"
    assert changes["threshold_k"] == "3.0"
    assert changes["hysteresis_k"] == "2.0"
    widget.hysteresis_spin.setValue(3.5)  # must be below the threshold
    widget.preview_segmentation()
    assert "hysteresis_k must be below threshold_k" in widget.message_label.text()
    widget.hysteresis_spin.setValue(2.0)

    widget.preview_segmentation()
    _wait(qtbot, widget, lambda: widget.preview is not None)
    assert "candidate segments" in widget.preview_label.text()
    assert widget.preview.detector == "oriented"
    assert PREVIEW_MASK_NAME in [layer.name for layer in viewer.layers]

    widget.compare_detectors()
    _wait(qtbot, widget, lambda: widget.compare_table.rowCount() == len(DETECTORS))
    assert "finds the most segment length" in widget.message_label.text()
    lengths = [float(widget.compare_table.item(r, 2).text()) for r in range(len(DETECTORS))]
    assert lengths == sorted(lengths, reverse=True)
    widget.compare_table.selectRow(len(DETECTORS) - 1)
    chosen = widget.compare_table.item(len(DETECTORS) - 1, 0).text()
    widget.use_detector()
    assert widget.detector_combo.currentData() == chosen

    # Save, change, load: the controls come back.
    saved = tmp_path / "mt-settings.toml"
    widget.save_settings(str(saved))
    assert load_settings(saved).line_detector == chosen
    widget.detector_combo.setCurrentIndex(widget.detector_combo.findData("hessian"))
    widget.threshold_spin.setValue(6.0)
    widget.load_settings(str(saved))
    assert widget.detector_combo.currentData() == chosen
    assert widget.threshold_spin.value() == pytest.approx(3.0)
    assert widget.selection_settings() == {}  # the file is now the base
    assert "mt-settings.toml" in widget.settings_file_label.text()
    widget.load_settings(str(tmp_path / "missing.toml"))
    assert "Settings" in widget.message_label.text()

    # A microtubule drawn by hand is measured, marked, and warned of.
    widget.draw_manual()
    layer = next(layer for layer in viewer.layers if layer.name == MANUAL_NAME)
    layer.add_paths([np.array([[10.0, 10.0, 10.0], [10.0, 10.0, 80.0]])])
    widget.analyze()
    _wait(qtbot, widget, lambda: widget.session.done is not None)
    result = widget.session.done.result
    assert widget.session.settings_file == saved
    assert result.settings.line_detector == chosen
    assert sum(s.manual for s in result.segments) == 1
    assert "drawn by hand" in widget.summary_text.toPlainText()
    rows = widget.session.segment_rows()
    assert any(row[5] == "drawn by hand" for row in rows)

    # The montage of the segments, as image files only.
    widget.report_edit.setText(str(tmp_path / "reports"))
    widget.html_box.setChecked(False)
    widget.pdf_box.setChecked(False)
    widget.montage_png_box.setChecked(True)
    widget.montage_tif_box.setChecked(True)
    widget.write_report()
    _wait(qtbot, widget, lambda: "Wrote" in widget.message_label.text())
    assert len(list((tmp_path / "reports").glob("*_montage.png"))) == 1
    assert len(list((tmp_path / "reports").glob("*_montage.tif"))) == 1
