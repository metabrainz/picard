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


def test_dialog_progress_and_indeterminate_modes(qapp) -> None:
    dialog = SessionProgressDialog("Loading session", "Reading…")

    assert dialog._progress_bar.minimum() == 0
    assert dialog._progress_bar.maximum() == 0

    dialog.set_progress(3, 10, "Preloading albums (3/10)…")
    assert dialog._progress_bar.minimum() == 0
    assert dialog._progress_bar.maximum() == 10
    assert dialog._progress_bar.value() == 3
    assert dialog._label.text() == "Preloading albums (3/10)…"

    dialog.set_indeterminate("Finalizing…")
    assert dialog._progress_bar.minimum() == 0
    assert dialog._progress_bar.maximum() == 0
    assert dialog._label.text() == "Finalizing…"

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
