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

"""Tests for SessionProgressDialog and MainWindow async session wiring."""

from unittest.mock import (
    Mock,
    patch,
)

from PyQt6 import (
    QtCore,
    QtGui,
)

from picard.session.session_manager import SessionOperationCancelled

from picard.ui.dialogs.sessionprogress import SessionProgressDialog
from picard.ui.mainwindow import MainWindow


def test_session_progress_dialog_indeterminate_and_progress(qapp) -> None:
    dialog = SessionProgressDialog("Loading Session", "Reading…")
    assert dialog.windowModality() == QtCore.Qt.WindowModality.ApplicationModal
    assert dialog.minimum() == 0
    assert dialog.maximum() == 0
    assert not dialog.cancel_event.is_set()

    dialog.set_progress(3, 10, "Restoring albums (3/10)…")
    assert dialog.maximum() == 10
    assert dialog.value() == 3
    assert dialog.labelText() == "Restoring albums (3/10)…"

    dialog.set_indeterminate("Finalizing…")
    assert dialog.minimum() == 0
    assert dialog.maximum() == 0
    assert dialog.labelText() == "Finalizing…"
    dialog.finish()
    qapp.processEvents()


def test_session_progress_dialog_cancel_defers_close_until_finish(qapp) -> None:
    dialog = SessionProgressDialog("Saving Session", "Saving…")
    dialog.show()

    event = QtGui.QCloseEvent()
    dialog.closeEvent(event)
    assert not event.isAccepted()
    assert dialog.cancel_event.is_set()
    assert not dialog._cancel_button.isEnabled()

    dialog.reject()
    assert dialog.cancel_event.is_set()

    dialog.finish()
    event2 = QtGui.QCloseEvent()
    dialog.closeEvent(event2)
    assert event2.isAccepted()
    qapp.processEvents()


def test_mainwindow_close_event_ignored_during_session_op() -> None:
    win = Mock(spec=MainWindow)
    win._session_op_in_progress = True
    event = Mock()

    MainWindow.closeEvent(win, event)

    event.ignore.assert_called_once()
    win.show_quit_confirmation.assert_not_called()


def _make_mock_mainwindow_for_session_ops() -> Mock:
    win = Mock(spec=MainWindow)
    win.tagger = Mock()
    win._session_op_in_progress = False
    win.set_statusbar_message = Mock()
    win._add_to_recent_sessions = Mock()
    win._remove_from_recent_sessions = Mock()
    return win


def test_mainwindow_run_async_session_save_success(qapp, config, monkeypatch) -> None:
    monkeypatch.setattr('picard.ui.mainwindow.get_config', lambda: config)
    win = _make_mock_mainwindow_for_session_ops()
    fake_dialog = Mock()
    fake_dialog.cancel_event = Mock()

    def fake_save_async(tagger, path, on_complete=None, cancel_event=None):
        on_complete(result=path, error=None)

    with (
        patch('picard.ui.mainwindow.SessionProgressDialog', return_value=fake_dialog),
        patch('picard.ui.mainwindow.save_session_to_path_async', side_effect=fake_save_async),
    ):
        ok = MainWindow._run_async_session_save(win, "/tmp/demo.mbps.gz", wait=True)

    assert ok is True
    assert win._session_op_in_progress is False
    assert config.persist['last_session_path'] == "/tmp/demo.mbps.gz"
    win._add_to_recent_sessions.assert_called_once_with("/tmp/demo.mbps.gz")
    fake_dialog.finish.assert_called_once()


def test_mainwindow_run_async_session_save_cancelled(qapp, config, monkeypatch) -> None:
    monkeypatch.setattr('picard.ui.mainwindow.get_config', lambda: config)
    win = _make_mock_mainwindow_for_session_ops()
    fake_dialog = Mock()
    fake_dialog.cancel_event = Mock()

    def fake_save_async(tagger, path, on_complete=None, cancel_event=None):
        on_complete(result=None, error=SessionOperationCancelled())

    with (
        patch('picard.ui.mainwindow.SessionProgressDialog', return_value=fake_dialog),
        patch('picard.ui.mainwindow.save_session_to_path_async', side_effect=fake_save_async),
    ):
        ok = MainWindow._run_async_session_save(win, "/tmp/demo.mbps.gz", wait=True)

    assert ok is False
    assert win._session_op_in_progress is False
    win._add_to_recent_sessions.assert_not_called()
    fake_dialog.finish.assert_called_once()


def test_mainwindow_run_async_session_load_progress_and_missing(qapp, config, monkeypatch) -> None:
    monkeypatch.setattr('picard.ui.mainwindow.get_config', lambda: config)
    win = _make_mock_mainwindow_for_session_ops()
    fake_dialog = Mock()
    fake_dialog.cancel_event = Mock()

    def fake_load_async(tagger, path, on_complete=None, on_progress=None, batched=False, cancel_event=None):
        assert batched is True
        on_progress('preload_cache', 2, 5)
        on_complete(result=None, error=FileNotFoundError(path))

    with (
        patch('picard.ui.mainwindow.SessionProgressDialog', return_value=fake_dialog),
        patch('picard.ui.mainwindow.load_session_from_path_async', side_effect=fake_load_async),
        patch('picard.ui.mainwindow.show_session_not_found_dialog') as mock_not_found,
    ):
        MainWindow._run_async_session_load(win, "/tmp/missing.mbps.gz", remove_from_recent_on_missing=True)

    fake_dialog.set_progress.assert_called_once()
    mock_not_found.assert_called_once_with(win, "/tmp/missing.mbps.gz")
    win._remove_from_recent_sessions.assert_called_once_with("/tmp/missing.mbps.gz")
    fake_dialog.finish.assert_called_once()
    assert win._session_op_in_progress is False


def test_mainwindow_run_async_session_save_waits_for_event_loop(qapp, config, monkeypatch) -> None:
    monkeypatch.setattr('picard.ui.mainwindow.get_config', lambda: config)
    win = _make_mock_mainwindow_for_session_ops()
    fake_dialog = Mock()
    fake_dialog.cancel_event = Mock()

    def fake_save_async(tagger, path, on_complete=None, cancel_event=None):
        QtCore.QTimer.singleShot(0, lambda: on_complete(result=path, error=None))

    with (
        patch('picard.ui.mainwindow.SessionProgressDialog', return_value=fake_dialog),
        patch('picard.ui.mainwindow.save_session_to_path_async', side_effect=fake_save_async),
    ):
        ok = MainWindow._run_async_session_save(win, "/tmp/deferred.mbps.gz", wait=True)

    assert ok is True
    assert win._session_op_in_progress is False
    fake_dialog.finish.assert_called_once()


def test_mainwindow_session_op_reentrancy_guard(qapp) -> None:
    win = _make_mock_mainwindow_for_session_ops()
    win._session_op_in_progress = True

    with patch('picard.ui.mainwindow.SessionProgressDialog') as mock_dialog:
        assert MainWindow._run_async_session_save(win, "/tmp/a.mbps.gz", wait=True) is False
        MainWindow._run_async_session_load(win, "/tmp/a.mbps.gz")

    mock_dialog.assert_not_called()


def test_session_progress_dialog_cancel_button_stays_visible_until_finish(qapp) -> None:
    """Clicking Cancel must keep the modal dialog visible until finish() is called."""
    dialog = SessionProgressDialog("Loading Session", "Restoring albums…")
    dialog.show()
    qapp.processEvents()

    dialog._cancel_button.click()
    qapp.processEvents()

    assert dialog.isVisible() is True
    assert dialog.windowModality() == QtCore.Qt.WindowModality.ApplicationModal
    assert dialog.cancel_event.is_set()
    assert not dialog._cancel_button.isEnabled()

    dialog.finish()
    assert dialog.isVisible() is False
    qapp.processEvents()


def test_mainwindow_suspend_while_loading_is_refcounted() -> None:
    """Nested enter/exit calls keep sorting and filtering suspended until the outermost exit."""
    win = Mock(spec=MainWindow)
    events = []
    win._suspend_while_loading_depth = 0
    win._suspend_while_loading_funcs = [
        Mock(on_enter=lambda: events.append('enter'), on_exit=lambda: events.append('exit'))
    ]

    MainWindow.suspend_while_loading_enter(win)
    MainWindow.suspend_while_loading_enter(win)
    MainWindow.suspend_while_loading_exit(win)
    assert events == ['enter']

    MainWindow.suspend_while_loading_exit(win)
    assert events == ['enter', 'exit']
