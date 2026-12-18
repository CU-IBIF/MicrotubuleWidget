"""The modality comparison dock widget (UI-02, CMP-01 … CMP-05).

Open a reference image (e.g. confocal) and an enhanced one (e.g. Airyscan,
NSPARC, Live-SR) of the same field, complete their metadata, confirm the pair
rule, and compare them in a worker thread. Both tubulin channels are shown
registered, as an overlay (reference magenta, enhanced green) or side by
side, with matched segments in colour and unmatched ones grey; the ratio plot
and the improvement factors are shown in the widget. The logic is in
:class:`~microtubulewidget.napari.session.PairSession`.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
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
    Runner,
    guard_layers,
    path_row,
    png_pixmap,
    report_names,
    row,
)
from microtubulewidget.napari.analysis_widget import LayerSet
from microtubulewidget.napari.session import FieldSession, PairSession, default_user

SIDES = ("reference", "enhanced")
GAP_UM = 2.0
"""Space between the images side by side."""


class ComparisonWidget(QWidget):
    """Compare a reference and an enhanced image of one field (UI-02)."""

    def __init__(self, napari_viewer: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        guard_layers()
        self.viewer = napari_viewer
        self.session = PairSession()
        self.layers = LayerSet(napari_viewer)
        self._filling = False

        layout = QVBoxLayout(self)
        # Two panels, as in the analysis widget: setting up (1–3) above, results (4–5) below.
        self.top_tabs = QTabWidget()
        self.bottom_tabs = QTabWidget()
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.top_tabs)
        splitter.addWidget(self.bottom_tabs)
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, stretch=1)

        files = QWidget()
        form = QFormLayout(files)
        self.reference_edit, reference_layout = path_row(
            self,
            "reference image, e.g. confocal",
            title="Reference image",
            file_filter=FILE_FILTER,
        )
        form.addRow("Reference", reference_layout)
        self.enhanced_edit, enhanced_layout = path_row(
            self,
            "enhanced image, e.g. Airyscan; empty when the reference file holds both",
            title="Enhanced image",
            file_filter=FILE_FILTER,
        )
        form.addRow("Enhanced", enhanced_layout)
        self.profile_edit, profile_layout = path_row(
            self,
            "microtubule profile (.toml) with pair rules",
            title="Microtubule profile",
            file_filter="TOML (*.toml)",
        )
        form.addRow("Profile", profile_layout)
        self.open_button = QPushButton("Open both")
        self.open_button.clicked.connect(self.open_files)
        form.addRow(self.open_button)
        self.top_tabs.addTab(files, "1. Images of one field")

        meta = QWidget()
        meta_layout = QVBoxLayout(meta)
        meta_layout.addWidget(QLabel("Edit a value to override it."))
        self.side_combo = QComboBox()
        for side in SIDES:
            self.side_combo.addItem(side, side)
        self.side_combo.currentIndexChanged.connect(lambda _: self._fill_side())
        self.tubulin_combo = QComboBox()
        self.tubulin_combo.setToolTip(
            "The tubulin channel of this image. With one file for both images, choose its "
            "confocal channel for the reference and its Airyscan channel for the enhanced one."
        )
        self.tubulin_combo.activated.connect(lambda _: self._tubulin_chosen())
        meta_layout.addLayout(
            row(QLabel("Image"), self.side_combo, QLabel("Tubulin"), self.tubulin_combo)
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
        self.top_tabs.addTab(meta, "2. Metadata")

        run = QWidget()
        run_form = QFormLayout(run)
        self.rule_combo = QComboBox()
        run_form.addRow("Pair rule", self.rule_combo)
        self.rule_label = QLabel()
        self.rule_label.setWordWrap(True)
        run_form.addRow(self.rule_label)
        self.unpaired_box = QCheckBox("unpaired (field means only; CMP-05)")
        run_form.addRow(self.unpaired_box)
        self.compare_button = QPushButton("Compare")
        self.compare_button.clicked.connect(self.compare)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setTextVisible(False)
        run_form.addRow(row(self.compare_button, self.progress))
        self.top_tabs.addTab(run, "3. Compare")

        results = QWidget()
        results_layout = QVBoxLayout(results)
        self.side_by_side = QCheckBox("side by side (otherwise overlaid)")
        self.side_by_side.toggled.connect(lambda _: self._show_layers())
        results_layout.addWidget(self.side_by_side)
        self.summary_text = QPlainTextEdit()
        self.summary_text.setReadOnly(True)
        self.summary_text.setMaximumHeight(160)
        results_layout.addWidget(self.summary_text)
        self.ratio_label = QLabel()
        self.ratio_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        results_layout.addWidget(self.ratio_label)
        results_layout.addStretch()
        self.bottom_tabs.addTab(results, "4. Results")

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
        self.user_edit = QLineEdit(default_user())
        self.user_edit.setPlaceholderText("your name")
        out_form.addRow("Your name", self.user_edit)
        self.record_button = QPushButton("Record pair in database")
        self.record_button.clicked.connect(self.record)
        out_form.addRow(self.record_button)
        self.report_edit, report_layout = path_row(
            self, "folder for the report", title="Report folder", folder=True
        )
        out_form.addRow("Report folder", report_layout)
        self.html_box = QCheckBox("HTML")
        self.html_box.setChecked(True)
        self.pdf_box = QCheckBox("PDF")
        self.xlsx_box = QCheckBox("XLSX")
        self.report_button = QPushButton("Write report")
        self.report_button.clicked.connect(self.write_report)
        out_form.addRow(row(self.html_box, self.pdf_box, self.xlsx_box, self.report_button))
        self.bottom_tabs.addTab(outputs, "5. Record and report")

        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.message_label)
        self.runner = Runner(
            self.message_label,
            self.progress,
            [self.open_button, self.compare_button, self.record_button, self.report_button],
        )
        self.runner.after = self._update_buttons
        self._update_buttons()

    # ------------------------------------------------------------ helpers

    def _say(self, text: str, error: bool = False) -> None:
        self.runner.say(text, error)

    def _side(self) -> FieldSession:
        return self.session.sides()[self.side_combo.currentData() or "reference"]

    def _update_buttons(self) -> None:
        sides = self.session.sides().values()
        ready = all(s.stack is not None and not s.problems() for s in sides)
        self.compare_button.setEnabled(ready)
        self.record_button.setEnabled(self.session.run is not None)
        self.report_button.setEnabled(self.session.run is not None)

    # ------------------------------------------------------------ open and metadata

    def open_files(self) -> None:
        """Open both images with the profile."""
        paths = [self.reference_edit.text().strip(), self.enhanced_edit.text().strip()]
        if not paths[0]:
            self._say("Choose both images first (or one file that holds both).", error=True)
            return
        paths[1] = paths[1] or paths[0]  # one file: e.g. confocal and Airyscan channels
        profile = self.profile_edit.text().strip() or None

        def work() -> tuple[int, int] | None:
            for side, path in zip(self.session.sides().values(), paths, strict=True):
                side.profile_path = None
                side.source.tubulin = None
                side.open(path, profile=profile)
            self.session.run = None
            return self.session.split_tubulin()

        self.runner.run(work, self._opened, "Opening")

    def _opened(self, split: tuple[int, int] | None = None) -> None:
        self.top_tabs.setCurrentIndex(1)
        self._show_images()
        self.layers.clear_segments()
        self._fill_side()
        self._fill_rules()
        self.summary_text.clear()
        self.ratio_label.clear()
        if split is not None:
            self._say(
                f"Opened one file for both images: tubulin channel {split[0]} is the "
                f"reference and {split[1]} the enhanced image. Check them, and each "
                "image's modality, in the Metadata tab."
            )
        elif self.session.one_file():
            self._say(
                "Opened one file for both images: choose each image's tubulin channel "
                "in the Metadata tab."
            )
        else:
            self._say("Opened both images.")

    def _show_images(self) -> None:
        """Show each image's channels; those of a one-file pair once."""
        images = []
        sides = self.session.sides()
        if self.session.one_file():
            sides = {"both": sides["reference"]}
        for name, side in sides.items():
            images += [
                replace(layer, name=f"{name}: {layer.name}") for layer in side.image_layers()
            ]
        self.layers.show_images(images)

    def _fill_side(self) -> None:
        """Show the chosen image's tubulin channel and metadata."""
        side = self._side()
        combo = self.tubulin_combo
        combo.blockSignals(True)
        combo.clear()
        if side.stack is not None:
            found = side.opened.roles.tubulin.index if side.opened is not None else None
            combo.addItem("by profile" if found is None else f"by profile ({found})", None)
            for index in range(side.stack.n_channels):
                name = side.stack.metadata.channels[index].name
                combo.addItem(f"{index}: {name.value if name is not None else 'channel'}", index)
            if side.source.tubulin is not None:
                combo.setCurrentIndex(combo.findData(side.source.tubulin))
        combo.blockSignals(False)
        self._fill_metadata()

    def _tubulin_chosen(self) -> None:
        try:
            self._side().set_role("tubulin", self.tubulin_combo.currentData())
        except Exception as exc:
            self._say(f"tubulin: {exc}", error=True)
            return
        self.session.run = None
        self._show_images()
        self._fill_side()
        self._fill_rules()

    def _fill_rules(self) -> None:
        self.rule_combo.clear()
        self.rule_combo.addItem("the rule that fits", None)
        for rule in self.session.rules():
            self.rule_combo.addItem(rule, rule)
        ready = all(s.opened is not None for s in self.session.sides().values())
        if not ready:
            self.rule_label.setText("")
            return
        fits, notes = self.session.suggested_rule()
        text = f"Fits rule {fits}." if fits else "No rule fits these images."
        self.rule_label.setText(" ".join([text, *notes]))

    def _fill_metadata(self) -> None:
        self._filling = True
        side = self._side()
        rows = side.metadata_rows()
        self.metadata_table.setRowCount(len(rows))
        for number, item_row in enumerate(rows):
            label = QTableWidgetItem(item_row.label)
            label.setFlags(label.flags() & ~Qt.ItemFlag.ItemIsEditable)
            label.setData(Qt.ItemDataRole.UserRole, item_row.key)
            value = QTableWidgetItem(item_row.value)
            source = QTableWidgetItem(item_row.source or "missing")
            source.setFlags(source.flags() & ~Qt.ItemFlag.ItemIsEditable)
            missing = item_row.required and not item_row.value
            if missing or item_row.source == "user":
                for item in (label, value, source):
                    item.setForeground(MISSING if missing else OVERRIDDEN)
                    font = item.font()
                    font.setItalic(missing)
                    font.setBold(not missing)
                    item.setFont(font)
            for column, item in enumerate((label, value, source)):
                self.metadata_table.setItem(number, column, item)
        self.metadata_table.resizeColumnToContents(0)
        problems = [
            f"{name}: {p}" for name, s in self.session.sides().items() for p in s.problems()
        ]
        self.problems_label.setStyleSheet(f"color: {'#e0331f' if problems else GOOD_COLOUR};")
        self.problems_label.setText(
            "Not ready: " + "; ".join(problems) if problems else "Both images are ready."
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
            self._side().set_value(key, item.text())
        except Exception as exc:
            self._say(f"{key}: {exc}", error=True)
        else:
            self._say(f"{self.side_combo.currentData()}: {key} set.")
            self.session.run = None
            self._fill_rules()
        self._fill_metadata()

    def set_value(self, side: str, key: str, value: str) -> None:
        """Override a metadata value of one image (as editing the table does)."""
        self.side_combo.setCurrentIndex(SIDES.index(side))
        for number in range(self.metadata_table.rowCount()):
            label = self.metadata_table.item(number, 0)
            if label is not None and label.data(Qt.ItemDataRole.UserRole) == key:
                self.metadata_table.item(number, 1).setText(value)
                return
        raise KeyError(key)

    # ------------------------------------------------------------ compare

    def compare(self) -> None:
        """Analyse both images and compare them in a worker thread."""
        self.session.rule = self.rule_combo.currentData()
        self.session.unpaired = self.unpaired_box.isChecked()
        self.runner.run(self.session.compare, lambda _: self._compared(), "Comparing")

    def _compared(self) -> None:
        self.bottom_tabs.setCurrentIndex(0)
        self.summary_text.setPlainText(self.session.summary_text())
        figure = self.session.ratio_figure()
        if figure is None:
            self.ratio_label.setText("No matched segments to plot.")
        else:
            self.ratio_label.setPixmap(
                png_pixmap(figure).scaledToWidth(
                    max(300, self.summary_text.width()),
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        self._show_layers()
        pair = self.session.run.pair
        self._say(f"Compared: {pair.status}; {len(pair.matches)} matched segments.")

    def _show_layers(self) -> None:
        if self.session.run is None:
            return
        images, paths = self.session.registered_layers()
        if self.side_by_side.isChecked():
            reference = images[0]
            width = reference.data.shape[-1] * reference.scale[-1] + GAP_UM

            def move(t: tuple[float, float, float]) -> tuple[float, float, float]:
                return (t[0], t[1], t[2] + width)

            images[1] = replace(images[1], translate=move(images[1].translate))
            paths[1] = replace(paths[1], translate=move(paths[1].translate))
        self.layers.show_images(images)
        for spec, key in zip(paths, SIDES, strict=True):
            self.layers.show_segments(spec, key)

    # ------------------------------------------------------------ outputs

    def record(self) -> None:
        """Record both fields and the pair (TRK-01)."""
        database = self.database_edit.text().strip()
        if not database:
            self._say("Choose a results database first.", error=True)
            return
        user = self.user_edit.text().strip()
        self.runner.run(
            lambda: self.session.record(database, user),
            lambda pid: self._say(f"Recorded as pair {pid} in {database}."),
            "Recording",
        )

    def write_report(self) -> None:
        """Write the pair report (REP-02)."""
        folder = self.report_edit.text().strip()
        formats = {
            f for f, box in (("html", self.html_box), ("pdf", self.pdf_box)) if box.isChecked()
        }
        xlsx = self.xlsx_box.isChecked()
        if not folder or not (formats or xlsx):
            self._say("Choose a report folder and at least one format.", error=True)
            return
        operator = self.user_edit.text().strip() or None
        self.runner.run(
            lambda: self.session.write_report(Path(folder), formats, xlsx=xlsx, operator=operator),
            lambda files: self._say("Wrote " + report_names(files)),
            "Writing the report",
        )


__all__ = ["ComparisonWidget"]
