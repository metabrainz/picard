# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Bob Swift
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

from unittest.mock import MagicMock

from picard import config as picard_config

import pytest

import picard.ui.dialogs.donotshowagainmessagebox as dnsa
import picard.ui.options.plugins as plugins_module
from picard.ui.options.plugins import Plugins3OptionsPage


@pytest.fixture(autouse=True)
def fake_config(monkeypatch, qapp):
    """Make the modules use the fake config installed by conftest.py (also provides QApplication)."""
    monkeypatch.setattr(dnsa, 'get_config', lambda: picard_config.config)


@pytest.fixture
def notes_dialog(monkeypatch):
    notes = MagicMock()
    notes.is_hidden.return_value = False
    monkeypatch.setattr(plugins_module, 'PluginNotesDialog', notes)
    return notes


@pytest.fixture
def single_shot(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(plugins_module.QtCore.QTimer, 'singleShot', mock)
    return mock


@pytest.fixture
def page(monkeypatch):
    tagger = MagicMock()
    tagger.get_plugins_available.return_value = (False, 'testing')
    tagger.get_plugin_manager.return_value = None
    monkeypatch.setattr('picard.ui.options.tagger_instance', lambda: tagger)
    page = Plugins3OptionsPage()
    yield page
    page.deleteLater()


def test_notes_shown_once_when_page_is_displayed(page, notes_dialog, single_shot):
    page.show()
    delay, show_notes = single_shot.call_args.args
    assert delay == 200
    notes_dialog.assert_not_called()

    show_notes()
    show_notes()

    notes_dialog.assert_called_once_with(page.window())
    notes_dialog.return_value.show.assert_called_once_with()
    page.hide()
    page.show()
    assert single_shot.call_count == 1


def test_notes_not_shown_if_page_is_hidden_before_timer_fires(page, notes_dialog, single_shot):
    page.show()
    show_notes = single_shot.call_args.args[1]
    page.hide()

    show_notes()

    notes_dialog.assert_not_called()


def test_notes_not_scheduled_when_hidden_by_user(page, notes_dialog, single_shot):
    notes_dialog.is_hidden.return_value = True

    page.show()

    single_shot.assert_not_called()


def test_immediate_effect_note_shown(monkeypatch):
    from PyQt6 import QtWidgets

    tagger = MagicMock()
    tagger.get_plugins_available.return_value = (True, '')
    plugin_manager = MagicMock()
    plugin_manager.plugins = []
    tagger.get_plugin_manager.return_value = plugin_manager

    app = QtWidgets.QApplication.instance()
    monkeypatch.setattr(app, 'get_plugin_manager', lambda: plugin_manager, raising=False)
    monkeypatch.setattr('picard.ui.options.tagger_instance', lambda: tagger)

    def make_list_widget(*a, **kw):
        w = QtWidgets.QTreeWidget(*a, **kw)
        w.plugin_selection_changed = MagicMock()
        w.plugin_state_changed = MagicMock()
        w.update_selected_plugins = MagicMock()
        w.set_updates = MagicMock()
        w.populate_plugins = MagicMock()
        w.select_plugin = MagicMock()
        w.topLevelItemCount = MagicMock(return_value=0)
        return w

    def make_details_widget(*a, **kw):
        w = QtWidgets.QWidget(*a, **kw)
        w.plugin_uninstalled = MagicMock()
        w.plugin_updated = MagicMock()
        w.show_plugin = MagicMock()
        return w

    monkeypatch.setattr(plugins_module, 'PluginListWidget', make_list_widget)
    monkeypatch.setattr(plugins_module, 'PluginDetailsWidget', make_details_widget)

    available_page = Plugins3OptionsPage()
    try:
        assert "immediately" in available_page.immediate_effect_label.text().lower()
        assert "make it so!" in available_page.immediate_effect_label.text().lower()
    finally:
        available_page.deleteLater()


def test_show_plugin_manager_action_opens_plugins_page():
    from unittest.mock import MagicMock

    from PyQt6 import QtCore

    from picard.const.actions import MainAction

    from picard.ui.mainwindow.actions import _create_show_plugin_manager_action

    parent = QtCore.QObject()
    parent.show_options = MagicMock()
    action = _create_show_plugin_manager_action(parent)
    assert MainAction.SHOW_PLUGIN_MANAGER.value == "show_plugin_manager_action"
    action.trigger()
    parent.show_options.assert_called_once_with(page="plugins")
