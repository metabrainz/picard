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
    subtest_cases,
)

from picard.album import (
    Album,
    AlbumStatus,
)
from picard.file import File
from picard.metadata import Metadata
from picard.track import Track


class AlbumTrackCountTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')

    def _load_album(self, *disc_counts):
        self.album = Album('123')
        self.album._new_metadata = Metadata({'totaldiscs': len(disc_counts), '~totalalbumtracks': sum(disc_counts)})
        self.album._new_tracks = []
        for disc, count in enumerate(disc_counts, 1):
            for number in range(1, count + 1):
                track = Track(f'{disc}-{number}', self.album)
                track.metadata.copy(self.album._new_metadata)
                track.metadata['discnumber'] = disc
                track.metadata['totaltracks'] = count
                self.album._new_tracks.append(track)
        self.album._finalize_loading_album()

    def _link_file(self, index, total):
        track = self.album.tracks[index]
        file = File(f'{index}-{len(track.files)}.flac')
        file.state = File.State.NORMAL
        if total is not None:
            file.orig_metadata['totaltracks'] = total
            file.metadata.copy(file.orig_metadata)
        track.add_file(file)
        return file

    def test_complete_release_can_have_mismatched_original_totals(self):
        # PICARD-3462: a scan can fill the standard release with files from a deluxe edition.
        self._load_album(12)
        for index in range(12):
            file = self._link_file(index, '15')
            self.assertEqual(file.orig_metadata['totaltracks'], '15')
            self.assertEqual(file.metadata['totaltracks'], '12')
        self.assertEqual(self.album.column('tracknumber'), '12')
        self.assertIs(self.album.track_count_matches(), False)
        self.assertTrue(self.album.is_complete())
        self.assertTrue(self.album.can_save)

    def test_incomplete_album_and_unmatched_files(self):
        self._load_album(12)
        extra = File('extra.flac')
        extra.state = File.State.NORMAL
        extra.orig_metadata['totaltracks'] = '15'
        self.album.unmatched_files.files.append(extra)
        self.assertIsNone(self.album.track_count_matches())
        self._link_file(0, ' 012 ')
        self.assertIs(self.album.track_count_matches(), True)
        self.assertFalse(self.album.is_complete())

    @subtest_cases('total', ['١٢', '१२'])
    def test_unicode_decimal_totals(self, total):
        self._load_album(12)
        self._link_file(0, total)
        self.assertIs(self.album.track_count_matches(), True)

    @subtest_cases('total', [None, '', '0', '-2', '+2', 'abc', '1/2', '1_2', '²', ['2', '3']])
    def test_unknown_totals(self, total):
        self._load_album(2)
        self._link_file(0, '2')
        self._link_file(1, total)
        self.assertIsNone(self.album.track_count_matches())

    def test_mismatch_takes_precedence_over_missing_total(self):
        self._load_album(2)
        self._link_file(0, None)
        self._link_file(1, '1')
        self.assertIs(self.album.track_count_matches(), False)
        self.album.tracks.reverse()
        self.assertIs(self.album.track_count_matches(), False)

    def test_multiple_files_on_one_track(self):
        self._load_album(1)
        self._link_file(0, '1')
        extra = self._link_file(0, '2')
        self.assertIs(self.album.track_count_matches(), False)
        self.album.tracks[0].remove_file(extra)
        self.assertIs(self.album.track_count_matches(), True)

    def test_single_disc_uses_matched_medium_before_scripts(self):
        self.set_config_values(
            setting={
                'enable_tagger_scripts': True,
                'list_of_scripts': [(0, 'renumber', True, '$set(~totalalbumtracks,99)$set(totaltracks,99)')],
            }
        )
        self._load_album(12)
        file = self._link_file(0, '12')
        self.assertEqual(self.album.metadata['~totalalbumtracks'], '99')
        self.assertEqual(file.metadata['totaltracks'], '99')
        self.assertIs(self.album.track_count_matches(), True)
        file.orig_metadata['totaltracks'] = '99'
        self.assertIs(self.album.track_count_matches(), False)

    def test_enhanced_cd_excludes_data_track_from_totaltracks(self):
        release = load_test_json('release.json')
        medium = release['media'][0]
        medium['data-tracks'] = [
            {'id': 'data-track', 'position': 11, 'number': '11', 'recording': {'id': 'data-recording'}}
        ]
        for track in medium['tracks'] + medium['data-tracks']:
            track['artist-credit'] = release['artist-credit']
            track['recording']['artist-credit'] = release['artist-credit']
        self.album = Album(release['id'])
        self.album.load()
        self.album._release_request_finished(release, None, False)
        file = self._link_file(0, '10')
        self.assertEqual(self.album.column('tracknumber'), '11')
        self.assertEqual(file.metadata['totaltracks'], '10')
        self.assertIs(self.album.track_count_matches(), True)
        file.orig_metadata['totaltracks'] = '11'
        self.assertIs(self.album.track_count_matches(), False)

    def test_multidisc_uses_matched_medium_before_scripts(self):
        self.set_config_values(
            setting={
                'enable_tagger_scripts': True,
                'list_of_scripts': [(0, 'flatten', True, '$set(totaldiscs,1)$set(totaltracks,7)')],
            }
        )
        self._load_album(4, 3)
        self._link_file(0, '4')
        file = self._link_file(4, '3')
        self.assertEqual(file.metadata['totaltracks'], '7')
        self.assertEqual(self.album.metadata['totaldiscs'], '1')
        self.assertIs(self.album.track_count_matches(), True)
        file.orig_metadata['totaltracks'] = '4'
        self.assertIs(self.album.track_count_matches(), False)

    @subtest_cases('total', ['', '0', 'invalid', ['4', '7']])
    def test_unknown_medium_total(self, total):
        self._load_album(4, 3)
        self._link_file(0, '4')
        file = self._link_file(4, '3')
        self.album.tracks[0].orig_metadata['totaltracks'] = total
        self.assertIsNone(self.album.track_count_matches())
        file.orig_metadata['totaltracks'] = '7'
        self.assertIs(self.album.track_count_matches(), False)

    def test_only_medium_total_is_required(self):
        self._load_album(1)
        self._link_file(0, '1')
        del self.album.metadata['~totalalbumtracks']
        del self.album.tracks[0].orig_metadata['totaldiscs']
        self.assertIs(self.album.track_count_matches(), True)

    def test_unavailable_release_or_count(self):
        self._load_album(1)
        self._link_file(0, '1')
        for status in (AlbumStatus.NONE, AlbumStatus.LOADING, AlbumStatus.ERROR):
            self.album.status = status
            self.assertIsNone(self.album.track_count_matches())
        self.album.status = AlbumStatus.LOADED
        del self.album.tracks[0].orig_metadata['totaltracks']
        self.assertIsNone(self.album.track_count_matches())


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
