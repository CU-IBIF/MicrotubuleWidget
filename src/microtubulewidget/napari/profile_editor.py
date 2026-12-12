"""The microtubule profile editor dock widget (UI-04).

Edit a profile as text (TOML, with comments kept), check it against the
schema at any time, and save it only when it is valid. *New* starts from a
template; the profile's instrument profile (``psf_profile``) is found
relative to the folder the profile is saved in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qtpy.QtGui import QFontDatabase
from qtpy.QtWidgets import (
    QFileDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from microtubulewidget.napari._common import ERROR_COLOUR, GOOD_COLOUR, row
from microtubulewidget.profiles import PROFILE_TEMPLATE, parse_profile_text


class ProfileEditor(QWidget):
    """Edit, check, and save microtubule profiles (UI-04)."""

    def __init__(self, napari_viewer: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.viewer = napari_viewer
        layout = QVBoxLayout(self)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("profile file (.toml)")
        open_button = QPushButton("Open…")
        open_button.clicked.connect(self._browse_open)
        new_button = QPushButton("New")
        new_button.clicked.connect(self.new)
        layout.addLayout(row(self.path_edit, open_button, new_button))
        self.text = QPlainTextEdit()
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.text.setMinimumHeight(360)
        layout.addWidget(self.text)
        self.check_button = QPushButton("Check")
        self.check_button.clicked.connect(self.check)
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(lambda: self.save())
        self.save_as_button = QPushButton("Save as…")
        self.save_as_button.clicked.connect(self._browse_save)
        layout.addLayout(row(self.check_button, self.save_button, self.save_as_button))
        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)

    def _say(self, text: str, error: bool = False) -> None:
        self.message_label.setStyleSheet(f"color: {ERROR_COLOUR if error else GOOD_COLOUR};")
        self.message_label.setText(text)

    def _folder(self) -> Path:
        path = self.path_edit.text().strip()
        return Path(path).parent if path else Path.cwd()

    def new(self) -> None:
        """Start a new profile from the template."""
        self.path_edit.clear()
        self.text.setPlainText(PROFILE_TEMPLATE)
        self._say("New profile from the template; edit it, then save it.")

    def open(self, path: str | Path) -> None:
        """Load a profile file into the editor."""
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            self._say(str(exc), error=True)
            return
        self.path_edit.setText(str(path))
        self.text.setPlainText(text)
        self.check()

    def check(self) -> bool:
        """Check the text against the schema; show the result."""
        name = Path(self.path_edit.text().strip() or "profile").name
        try:
            profile = parse_profile_text(self.text.toPlainText(), self._folder(), name)
        except Exception as exc:  # any problem is shown, never raised in the event loop
            self._say(f"Not valid: {exc}", error=True)
            return False
        roles = ", ".join(profile.roles) or "none"
        self._say(
            f"Valid: profile {profile.id} for instrument {profile.instrument.instrument_id}; "
            f"roles {roles}; {len(profile.processing)} processing rule(s), "
            f"{len(profile.pairs)} pair rule(s)."
        )
        return True

    def save(self, path: str | Path | None = None) -> bool:
        """Save the profile if it is valid (in ``path``, or the current file)."""
        if path is not None:
            self.path_edit.setText(str(path))
        target = self.path_edit.text().strip()
        if not target:
            self._say("Choose where to save the profile (Save as…).", error=True)
            return False
        if not self.check():
            return False
        Path(target).write_text(self.text.toPlainText(), encoding="utf-8")
        self._say(f"Saved {target}. " + self.message_label.text())
        return True

    def _browse_open(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Microtubule profile", "", "TOML (*.toml)")
        if path:
            self.open(path)

    def _browse_save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save profile", "", "TOML (*.toml)")
        if path:
            self.save(path)


__all__ = ["ProfileEditor"]
