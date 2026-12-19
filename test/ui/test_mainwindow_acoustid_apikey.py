# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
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

"""The main window asks for the AcoustID user API key before scanning without one."""

from unittest.mock import (
    MagicMock,
    Mock,
)

from PyQt6 import QtWidgets

import pytest

import picard.ui.mainwindow as mainwindow_mod
from picard.ui.mainwindow import MainWindow


@pytest.fixture()
def window(monkeypatch, config):
    # picard.ui.mainwindow imported get_config before the test config was installed
    monkeypatch.setattr(mainwindow_mod, 'get_config', lambda: config)
    config.setting['fingerprinting_system'] = 'acoustid'
    config.setting['acoustid_apikey'] = ''
    window = Mock(spec=MainWindow)
    window.tagger = Mock()
    window.tagger.use_acoustid = True
    window.selected_objects = [Mock()]
    window.tutorial = Mock()
    window._ensure_acoustid_apikey = MainWindow._ensure_acoustid_apikey.__get__(window)
    window._ensure_fingerprinting_configured = MainWindow._ensure_fingerprinting_configured.__get__(window)
    window.analyze = MainWindow.analyze.__get__(window)
    window._on_submit_acoustid = MainWindow._on_submit_acoustid.__get__(window)
    return window


def test_ensure_apikey_calls_back_when_key_is_set(window, config):
    config.setting['acoustid_apikey'] = 'a-user-key'
    callback = Mock()

    window._ensure_acoustid_apikey(callback)

    callback.assert_called_once_with()
    window._show_acoustid_apikey_info.assert_not_called()


def test_ensure_apikey_does_not_ask_when_acoustid_is_not_used(window):
    window.tagger.use_acoustid = False
    callback = Mock()

    window._ensure_acoustid_apikey(callback)

    callback.assert_called_once_with()
    window._show_acoustid_apikey_info.assert_not_called()


def test_ensure_apikey_cancelled(window):
    window._show_acoustid_apikey_info.return_value = False
    callback = Mock()

    window._ensure_acoustid_apikey(callback)

    window._show_acoustid_apikey_info.assert_called_once()
    window.show_options.assert_not_called()
    callback.assert_not_called()


@pytest.mark.parametrize(('key_entered', 'called'), [('a-user-key', True), ('', False)])
def test_ensure_apikey_continues_only_if_a_key_was_set(window, config, key_entered, called):
    window._show_acoustid_apikey_info.return_value = True
    dialog = MagicMock()
    window.show_options.return_value = dialog
    callback = Mock()

    window._ensure_acoustid_apikey(callback)

    window.show_options.assert_called_once_with('fingerprinting')
    callback.assert_not_called()
    # the options dialog is closed, with or without a key
    config.setting['acoustid_apikey'] = key_entered
    on_finished = dialog.finished.connect.call_args.args[0]
    on_finished(0)
    assert callback.called is called


def test_analyze_scans_when_key_is_set(window, config):
    config.setting['acoustid_apikey'] = 'a-user-key'

    window.analyze()

    window.tagger.analyze.assert_called_once_with(window.selected_objects)
    window.tutorial.show.assert_called_once_with('scan')


def test_analyze_does_not_scan_without_key(window):
    window._show_acoustid_apikey_info.return_value = False

    window.analyze()

    window.tagger.analyze.assert_not_called()


def test_submit_without_key_offers_the_options(window):
    window._show_acoustid_apikey_info.return_value = True

    window._on_submit_acoustid()

    window.show_options.assert_called_once_with('fingerprinting')
    window.tagger.acoustid_manager.submit.assert_not_called()


def test_submit_with_key(window, config):
    config.setting['acoustid_apikey'] = 'a-user-key'

    window._on_submit_acoustid()

    window.tagger.acoustid_manager.submit.assert_called_once_with()
    window._show_acoustid_apikey_info.assert_not_called()


def _click_on_exec(monkeypatch, choose):
    """Make ``QMessageBox.exec()`` return as if the button that ``choose(box)`` gives was clicked."""
    shown = {}

    def exec_(box):
        shown['box'] = box
        choose(box).click()
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, 'exec', exec_)
    return shown


def test_apikey_info_returns_true_when_the_options_are_chosen(qapp, monkeypatch):
    shown = _click_on_exec(
        monkeypatch, lambda box: next(b for b in box.buttons() if b.text() == "Open AcoustID options")
    )

    assert MainWindow._show_acoustid_apikey_info(None, "A title", "Some text") is True
    assert shown['box'].windowTitle() == "A title"
    assert shown['box'].text() == "Some text"


def test_apikey_info_returns_false_when_cancelled(qapp, monkeypatch):
    _click_on_exec(monkeypatch, lambda box: box.button(QtWidgets.QMessageBox.StandardButton.Cancel))

    assert MainWindow._show_acoustid_apikey_info(None, "A title", "Some text") is False
