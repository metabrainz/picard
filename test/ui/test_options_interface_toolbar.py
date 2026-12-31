# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Mrityunjay Singh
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


from functools import partial
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard.extension_points.item_actions import BaseAction
from picard.extension_points.plugin_tools_menu import (
    PLUGIN_ACTION_ID_PREFIX,
    ext_point_plugin_tools_items,
    is_plugin_action_id,
    plugin_action_toolbar_id,
    plugin_toolbar_actions,
    register_tools_menu_action,
)
from picard.util import icontheme

import pytest

import picard.resources  # noqa: F401 # pylint: disable=unused-import

from picard.ui.enums import MainAction
import picard.ui.mainwindow as mainwindow_mod
from picard.ui.mainwindow import MainWindow
from picard.ui.options.interface_toolbar import InterfaceToolbarOptionsPage
import picard.ui.util as ui_util_mod


class _ToolbarTestAction(BaseAction):
    TITLE = "Toolbar Test Action"

    def callback(self, objs):
        pass


class _SubmenuToolbarAction(_ToolbarTestAction):
    MENU = ("Submenu",)


def _image(icon):
    return icon.pixmap(16, 16).toImage()


def _color_icon(color):
    pixmap = QtGui.QPixmap(16, 16)
    pixmap.fill(QtGui.QColor(color))
    return QtGui.QIcon(pixmap)


def _resource_image(name):
    return _image(QtGui.QIcon(f':/images/{name}.png'))


def _button_image(win, action):
    return _image(win.toolbar.widgetForAction(action).icon())


class _IconToolbarAction(_ToolbarTestAction):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setIcon(_color_icon('red'))


class _RaisingToolbarAction(BaseAction):
    TITLE = "Raising Toolbar Action"

    def __init__(self, parent=None):
        raise RuntimeError("cannot construct")

    def callback(self, objs):
        pass


@pytest.fixture()
def registered_plugin_action():
    # Defined in a test module, so ExtensionPoint stores it as an internal
    # (non-plugin) extension that is always iterated, no plugin enable needed.
    register_tools_menu_action(_ToolbarTestAction)
    yield _ToolbarTestAction
    ext_point_plugin_tools_items.unregister(_ToolbarTestAction.__module__, lambda item: item is _ToolbarTestAction)


@pytest.fixture()
def toolbar_options_page(qapp, patch_tagger_instance, config):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.window.plugin_action.return_value = None
    page = InterfaceToolbarOptionsPage()
    page.load()
    return page


def test_plugin_action_toolbar_id_format():
    action_id = plugin_action_toolbar_id(_ToolbarTestAction)
    assert action_id.startswith(PLUGIN_ACTION_ID_PREFIX)
    assert _ToolbarTestAction.__module__ in action_id
    assert action_id.endswith('_ToolbarTestAction')


def test_is_plugin_action_id():
    assert is_plugin_action_id(plugin_action_toolbar_id(_ToolbarTestAction))
    assert is_plugin_action_id('plugin_action:x:Y')
    assert not is_plugin_action_id('add_files_action')
    assert not is_plugin_action_id(MainAction.ADD_FILES)
    assert not is_plugin_action_id('-')


def test_plugin_toolbar_actions_maps_registered(registered_plugin_action):
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    assert plugin_toolbar_actions()[action_id] is registered_plugin_action


def test_plugin_toolbar_actions_omits_absent():
    assert plugin_toolbar_actions().get('plugin_action:does.not:Exist') is None


def test_registered_plugin_action_is_offered(toolbar_options_page, registered_plugin_action):
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    offered = {item.action_id for item in toolbar_options_page._make_missing_actions_list()}
    assert action_id in offered


def test_plugin_action_round_trips_through_layout(toolbar_options_page, registered_plugin_action):
    page = toolbar_options_page
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    item = page._insert_item(action_id)
    assert item.text() == "Toolbar Test Action"
    assert item.data(0x0100) == action_id  # Qt.ItemDataRole.UserRole
    assert action_id in list(page._data2layout())


def test_populate_includes_registered_plugin_action(qapp, patch_tagger_instance, config, registered_plugin_action):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.window.plugin_action.return_value = None
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    page = InterfaceToolbarOptionsPage()
    page.load()
    assert action_id in list(page._itemlist_datas())


def test_populate_keeps_absent_plugin_action_as_item(qapp, patch_tagger_instance, config):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.window.plugin_action.return_value = None
    absent = 'plugin_action:does.not:Exist'
    config.setting['toolbar_layout'] = [absent]
    page = InterfaceToolbarOptionsPage()
    page.load()
    # An unavailable plugin entry stays as an item, labelled with its raw id.
    assert list(page._itemlist_datas()) == [absent]
    assert page.ui.toolbar_layout_list.item(0).text() == absent


def test_absent_plugin_action_preserved_in_place_on_save(qapp, patch_tagger_instance, config):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.window.plugin_action.return_value = None
    absent = 'plugin_action:does.not:Exist'
    layout = [MainAction.ADD_FILES.value, absent, MainAction.SAVE.value]
    config.setting['toolbar_layout'] = layout
    page = InterfaceToolbarOptionsPage()
    page.load()
    # The entry is kept in its original position in what update_layout_config() writes.
    assert list(page._data2layout()) == layout


@pytest.mark.parametrize(('is_dark_theme', 'resource_name'), [(False, 'plugin'), (True, 'plugin-dark')])
def test_plugin_action_without_icon_gets_generic_icon_in_options_list(
    toolbar_options_page, patch_tagger_instance, current_theme, registered_plugin_action, is_dark_theme, resource_name
):
    patch_tagger_instance('picard.extension_points.item_actions')
    current_theme.is_dark_theme = is_dark_theme
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    toolbar_options_page.tagger.window.plugin_action.side_effect = {action_id: registered_plugin_action()}.get
    item = toolbar_options_page._insert_item(action_id)
    assert not item.icon().isNull()
    assert _image(item.icon()) == _resource_image(resource_name)
    icon_size = toolbar_options_page.ui.toolbar_layout_list.iconSize()
    assert icon_size == QtCore.QSize(16, 16)
    assert item.icon().actualSize(icon_size) == QtCore.QSize(16, 16)


def test_plugin_action_with_own_icon_uses_own_icon_in_options_list(toolbar_options_page, patch_tagger_instance):
    patch_tagger_instance('picard.extension_points.item_actions')
    register_tools_menu_action(_IconToolbarAction)
    try:
        action_id = plugin_action_toolbar_id(_IconToolbarAction)
        toolbar_options_page.tagger.window.plugin_action.side_effect = {action_id: _IconToolbarAction()}.get
        item = toolbar_options_page._insert_item(action_id)
        assert not item.icon().isNull()
        assert _image(item.icon()) == _image(_color_icon('red'))
    finally:
        ext_point_plugin_tools_items.unregister(__name__, lambda item: item is _IconToolbarAction)


def test_absent_plugin_action_gets_generic_icon_in_options_list(qapp, patch_tagger_instance, config, current_theme):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.window.plugin_action.return_value = None
    absent = 'plugin_action:does.not:Exist'
    config.setting['toolbar_layout'] = [absent]
    page = InterfaceToolbarOptionsPage()
    page.load()
    item = page.ui.toolbar_layout_list.item(0)
    assert item is not None
    assert item.text() == absent
    assert not item.icon().isNull()
    assert _image(item.icon()) == _resource_image('plugin')


def test_plugin_action_returns_loaded_action_or_none():
    action = object()
    win = cast(MainWindow, SimpleNamespace(_plugin_actions={'plugin_action:a:B': action}))
    assert MainWindow.plugin_action(win, 'plugin_action:a:B') is action
    assert MainWindow.plugin_action(win, 'plugin_action:does.not:Exist') is None


def test_builtin_action_icon_unchanged_in_options_list(toolbar_options_page):
    item = toolbar_options_page._insert_item(MainAction.SAVE)
    assert not item.icon().isNull()
    assert _image(item.icon()) == _image(icontheme.lookup('document-save', icontheme.ICON_SIZE_MENU))


def _build_toolbar(config, monkeypatch):
    # Exercise the real MainWindow menu and toolbar builders with a mock self,
    # the same pattern the other mainwindow tests use.
    monkeypatch.setattr(mainwindow_mod, 'get_config', lambda: config)
    win = MagicMock()
    win.toolbar = None
    win.plugin_tools_menu = QtWidgets.QMenu()
    # The real method, as QAction.changed of plugin actions is connected to it.
    win._update_plugin_button_icon = partial(MainWindow._update_plugin_button_icon, win)
    MainWindow._make_plugin_tools_menu(win)
    MainWindow.create_action_toolbar(win)
    return win


def test_create_action_toolbar_adds_registered_plugin_action(
    qapp, config, monkeypatch, patch_tagger_instance, registered_plugin_action
):
    # BaseAction.__init__ needs a tagger instance when the action is created.
    patch_tagger_instance('picard.extension_points.item_actions')
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    win = _build_toolbar(config, monkeypatch)
    assert action_id in win._toolbar_actions
    action = win._toolbar_actions[action_id]
    assert isinstance(action, registered_plugin_action)
    assert action in win.toolbar.actions()
    # set_tab_order must handle the plugin action without error.
    MainWindow.set_tab_order(win)
    assert win.setTabOrder.called


def test_toolbar_and_plugin_tools_menu_share_the_action(
    qapp, config, monkeypatch, patch_tagger_instance, registered_plugin_action
):
    # A plugin may keep track of its latest action instance only, so a second
    # instance would not follow when the plugin disables the action.
    patch_tagger_instance('picard.extension_points.item_actions')
    config.setting['toolbar_layout'] = [plugin_action_toolbar_id(registered_plugin_action)]
    win = _build_toolbar(config, monkeypatch)
    (menu_action,) = win.plugin_tools_menu.actions()
    assert win.toolbar.actions() == [menu_action]
    menu_action.setEnabled(False)
    assert not win.toolbar.widgetForAction(menu_action).isEnabled()


@pytest.fixture()
def current_theme(monkeypatch):
    theme = SimpleNamespace(is_dark_theme=False)
    monkeypatch.setattr(mainwindow_mod, 'theme', theme)
    monkeypatch.setattr(ui_util_mod, 'theme', theme)
    return theme


def test_plugin_action_without_icon_gets_generic_icon_on_button_only(
    qapp, config, monkeypatch, patch_tagger_instance, current_theme, registered_plugin_action
):
    patch_tagger_instance('picard.extension_points.item_actions')
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    win = _build_toolbar(config, monkeypatch)
    action = win._toolbar_actions[action_id]
    assert _button_image(win, action) == _resource_image('plugin')
    assert action.icon().isNull()
    assert action.isIconVisibleInMenu() == QtGui.QAction().isIconVisibleInMenu()
    assert action.toolTip() == "Toolbar Test Action"


def test_generic_plugin_icon_stays_on_button_after_action_change(
    qapp, config, monkeypatch, patch_tagger_instance, current_theme, registered_plugin_action
):
    patch_tagger_instance('picard.extension_points.item_actions')
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    win = _build_toolbar(config, monkeypatch)
    action = win._toolbar_actions[action_id]
    action.setEnabled(False)
    assert _button_image(win, action) == _resource_image('plugin')


def test_generic_plugin_icon_follows_theme_switch(
    qapp, config, monkeypatch, patch_tagger_instance, current_theme, registered_plugin_action
):
    patch_tagger_instance('picard.extension_points.item_actions')
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    win = _build_toolbar(config, monkeypatch)
    action = win._toolbar_actions[action_id]
    light = _resource_image('plugin')
    dark = _resource_image('plugin-dark')
    assert light != dark
    for is_dark_theme, expected in ((True, dark), (False, light)):
        current_theme.is_dark_theme = is_dark_theme
        MainWindow._update_toolbar_theme(win)
        assert _button_image(win, action) == expected
        assert action.icon().isNull()


@pytest.mark.parametrize('set_later', [False, True], ids=['set-in-init', 'set-later'])
def test_plugin_own_icon_is_shown_on_button(qapp, config, monkeypatch, patch_tagger_instance, current_theme, set_later):
    patch_tagger_instance('picard.extension_points.item_actions')
    action_class = _ToolbarTestAction if set_later else _IconToolbarAction
    register_tools_menu_action(action_class)
    try:
        action_id = plugin_action_toolbar_id(action_class)
        config.setting['toolbar_layout'] = [action_id]
        win = _build_toolbar(config, monkeypatch)
        action = win._toolbar_actions[action_id]
        if set_later:
            action.setIcon(_color_icon('red'))
        own = _image(_color_icon('red'))
        assert _button_image(win, action) == own
        current_theme.is_dark_theme = True
        MainWindow._update_toolbar_theme(win)
        assert _button_image(win, action) == own
        assert action.isIconVisibleInMenu() == QtGui.QAction().isIconVisibleInMenu()
    finally:
        ext_point_plugin_tools_items.unregister(__name__, lambda item: item is action_class)


def test_generic_plugin_icon_after_rebuild(
    qapp, config, monkeypatch, patch_tagger_instance, current_theme, registered_plugin_action
):
    patch_tagger_instance('picard.extension_points.item_actions')
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    win = _build_toolbar(config, monkeypatch)
    old_action = win._toolbar_actions[action_id]
    generic = _resource_image('plugin')

    # A new toolbar with the same action.
    MainWindow.create_action_toolbar(win)
    old_action.setEnabled(False)
    assert _button_image(win, old_action) == generic

    # A new menu and a new toolbar, so a new action.
    MainWindow._make_plugin_tools_menu(win)
    MainWindow.create_action_toolbar(win)
    action = win._toolbar_actions[action_id]
    assert action is not old_action
    action.setEnabled(False)
    assert _button_image(win, action) == generic


def test_plugin_action_without_toolbar_button_is_ignored(
    qapp, config, monkeypatch, patch_tagger_instance, current_theme, registered_plugin_action
):
    patch_tagger_instance('picard.extension_points.item_actions')
    config.setting['toolbar_layout'] = []
    win = _build_toolbar(config, monkeypatch)
    (action,) = win.plugin_tools_menu.actions()
    action.setEnabled(False)
    MainWindow._update_toolbar_theme(win)
    # The menu is created before the toolbar at startup.
    win.toolbar = None
    action.setEnabled(True)
    assert action.icon().isNull()


def test_create_action_toolbar_skips_absent_plugin_action(qapp, config, monkeypatch):
    config.setting['toolbar_layout'] = ['plugin_action:does.not:Exist']
    win = _build_toolbar(config, monkeypatch)
    assert win._toolbar_actions == {}
    assert win.toolbar.actions() == []


def test_failing_plugin_action_is_left_out_of_menu_and_toolbar(qapp, config, monkeypatch, patch_tagger_instance):
    patch_tagger_instance('picard.extension_points.item_actions')
    register_tools_menu_action(_RaisingToolbarAction)
    register_tools_menu_action(_ToolbarTestAction)
    try:
        working_id = plugin_action_toolbar_id(_ToolbarTestAction)
        config.setting['toolbar_layout'] = [plugin_action_toolbar_id(_RaisingToolbarAction), working_id]
        win = _build_toolbar(config, monkeypatch)
        # The constructor error must not stop the actions registered after it.
        (menu_action,) = win.plugin_tools_menu.actions()
        assert isinstance(menu_action, _ToolbarTestAction)
        assert win.toolbar.actions() == [menu_action]
        assert list(win._toolbar_actions) == [working_id]
    finally:
        ext_point_plugin_tools_items.unregister(
            __name__, lambda item: item in {_RaisingToolbarAction, _ToolbarTestAction}
        )


@pytest.mark.parametrize('action_class', [_ToolbarTestAction, _SubmenuToolbarAction])
def test_rebuild_leaves_only_the_current_plugin_action(qapp, config, monkeypatch, patch_tagger_instance, action_class):
    patch_tagger_instance('picard.extension_points.item_actions')
    register_tools_menu_action(action_class)
    try:
        action_id = plugin_action_toolbar_id(action_class)
        config.setting['toolbar_layout'] = [action_id]
        win = _build_toolbar(config, monkeypatch)
        for _unused in range(3):
            MainWindow._make_plugin_tools_menu(win)
            MainWindow.create_action_toolbar(win)
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete.value)
        current = win._plugin_actions[action_id]
        assert win.plugin_tools_menu.findChildren(BaseAction) == [current]
        assert win.toolbar.actions() == [current]
    finally:
        ext_point_plugin_tools_items.unregister(__name__, lambda item: item is action_class)


def test_rebuild_with_plugin_action_only_in_menu(
    qapp, config, monkeypatch, patch_tagger_instance, registered_plugin_action
):
    # clear() deletes a menu-only action at once, so it must not be touched afterwards.
    patch_tagger_instance('picard.extension_points.item_actions')
    config.setting['toolbar_layout'] = []
    win = _build_toolbar(config, monkeypatch)
    MainWindow._make_plugin_tools_menu(win)
    (menu_action,) = win.plugin_tools_menu.actions()
    assert list(win._plugin_actions.values()) == [menu_action]


def test_rebuild_action_toolbar_runs_when_plugin_action_present(qapp, config, monkeypatch, registered_plugin_action):
    action_id = plugin_action_toolbar_id(registered_plugin_action)
    config.setting['toolbar_layout'] = [action_id]
    monkeypatch.setattr(mainwindow_mod, 'get_config', lambda: config)
    win = MagicMock()
    MainWindow._rebuild_action_toolbar(win)
    win.create_action_toolbar.assert_called_once()
    # The new toolbar needs the user's "show labels" setting applied again.
    win.update_toolbar_style.assert_called_once()
    win.set_tab_order.assert_called_once()


def test_rebuild_action_toolbar_skips_when_no_plugin_action(qapp, config, monkeypatch):
    config.setting['toolbar_layout'] = [MainAction.SAVE.value, '-']
    monkeypatch.setattr(mainwindow_mod, 'get_config', lambda: config)
    win = MagicMock()
    MainWindow._rebuild_action_toolbar(win)
    win.create_action_toolbar.assert_not_called()
