# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025-2026 Bob Swift
# Copyright (C) 2026 Laurent Monin
# Copyright (C) 2026 Philipp Wolfer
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


from typing import ClassVar

from PyQt6 import (
    QtCore,
    QtWidgets,
)

from picard import log
from picard.config import (
    get_config,
    get_quick_menu_items,
    merge_quick_menu_selection,
)
from picard.const.defaults import DEFAULT_QUICK_MENU_ITEMS
from picard.extension_points.options_pages import register_options_page
from picard.i18n import (
    N_,
    gettext as _,
)

from picard.ui.forms.ui_options_interface_quick_menu import Ui_InterfaceQuickMenuOptionsPage
from picard.ui.options import (
    OptionsPage,
    PageOptionConfigs,
)


class InterfaceQuickMenuOptionsPage(OptionsPage):
    NAME = 'interface_quick_menu'
    TITLE = N_("Quick Settings Menu")
    PARENT = 'interface'
    SORT_ORDER = 40
    ACTIVE = True
    HELP_URL = "/config/options_interface_quick_menu.html"

    OPTIONS: ClassVar[PageOptionConfigs] = {
        'quick_menu_items': {'widgets': ['quick_menu_groupBox']},
    }

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.ui = Ui_InterfaceQuickMenuOptionsPage()
        self.ui.setupUi(self)
        # Keys last loaded or restored. save() keeps entries from this list
        # that are not currently in the tree (a plugin is disabled or removed).
        self.menu_items: list[str] = []
        self._saved_items: list[str] = []

    def load(self):
        config = get_config()
        self._saved_items = list(config.setting['quick_menu_items'])
        self.menu_items = list(self._saved_items)
        self._make_tree()

    def _make_child_item(self, name, title, checked):
        item = QtWidgets.QTreeWidgetItem([_(title)])
        item.setData(0, QtCore.Qt.ItemDataRole.UserRole, name)
        item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
        state = QtCore.Qt.CheckState.Checked if checked else QtCore.Qt.CheckState.Unchecked
        item.setCheckState(0, state)
        return item

    def _make_tree(self):
        self.ui.quick_menu_items.clear()
        for group in get_quick_menu_items():
            expand = False

            title = _(group['title'])
            parent = group.get('parent', '')
            name = group['name']

            widget_item = QtWidgets.QTreeWidgetItem([title])
            widget_item.setData(0, QtCore.Qt.ItemDataRole.UserRole, name)
            widget_item.setFlags(
                QtCore.Qt.ItemFlag.ItemIsEnabled
                | QtCore.Qt.ItemFlag.ItemIsUserCheckable
                | QtCore.Qt.ItemFlag.ItemIsAutoTristate
            )
            widget_item.setCheckState(0, QtCore.Qt.CheckState.Unchecked)
            for setting in group['options']:
                checked = bool(self.menu_items and setting.key in self.menu_items)
                expand = expand or checked
                widget_item.addChild(self._make_child_item(setting.key, setting.title, checked))
            added = False
            if parent:
                # Find parent item
                for i in range(self.ui.quick_menu_items.topLevelItemCount()):
                    tl_item = self.ui.quick_menu_items.topLevelItem(i)
                    if tl_item.data(0, QtCore.Qt.ItemDataRole.UserRole) == parent:
                        tl_item.addChild(widget_item)
                        added = True
                        break
                if not added:
                    log.warning("Parent '%s' not found for quick settings group '%s'", parent, name)
            if not added:
                self.ui.quick_menu_items.addTopLevelItem(widget_item)
            widget_item.setExpanded(expand)
        self._refresh_group_check_states()

    def _iter_option_items(self):
        """Yield leaf option rows. Group nodes carry ItemIsAutoTristate."""

        def walk(item):
            if item.flags() & QtCore.Qt.ItemFlag.ItemIsAutoTristate:
                for index in range(item.childCount()):
                    yield from walk(item.child(index))
                return
            yield item

        tree = self.ui.quick_menu_items
        for index in range(tree.topLevelItemCount()):
            yield from walk(tree.topLevelItem(index))

    def _refresh_group_check_states(self):
        """Set each group's tristate from its children.

        Child check states are applied before the row is inserted, so a parent
        that only contains subgroups (the Plugins node) would stay unchecked.
        ItemIsAutoTristate is cleared while the group state is written because
        setting a group's check state would otherwise overwrite its children.
        """

        def refresh(item):
            if not (item.flags() & QtCore.Qt.ItemFlag.ItemIsAutoTristate):
                return item.checkState(0)
            states = [refresh(item.child(index)) for index in range(item.childCount())]
            if not states or all(state == QtCore.Qt.CheckState.Unchecked for state in states):
                state = QtCore.Qt.CheckState.Unchecked
            elif all(state == QtCore.Qt.CheckState.Checked for state in states):
                state = QtCore.Qt.CheckState.Checked
            else:
                state = QtCore.Qt.CheckState.PartiallyChecked
            flags = item.flags()
            item.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, state)
            item.setFlags(flags)
            return state

        tree = self.ui.quick_menu_items
        for index in range(tree.topLevelItemCount()):
            refresh(tree.topLevelItem(index))

    def save(self):
        config = get_config()
        selected = [
            item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            for item in self._iter_option_items()
            if item.checkState(0) == QtCore.Qt.CheckState.Checked
        ]
        visible = {item.data(0, QtCore.Qt.ItemDataRole.UserRole) for item in self._iter_option_items()}
        config.setting['quick_menu_items'] = merge_quick_menu_selection(list(self._saved_items), visible, selected)

    def restore_defaults(self):
        # Replace the saved baseline so pins for plugins that are not currently
        # enabled are cleared too. They are not in the tree, and merging
        # against the previous baseline would keep them.
        self._saved_items = list(DEFAULT_QUICK_MENU_ITEMS)
        self.menu_items = list(self._saved_items)
        self._make_tree()


register_options_page(InterfaceQuickMenuOptionsPage)
