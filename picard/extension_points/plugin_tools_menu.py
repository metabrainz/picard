# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025-2026 Philipp Wolfer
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


from PyQt6.QtCore import (
    QObject,
    pyqtSignal,
)

from picard.extension_points.item_actions import BaseAction
from picard.plugin import ExtensionPoint


class Signaler(QObject):
    plugin_tools_updated = pyqtSignal()


signaler = Signaler()
ext_point_plugin_tools_items = ExtensionPoint[type[BaseAction]](label='plugin_tools_items')

# Prefix marking a toolbar layout entry as a plugin Tools-menu action rather
# than a built-in MainAction. Kept distinct so MainAction(value) still raises
# ValueError for these ids (that is how the toolbar builder skips them).
PLUGIN_ACTION_ID_PREFIX = 'plugin_action:'


def register_tools_menu_action(action: type[BaseAction]) -> None:
    ext_point_plugin_tools_items.register(action.__module__, action)
    signaler.plugin_tools_updated.emit()


def plugin_action_toolbar_id(action_class: type[BaseAction]) -> str:
    """Return a stable toolbar-layout id for a plugin Tools-menu action class.

    The id is derived from the action class' import path so it survives restarts
    as long as the plugin keeps the same module and class name.
    """
    return f"{PLUGIN_ACTION_ID_PREFIX}{action_class.__module__}:{action_class.__qualname__}"


def is_plugin_action_id(action_id: str) -> bool:
    """Return True if a toolbar-layout entry refers to a plugin action."""
    return action_id.startswith(PLUGIN_ACTION_ID_PREFIX)


def plugin_toolbar_actions() -> dict[str, type[BaseAction]]:
    """Map each registered Tools-menu action's toolbar id to its action class."""
    return {plugin_action_toolbar_id(action_class): action_class for action_class in ext_point_plugin_tools_items}
