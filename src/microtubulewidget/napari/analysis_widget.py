"""The microtubule analysis dock widget (UI-01, UI-05, SEG-12).

Open a cell stack, check or override its metadata and channel roles, analyse
it in a worker thread, review the segments in 2D or 3D (accepted green,
rejected red, reviewed orange), click a segment to see its cross-section and
widths, include or exclude segments by hand, then record, report, and sign.
All logic is in :class:`~microtubulewidget.napari.session.FieldSession`.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from microtubulewidget.napari._common import (
    FILE_FILTER,
    GOOD_COLOUR,
    MISSING,
    OVERRIDDEN,
    RIGHT,
    Runner,
    choose_series,
    guard_layers,
    path_row,
    png_pixmap,
    report_names,
    row,
)
from microtubulewidget.napari.session import FieldSession, SegmentPaths, default_user
from microtubulewidget.segment.detectors import DETECTORS
from microtubulewidget.settings import AnalysisSettings

SEGMENT_COLUMNS = ("Segment", "Status", "Lateral (nm)", "Axial (nm)", "Length (µm)", "Review")
DEFAULT_MEANING = "reviewed and approved"
EDGE_WIDTH_UM = 0.08
REGIONS_NAME = "exclusion regions"
MANUAL_NAME = "manual segments"
PREVIEW_MASK_NAME = "segmentation preview: mask"
PREVIEW_SEGMENTS_NAME = "segmentation preview: segments"
COMPARE_COLUMNS = ("Detector", "Segments", "Length (µm)", "Objects", "Mask (%)")


class LayerSet:
    """Image and segment layers of one widget, updated in place where possible (DEF-01)."""

    def __init__(self, viewer: Any) -> None:
        self.viewer = viewer
        self.images: list[Any] = []
        self.segments: dict[str, Any] = {}
        self.regions: Any = None
        """Shapes layer of user-drawn regions not to measure (SEG-11)."""
        self.manual: Any = None
        """Shapes layer of microtubules drawn by hand (SEG-16)."""
        self.preview: dict[str, Any] = {}
        """Layers of the segmentation preview (SEG-15)."""

    def show_images(self, specs: list[Any]) -> None:
        """Show image layers, reusing the existing ones."""
        existing = [layer for layer in self.images if layer in self.viewer.layers]
        layers = []
        for number, spec in enumerate(specs):
            layer = existing[number] if number < len(existing) else None
            if layer is not None and layer.data.ndim == spec.data.ndim:
                layer.data = spec.data
                layer.scale = spec.scale
                layer.translate = spec.translate
                layer.name = spec.name
                layer.colormap = spec.colormap
                layer.reset_contrast_limits_range()
                layer.contrast_limits = spec.contrast_limits
            else:
                if layer is not None:
                    self.viewer.layers.remove(layer)
                layer = self.viewer.add_image(
                    spec.data,
                    name=spec.name,
                    scale=spec.scale,
                    translate=spec.translate,
                    colormap=spec.colormap,
                    contrast_limits=spec.contrast_limits,
                    blending="additive",
                )
            layers.append(layer)
        for layer in existing[len(specs) :]:
            self.viewer.layers.remove(layer)
        self.images = layers
        for layer in [self.regions, *self.segments.values()]:  # keep these above the images
            if layer is not None and layer in self.viewer.layers:
                self.viewer.layers.move(self.viewer.layers.index(layer), len(self.viewer.layers))
        self.viewer.reset_view()

    def show_segments(self, spec: SegmentPaths, key: str = "segments") -> Any:
        """Show centrelines as paths, replacing the layer of the same key."""
        old = self.segments.get(key)
        if old is not None and old in self.viewer.layers:
            self.viewer.layers.remove(old)
        layer = self.viewer.add_shapes(
            spec.paths or None,
            ndim=3,
            shape_type="path",
            edge_color=spec.colours or "red",
            edge_width=EDGE_WIDTH_UM / spec.scale[-1],  # in pixels
            features=spec.features if spec.paths else None,
            translate=spec.translate,
            scale=spec.scale,
            name=spec.name,
        )
        self.segments[key] = layer
        return layer

    def show_regions(self, scale: tuple[float, float, float]) -> Any:
        """Show an empty layer for drawing regions not to measure, in pixels at ``scale``."""
        if self.regions is not None and self.regions in self.viewer.layers:
            self.viewer.layers.remove(self.regions)
        self.regions = self.viewer.add_shapes(
            None,
            ndim=3,
            scale=scale,
            name=REGIONS_NAME,
            face_color=[1.0, 1.0, 0.0, 0.15],
            edge_color="yellow",
            edge_width=2,
        )
        return self.regions

    def region_shapes(self) -> list[Any]:
        """Return the drawn regions, as arrays of ``(z, y, x)`` pixel vertices."""
        if self.regions is None or self.regions not in self.viewer.layers:
            return []
        return list(self.regions.data)

    def show_manual(self, scale: tuple[float, float, float]) -> Any:
        """Show (or select) the layer for drawing missed microtubules, in pixels (SEG-16)."""
        if self.manual is None or self.manual not in self.viewer.layers:
            self.manual = self.viewer.add_shapes(
                None,
                ndim=3,
                scale=scale,
                name=MANUAL_NAME,
                shape_type="path",
                edge_color="magenta",
                edge_width=2,
            )
        self.viewer.layers.selection.active = self.manual
        self.manual.mode = "add_path"
        return self.manual

    def manual_paths(self) -> list[Any]:
        """Return the drawn centrelines, as arrays of ``(z, y, x)`` pixel vertices."""
        if self.manual is None or self.manual not in self.viewer.layers:
            return []
        return [
            d
            for d, kind in zip(self.manual.data, self.manual.shape_type, strict=True)
            if kind in ("path", "line")
        ]

    def show_preview(self, preview: Any, scale: tuple[float, float]) -> None:
        """Show a segmentation preview: the filament mask and the candidate segments (SEG-15)."""
        mask = preview.ridge.mask.astype(np.uint8)
        labels = np.clip(preview.graph.labels, 0, None).astype(np.int32)
        for key, data, make in (
            (PREVIEW_MASK_NAME, mask, self._add_mask),
            (PREVIEW_SEGMENTS_NAME, labels, self._add_labels),
        ):
            layer = self.preview.get(key)
            if (
                layer is not None
                and layer in self.viewer.layers
                and layer.data.shape == data.shape
            ):
                layer.data = data
                layer.scale = scale
            else:
                if layer is not None and layer in self.viewer.layers:
                    self.viewer.layers.remove(layer)
                self.preview[key] = make(data, scale)

    def _add_mask(self, data: Any, scale: tuple[float, float]) -> Any:
        return self.viewer.add_image(
            data,
            name=PREVIEW_MASK_NAME,
            scale=scale,
            colormap="cyan",
            opacity=0.35,
            blending="additive",
            contrast_limits=(0, 1),
        )

    def _add_labels(self, data: Any, scale: tuple[float, float]) -> Any:
        return self.viewer.add_labels(data, name=PREVIEW_SEGMENTS_NAME, scale=scale)

    def clear_manual(self) -> None:
        """Remove the layer of microtubules drawn by hand (it belongs to the last file)."""
        if self.manual is not None and self.manual in self.viewer.layers:
            self.viewer.layers.remove(self.manual)
        self.manual = None

    def clear_preview(self) -> None:
        """Remove the segmentation preview layers."""
        for layer in self.preview.values():
            if layer in self.viewer.layers:
                self.viewer.layers.remove(layer)
        self.preview = {}

    def clear_segments(self) -> None:
        """Remove the segment layers."""
        for layer in self.segments.values():
            if layer in self.viewer.layers:
                self.viewer.layers.remove(layer)
        self.segments = {}


class _SortItem(QTableWidgetItem):
    """A table cell that sorts numbers by value, numbers before text, and text by name."""

    def _key(self) -> tuple[int, float, str]:
        text = self.text()
        try:
            return (0, float(text), "")
        except ValueError:
            return (1, 0.0, text.lower())

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _SortItem):
            return self._key() < other._key()
        return bool(super().__lt__(other))


def _length_spin(value: float, low: float, high: float) -> QDoubleSpinBox:
    """Return a spin box for a length in micrometres."""
    spin = QDoubleSpinBox()
    spin.setRange(low, high)
    spin.setDecimals(1)
    spin.setSingleStep(0.5)
    spin.setSuffix(" µm")
    spin.setValue(value)
    return spin


class AnalysisWidget(QWidget):
    """Analyse one microtubule field in napari (UI-01)."""

    def __init__(self, napari_viewer: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        guard_layers()
        self.viewer = napari_viewer
        self.session = FieldSession()
        self.layers = LayerSet(napari_viewer)
        self.series_chooser: Callable[..., int | None] = choose_series
        """Asks the user for a series; replaced in tests."""
        self._series: list[Any] = []
        self._series_path: str | None = None
        self.series_index = 0
        self._filling = False
        self._settings_profile: object = ()
        self.preview: Any = None
        """The last segmentation preview (SEG-15)."""
        self.previews: dict[str, Any] = {}
        """The last detector comparison, by detector."""
        """The profile the Analyse tab's selection controls were last set from."""

        layout = QVBoxLayout(self)
        # Two panels (UI-01): setting up (1–4) above, results and outputs (5–7) below.
        self.top_tabs = QTabWidget()
        self.bottom_tabs = QTabWidget()
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.top_tabs)
        splitter.addWidget(self.bottom_tabs)
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, stretch=1)

        # ---------------------------------------------------- file
        source = QWidget()
        form = QFormLayout(source)
        self.path_edit, path_layout = path_row(
            self,
            "an .nd2, .lif, .czi, or .tif file",
            title="Open cell stack",
            file_filter=FILE_FILTER,
        )
        form.addRow("File", path_layout)
        self.series_label = QLabel("–")
        self.change_series_button = QPushButton("Change…")
        self.change_series_button.clicked.connect(self.change_series)
        self.change_series_button.setEnabled(False)
        form.addRow("Series", row(self.series_label, self.change_series_button))
        self.profile_edit, profile_layout = path_row(
            self,
            "microtubule profile (.toml), recommended",
            title="Microtubule profile",
            file_filter="TOML (*.toml)",
        )
        form.addRow("Profile", profile_layout)
        self.raw_edit, raw_layout = path_row(
            self,
            "optional raw image of a processed one (IMP-07)",
            title="Raw image",
            file_filter=FILE_FILTER,
        )
        form.addRow("Raw image", raw_layout)
        self.psf_edit, psf_layout = path_row(
            self,
            "optional PSFWidget database, read-only (THE-03)",
            title="PSFWidget database",
            file_filter="SQLite (*.sqlite *.db)",
        )
        form.addRow("Bead results", psf_layout)
        self.open_button = QPushButton("Open")
        self.open_button.clicked.connect(self.open_file)
        form.addRow(self.open_button)
        self.top_tabs.addTab(source, "1. File")

        # ---------------------------------------------------- metadata and roles
        meta = QWidget()
        meta_layout = QVBoxLayout(meta)
        meta_layout.addWidget(QLabel("Edit a value to override it."))
        self.tubulin_combo = QComboBox()
        self.nucleus_combo = QComboBox()
        self.tubulin_combo.activated.connect(lambda _: self._role_chosen("tubulin"))
        self.nucleus_combo.activated.connect(lambda _: self._role_chosen("nucleus"))
        meta_layout.addLayout(
            row(QLabel("Tubulin"), self.tubulin_combo, QLabel("Nucleus"), self.nucleus_combo)
        )
        self.metadata_table = QTableWidget(0, 3)
        self.metadata_table.setHorizontalHeaderLabels(["Field", "Value", "From"])
        self.metadata_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.metadata_table.verticalHeader().setVisible(False)
        self.metadata_table.itemChanged.connect(self._value_edited)
        meta_layout.addWidget(self.metadata_table)
        self.problems_label = QLabel()
        self.problems_label.setWordWrap(True)
        meta_layout.addWidget(self.problems_label)
        self.top_tabs.addTab(meta, "2. Metadata and channels")

        # ---------------------------------------------------- segmentation test
        seg = QWidget()
        seg_layout = QVBoxLayout(seg)
        seg_layout.addWidget(
            QLabel(
                "Try line detectors and thresholds on this field before analysing, "
                "so that as many microtubules as possible are found (SEG-15)."
            )
        )
        defaults = AnalysisSettings()
        self.detector_combo = QComboBox()
        for name, description in DETECTORS.items():
            self.detector_combo.addItem(description, name)
        self.detector_combo.currentIndexChanged.connect(lambda _: self._detector_changed())
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.5, 30.0)
        self.threshold_spin.setSingleStep(0.5)
        self.threshold_spin.setDecimals(1)
        self.threshold_spin.setValue(defaults.threshold_k)
        self.threshold_spin.setToolTip(
            "Threshold: median + k robust SD of the line response. Lower finds dimmer "
            "microtubules, and more noise."
        )
        self.hysteresis_box = QCheckBox("Hysteresis, low k")
        self.hysteresis_box.setToolTip(
            "Keep dimmer pixels (above the low k) where they connect to pixels above the "
            "threshold: dim stretches of a microtubule stay with its bright ones."
        )
        self.hysteresis_spin = QDoubleSpinBox()
        self.hysteresis_spin.setRange(0.1, 29.5)
        self.hysteresis_spin.setSingleStep(0.5)
        self.hysteresis_spin.setDecimals(1)
        self.hysteresis_spin.setValue(2.0)
        self.hysteresis_spin.setEnabled(False)
        self.hysteresis_box.toggled.connect(self.hysteresis_spin.setEnabled)
        self.scales_edit = QLineEdit(", ".join(f"{v:g}" for v in defaults.ridge_scales))
        self.scales_edit.setToolTip(
            "Filter scales as multiples of the expected sigma, e.g. 0.75, 1.0"
        )
        self.background_spin = _length_spin(defaults.background_sigma_um, 0.0, 50.0)
        self.background_spin.setToolTip("Scale of the background removed first; 0 for none.")
        self.relative_spin = QDoubleSpinBox()
        self.relative_spin.setRange(0.0, 1.0)
        self.relative_spin.setSingleStep(0.05)
        self.relative_spin.setDecimals(2)
        self.relative_spin.setValue(defaults.relative_threshold)
        self.relative_spin.setToolTip(
            "Least fraction of the local maximum a mask pixel needs (keeps neighbours apart)."
        )
        self.min_object_spin = _length_spin(defaults.min_object_length_um, 0.0, 50.0)
        self.min_object_spin.setToolTip("Mask objects shorter than this are dropped.")
        self.elongation_spin = QDoubleSpinBox()
        self.elongation_spin.setRange(1.0, 10.0)
        self.elongation_spin.setSingleStep(0.5)
        self.elongation_spin.setDecimals(1)
        self.elongation_spin.setValue(defaults.line_elongation)
        self.elongation_spin.setToolTip("Length of the oriented filters, in widths.")
        seg_form = QFormLayout()
        seg_form.addRow("Line detector", self.detector_combo)
        seg_form.addRow("Threshold k", self.threshold_spin)
        seg_form.addRow(self.hysteresis_box, self.hysteresis_spin)
        seg_form.addRow("Filter scales", self.scales_edit)
        seg_form.addRow("Background scale", self.background_spin)
        seg_form.addRow("Relative threshold", self.relative_spin)
        seg_form.addRow("Minimum object", self.min_object_spin)
        seg_form.addRow("Filter length (oriented)", self.elongation_spin)
        seg_layout.addLayout(seg_form)
        self.preview_button = QPushButton("Preview")
        self.preview_button.setToolTip("Show the mask and candidate segments of these settings.")
        self.preview_button.clicked.connect(self.preview_segmentation)
        self.compare_detectors_button = QPushButton("Compare detectors")
        self.compare_detectors_button.setToolTip(
            "Preview every line detector with these settings and list what each finds."
        )
        self.compare_detectors_button.clicked.connect(self.compare_detectors)
        seg_layout.addLayout(row(self.preview_button, self.compare_detectors_button))
        self.preview_label = QLabel()
        self.preview_label.setWordWrap(True)
        seg_layout.addWidget(self.preview_label)
        self.compare_table = QTableWidget(0, len(COMPARE_COLUMNS))
        self.compare_table.setHorizontalHeaderLabels(COMPARE_COLUMNS)
        self.compare_table.verticalHeader().setVisible(False)
        self.compare_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.compare_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.compare_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.compare_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.compare_table.cellDoubleClicked.connect(lambda r, _c: self.use_detector(r))
        seg_layout.addWidget(self.compare_table)
        self.use_detector_button = QPushButton("Use selected detector")
        self.use_detector_button.clicked.connect(lambda: self.use_detector())
        seg_layout.addWidget(self.use_detector_button)
        self.draw_button = QPushButton("Draw missed microtubules…")
        self.draw_button.setToolTip(
            "Trace microtubules the segmentation misses as paths on the 'manual segments' "
            "layer. They are measured like found ones, marked as drawn by hand, and the "
            "result and report always warn of them (SEG-16)."
        )
        self.draw_button.clicked.connect(self.draw_manual)
        seg_layout.addWidget(self.draw_button)
        self.load_settings_button = QPushButton("Load settings…")
        self.load_settings_button.clicked.connect(lambda: self.load_settings())
        self.save_settings_button = QPushButton("Save settings…")
        self.save_settings_button.clicked.connect(lambda: self.save_settings())
        self.settings_file_label = QLabel("Settings: profile")
        self.settings_file_label.setWordWrap(True)
        seg_layout.addLayout(row(self.load_settings_button, self.save_settings_button))
        seg_layout.addWidget(self.settings_file_label)
        seg_layout.addStretch()
        self.top_tabs.addTab(seg, "3. Segmentation")

        # ---------------------------------------------------- analysis
        run = QWidget()
        run_layout = QVBoxLayout(run)
        self.min_length_spin = _length_spin(defaults.min_length_um, 0.1, 100.0)
        self.min_length_spin.setToolTip("Shortest segment that is measured (SEG-03).")
        self.min_total_spin = _length_spin(defaults.min_length_total_um, 0.0, 10000.0)
        self.min_total_spin.setToolTip(
            "Accepted length needed in the field for its widths to be evaluated (SEG-14)."
        )
        self.min_segments_spin = QSpinBox()
        self.min_segments_spin.setRange(1, 10000)
        self.min_segments_spin.setValue(defaults.min_segments)
        self.min_segments_spin.setToolTip("Accepted segments needed in the field (SEG-14).")
        self.include_curved_box = QCheckBox("Include curved microtubules")
        self.include_curved_box.setToolTip(
            "Measure segments however tightly they bend; widths are still measured across "
            "the fitted centreline."
        )
        self.min_radius_spin = _length_spin(defaults.min_curvature_radius_um, 0.1, 1000.0)
        self.min_radius_spin.setToolTip(
            "Segments that bend more tightly than this radius are rejected as curved (SEG-04)."
        )
        self.include_curved_box.toggled.connect(lambda on: self.min_radius_spin.setEnabled(not on))
        selection = QFormLayout()
        selection.addRow("Minimum segment length", self.min_length_spin)
        selection.addRow("Minimum total length", self.min_total_spin)
        selection.addRow("Minimum segments", self.min_segments_spin)
        selection.addRow(self.include_curved_box)
        selection.addRow("Minimum bend radius", self.min_radius_spin)
        run_layout.addLayout(selection)
        self.settings_edit = QLineEdit()
        self.settings_edit.setPlaceholderText("optional settings, e.g. min_snr=5 min_segments=8")
        run_layout.addWidget(self.settings_edit)
        self.analyze_button = QPushButton("Analyse")
        self.analyze_button.clicked.connect(self.analyze)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setTextVisible(False)
        run_layout.addLayout(row(self.analyze_button, self.progress))
        run_layout.addStretch()
        self.top_tabs.addTab(run, "4. Analyse")

        # ---------------------------------------------------- results and review
        results = QWidget()
        results_layout = QVBoxLayout(results)
        self.summary_text = QPlainTextEdit()
        self.summary_text.setReadOnly(True)
        self.summary_text.setMaximumHeight(140)
        results_layout.addWidget(self.summary_text)
        self.segment_table = QTableWidget(0, len(SEGMENT_COLUMNS))
        self.segment_table.setHorizontalHeaderLabels(SEGMENT_COLUMNS)
        self.segment_table.verticalHeader().setVisible(False)
        self.segment_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.segment_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.segment_table.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeMode.Stretch
        )
        # Click a column header to sort; click it again to reverse the order.
        self.segment_table.setSortingEnabled(True)
        self.segment_table.itemSelectionChanged.connect(self._segment_selected)
        results_layout.addWidget(self.segment_table)
        self.detail_label = QLabel()
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        results_layout.addWidget(self.detail_label)
        self.view_3d = QCheckBox("3D view")
        self.view_3d.toggled.connect(
            lambda on: setattr(self.viewer.dims, "ndisplay", 3 if on else 2)
        )
        results_layout.addWidget(self.view_3d)
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("reason, e.g. two crossing microtubules")
        self.reviewer_edit = QLineEdit(default_user())
        self.reviewer_edit.setPlaceholderText("your name")
        review_form = QFormLayout()
        review_form.addRow("Reason", self.reason_edit)
        review_form.addRow("Reviewer", self.reviewer_edit)
        results_layout.addLayout(review_form)
        self.exclude_button = QPushButton("Exclude selected")
        self.exclude_button.clicked.connect(lambda: self.review_selected(accept=False))
        self.include_button = QPushButton("Include selected")
        self.include_button.clicked.connect(lambda: self.review_selected(accept=True))
        self.undo_button = QPushButton("Undo review")
        self.undo_button.clicked.connect(self.undo_review)
        results_layout.addLayout(row(self.exclude_button, self.include_button, self.undo_button))
        self.bottom_tabs.addTab(results, "5. Results and review")

        # ---------------------------------------------------- outputs
        outputs = QWidget()
        out_form = QFormLayout(outputs)
        self.database_edit, database_layout = path_row(
            self,
            "results database (.sqlite)",
            title="Results database",
            file_filter="SQLite (*.sqlite *.db)",
            save=True,
        )
        out_form.addRow("Database", database_layout)
        self.record_button = QPushButton("Record in database")
        self.record_button.clicked.connect(self.record)
        out_form.addRow(self.record_button)
        self.report_edit, report_layout = path_row(
            self, "folder for the report", title="Report folder", folder=True
        )
        out_form.addRow("Report folder", report_layout)
        self.html_box = QCheckBox("HTML")
        self.html_box.setChecked(True)
        self.pdf_box = QCheckBox("PDF")
        self.pdf_box.setChecked(True)
        self.xlsx_box = QCheckBox("XLSX")
        self.report_button = QPushButton("Write report")
        self.report_button.clicked.connect(self.write_report)
        self.montage_png_box = QCheckBox("Montage PNG")
        self.montage_tif_box = QCheckBox("Montage TIFF")
        self.montage_png_box.setToolTip(
            "Also write a montage image of every segmented microtubule (the report has it too)."
        )
        self.montage_tif_box.setToolTip(self.montage_png_box.toolTip())
        out_form.addRow(row(self.html_box, self.pdf_box, self.xlsx_box, self.report_button))
        out_form.addRow(row(self.montage_png_box, self.montage_tif_box))
        self.bottom_tabs.addTab(outputs, "6. Record and report")

        # ---------------------------------------------------- approval
        approval = QWidget()
        approval_form = QFormLayout(approval)
        self.report_combo = QComboBox()
        self.report_combo.setEditable(True)
        approval_form.addRow("Report", self.report_combo)
        self.meaning_edit = QLineEdit(DEFAULT_MEANING)
        approval_form.addRow("Meaning", self.meaning_edit)
        self.comment_edit = QLineEdit()
        self.comment_edit.setPlaceholderText("optional comment")
        approval_form.addRow("Comment", self.comment_edit)
        self.approve_button = QPushButton("Approve")
        self.approve_button.clicked.connect(lambda: self.approve_report(approved=True))
        self.reject_button = QPushButton("Reject")
        self.reject_button.clicked.connect(lambda: self.approve_report(approved=False))
        self.verify_button = QPushButton("Check signature")
        self.verify_button.clicked.connect(self.check_signature)
        approval_form.addRow(row(self.approve_button, self.reject_button, self.verify_button))
        self.bottom_tabs.addTab(approval, "7. Review and approval")

        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.message_label)
        self.runner = Runner(
            self.message_label,
            self.progress,
            [
                self.open_button,
                self.preview_button,
                self.compare_detectors_button,
                self.analyze_button,
                self.record_button,
                self.report_button,
                self.exclude_button,
                self.include_button,
            ],
        )
        self.runner.after = self._update_buttons
        self._update_buttons()

    # ------------------------------------------------------------ helpers

    def _say(self, text: str, error: bool = False) -> None:
        self.runner.say(text, error)

    def _update_buttons(self) -> None:
        has_stack = self.session.stack is not None
        has_result = self.session.done is not None
        ready = has_stack and not self.session.problems()
        self.analyze_button.setEnabled(ready)
        self.preview_button.setEnabled(ready)
        self.compare_detectors_button.setEnabled(ready)
        self.use_detector_button.setEnabled(self.compare_table.rowCount() > 0)
        self.draw_button.setEnabled(has_stack)
        for widget in (
            self.record_button,
            self.report_button,
            self.exclude_button,
            self.include_button,
            self.undo_button,
        ):
            widget.setEnabled(has_result)

    def _show_series(self) -> None:
        chosen = [item for item in self._series if item.index == self.series_index]
        if chosen:
            item = chosen[0]
            sizes = " ".join(f"{k}{v}" for k, v in item.sizes.items())
            total = f" of {len(self._series)}" if len(self._series) > 1 else ""
            self.series_label.setText(f"{item.index}{total}: {item.name} ({sizes})")
        else:
            self.series_label.setText("–")
        self.change_series_button.setEnabled(len(self._series) > 1)

    def select_file(self, path: str | Path) -> bool:
        """Choose a file and, if it holds several series, ask which one (IMP-02)."""
        from psfwidget.io import list_series

        path = str(path)
        try:
            series = list_series(path)
        except Exception as exc:  # shown to the user rather than raised in the event loop
            self._say(f"Cannot read {Path(path).name}: {exc}", error=True)
            return False
        if not series:
            self._say(f"{Path(path).name} holds no image series.", error=True)
            return False
        index = series[0].index
        if len(series) > 1:
            chosen = self.series_chooser(Path(path).name, series, index, self)
            if chosen is None:
                self._say(f"No series chosen; {Path(path).name} was not selected.")
                return False
            index = chosen
        self.path_edit.setText(path)
        self._series, self._series_path, self.series_index = series, path, index
        self._show_series()
        return True

    def change_series(self) -> None:
        """Choose another series of the current file; *Open* loads it."""
        if self._series_path is None or len(self._series) < 2:
            return
        chosen = self.series_chooser(
            Path(self._series_path).name, self._series, self.series_index, self
        )
        if chosen is not None and chosen != self.series_index:
            self.series_index = chosen
            self._show_series()
            self._say(f"Series {chosen} chosen; press Open to load it.")

    def load_path(self, path: str | Path) -> None:
        """Select a file and open it (drag and drop, *File → Open*; IMP-10)."""
        if self.select_file(path):
            self.open_file()

    # ------------------------------------------------------------ open and metadata

    def open_file(self) -> None:
        """Open the chosen file and series with the chosen profile."""
        path = self.path_edit.text().strip()
        if not path:
            self._say("Choose a file first.", error=True)
            return
        if path != self._series_path and not self.select_file(path):
            return
        series = self.series_index
        profile = self.profile_edit.text().strip() or None
        raw = self.raw_edit.text().strip() or None
        psf = self.psf_edit.text().strip() or None

        def work() -> FieldSession:
            self.session.profile_path = None
            self.session.raw = None
            self.session.psf_db = Path(psf) if psf else None
            self.session.open(path, series=series, profile=profile)
            if raw:
                self.session.raw = Path(raw)
            return self.session

        self.runner.run(work, lambda _: self._opened(), "Opening")

    def _opened(self) -> None:
        self.layers.show_images(self.session.image_layers())
        self.layers.clear_segments()
        self.layers.clear_preview()
        self.layers.clear_manual()
        self.compare_table.setRowCount(0)
        self.preview_label.clear()
        self.layers.show_regions(self.session.display_scale())
        self._fill_roles()
        self._fill_metadata()
        self._fill_results()
        self._show_selection_settings()
        self.top_tabs.setCurrentIndex(1)
        stack = self.session.stack
        self._say(f"Opened {stack.provenance.path.name}, series {self.session.source.series}.")

    def _fill_roles(self) -> None:
        stack = self.session.stack
        opened = self.session.opened
        for combo, role in ((self.tubulin_combo, "tubulin"), (self.nucleus_combo, "nucleus")):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("by profile" if role == "tubulin" else "by profile / none", None)
            for index in range(stack.n_channels):
                name = stack.metadata.channels[index].name
                combo.addItem(f"{index}: {name.value if name is not None else 'channel'}", index)
            chosen = getattr(self.session.source, role)
            if chosen is not None:
                combo.setCurrentIndex(combo.findData(chosen))
            combo.blockSignals(False)
        if opened is not None:
            tubulin = opened.roles.tubulin.index
            self.tubulin_combo.setItemText(0, f"by profile ({tubulin})")

    def _role_chosen(self, role: str) -> None:
        combo = self.tubulin_combo if role == "tubulin" else self.nucleus_combo
        try:
            self.session.set_role(role, combo.currentData())
        except Exception as exc:
            self._say(f"{role}: {exc}", error=True)
            return
        self.layers.show_images(self.session.image_layers())
        self._fill_roles()
        self._fill_metadata()
        self._fill_results()

    def _fill_metadata(self) -> None:
        self._filling = True
        rows = self.session.metadata_rows()
        self.metadata_table.setRowCount(len(rows))
        for number, item_row in enumerate(rows):
            label = QTableWidgetItem(item_row.label)
            label.setFlags(label.flags() & ~Qt.ItemFlag.ItemIsEditable)
            label.setData(Qt.ItemDataRole.UserRole, item_row.key)
            if item_row.note:
                label.setToolTip(item_row.note)
            value = QTableWidgetItem(item_row.value)
            source = QTableWidgetItem(item_row.source or "missing")
            source.setFlags(source.flags() & ~Qt.ItemFlag.ItemIsEditable)
            missing = item_row.required and not item_row.value
            changed = item_row.source == "user"
            if missing or changed:
                for item in (label, value, source):
                    item.setForeground(MISSING if missing else OVERRIDDEN)
                    font = item.font()
                    font.setItalic(missing)
                    font.setBold(not missing)
                    item.setFont(font)
            for column, item in enumerate((label, value, source)):
                self.metadata_table.setItem(number, column, item)
        self.metadata_table.resizeColumnToContents(0)
        problems = self.session.problems()
        self.problems_label.setStyleSheet(f"color: {'#e0331f' if problems else GOOD_COLOUR};")
        self.problems_label.setText(
            "Not ready: " + "; ".join(problems) if problems else "Ready for analysis."
        )
        self._filling = False
        self._update_buttons()

    def _value_edited(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != 1:
            return
        label = self.metadata_table.item(item.row(), 0)
        if label is None:
            return
        key = label.data(Qt.ItemDataRole.UserRole)
        try:
            self.session.set_value(key, item.text())
        except Exception as exc:
            self._say(f"{key}: {exc}", error=True)
        else:
            self._say(f"{key} set." if item.text().strip() else f"{key} override removed.")
            if key.startswith("voxel") or "excitation" in key or "emission" in key:
                self.layers.show_images(self.session.image_layers())  # scale, roles
                self._fill_roles()
            self.layers.clear_segments()
            self._fill_results()
        self._fill_metadata()

    # ------------------------------------------------------------ analysis and review

    def analyze(self) -> None:
        """Analyse the open field in a worker thread."""
        if not self._apply_settings():
            return
        if self.session.set_regions(self.layers.region_shapes()):
            self._say(f"Excluding {len(self.session.regions)} drawn region(s) (SEG-11).")
        if self.session.set_manual(self.layers.manual_paths()):
            self._say(
                f"Adding {len(self.session.manual)} microtubule(s) drawn by hand; the result "
                "will carry a warning (SEG-16)."
            )
        self.runner.run(self.session.analyze, lambda _: self._analysed(), "Analysing")

    def _apply_settings(self) -> bool:
        """Give the session the settings of the controls and the text box; say why not."""
        from microtubulewidget.cli import parse_settings

        text = self.settings_edit.text().replace(",", " ").split()
        try:
            typed = dict(t.split("=", 1) for t in text)
            overrides = {**self.selection_settings(), **typed}
            parse_settings(
                [f"{k}={v}" for k, v in overrides.items()], self.session.base_settings()
            )
        except ValueError as exc:
            self._say(f"Settings: {exc}", error=True)
            return False
        self.session.settings = overrides
        return True

    def control_settings(self) -> dict[str, Any]:
        """Return the values of the Segmentation and Analyse tabs' controls, by setting."""
        text = self.scales_edit.text().replace(";", ",")
        try:
            scales = tuple(float(v) for v in text.split(",") if v.strip())
        except ValueError:
            raise ValueError(f"filter scales must be numbers, got {text!r}") from None
        radius = 0.0 if self.include_curved_box.isChecked() else self.min_radius_spin.value()
        return {
            "line_detector": self.detector_combo.currentData(),
            "threshold_k": self.threshold_spin.value(),
            "hysteresis_k": (
                self.hysteresis_spin.value() if self.hysteresis_box.isChecked() else None
            ),
            "ridge_scales": scales,
            "background_sigma_um": self.background_spin.value(),
            "relative_threshold": self.relative_spin.value(),
            "min_object_length_um": self.min_object_spin.value(),
            "line_elongation": self.elongation_spin.value(),
            "min_length_um": self.min_length_spin.value(),
            "min_length_total_um": self.min_total_spin.value(),
            "min_segments": self.min_segments_spin.value(),
            "min_curvature_radius_um": radius,
        }

    def selection_settings(self) -> dict[str, str]:
        """Return the settings of the Segmentation and Analyse tabs that differ from the base.

        The base is the profile's settings (or the defaults without a profile), then
        a loaded settings file's, so that controls left alone do not override them.
        Settings typed in the text box win over the controls.
        """
        from microtubulewidget.settings import settings_changes

        base = self.session.base_settings()
        values = base.to_dict()
        for key, value in self.control_settings().items():
            same = (
                value == values[key]
                if not isinstance(value, float) or values[key] is None
                else math.isclose(value, values[key])
            )
            if isinstance(value, tuple):
                same = len(value) == len(values[key]) and all(
                    math.isclose(a, b) for a, b in zip(value, values[key], strict=True)
                )
            if not same:
                values[key] = list(value) if isinstance(value, tuple) else value
        changed = AnalysisSettings.from_dict(values)
        return settings_changes(changed, base)

    def _show_selection_settings(self, *, force: bool = False) -> None:
        """Show the base settings in the controls when the profile or settings file changes."""
        key = (self.session.profile_path, self.session.settings_file)
        if key == self._settings_profile and not force:
            return
        self._settings_profile = key
        base = self.session.base_settings()
        self.detector_combo.setCurrentIndex(self.detector_combo.findData(base.line_detector))
        self.threshold_spin.setValue(base.threshold_k)
        self.hysteresis_box.setChecked(base.hysteresis_k is not None)
        if base.hysteresis_k is not None:
            self.hysteresis_spin.setValue(base.hysteresis_k)
        self.scales_edit.setText(", ".join(f"{v:g}" for v in base.ridge_scales))
        self.background_spin.setValue(base.background_sigma_um)
        self.relative_spin.setValue(base.relative_threshold)
        self.min_object_spin.setValue(base.min_object_length_um)
        self.elongation_spin.setValue(base.line_elongation)
        self.min_length_spin.setValue(base.min_length_um)
        self.min_total_spin.setValue(base.min_length_total_um)
        self.min_segments_spin.setValue(base.min_segments)
        curved = base.min_curvature_radius_um == 0
        self.include_curved_box.setChecked(curved)
        if not curved:
            self.min_radius_spin.setValue(base.min_curvature_radius_um)
        self._detector_changed()

    def _detector_changed(self) -> None:
        self.elongation_spin.setEnabled(self.detector_combo.currentData() == "oriented")

    # ------------------------------------------------------------ segmentation test (SEG-15)

    def preview_segmentation(self) -> None:
        """Preview the mask and candidate segments of the current settings, in a worker."""
        if not self._apply_settings():
            return
        self.session.set_regions(self.layers.region_shapes())
        self.runner.run(lambda: self.session.preview_segmentation(), self._previewed, "Previewing")

    def _previewed(self, preview: Any) -> None:
        self.preview = preview
        self.layers.show_preview(preview, self.session.display_scale()[1:])
        self.preview_label.setText(
            f"{DETECTORS[preview.detector]}: {preview.n_segments} candidate segments of "
            f"at least {preview.min_length_um:g} µm, {preview.total_length_um:.1f} µm in "
            f"total, in {preview.n_objects} mask objects ({100 * preview.coverage:.1f}% of "
            "the field). Check the preview layers for missed or false microtubules."
        )
        self._say("Segmentation preview shown.")

    def compare_detectors(self) -> None:
        """Preview every line detector with the current settings and list the results."""
        if not self._apply_settings():
            return
        self.session.set_regions(self.layers.region_shapes())
        self.runner.run(
            lambda: self.session.preview_segmentation(compare=True),
            self._compared,
            "Comparing detectors",
        )

    def _compared(self, previews: dict[str, Any]) -> None:
        self.previews = previews
        table = self.compare_table
        table.setSortingEnabled(False)
        table.setRowCount(len(previews))
        for number, (name, p) in enumerate(previews.items()):
            values = (
                name,
                str(p.n_segments),
                f"{p.total_length_um:.1f}",
                str(p.n_objects),
                f"{100 * p.coverage:.1f}",
            )
            for column, value in enumerate(values):
                item = _SortItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, name)
                    item.setToolTip(DETECTORS[name])
                else:
                    item.setTextAlignment(RIGHT)
                table.setItem(number, column, item)
        table.setSortingEnabled(True)
        table.sortItems(2, Qt.SortOrder.DescendingOrder)
        best = table.item(0, 0).data(Qt.ItemDataRole.UserRole) if previews else None
        self._update_buttons()
        if best is not None:
            table.selectRow(0)
            self.layers.show_preview(previews[best], self.session.display_scale()[1:])
            self._say(
                f"Compared {len(previews)} detectors: {best} finds the most segment length "
                "(shown). Select a row and press 'Use selected detector' to use it."
            )

    def use_detector(self, row_number: int | None = None) -> None:
        """Use the detector of the selected (or given) row of the comparison table."""
        if row_number is None:
            rows = {index.row() for index in self.compare_table.selectedIndexes()}
            if not rows:
                self._say("Select a detector in the table first.", error=True)
                return
            row_number = min(rows)
        name = self.compare_table.item(row_number, 0).data(Qt.ItemDataRole.UserRole)
        self.detector_combo.setCurrentIndex(self.detector_combo.findData(name))
        preview = getattr(self, "previews", {}).get(name)
        if preview is not None:
            self.layers.show_preview(preview, self.session.display_scale()[1:])
        self._say(f"Line detector: {DETECTORS[name]}.")

    def draw_manual(self) -> None:
        """Select the layer for tracing microtubules the segmentation misses (SEG-16)."""
        self.layers.show_manual(self.session.display_scale())
        self._say(
            "Draw a path along each missed microtubule on the 'manual segments' layer "
            "(click its points, double-click to finish), then analyse. Drawn segments are "
            "measured, marked as drawn by hand, and the result and report warn of them."
        )

    def load_settings(self, path: str | None = None) -> None:
        """Load saved analysis settings and show them in the controls (SEG-17)."""
        if path is None:
            from qtpy.QtWidgets import QFileDialog

            path, _ = QFileDialog.getOpenFileName(
                self, "Load analysis settings", "", "Settings (*.toml)"
            )
            if not path:
                return
        try:
            self.session.load_settings(path)
        except ValueError as exc:
            self._say(f"Settings: {exc}", error=True)
            return
        self.settings_edit.clear()
        self._show_selection_settings(force=True)
        self.settings_file_label.setText(f"Settings: {Path(path).name} (on top of the profile)")
        self._say(f"Loaded settings from {Path(path).name}.")

    def save_settings(self, path: str | None = None) -> None:
        """Save the settings the analysis would use now, to load them again later (SEG-17)."""
        if not self._apply_settings():
            return
        if path is None:
            from qtpy.QtWidgets import QFileDialog

            path, _ = QFileDialog.getSaveFileName(
                self, "Save analysis settings", "mt-settings.toml", "Settings (*.toml)"
            )
            if not path:
                return
        try:
            written = self.session.save_settings(path)
        except (OSError, ValueError) as exc:
            self._say(f"Settings: {exc}", error=True)
            return
        self._say(f"Saved the analysis settings to {written.name}.")

    def _analysed(self) -> None:
        self.bottom_tabs.setCurrentIndex(0)
        self._fill_results()
        result = self.session.done.result
        self._say(
            f"Analysed: {len(result.accepted)} of {len(result.segments)} segments accepted "
            f"({result.status})."
        )

    def _fill_results(self) -> None:
        self.summary_text.setPlainText(self.session.summary_text())
        rows = self.session.segment_rows()
        self.segment_table.blockSignals(True)
        # Filling a sorted table moves rows while they are filled: sort afterwards.
        self.segment_table.setSortingEnabled(False)
        self.segment_table.setRowCount(len(rows))
        for number, values in enumerate(rows):
            for column, value in enumerate(values):
                item = _SortItem(str(value))
                if column in (0, 2, 3, 4):
                    item.setTextAlignment(RIGHT)
                if column == 1 and value != "accepted":
                    item.setForeground(MISSING)
                self.segment_table.setItem(number, column, item)
        self.segment_table.setSortingEnabled(True)
        self.segment_table.blockSignals(False)
        self.detail_label.clear()
        spec = self.session.segment_layer()
        if spec is not None:
            layer = self.layers.show_segments(spec)
            layer.mouse_drag_callbacks.append(self._clicked)
        self._update_buttons()

    def _clicked(self, layer: Any, event: Any) -> None:
        """Select the segment nearest a click on the segments layer (UI-01)."""
        position = layer.world_to_data(event.position)  # pixels
        y = float(position[-2]) * float(layer.scale[-2])
        x = float(position[-1]) * float(layer.scale[-1])
        index = self.session.nearest_segment(y, x)
        if index is not None:
            self.select_segments([index])

    def select_segments(self, indices: list[int]) -> None:
        """Select segments in the table (and show the first one's detail)."""
        self.segment_table.clearSelection()
        mode = self.segment_table.selectionMode()
        self.segment_table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for number in range(self.segment_table.rowCount()):
            item = self.segment_table.item(number, 0)
            if item is not None and int(item.text()) in indices:
                self.segment_table.selectRow(number)
        self.segment_table.setSelectionMode(mode)

    def selected_segments(self) -> list[int]:
        """Return the indices of the segments selected in the table."""
        rows = sorted({index.row() for index in self.segment_table.selectedIndexes()})
        return [int(self.segment_table.item(r, 0).text()) for r in rows]

    def _segment_selected(self) -> None:
        selected = self.selected_segments()
        if not selected:
            self.detail_label.clear()
            return
        try:
            pixmap = png_pixmap(self.session.segment_figure(selected[0]))
        except Exception as exc:  # e.g. matplotlib not installed
            self.detail_label.setText(f"No figure: {exc}")
            return
        self.detail_label.setPixmap(
            pixmap.scaledToWidth(
                max(300, self.segment_table.width()),
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def review_selected(self, *, accept: bool) -> None:
        """Include or exclude the selected segments with the given reason (SEG-12)."""
        selected = self.selected_segments()
        if not selected:
            self._say("Select segments in the table, or click them in the viewer.", error=True)
            return
        reason = self.reason_edit.text().strip()
        reviewer = self.reviewer_edit.text().strip()
        if not reason or not reviewer:
            self._say("Give a reason and your name for the review.", error=True)
            return
        try:
            for index in selected:
                self.session.decide(index, accept=accept, reason=reason, reviewer=reviewer)
        except Exception as exc:
            self._say(str(exc), error=True)
        else:
            self._say(
                f"{'Included' if accept else 'Excluded'} {len(selected)} segment(s); "
                "field widths updated."
            )
        self._fill_results()
        self.select_segments(selected)

    def undo_review(self) -> None:
        """Return to the automatic selection."""
        self.session.undo_decisions()
        self._fill_results()
        self._say("Review undone; showing the automatic selection.")

    # ------------------------------------------------------------ outputs

    def record(self) -> None:
        """Record the reviewed field in the results database."""
        database = self.database_edit.text().strip()
        if not database:
            self._say("Choose a results database first.", error=True)
            return
        user = self.reviewer_edit.text().strip()
        self.runner.run(
            lambda: self.session.record(database, user),
            lambda sid: self._say(f"Recorded as session {sid} in {database}."),
            "Recording",
        )

    def write_report(self) -> None:
        """Write the field report to the chosen folder."""
        folder = self.report_edit.text().strip()
        formats = {
            f for f, box in (("html", self.html_box), ("pdf", self.pdf_box)) if box.isChecked()
        }
        xlsx = self.xlsx_box.isChecked()
        montage = {
            f
            for f, box in (("png", self.montage_png_box), ("tif", self.montage_tif_box))
            if box.isChecked()
        }
        if not folder or not (formats or xlsx or montage):
            self._say("Choose a report folder and at least one format.", error=True)
            return
        database = self.database_edit.text().strip() or None
        operator = self.reviewer_edit.text().strip() or None
        self.runner.run(
            lambda: self.session.write_report(
                folder,
                formats,
                xlsx=xlsx,
                montage=montage,
                database=database,
                operator=operator,
            ),
            self._reports_written,
            "Writing the report",
        )

    def _reports_written(self, files: list[Path]) -> None:
        for path in files:
            if path.suffix in (".html", ".pdf") and self.report_combo.findData(str(path)) < 0:
                self.report_combo.insertItem(0, path.name, str(path))
                self.report_combo.setCurrentIndex(0)
        self._say("Wrote " + report_names(files))

    def _approval_inputs(self) -> tuple[Path, str] | None:
        report = self.report_combo.currentData() or self.report_combo.currentText().strip()
        database = self.database_edit.text().strip()
        if not report or not database:
            self._say("Choose a report and a results database first.", error=True)
            return None
        return Path(report), database

    def approve_report(self, *, approved: bool) -> None:
        """Sign the chosen report as approved or rejected (QA-02)."""
        inputs = self._approval_inputs()
        if inputs is None:
            return
        report, database = inputs
        try:
            record = self.session.approve(
                report,
                database,
                approved=approved,
                meaning=self.meaning_edit.text(),
                comment=self.comment_edit.text(),
                reviewer=self.reviewer_edit.text(),
            )
        except Exception as exc:
            self._say(str(exc), error=True)
            return
        self._say(
            f"{report.name} {record['decision']} by {record['user']} at {record['utc']} "
            f"(revision {record['revision']}); signature saved in the database and next to "
            "the report."
        )

    def check_signature(self) -> None:
        """Show whether the chosen report is signed and unchanged since signing."""
        from microtubulewidget.glp import verify

        inputs = self._approval_inputs()
        if inputs is None:
            return
        report, database = inputs
        try:
            found, named = verify(database, report)
        except Exception as exc:
            self._say(str(exc), error=True)
            return
        if not found:
            why = "has changed since it was signed" if named else "has not been signed"
            self._say(f"{report.name} {why}.", error=True)
            return
        self._say(
            "; ".join(
                f"{a['decision']} by {a['user']} at {a['utc']} (revision {a['revision']})"
                for a in found
            )
        )


__all__ = ["AnalysisWidget", "LayerSet"]
