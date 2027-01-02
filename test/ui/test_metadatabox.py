# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024 Laurent Monin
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


from unittest.mock import (
    MagicMock,
    Mock,
)

from PyQt6 import (
    QtWidgets,
    sip,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.browser.filelookup import FileLookup
from picard.config import get_config

from picard.ui.metadatabox import MetadataBox
from picard.ui.options.tags import TagsOptionsPage


class MetadataBoxFileLookupTest(PicardTestCase):
    def test_filelook_methods(self):
        """Test if methods listed in MetadataBox.LOOKUP_TAGS are valid FileLookup methods"""
        for method_as_string in MetadataBox.LOOKUP_TAGS.values():
            method = getattr(FileLookup, method_as_string, None)
            self.assertIsNotNone(method, f"No such FileLookup.{method_as_string}")
            self.assertTrue(callable(method), f"FileLookup.{method_as_string} is not callable")


class MetadataBoxColorsChangedTest(PicardTestCase):
    def test_on_colors_changed_refreshes_without_dropping_caches(self):
        """Changing interface colors must refresh the box so tag highlights update.

        Regression test: the metadata box did not react to interface color
        changes, so after changing e.g. the "Tag added" color and applying, the
        box kept showing the old color until the next selection change rebuilt
        it. It now refreshes on theme.colors_changed.
        """
        box = MetadataBox.__new__(MetadataBox)
        box.update = Mock()

        box._on_colors_changed()

        box.update.assert_called_once_with(drop_album_caches=False)


class MetadataBoxPreservedTagsTest(PicardTestCase):
    ADD = 'Add to "Preserve Tags" List'
    REMOVE = 'Remove from "Preserve Tags" List'

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.ui.metadatabox', 'picard.ui.options')
        self.tagger.get_plugin_manager = Mock(return_value=None)
        self.tagger.format_registry = MagicMock()
        self.set_config_values(persist={'show_changes_first': False})
        # The fake config has no change signal for the box to connect to
        object.__setattr__(get_config().setting, 'setting_changed', Mock())

    def _create_box(self):
        box = MetadataBox()
        # Delete it right away: a box left alive reacts to color changes in later tests
        self.addCleanup(sip.delete, box)
        box._tag_is_editable = Mock(return_value=True)
        return box

    def _save_in_options(self, preserved_tags):
        page = TagsOptionsPage()
        self.addCleanup(sip.delete, page)
        page.load()
        page.ui.preserved_tags.update(preserved_tags)
        page.save()

    def _preserve_action(self, box, tag):
        """Return the "Preserve Tags" entry of the context menu for a single selected tag."""
        menu = QtWidgets.QMenu(box)
        box._add_preserved_tags_actions(menu, [tag])
        actions = [action for action in menu.actions() if action.text() in {self.ADD, self.REMOVE}]
        self.assertEqual(1, len(actions))
        return actions[0]

    @subtest_cases(
        'before,saved_in_options,tag,entry,expected',
        {
            'add keeps a tag added in options': ([], ['genre'], 'title', ADD, ['genre', 'title']),
            'add keeps a tag removed in options out': (['genre'], [], 'title', ADD, ['title']),
            'remove keeps a tag added in options': (['title'], ['genre', 'title'], 'title', REMOVE, ['genre']),
            'entry follows a tag added in options': ([], ['title'], 'title', REMOVE, []),
            'entry follows a tag removed in options': (['title'], [], 'title', ADD, ['title']),
        },
    )
    def test_menu_uses_the_list_saved_in_options(self, before, saved_in_options, tag, entry, expected):
        """The menu must not work on the list as it was when the box was created."""
        self.set_config_values({'preserved_tags': before})
        box = self._create_box()
        self._save_in_options(saved_in_options)

        action = self._preserve_action(box, tag)
        self.assertEqual(entry, action.text())
        action.trigger()

        self.assertEqual(expected, get_config().setting['preserved_tags'])

    def test_trigger_uses_the_list_saved_after_the_menu_was_built(self):
        self.set_config_values({'preserved_tags': []})
        box = self._create_box()
        action = self._preserve_action(box, 'title')
        self._save_in_options(['genre'])

        action.trigger()

        self.assertEqual(['genre', 'title'], get_config().setting['preserved_tags'])
