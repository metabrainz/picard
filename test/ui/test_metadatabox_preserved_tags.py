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

"""The "Preserve Tags" entries of the metadata box context menu."""

from unittest.mock import (
    Mock,
    patch,
)

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
    sip,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.config import get_config
from picard.tagdiff import TagDiff

from picard.ui.metadatabox import MetadataBox


ADD = 'Add to "Preserve Tags" List'
REMOVE = 'Remove from "Preserve Tags" List'

TAGS = ('title', 'artist', 'album', 'genre')
READONLY_TAGS = ('~length', '~bitrate')


class MetadataBoxPreservedTagsMenuTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(persist={'show_changes_first': False})
        # The fake config has no change signal for the box to connect to
        object.__setattr__(get_config().setting, 'setting_changed', Mock())
        self.tagger.get_plugin_manager = Mock(return_value=None)

    def _make_box(self, preserved):
        self.set_config_values({'preserved_tags': preserved})
        with patch('picard.ui.metadatabox.tagger_instance', return_value=self.tagger):
            box = MetadataBox()
        # Delete it right away: a box left alive reacts to color changes in later tests
        self.addCleanup(sip.delete, box)

        tag_diff = TagDiff()
        tag_diff.objects = 1
        for tag in TAGS:
            tag_diff.add(tag, old=['old'], new=['new'])
        for tag in READONLY_TAGS:
            tag_diff.add(tag, old='1000', new='1000', removable=False, readonly=True)
        tag_diff.tag_names = list(TAGS + READONLY_TAGS)

        box.tag_diff = tag_diff
        box.objects = {Mock()}
        box.setRowCount(len(tag_diff.tag_names))
        for row, tag in enumerate(tag_diff.tag_names):
            box.setItem(row, MetadataBox.COLUMN_TAG, QtWidgets.QTableWidgetItem(tag))
        return box

    def _open_menu(self, preserved, selected):
        """Right-click the selected tags and return the actions of the context menu."""
        box = self._make_box(preserved)
        for tag in selected:
            box.item(box.tag_diff.tag_names.index(tag), MetadataBox.COLUMN_TAG).setSelected(True)

        menus = []
        event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, QtCore.QPoint(1, 1), QtCore.QPoint(1, 1))
        with patch.object(QtWidgets.QMenu, 'exec', lambda menu, *args: menus.append(menu)):
            box.contextMenuEvent(event)
        return menus[0].actions()

    def _preserve_actions(self, preserved, selected):
        return {
            action.text(): action for action in self._open_menu(preserved, selected) if action.text() in {ADD, REMOVE}
        }

    def test_several_unpreserved_tags_are_all_added(self):
        actions = self._preserve_actions(['genre'], ['title', 'artist', 'album'])

        self.assertEqual([ADD], list(actions))
        actions[ADD].trigger()

        self.assertEqual(['album', 'artist', 'genre', 'title'], get_config().setting['preserved_tags'])

    def test_several_preserved_tags_are_all_removed(self):
        actions = self._preserve_actions(['album', 'artist', 'title'], ['title', 'artist'])

        self.assertEqual([REMOVE], list(actions))
        actions[REMOVE].trigger()

        self.assertEqual(['album'], get_config().setting['preserved_tags'])

    @subtest_cases(
        "entry,expected",
        [
            (ADD, ['album', 'artist', 'genre', 'title']),
            (REMOVE, ['album']),
        ],
    )
    def test_mixed_selection_entries_change_only_the_tags_they_cover(self, entry, expected):
        actions = self._preserve_actions(['album', 'genre'], ['title', 'artist', 'genre'])

        self.assertEqual([ADD, REMOVE], list(actions))
        actions[entry].trigger()

        self.assertEqual(expected, get_config().setting['preserved_tags'])

    def test_readonly_tag_in_selection_is_never_added(self):
        actions = self._preserve_actions([], ['title', 'artist', '~length'])

        self.assertTrue(actions[ADD].isEnabled())
        actions[ADD].trigger()

        self.assertEqual(['artist', 'title'], get_config().setting['preserved_tags'])

    def test_readonly_tag_in_selection_is_never_removed(self):
        actions = self._preserve_actions(['title', '~length'], ['title', '~length'])

        self.assertTrue(actions[REMOVE].isEnabled())
        actions[REMOVE].trigger()

        self.assertEqual(['~length'], get_config().setting['preserved_tags'])

    @subtest_cases(
        "preserved,entry",
        [
            ([], ADD),
            (list(READONLY_TAGS), REMOVE),
        ],
    )
    def test_only_readonly_tags_give_a_disabled_entry(self, preserved, entry):
        actions = self._preserve_actions(preserved, READONLY_TAGS)

        self.assertEqual([entry], list(actions))
        self.assertFalse(actions[entry].isEnabled())

    @subtest_cases(
        "preserved,entry,saved_later,expected",
        [
            ([], ADD, ['genre'], ['artist', 'genre', 'title']),
            (['artist', 'title'], REMOVE, ['artist', 'genre', 'title'], ['genre']),
        ],
    )
    def test_entry_keeps_a_change_saved_while_the_menu_is_open(self, preserved, entry, saved_later, expected):
        actions = self._preserve_actions(preserved, ['title', 'artist'])
        self.set_config_values({'preserved_tags': saved_later})

        actions[entry].trigger()

        self.assertEqual(expected, get_config().setting['preserved_tags'])

    @subtest_cases(
        "preserved,tag,entry,enabled",
        [
            ([], 'title', ADD, True),
            (['title'], 'title', REMOVE, True),
            ([], '~length', ADD, False),
            (['~length'], '~length', REMOVE, False),
        ],
    )
    def test_single_tag_entry_follows_edit(self, preserved, tag, entry, enabled):
        actions = self._open_menu(preserved, [tag])

        self.assertEqual(["Edit…", entry], [action.text() for action in actions[:2]])
        self.assertEqual(enabled, actions[0].isEnabled())
        self.assertEqual(enabled, actions[1].isEnabled())
        self.assertNotIn(REMOVE if entry == ADD else ADD, [action.text() for action in actions])
