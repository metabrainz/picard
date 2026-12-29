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
from unittest.mock import (
    Mock,
    patch,
)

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


# Image name to cover art type, images with different names have different data
IMAGE_TYPES = {'front': 'front', 'medium': 'medium', 'other medium': 'medium', 'booklet': 'booklet'}


class KeepOriginalImagesTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tagger.acoustid_manager = Mock()
        self.tagger.isrc_submit_manager = Mock()
        self.set_config_values(
            {
                'save_images_to_tags': True,
                'embed_only_one_front_image': False,
                'clear_existing_tags': False,
                'load_image_behavior': 'replace',
            }
        )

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

    def _set_images(self, file, orig, new):
        for images, names in ((file.orig_metadata.images, orig), (file.metadata.images, new)):
            for name in names:
                images.append(create_image(name.encode(), types=[IMAGE_TYPES[name]], support_types=True))
            self.assertEqual(len(names), len(images))
        file.state = File.State.NORMAL
        file.update(signal=False)

    def _album_with_images(self, *changes):
        """Album with one track and file for each (original images, new images)."""
        album = Album('album')
        album.tracks = [Track(f'track{i}', album) for i in range(len(changes))]
        files = []
        for track, (orig, new) in zip(album.tracks, changes, strict=True):
            file = File(f'{track.id}.mp3')
            track.add_file(file)
            file.parent_item = track
            files.append(file)
            # Only set the images now, add_file replaces the new ones with those of the track
            self._set_images(file, orig, new)
            track.update_metadata_images()
        album.update_metadata_images()
        return album, files

    def _other_images_changed(self, item):
        return CoverArtBox._other_images_changed(Mock(item=item))

    @subtest_cases(
        'orig,new,expected',
        {
            'medium changed': (['front', 'medium'], ['front', 'other medium'], True),
            'medium added': (['front'], ['front', 'medium'], True),
            'medium removed': (['front', 'medium'], ['front'], True),
            'identical': (['front', 'medium'], ['front', 'medium'], False),
            'no original images': ([], ['front'], False),
            'no new images': (['front'], [], False),
        },
    )
    def test_offered_if_other_images_changed(self, orig, new, expected):
        album, files = self._album_with_images((orig, new))
        if not expected:
            # Give the file unsaved changes, so that only the images decide
            files[0].metadata['title'] = 'new'
            files[0].update(signal=False)
            self.assertEqual(File.State.CHANGED, files[0].state)
        for item in (files[0], TempItemList(items=files), album.tracks[0], album):
            with self.subTest(item=type(item).__name__):
                self.assertEqual(expected, self._other_images_changed(item))

    def test_not_offered_if_there_is_nothing_to_save(self):
        self.set_config_values({'embed_only_one_front_image': True})
        _album, files = self._album_with_images((['front'], ['front', 'medium']))

        self.assertEqual(File.State.NORMAL, files[0].state)
        self.assertFalse(self._other_images_changed(files[0]))

    def test_offered_if_files_swap_images(self):
        # The images of the album and of the selection stay equal, only those of the files differ
        album, files = self._album_with_images((['medium'], ['booklet']), (['booklet'], ['medium']))
        for item in (TempItemList(items=files), album):
            with self.subTest(item=type(item).__name__):
                self.assertEqual(item.orig_metadata.images, item.metadata.images)
                self.assertTrue(self._other_images_changed(item))

    def test_offered_if_only_an_unmatched_file_differs(self):
        album, files = self._album_with_images((['front'], ['front']))
        unmatched_file = File('unmatched.mp3')
        album.unmatched_files.add_file(unmatched_file)
        self._set_images(unmatched_file, ['front'], ['front', 'medium'])
        for item in (TempItemList(items=[*files, unmatched_file]), album):
            with self.subTest(item=type(item).__name__):
                self.assertTrue(self._other_images_changed(item))

    @subtest_cases(
        'orig_visible,other_changed,expected',
        {
            'original thumbnail shown': (True, False, True),
            'other images changed': (False, True, True),
            'neither': (False, False, False),
        },
    )
    def test_keep_original_menu_entry(self, orig_visible, other_changed, expected):
        box = Mock(item=None)
        box.orig_cover_art.isVisible.return_value = orig_visible
        box._other_images_changed.return_value = other_changed
        with (
            patch('picard.ui.coverartbox.QtGui') as qtgui,
            patch('picard.ui.coverartbox.QtWidgets'),
            patch('picard.ui.coverartbox.context_menu_global_pos'),
        ):
            CoverArtBox.contextMenuEvent(box, Mock())
        offered = any(call.args == ('Keep original cover art',) for call in qtgui.QAction.call_args_list)
        self.assertEqual(expected, offered)

    def test_not_offered_without_item(self):
        self.assertFalse(self._other_images_changed(None))
