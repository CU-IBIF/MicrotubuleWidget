"""Shared pieces of the dock widgets: layout, messages, worker threads (UI-05)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from qtpy.QtCore import Qt
from qtpy.QtGui import QColor, QImage, QPixmap
from qtpy.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QWidget,
)

FILE_FILTER = "Cell stacks (*.nd2 *.lif *.czi *.tif *.tiff);;All files (*)"
ERROR_COLOUR = "#e0331f"
GOOD_COLOUR = "#0ca30c"
MISSING = QColor(ERROR_COLOUR)
"""Text colour (italic) of a required value that is missing (as PSFWidget, UI-06)."""
OVERRIDDEN = QColor("#eb6834")
"""Text colour (bold) of a value the user changed."""
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def row(*widgets: QWidget) -> QHBoxLayout:
    """Lay widgets out side by side."""
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    return layout


def guard_layers() -> None:
    """Use PSFWidget's work-around for napari's layer list, when available (DEF-01)."""
    try:
        from psfwidget.napari._compat import guard_layer_list
    except ImportError:  # pragma: no cover - depends on the PSFWidget version
        return
    guard_layer_list()


def path_row(
    parent: QWidget,
    placeholder: str,
    *,
    title: str,
    file_filter: str = "",
    folder: bool = False,
    save: bool = False,
) -> tuple[QLineEdit, QHBoxLayout]:
    """Return a path box with a *Browse…* button."""
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    button = QPushButton("Browse…")

    def browse() -> None:
        if folder:
            path = QFileDialog.getExistingDirectory(parent, title)
        elif save:
            path, _ = QFileDialog.getSaveFileName(
                parent, title, "", file_filter, options=QFileDialog.Option.DontConfirmOverwrite
            )
        else:
            path, _ = QFileDialog.getOpenFileName(parent, title, "", file_filter)
        if path:
            edit.setText(path)

    button.clicked.connect(browse)
    return edit, row(edit, button)


def choose_series(name: str, series: Sequence[Any], current: int, parent: QWidget) -> int | None:
    """Ask which series of a multi-series file to use (IMP-02); ``None`` if cancelled."""
    labels = [
        f"{s.index}: {s.name} ({' '.join(f'{k}{v}' for k, v in s.sizes.items())})" for s in series
    ]
    start = next((i for i, s in enumerate(series) if s.index == current), 0)
    text, ok = QInputDialog.getItem(parent, f"Series of {name}", "Series", labels, start, False)
    if not ok:
        return None
    return int(series[labels.index(text)].index)


def png_pixmap(data: bytes | None) -> QPixmap:
    """Return a pixmap from PNG bytes (empty for ``None``)."""
    pixmap = QPixmap()
    if data:
        pixmap.convertFromImage(QImage.fromData(data, "PNG"))
    return pixmap


class Runner:
    """Messages, a busy bar, and work in worker threads for one widget (UI-05)."""

    def __init__(self, message: QLabel, progress: QProgressBar, buttons: Sequence[QWidget]):
        self.message = message
        self.progress = progress
        self.buttons = list(buttons)
        self.worker: Any = None
        self.after: Callable[[], None] = lambda: None
        """Called when work ends, to enable the buttons that apply."""

    def say(self, text: str, error: bool = False) -> None:
        """Show a message (red for an error)."""
        self.message.setStyleSheet(f"color: {ERROR_COLOUR};" if error else "")
        self.message.setText(text)

    def busy(self, busy: bool) -> None:
        """Show work in progress and disable the buttons while it lasts."""
        self.progress.setRange(0, 0 if busy else 1)
        for widget in self.buttons:
            widget.setEnabled(not busy)
        if not busy:
            self.after()

    def run(self, work: Callable[[], Any], done: Callable[[Any], None], what: str) -> None:
        """Run ``work`` in a worker thread so the viewer stays responsive (UI-05)."""
        from napari.qt.threading import FunctionWorker

        self.busy(True)
        self.say(f"{what}…")
        # Not create_worker: with a viewer open, napari 0.10's create_worker connects a
        # status callback to ``errored`` that takes the wrong number of arguments, so a
        # failed task also raises a TypeError that hides the real error.
        worker = FunctionWorker(work)

        def finish(value: Any) -> None:
            try:
                done(value)
            except Exception as exc:  # shown to the user rather than raised in the event loop
                self.say(f"{what} failed: {exc}", error=True)

        worker.returned.connect(finish)
        worker.errored.connect(lambda exc: self.say(f"{what} failed: {exc}", error=True))
        worker.finished.connect(lambda: self.busy(False))
        self.worker = worker
        worker.start()


def report_names(paths: Sequence[Path]) -> str:
    """Written files, for a message."""
    return ", ".join(str(p) for p in paths)
