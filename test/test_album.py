# Picard, the next-generation MusicBrainz tagger
#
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


import os
from unittest.mock import (
    Mock,
)

from PyQt6 import QtGui

from test.picardtestcase import (
    PicardTestCase,
    load_test_json,
)

from picard.album import (
    Album,
    AlbumStatus,
)
from picard.file import File
from picard.metadata import Metadata
from picard.releasegroup import ReleaseGroup
from picard.session.session_exporter import SessionExporter
from picard.track import Track
from picard.workspace import workspace


class TrackTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.album = Album('123')

    def test_column(self):
        self.album.metadata['test'] = 'foo'
        self.assertEqual(self.album.column('test'), 'foo')
        self.assertEqual(self.album.column('unknown'), '')

    def test_finalize_loading_album_preserves_script_whitespace(self):
        # PICARD-3570: whitespace in tagging script output (e.g. join phrases
        # like " feat. ") must not be stripped when an album is loaded.
        self.set_config_values(
            setting={
                'enable_tagger_scripts': True,
                'list_of_scripts': [(0, 'test', True, '$setmulti(test,a ; b)')],
            }
        )
        track = Track('456')
        self.album._new_tracks = [track]
        self.album._new_metadata = Metadata()
        self.album._finalize_loading_album()
        self.assertEqual(track.metadata.getall('test'), ['a ', 'b'])
        self.assertEqual(self.album.metadata.getall('test'), ['a ', 'b'])

    def test_column_title(self):
        self.assertEqual(self.album.column('title'), '')
        self.album.metadata['album'] = 'Foo'
        self.assertEqual(self.album.column('title'), 'Foo')
        self.album.status = AlbumStatus.LOADING
        self.assertEqual(self.album.column('title'), "[loading album information]")
        self.album.status = AlbumStatus.ERROR
        self.assertEqual(self.album.column('title'), f"[could not load album {self.album.id}]")

    def test_title_text(self):
        self.assertEqual(self.album.title_text, '')
        self.album.metadata['album'] = 'Foo'
        self.assertEqual(self.album.title_text, 'Foo')
        self.album.tracks.append(Track('t1'))
        self.assertEqual(self.album.title_text, 'Foo')
        self.album.status = AlbumStatus.LOADING
        self.assertEqual(self.album.title_text, "[loading album information]")
        self.album.status = AlbumStatus.ERROR
        self.assertEqual(self.album.title_text, f"[could not load album {self.album.id}]")

    def test_column_title_with_tracks(self):
        self.album.metadata['album'] = 'Foo'
        self.assertEqual(self.album.column('title'), 'Foo')
        track1 = Track('t1')
        self.album.tracks.append(track1)
        self.assertEqual(self.album.column('title'), 'Foo‎ (0/1; 0 images)')
        track2 = Track('t2')
        self.album.tracks.append(track2)
        self.assertEqual(self.album.column('title'), 'Foo‎ (0/2; 0 images)')
        track2.metadata.images.append(Mock())
        self.album.update_metadata_images_from_children()
        self.assertEqual(self.album.column('title'), 'Foo‎ (0/2; 1 image)')
        file1 = File('somefile.opus')
        track2.files.append(file1)
        self.assertEqual(self.album.column('title'), 'Foo‎ (1/2; 1*; 1 image)')
        file1.state = File.State.NORMAL
        self.assertEqual(self.album.column('title'), 'Foo‎ (1/2; 1 image)')

    def test_column_title_rtl_suffix_displays_intact(self):
        def visual_order(text):
            layout = QtGui.QTextLayout(text, QtGui.QFont())
            layout.beginLayout()
            line = layout.createLine()
            line.setLineWidth(10000)
            layout.endLayout()
            positions = []
            for i, char in enumerate(text):
                x = min(line.cursorToX(i)[0], line.cursorToX(i + 1)[0])
                positions.append((x, char))
            return ''.join(char for _x, char in sorted(positions))

        suffix = '(0/2; 0 images)'
        self.album.metadata['album'] = '\u0627\u0644\u0639\u0631\u0628\u064a\u0629'
        self.album.tracks.extend([Track('t1'), Track('t2')])
        title = self.album.column('title')
        self.assertIn(suffix, visual_order(title))
        # Control: without the mark the suffix is scrambled for RTL titles
        self.assertNotIn(suffix, visual_order(title.replace('\u200e', '')))

    def test_column_length(self):
        self.assertEqual(self.album.column('~length'), '')
        self.album.metadata.length = 6000
        self.assertEqual(self.album.column('~length'), '0:06')

    def test_column_artist(self):
        self.album.metadata['artist'] = 'The Artist'
        self.album.metadata['albumartist'] = 'The Album Artist'
        self.assertEqual(self.album.column('artist'), 'The Album Artist')
        self.assertEqual(self.album.column('artist'), self.album.column('albumartist'))

    def test_column_tracknumber(self):
        self.album.metadata['tracknumber'] = '3'
        self.album.metadata['~totalalbumtracks'] = '42'
        self.assertEqual(self.album.column('tracknumber'), '42')
        self.assertEqual(self.album.column('tracknumber'), self.album.column('~totalalbumtracks'))

    def test_column_discnumber(self):
        self.album.metadata['discnumber'] = '3'
        self.album.metadata['totaldiscs'] = '42'
        self.assertEqual(self.album.column('discnumber'), '42')
        self.assertEqual(self.album.column('discnumber'), self.album.column('totaldiscs'))

    def test_column_coverart(self):
        image = Mock()
        image.dimensions_as_string.return_value = '100x100'
        self.album.metadata.images.append(image)
        self.assertEqual(self.album.column('covercount'), '1')
        self.assertEqual(self.album.column('coverdimensions'), '100x100')

    def test_release_node_cache_none(self):
        self.assertIsNone(self.album._release_node_cache)
        self.album._release_node_cache = None
        self.assertIsNone(self.album._release_node_cache)
        self.assertIsNone(self.album._release_node_cache_datahash)

    def test_release_node_cache_roundtrip(self):
        node = {
            'id': 'abc',
            'media': [{'tracks': [{'title': f'T{i}'} for i in range(12)]}],
            'artist-credit': [{'name': 'X', 'joinphrase': ''}],
        }
        self.album._release_node_cache = node
        self.assertEqual(self.album._release_node_cache, node)

    def test_release_node_cache_roundtrip_real_release(self):
        # Exact round-trip for a real MB release node (nested, Unicode, etc.).
        node = load_test_json('release.json')
        self.album._release_node_cache = node
        self.assertEqual(self.album._release_node_cache, node)

    def test_release_node_cache_is_backed_by_tempfile(self):
        node = {'media': [{'tracks': [{'title': 'Song'} for _unused in range(30)]}]}
        self.album._release_node_cache = node
        datahash = self.album._release_node_cache_datahash
        self.assertIsNotNone(datahash)
        self.assertTrue(os.path.exists(datahash.filename))

    def test_release_node_cache_missing_file_returns_none(self):
        # If the backing temp file disappears, the getter degrades to None
        # rather than raising.
        node = {'id': 'abc', 'media': []}
        self.album._release_node_cache = node
        os.unlink(self.album._release_node_cache_datahash.filename)
        self.assertIsNone(self.album._release_node_cache)

    def _album_with_edited_track(self):
        self.set_config_values(
            setting={
                'enable_tag_saving': False,
                'move_files': False,
                'rename_files': False,
                'session_include_mb_data': True,
            }
        )
        track = Track('456', self.album)
        track.metadata['title'] = 'Edited'
        self.album.tracks = [track]
        self.album.release_group = ReleaseGroup('789')
        self.album.loaded = True
        workspace().albums[self.album.id] = self.album

    def _exported_track_overrides(self):
        return SessionExporter().export_session(workspace())['album_track_overrides']

    def test_switch_release_version_does_not_export_old_track_overrides(self):
        """Tags of the old release's tracks must not be saved under the new MBID (PICARD-3675)."""
        self._album_with_edited_track()
        self.assertEqual({'123': {'456': {'title': ['Edited']}}}, self._exported_track_overrides())

        self.album.switch_release_version('abc')
        self.assertEqual(AlbumStatus.LOADING, self.album.status)
        self.assertEqual({}, self._exported_track_overrides())

        self.album._release_request_finished(None, Mock(), error=True)
        self.assertEqual(AlbumStatus.ERROR, self.album.status)
        self.assertEqual('abc', self.album.id)
        self.assertEqual({}, self._exported_track_overrides())

    def test_switch_release_version_while_loading_loads_new_release(self):
        """A pending load is aborted and the new release is requested instead."""
        self._album_with_edited_track()
        old_request, new_request = Mock(), Mock()
        self.tagger.mb_api.get_release_by_id.side_effect = [old_request, new_request]
        self.album.load(refresh=True)

        self.album.switch_release_version('abc')

        self.assertEqual([], self.album.tracks)
        self.tagger.webservice.abort_task.assert_any_call(old_request)
        self.assertEqual('abc', self.tagger.mb_api.get_release_by_id.call_args.args[0])
        self.assertIs(new_request, self.album._load_request)

    def test_failed_switch_during_refresh_does_not_export_old_track_overrides(self):
        """If the new release fails to load, the old tracks must not be saved under its MBID."""
        self._album_with_edited_track()
        self.album.load(refresh=True)
        self.album.switch_release_version('abc')

        self.album._release_request_finished(None, Mock(), error=True)

        self.assertEqual(AlbumStatus.ERROR, self.album.status)
        self.assertEqual({}, self._exported_track_overrides())

    def test_failed_refresh_keeps_track_overrides(self):
        """Edits still belong to the release if only refreshing it failed."""
        self._album_with_edited_track()
        self.album.load(refresh=True)
        self.album._release_request_finished(None, Mock(), error=True)
        self.assertEqual({'123': {'456': {'title': ['Edited']}}}, self._exported_track_overrides())
