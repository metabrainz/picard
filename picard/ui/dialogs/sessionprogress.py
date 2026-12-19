# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 The MusicBrainz Team
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.

"""Modal progress dialog for asynchronous session save and load operations."""

import threading

from PyQt6 import (
    QtCore,
    QtWidgets,
)

from picard.i18n import gettext as _


class SessionProgressDialog(QtWidgets.QDialog):
    """Application-modal progress dialog with safe cancellation for session I/O.

    Uses ``QDialog`` directly instead of ``QProgressDialog`` because Qt hides
    ``QProgressDialog`` immediately when Cancel is clicked (notably on macOS),
    dropping modal protection before async cancellation completes.
    """

    canceled = QtCore.pyqtSignal()

    def __init__(self, title: str, label: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.cancel_event = threading.Event()
        self._finished = False

        self.setWindowTitle(title)
        self.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
        self.setMinimumWidth(360)

        layout = QtWidgets.QVBoxLayout(self)
        self._label = QtWidgets.QLabel(label, self)
        self._progress_bar = QtWidgets.QProgressBar(self)
        self._progress_bar.setRange(0, 0)
        self._cancel_button = QtWidgets.QPushButton(_("Cancel"), self)
        self._cancel_button.clicked.connect(self.cancel_operation)

        button_row = QtWidgets.QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self._cancel_button)

        layout.addWidget(self._label)
        layout.addWidget(self._progress_bar)
        layout.addLayout(button_row)

    def labelText(self) -> str:
        return self._label.text()

    def setLabelText(self, label: str) -> None:
        self._label.setText(label)

    def minimum(self) -> int:
        return self._progress_bar.minimum()

    def maximum(self) -> int:
        return self._progress_bar.maximum()

    def value(self) -> int:
        return self._progress_bar.value()

    def setRange(self, minimum: int, maximum: int) -> None:
        self._progress_bar.setRange(minimum, maximum)

    def setValue(self, value: int) -> None:
        self._progress_bar.setValue(value)

    def set_indeterminate(self, label: str | None = None) -> None:
        """Switch the progress bar to busy/indeterminate mode."""
        if label is not None:
            self.setLabelText(label)
        if self.minimum() != 0 or self.maximum() != 0:
            self.setRange(0, 0)

    def set_progress(self, done: int, total: int, label: str | None = None) -> None:
        """Switch to determinate progress and update the current count."""
        if label is not None:
            self.setLabelText(label)
        if self.minimum() != 0 or self.maximum() != total:
            self.setRange(0, total)
        self.setValue(done)

    def cancel_operation(self) -> None:
        """Request cooperative cancellation while keeping the dialog modal."""
        if self.cancel_event.is_set():
            return
        self.cancel_event.set()
        self.setLabelText(_("Cancelling…"))
        self._cancel_button.setEnabled(False)
        self.canceled.emit()

    def finish(self) -> None:
        """Mark the operation finished and close the dialog."""
        self._finished = True
        self.close()
        self.deleteLater()

    def reject(self) -> None:
        if self._finished:
            super().reject()
            return
        self.cancel_operation()

    def closeEvent(self, event) -> None:
        if self._finished:
            super().closeEvent(event)
            return
        self.cancel_operation()
        event.ignore()
