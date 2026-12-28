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
    """Application-modal progress dialog for async session save/load.

    Subclasses ``QDialog`` directly instead of ``QProgressDialog`` because Qt
    hides ``QProgressDialog`` immediately when Cancel is clicked (even with
    ``setAutoClose(False)``), dropping modal protection before the async
    operation finishes acknowledging cancellation.
    """

    def __init__(self, title: str, label: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.cancel_event = threading.Event()
        self._cancel_enabled = True
        self._finished = False
        self._wait_cursor_active = False
        self._show_timer = QtCore.QTimer(self)
        self._show_timer.setSingleShot(True)
        self._show_timer.timeout.connect(self._show_if_pending)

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

    def set_progress(self, done: int, total: int, label: str | None = None) -> None:
        """Switch to determinate progress and update the current count."""
        if label is not None:
            self._label.setText(label)
        if self._progress_bar.minimum() != 0 or self._progress_bar.maximum() != total:
            self._progress_bar.setRange(0, total)
        self._progress_bar.setValue(done)

    def disable_cancel(self, label: str | None = None) -> None:
        """Disable cancellation once the operation can no longer be aborted safely."""
        self._cancel_enabled = False
        self._cancel_button.setEnabled(False)
        if label is not None:
            self._label.setText(label)

    def cancel_operation(self) -> None:
        """Request cooperative cancellation while keeping the dialog modal."""
        if not self._cancel_enabled or self.cancel_event.is_set():
            return
        self.cancel_event.set()
        self._label.setText(_("Cancelling…"))
        self._cancel_button.setEnabled(False)

    def show_delayed(self, delay_ms: int) -> None:
        """Show a wait cursor immediately and display the dialog after ``delay_ms``."""
        if self._finished:
            return
        if not self._wait_cursor_active:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
            self._wait_cursor_active = True
        self._show_timer.start(delay_ms)

    def _show_if_pending(self) -> None:
        if self._finished:
            return
        self._restore_wait_cursor()
        self.show()

    def _restore_wait_cursor(self) -> None:
        if self._wait_cursor_active:
            self._wait_cursor_active = False
            QtWidgets.QApplication.restoreOverrideCursor()

    def finish(self) -> None:
        """Mark the operation finished, stop pending show timer, and close the dialog."""
        self._finished = True
        self._show_timer.stop()
        self._restore_wait_cursor()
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
