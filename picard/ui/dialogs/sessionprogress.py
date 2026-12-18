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


class SessionProgressDialog(QtWidgets.QProgressDialog):
    """Application-modal progress dialog with safe cancellation for session I/O.

    Starts in indeterminate (busy) mode for background YAML/gzip work and can
    switch to determinate progress while cached albums are restored on the main
    thread. Clicking Cancel (or pressing Escape) sets ``cancel_event`` and waits
    for the operation callback to call :meth:`finish` before closing.
    """

    def __init__(self, title: str, label: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(label, None, 0, 0, parent)
        self.cancel_event = threading.Event()
        self._finished = False

        self.setWindowTitle(title)
        self.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
        self.setMinimumDuration(0)
        self.setAutoClose(False)
        self.setAutoReset(False)
        self.setMinimumWidth(360)

        self._cancel_button = QtWidgets.QPushButton(_("Cancel"), self)
        self.setCancelButton(self._cancel_button)
        self.canceled.connect(self.cancel_operation)

    def set_indeterminate(self, label: str | None = None) -> None:
        """Switch the progress bar to busy/indeterminate mode."""
        if label is not None:
            self.setLabelText(label)
        self.setRange(0, 0)

    def set_progress(self, done: int, total: int, label: str | None = None) -> None:
        """Switch to determinate progress and update the current count."""
        if label is not None:
            self.setLabelText(label)
        self.setRange(0, total)
        self.setValue(done)

    def cancel_operation(self) -> None:
        """Request cooperative cancellation and disable repeat clicks."""
        if self.cancel_event.is_set():
            return
        self.cancel_event.set()
        self.setLabelText(_("Cancelling…"))
        self._cancel_button.setEnabled(False)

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
