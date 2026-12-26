#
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


"""Tests for the "Keep original cover art" action of the cover art box."""

from functools import partial
from unittest.mock import Mock

from test.picardtestcase import (
    PicardTestCase,
    create_image,
    subtest_cases,
)

from picard.album import Album
from picard.cluster import TempItemList
from picard.file import File
from picard.track import Track

from picard.ui.coverartbox import CoverArtBox


class KeepOriginalImagesTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tagger.acoustid_manager = Mock()
        self.tagger.isrc_submit_manager = Mock()
        self.set_config_values({'save_images_to_tags': True, 'clear_existing_tags': False})

    def _changed_file(self, name):
        file = File(name)
        file.state = File.State.NORMAL
        file.orig_metadata.images.append(create_image(b'orig', types=['front']))
        file.metadata.images.append(create_image(b'new', types=['front']))
        file.update(signal=False)
        self.assertEqual(File.State.CHANGED, file.state)
        return file

    def _keep_original(self, item, files):
        """Run the action and return the state in which each file's row was repainted."""
        repainted = {}
        ui_items = []  # Item.ui_item is only a weak reference

        def repaint(file, update_selection=True):
            # PICARD-1828: the selection must not be refreshed
            self.assertFalse(update_selection)
            if file.parent_item:
                # The rows of tracks also show their images
                self.assertEqual(file.orig_metadata.images, file.parent_item.metadata.images)
            repainted[file] = file.state

        for file in files:
            ui_item = Mock()
            ui_item.update.side_effect = partial(repaint, file)
            file.ui_item = ui_item
            ui_items.append(ui_item)
        CoverArtBox.keep_original_images(Mock(item=item))
        return repainted

    def _album(self):
        album = Album('album')
        album.tracks = [Track('track1', album), Track('track2', album)]
        files = []
        for track in album.tracks:
            file = self._changed_file(f'{track.id}.mp3')
            track.add_file(file)
            file.parent_item = track
            files.append(file)
        return album, files

    @subtest_cases('selected', ['file', 'multiple files', 'track'])
    def test_matched_files_are_repainted(self, selected):
        album, files = self._album()
        item, expected = {
            'file': (files[0], files[:1]),
            'multiple files': (TempItemList(items=files), files),
            'track': (album.tracks[0], files[:1]),
        }[selected]

        repainted = self._keep_original(item, files)

        self.assertEqual(dict.fromkeys(expected, File.State.NORMAL), repainted)

    def test_album_is_repainted_once_for_all_tracks(self):
        album, files = self._album()
        unmatched_file = self._changed_file('unmatched.mp3')
        album.unmatched_files.add_file(unmatched_file)
        ui_item = Mock()
        album.ui_item = ui_item

        repainted = self._keep_original(album, [*files, unmatched_file])

        self.assertEqual({unmatched_file: File.State.NORMAL}, repainted)
        self.assertEqual([File.State.NORMAL] * 2, [file.state for file in files])
        ui_item.update.assert_any_call(True, update_selection=False)

    def test_file_with_other_changes_stays_changed(self):
        file = self._changed_file('a.mp3')
        file.orig_metadata['title'] = 'old'
        file.metadata['title'] = 'new'

        repainted = self._keep_original(file, [file])

        self.assertEqual({file: File.State.CHANGED}, repainted)
