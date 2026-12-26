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

"""Tests for SessionProgressDialog."""

from PyQt6 import QtCore

from picard.ui.dialogs.sessionprogress import SessionProgressDialog


def test_dialog_stays_visible_when_cancel_button_clicked(qapp) -> None:
    """Clicking Cancel must set cancel_event and keep the dialog modal until finish()."""
    dialog = SessionProgressDialog("Loading session", "Reading session file…")
    dialog.show()
    qapp.processEvents()

    assert dialog.isVisible()
    assert dialog.windowModality() == QtCore.Qt.WindowModality.ApplicationModal
    assert dialog._cancel_button.isEnabled()
    assert not dialog.cancel_event.is_set()

    dialog._cancel_button.click()
    qapp.processEvents()

    assert dialog.cancel_event.is_set()
    assert not dialog._cancel_button.isEnabled()
    assert dialog.isVisible()

    dialog.finish()
    qapp.processEvents()

    assert not dialog.isVisible()


def test_dialog_starts_indeterminate_and_switches_to_progress(qapp) -> None:
    dialog = SessionProgressDialog("Loading session", "Reading…")

    assert dialog._progress_bar.minimum() == 0
    assert dialog._progress_bar.maximum() == 0

    dialog.set_progress(3, 10, "Preloading albums (3/10)…")
    assert dialog._progress_bar.minimum() == 0
    assert dialog._progress_bar.maximum() == 10
    assert dialog._progress_bar.value() == 3
    assert dialog._label.text() == "Preloading albums (3/10)…"

    assert not hasattr(dialog, 'set_indeterminate')

    dialog.finish()


def test_disable_cancel_prevents_cancellation_and_keeps_modal(qapp) -> None:
    dialog = SessionProgressDialog("Loading session", "Reading…")
    dialog.show()
    qapp.processEvents()

    dialog.disable_cancel("Restoring session (cannot be cancelled)…")
    assert not dialog._cancel_button.isEnabled()
    assert dialog._label.text() == "Restoring session (cannot be cancelled)…"

    dialog._cancel_button.click()
    dialog.reject()
    dialog.close()
    qapp.processEvents()

    assert not dialog.cancel_event.is_set()
    assert dialog.isVisible()

    dialog.finish()
    qapp.processEvents()
    assert not dialog.isVisible()


def test_dialog_has_no_unused_canceled_signal(qapp) -> None:
    dialog = SessionProgressDialog("Saving", "Saving…")
    assert not hasattr(dialog, 'canceled')
    dialog.finish()


def test_show_delayed_wait_cursor_and_early_finish(qapp) -> None:
    """Finishing before delay stops the timer, keeps the dialog hidden, and restores the cursor."""
    assert qapp.overrideCursor() is None
    dialog = SessionProgressDialog("Saving", "Saving…")

    dialog.show_delayed(500)
    assert not dialog.isVisible()
    assert dialog._show_timer.isActive()
    cursor = qapp.overrideCursor()
    assert cursor is not None
    assert cursor.shape() == QtCore.Qt.CursorShape.WaitCursor

    dialog.finish()
    qapp.processEvents()
    assert not dialog._show_timer.isActive()
    assert not dialog.isVisible()
    assert qapp.overrideCursor() is None

    # Calling finish again must not pop an unrelated cursor.
    dialog.finish()
    assert qapp.overrideCursor() is None


def test_show_delayed_shows_dialog_and_restores_cursor_on_timeout(qapp) -> None:
    """When delay elapses, dialog appears and wait cursor is restored."""
    assert qapp.overrideCursor() is None
    dialog = SessionProgressDialog("Loading", "Loading…")

    dialog.show_delayed(20)
    assert not dialog.isVisible()

    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(80, loop.quit)
    loop.exec()

    assert dialog.isVisible()
    assert qapp.overrideCursor() is None

    dialog.finish()
    qapp.processEvents()
    assert not dialog.isVisible()
    assert qapp.overrideCursor() is None
