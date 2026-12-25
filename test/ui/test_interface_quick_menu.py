# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Debangshu Das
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


from PyQt6 import (
    QtCore,
    QtWidgets,
)
from PyQt6.QtTest import QTest

import picard.config as picard_config
from picard.config import (
    BoolOption,
    register_quick_menu_item,
    unregister_quick_menu_section,
)

import pytest

import picard.ui.options.interface_quick_menu as quick_menu


SECTION = 'plugin.picard-3341-test'
ENABLED_KEY = f'{SECTION}/enabled'
OTHER_KEY = f'{SECTION}/other'
HIDDEN_KEY = 'plugin.not-installed/enabled'


@pytest.fixture
def plugin_quick_menu():
    enabled = BoolOption(SECTION, 'enabled', False, title='Enabled')
    other = BoolOption(SECTION, 'other', False, title='Other')
    register_quick_menu_item(1, 'picard_3341_plugin', 'plugins', 'Test Plugin', enabled)
    register_quick_menu_item(1, 'picard_3341_plugin', 'plugins', 'Test Plugin', other)
    try:
        yield
    finally:
        unregister_quick_menu_section(SECTION)
        enabled.unregister()
        other.unregister()


@pytest.fixture
def page(qapp, patch_tagger_instance, monkeypatch):
    monkeypatch.setattr(quick_menu, 'get_config', lambda: picard_config.config)
    patch_tagger_instance('picard.ui.options')
    return quick_menu.InterfaceQuickMenuOptionsPage()


def _option_item(page, key):
    for item in page._iter_option_items():
        if item.data(0, QtCore.Qt.ItemDataRole.UserRole) == key:
            return item
    raise AssertionError(f'{key} not in the quick settings tree')


def test_plugin_option_is_nested_under_plugins(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = [ENABLED_KEY]
    page.load()

    enabled = _option_item(page, ENABLED_KEY)
    other = _option_item(page, OTHER_KEY)
    assert enabled.text(0) == 'Enabled'
    assert enabled.checkState(0) == QtCore.Qt.CheckState.Checked
    assert other.checkState(0) == QtCore.Qt.CheckState.Unchecked

    plugin_group = enabled.parent()
    plugins = plugin_group.parent()
    assert plugin_group is not None
    assert plugin_group.text(0) == 'Test Plugin'
    assert plugin_group.data(0, QtCore.Qt.ItemDataRole.UserRole) == 'picard_3341_plugin'
    assert plugin_group.checkState(0) == QtCore.Qt.CheckState.PartiallyChecked
    assert plugins is not None
    assert plugins.data(0, QtCore.Qt.ItemDataRole.UserRole) == 'plugins'
    assert plugins.text(0) == 'Plugins'
    assert plugins.checkState(0) != QtCore.Qt.CheckState.Unchecked


def test_checking_a_child_updates_ancestor_check_states(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = []
    page.load()

    enabled = _option_item(page, ENABLED_KEY)
    other = _option_item(page, OTHER_KEY)
    plugin_group = enabled.parent()
    plugins = plugin_group.parent()
    assert plugin_group.checkState(0) == QtCore.Qt.CheckState.Unchecked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.Unchecked

    enabled.setCheckState(0, QtCore.Qt.CheckState.Checked)
    assert plugin_group.checkState(0) == QtCore.Qt.CheckState.PartiallyChecked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.PartiallyChecked

    other.setCheckState(0, QtCore.Qt.CheckState.Checked)
    assert plugin_group.checkState(0) == QtCore.Qt.CheckState.Checked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.Checked

    enabled.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    other.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    assert plugin_group.checkState(0) == QtCore.Qt.CheckState.Unchecked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.Unchecked


def _click_item_checkbox(page, item):
    tree = page.ui.quick_menu_items
    page.resize(520, 720)
    page.show()
    parent = item.parent()
    while parent is not None:
        parent.setExpanded(True)
        parent = parent.parent()
    QTest.qWait(0)
    index = tree.indexFromItem(item, 0)
    option = QtWidgets.QStyleOptionViewItem()
    tree.initViewItemOption(option)
    option.rect = tree.visualRect(index)
    option.index = index
    option.features |= QtWidgets.QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
    option.checkState = item.checkState(0)
    check_rect = tree.style().subElementRect(QtWidgets.QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, tree)
    QTest.mouseClick(
        tree.viewport(),
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        check_rect.center(),
    )


def test_clicking_a_child_checkbox_updates_ancestor_groups(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = []
    page.load()
    enabled = _option_item(page, ENABLED_KEY)
    _click_item_checkbox(page, enabled)

    assert enabled.checkState(0) == QtCore.Qt.CheckState.Checked
    assert enabled.parent().checkState(0) == QtCore.Qt.CheckState.PartiallyChecked
    assert enabled.parent().parent().checkState(0) == QtCore.Qt.CheckState.PartiallyChecked


def test_parent_checkbox_stays_in_sync_after_it_is_toggled(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = []
    page.load()
    enabled = _option_item(page, ENABLED_KEY)
    plugins = enabled.parent().parent()

    _click_item_checkbox(page, plugins)
    assert enabled.checkState(0) == QtCore.Qt.CheckState.Checked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.Checked

    _click_item_checkbox(page, plugins)
    assert enabled.checkState(0) == QtCore.Qt.CheckState.Unchecked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.Unchecked

    _click_item_checkbox(page, enabled)
    assert enabled.checkState(0) == QtCore.Qt.CheckState.Checked
    assert enabled.parent().checkState(0) == QtCore.Qt.CheckState.PartiallyChecked
    assert plugins.checkState(0) == QtCore.Qt.CheckState.PartiallyChecked


def test_save_keeps_key_for_plugin_that_is_not_installed(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = [ENABLED_KEY, HIDDEN_KEY]
    page.load()
    page.save()

    saved = list(picard_config.config.setting['quick_menu_items'])
    assert HIDDEN_KEY in saved
    assert ENABLED_KEY in saved
    assert OTHER_KEY not in saved


def test_plugin_option_registered_by_two_pages_is_listed_once(page, plugin_quick_menu):
    enabled = picard_config.Option.get(SECTION, 'enabled')
    register_quick_menu_item(2, 'picard_3341_plugin_advanced', 'plugins', 'Advanced', enabled)
    picard_config.config.setting['quick_menu_items'] = [ENABLED_KEY]
    page.load()

    matches = [
        item for item in page._iter_option_items() if item.data(0, QtCore.Qt.ItemDataRole.UserRole) == ENABLED_KEY
    ]
    assert len(matches) == 1
    matches[0].setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    page.save()
    assert ENABLED_KEY not in list(picard_config.config.setting['quick_menu_items'])


def test_unchecking_a_plugin_option_removes_its_key(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = [ENABLED_KEY, HIDDEN_KEY]
    page.load()
    _option_item(page, ENABLED_KEY).setCheckState(0, QtCore.Qt.CheckState.Unchecked)
    page.save()

    saved = list(picard_config.config.setting['quick_menu_items'])
    assert ENABLED_KEY not in saved
    assert HIDDEN_KEY in saved


def test_restore_defaults_drops_hidden_plugin_key(page, plugin_quick_menu):
    picard_config.config.setting['quick_menu_items'] = [ENABLED_KEY, HIDDEN_KEY]
    page.load()
    page.restore_defaults()
    page.save()

    saved = list(picard_config.config.setting['quick_menu_items'])
    assert HIDDEN_KEY not in saved
    assert ENABLED_KEY not in saved
