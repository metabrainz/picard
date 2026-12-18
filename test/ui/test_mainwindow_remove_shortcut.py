# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Karunya Muddana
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

"""Delete key and the shortcut shown for the Remove action."""

from unittest.mock import MagicMock

from PyQt6 import (
    QtCore,
    QtGui,
    QtTest,
    QtWidgets,
)

import pytest

from picard.ui.mainwindow import MainWindow
from picard.ui.mainwindow.actions import _create_remove_action
from picard.ui.metadatabox import MetadataBox


class BareMetadataBox(MetadataBox):
    """MetadataBox without its setup (tagger, config), only its key handling."""

    def __init__(self, parent):
        QtWidgets.QTableWidget.__init__(self, 1, 1, parent)


class FakeWindow(QtWidgets.QMainWindow):
    """Main window with the Remove action in its Edit menu, as in Picard."""

    def __init__(self):
        super().__init__()
        self.remove_selected_objects = MagicMock()
        self.delete_presses = 0
        self.metadata_box = BareMetadataBox(self)
        self.setCentralWidget(self.metadata_box)
        self.remove_action = _create_remove_action(self)
        self.remove_action.setEnabled(True)
        self.menuBar().addMenu("&Edit").addAction(self.remove_action)

    def keyPressEvent(self, event):
        # Count Delete presses that reach the window, where Picard routes them
        if event.key() == QtCore.Qt.Key.Key_Delete:
            self.delete_presses += 1


@pytest.fixture()
def window(qapp):
    window = FakeWindow()
    window.show()
    window.activateWindow()
    # Qt only delivers shortcuts to the active window
    assert QtTest.QTest.qWaitForWindowActive(window)
    window.metadata_box.setFocus()
    yield window
    window.close()
    window.deleteLater()


def test_remove_action_shows_delete_shortcut(window):
    shortcut = window.remove_action.shortcut()
    assert shortcut.matches(QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Delete)) == (
        QtGui.QKeySequence.SequenceMatch.ExactMatch
    )


def test_remove_shortcut_does_not_fire_from_other_widgets(window):
    # PICARD-1754: a window-wide Delete shortcut removed whole files while a
    # tag was selected in the metadata box. Delete must reach the focused
    # widget instead, so MainWindow.keyPressEvent() can route it.
    QtTest.QTest.keyClick(window.metadata_box, QtCore.Qt.Key.Key_Delete)
    window.remove_selected_objects.assert_not_called()
    assert window.delete_presses == 1


def test_metadata_box_wins_over_app_wide_shortcut(window):
    # The native macOS menu bar ignores WidgetShortcut, so Remove acts as if
    # it were app-wide there. The metadata box claims Delete through
    # ShortcutOverride, so the key still goes to keyPressEvent().
    window.remove_action.setShortcutContext(QtCore.Qt.ShortcutContext.ApplicationShortcut)
    QtTest.QTest.keyClick(window.metadata_box, QtCore.Qt.Key.Key_Delete)
    window.remove_selected_objects.assert_not_called()
    assert window.delete_presses == 1


def shortcut_override(key, modifiers=QtCore.Qt.KeyboardModifier.NoModifier):
    event = QtGui.QKeyEvent(QtCore.QEvent.Type.ShortcutOverride, key, modifiers)
    event.ignore()
    return event


def test_metadata_box_claims_delete(window):
    event = shortcut_override(QtCore.Qt.Key.Key_Delete)
    QtWidgets.QApplication.sendEvent(window.metadata_box, event)
    assert event.isAccepted()


def test_metadata_box_leaves_other_shortcuts_alone(window):
    event = shortcut_override(QtCore.Qt.Key.Key_Q, QtCore.Qt.KeyboardModifier.ControlModifier)
    QtWidgets.QApplication.sendEvent(window.metadata_box, event)
    assert not event.isAccepted()


def press_delete(metadata_box_has_focus):
    window = MagicMock()
    window.metadata_box.hasFocus.return_value = metadata_box_has_focus
    event = QtGui.QKeyEvent(
        QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Delete, QtCore.Qt.KeyboardModifier.NoModifier
    )
    MainWindow.keyPressEvent(window, event)
    return window


@pytest.mark.usefixtures('qapp')
def test_delete_in_metadata_box_removes_tags():
    window = press_delete(metadata_box_has_focus=True)
    window.metadata_box.remove_selected_tags.assert_called_once_with()
    window.remove_selected_objects.assert_not_called()


@pytest.mark.usefixtures('qapp')
def test_delete_elsewhere_removes_files_and_albums():
    window = press_delete(metadata_box_has_focus=False)
    window.remove_selected_objects.assert_called_once_with()
    window.metadata_box.remove_selected_tags.assert_not_called()
