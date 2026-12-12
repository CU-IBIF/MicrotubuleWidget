"""The tracking dock widget: interactive Levey-Jennings charts (UI-03, TRK-03 … TRK-05).

As PSFWidget's: choose a results database (and the microtubule profile whose
``[tracking]`` and spec limits apply), a configuration (field or pair), and a
metric. Hovering over a point shows the result; clicking selects it so it can
be excluded or included again with a reason. Events (service, alignment, a
new slide, …) can be added, optionally starting new control limits. Every
change goes through the append-only database and its audit log. The logic is
in :class:`~microtubulewidget.napari.tracking_session.TrackingSession`.
"""

from __future__ import annotations

from typing import Any

from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from microtubulewidget.napari._common import Runner, path_row, row
from microtubulewidget.napari.session import default_user
from microtubulewidget.napari.tracking_session import (
    TrackingSession,
    describe_point,
    nearest_point,
)
from microtubulewidget.tracking.commands import EVENT_KINDS


class TrackingWidget(QWidget):
    """Browse configurations and their Levey-Jennings charts (UI-03)."""

    def __init__(self, napari_viewer: Any = None, parent: QWidget | None = None) -> None:
        from matplotlib.backends.backend_qtagg import (  # type: ignore[attr-defined]
            FigureCanvasQTAgg,
            NavigationToolbar2QT,
        )
        from matplotlib.figure import Figure

        super().__init__(parent)
        self.viewer = napari_viewer
        self.session = TrackingSession()
        self.series: Any = None
        self.points: list[Any] = []
        self.selected: Any = None
        self._axes: Any = None

        layout = QVBoxLayout(self)
        source = QGroupBox("Results database")
        form = QFormLayout(source)
        self.database_edit, database_layout = path_row(
            self,
            "results database (.sqlite)",
            title="Results database",
            file_filter="SQLite (*.sqlite *.db)",
        )
        form.addRow("Database", database_layout)
        self.profile_edit, profile_layout = path_row(
            self,
            "microtubule profile (tracking settings, spec limits)",
            title="Microtubule profile",
            file_filter="TOML (*.toml)",
        )
        form.addRow("Profile", profile_layout)
        self.load_button = QPushButton("Load")
        self.load_button.clicked.connect(lambda: self.load())
        form.addRow(self.load_button)
        layout.addWidget(source)

        self.configuration_list = QListWidget()
        self.configuration_list.currentRowChanged.connect(lambda _: self._fill_metrics())
        layout.addWidget(self.configuration_list)
        self.metric_combo = QComboBox()
        self.metric_combo.currentIndexChanged.connect(lambda _: self.show_chart())
        layout.addLayout(row(QLabel("Metric"), self.metric_combo))

        self.figure = Figure(figsize=(6, 3.6))  # render() places its own axes
        self.canvas = FigureCanvasQTAgg(self.figure)  # type: ignore[no-untyped-call]
        self.canvas.setMinimumHeight(280)
        self.canvas.mpl_connect("motion_notify_event", self._hover)
        self.canvas.mpl_connect("button_press_event", self._click)
        layout.addWidget(NavigationToolbar2QT(self.canvas, self))  # type: ignore[no-untyped-call]
        layout.addWidget(self.canvas)
        self.info_label = QLabel("Hover over a point to see the result; click to select it.")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        changes = QGroupBox("Exclusions and events (TRK-03, TRK-05)")
        change_form = QFormLayout(changes)
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("reason or event description")
        change_form.addRow("Reason", self.reason_edit)
        self.user_edit = QLineEdit(default_user())
        change_form.addRow("Your name", self.user_edit)
        self.exclude_button = QPushButton("Exclude selected")
        self.exclude_button.clicked.connect(lambda: self.set_excluded(True))
        self.include_button = QPushButton("Include selected")
        self.include_button.clicked.connect(lambda: self.set_excluded(False))
        change_form.addRow(row(self.exclude_button, self.include_button))
        self.event_kind = QComboBox()
        for kind in EVENT_KINDS:
            self.event_kind.addItem(kind, kind)
        self.rebaseline_box = QCheckBox("start new control limits")
        self.event_button = QPushButton("Add event now")
        self.event_button.clicked.connect(self.add_event)
        change_form.addRow(row(self.event_kind, self.rebaseline_box, self.event_button))
        self.save_button = QPushButton("Save chart…")
        self.save_button.clicked.connect(self._save_chart)
        change_form.addRow(self.save_button)
        layout.addWidget(changes)

        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setVisible(False)
        self.runner = Runner(self.message_label, self.progress, [])
        layout.addStretch()
        self._update_buttons()

    def _say(self, text: str, error: bool = False) -> None:
        self.runner.say(text, error)

    def _update_buttons(self) -> None:
        chosen = self.configuration_list.currentRow() >= 0
        for widget in (self.exclude_button, self.include_button):
            widget.setEnabled(self.selected is not None)
        self.event_button.setEnabled(chosen)
        self.save_button.setEnabled(self.series is not None)

    # ------------------------------------------------------------ loading

    def load(self, message: str | None = None) -> None:
        """Load the configurations in the database, then show ``message`` if given."""
        database = self.database_edit.text().strip()
        if not database:
            self._say("Choose a results database first.", error=True)
            return
        try:
            tracked = self.session.load(database, self.profile_edit.text().strip() or None)
        except Exception as exc:
            self._say(str(exc), error=True)
            return
        current = max(self.configuration_list.currentRow(), 0)
        self.configuration_list.blockSignals(True)
        self.configuration_list.clear()
        for item in tracked:
            self.configuration_list.addItem(item.label)
        self.configuration_list.blockSignals(False)
        if tracked:
            self.configuration_list.setCurrentRow(min(current, len(tracked) - 1))
        self._fill_metrics()
        self._say(message or f"{len(tracked)} configuration(s).")

    def _fill_metrics(self) -> None:
        from psfwidget.tracking.chart import metric_label

        index = self.configuration_list.currentRow()
        current = self.metric_combo.currentData()
        self.metric_combo.blockSignals(True)
        self.metric_combo.clear()
        if 0 <= index < len(self.session.tracked):
            metrics = self.session.metrics(self.session.tracked[index].kind)
            for metric in metrics:
                self.metric_combo.addItem(metric_label(metric), metric)
            if current in metrics:
                self.metric_combo.setCurrentIndex(metrics.index(current))
        self.metric_combo.blockSignals(False)
        self.show_chart()

    def show_chart(self) -> None:
        """Draw the chart of the selected configuration and metric."""
        from psfwidget.tracking.chart import ChartError, render

        index = self.configuration_list.currentRow()
        metric = self.metric_combo.currentData()
        self.selected = None
        self.figure.clear()
        self.series, self._axes, self.points = None, None, []
        if 0 <= index < len(self.session.tracked) and metric is not None:
            self.series = self.session.series(index, metric)
            try:
                self._axes, self.points = render(self.series, self.figure)
            except ChartError as exc:
                self.figure.clear()
                self.info_label.setText(str(exc))
        self.canvas.draw_idle()  # type: ignore[no-untyped-call]
        self._update_buttons()

    # ------------------------------------------------------------ interaction

    def _kind(self) -> str:
        return str(self.session.tracked[self.configuration_list.currentRow()].kind)

    def _hover(self, event: Any) -> None:
        if self._axes is None or event.inaxes is not self._axes or self.series is None:
            return
        point = nearest_point(self._axes, self.points, event.x, event.y)
        if point is not None:
            self.info_label.setText(describe_point(point, self.series.metric, self._kind()))

    def _click(self, event: Any) -> None:
        if self._axes is None or event.inaxes is not self._axes:
            return
        self.select(nearest_point(self._axes, self.points, event.x, event.y))

    def select(self, point: Any) -> None:
        """Select a result on the chart (``None`` clears the selection)."""
        self.selected = point
        if point is not None and self.series is not None:
            self.info_label.setText(
                "Selected:\n" + describe_point(point, self.series.metric, self._kind())
            )
        self._update_buttons()

    def set_excluded(self, excluded: bool) -> None:
        """Exclude or include the selected result, with a reason (TRK-05)."""
        if self.selected is None:
            self._say("Click a point on the chart first.", error=True)
            return
        result_id = self.selected.session.session_id
        try:
            self.session.set_excluded(
                self.configuration_list.currentRow(),
                result_id,
                excluded,
                self.reason_edit.text(),
                self.user_edit.text(),
            )
        except Exception as exc:
            self._say(str(exc), error=True)
            return
        self.load(f"{'Excluded' if excluded else 'Included'} {self._kind()} result {result_id}.")

    def add_event(self) -> None:
        """Record an event for the selected configuration's instrument now (TRK-03)."""
        index = self.configuration_list.currentRow()
        if index < 0:
            self._say("Choose a configuration first.", error=True)
            return
        try:
            self.session.add_event(
                index,
                self.event_kind.currentData(),
                self.reason_edit.text(),
                self.user_edit.text(),
                rebaseline=self.rebaseline_box.isChecked(),
            )
        except Exception as exc:
            self._say(str(exc), error=True)
            return
        self.load(f"Event ({self.event_kind.currentData()}) recorded.")

    def _save_chart(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save chart", "", "PNG (*.png);;SVG (*.svg);;PDF (*.pdf)"
        )
        if path:
            self.figure.savefig(path, dpi=150)
            self._say(f"Saved {path}.")


__all__ = ["TrackingWidget"]
