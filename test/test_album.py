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
    patch,
)

from PyQt6 import (
    QtGui,
    QtWidgets,
)

from test.picardtestcase import (
    PicardTestCase,
    load_test_json,
)

from picard.album import (
    Album,
    AlbumStatus,
    NatAlbum,
)
from picard.file import File
from picard.metadata import Metadata
from picard.track import Track
from picard.util.imagelist import ImageList

from picard.ui.columns import Columns
from picard.ui.itemviews import (
    AlbumItem,
    AlbumTreeView,
    _field_column_key,
)
from picard.ui.itemviews.columns import create_common_columns
from picard.ui.itemviews.custom_columns import CustomColumn
from picard.ui.itemviews.custom_columns.utils import (
    parse_bitrate,
    parse_filesize,
)


class TrackTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.album = Album('123')

    def test_column(self):
        self.album.metadata['test'] = 'foo'
        self.assertEqual(self.album.column('test'), 'foo')
        self.assertEqual(self.album.column('unknown'), '')

    def test_column_aggregates_child_items(self):
        track1 = Track('t1')
        track1.metadata['composer'] = 'Bach'
        track2 = Track('t2')
        track2.metadata['composer'] = 'Bach'
        self.album.tracks.extend([track1, track2])

        # Same value across all child items shows that value
        self.assertEqual(self.album.column('composer'), 'Bach')
        # Unset on all child items stays empty
        self.assertEqual(self.album.column('lyricist'), '')

        # Partial value (only some child items set) stays empty
        track1.metadata['lyricist'] = 'Picander'
        self.assertEqual(self.album.column('lyricist'), '')

        # Multiple distinct values show the count
        track2.metadata['composer'] = 'Mozart'
        self.assertEqual(self.album.column('composer'), '2 values')

        # Unmatched files do not affect album column aggregation
        unmatched = File('unmatched.flac')
        unmatched.metadata['composer'] = 'Beethoven'
        self.album.unmatched_files.files.append(unmatched)
        self.assertEqual(self.album.column('composer'), '2 values')

        # Single-file track and album preserve ~bitrate / ~filesize formatting
        self.set_config_values(setting={'clear_existing_tags': False})
        file1 = File('a.flac')
        file1.orig_metadata['~bitrate'] = '320.0'
        file1.metadata['~bitrate'] = '320.0'
        file1.orig_metadata['~filesize'] = '5242880'
        file1.metadata['~filesize'] = '5242880'
        file2 = File('b.flac')
        file2.orig_metadata['~bitrate'] = '320.0'
        file2.metadata['~bitrate'] = '320.0'
        file2.orig_metadata['~filesize'] = '5242880'
        file2.metadata['~filesize'] = '5242880'
        track1.files.append(file1)
        track2.files.append(file2)
        self.assertEqual(track1.column('~bitrate'), '320 kbps')
        self.assertEqual(track1.column('~filesize'), '5 MiB')
        self.assertEqual(self.album.column('~bitrate'), '320 kbps')
        self.assertEqual(self.album.column('~filesize'), '5 MiB')

        # Multi-bitrate album shows '2 values' and does not sort as 2 kbps
        file2.orig_metadata['~bitrate'] = '192.0'
        file2.metadata['~bitrate'] = '192.0'
        self.assertEqual(self.album.column('~bitrate'), '2 values')

        with self.assertRaises(ValueError):
            parse_bitrate('2 values')
        bitrate_col = next(c for c in create_common_columns() if c.key == '~bitrate')
        self.assertLess(bitrate_col.sortkey(track1), bitrate_col.sortkey(self.album))

        # Batch columns_values matches individual column() calls
        batch = self.album.columns_values(['composer', 'lyricist', '~bitrate', '~filesize'])
        self.assertEqual(
            batch,
            {
                'composer': '2 values',
                'lyricist': '',
                '~bitrate': '2 values',
                '~filesize': '5 MiB',
            },
        )

        # Album-level metadata takes precedence over child aggregation
        self.album.metadata['composer'] = 'Various'
        self.assertEqual(self.album.column('composer'), 'Various')

    def test_column_nested_multifile_and_filesize_sorting(self):
        self.set_config_values(setting={'clear_existing_tags': False})
        tm1 = Track('tm1')
        f1a = File('1a.flac')
        f1a.metadata['composer'] = 'Bach'
        f1a.orig_metadata['~filesize'] = str(5 * 1024 * 1024)
        f1b = File('1b.flac')
        f1b.metadata['composer'] = 'Mozart'
        f1b.orig_metadata['~filesize'] = str(500 * 1024)
        tm1.files.extend([f1a, f1b])

        tm2 = Track('tm2')
        f2a = File('2a.flac')
        f2a.metadata['composer'] = 'Vivaldi'
        f2a.orig_metadata['~filesize'] = str(5 * 1024 * 1024)
        f2b = File('2b.flac')
        f2b.metadata['composer'] = 'Handel'
        f2b.orig_metadata['~filesize'] = str(5 * 1024 * 1024)
        tm2.files.extend([f2a, f2b])

        self.album.tracks.extend([tm1, tm2])
        # Never collide '2 values' + '2 values' into '2 values'
        self.assertEqual(self.album.column('composer'), '4 values')
        self.assertEqual(self.album.columns_values(['composer']), {'composer': '4 values'})

        # '3 values' + 'Bach' -> '3 values' (not '2 values')
        f2b.metadata['composer'] = 'Bach'
        self.assertEqual(self.album.column('composer'), '3 values')

        # Filesize sorting: 500 KiB < 5 MiB < '2 values'
        filesize_col = next(c for c in create_common_columns() if c.key == '~filesize')
        with self.assertRaises(ValueError):
            parse_filesize('2 values')
        self.assertLess(filesize_col.sortkey(f1b), filesize_col.sortkey(f1a))
        self.assertLess(filesize_col.sortkey(f1a), filesize_col.sortkey(self.album))

    def test_nat_album_skips_child_aggregation_and_field_column_filter(self):
        nat = NatAlbum()
        t = Track('nat1')
        t.metadata['composer'] = 'Bach'
        nat.tracks.append(t)
        self.assertEqual(nat.column('composer'), '')
        self.assertEqual(nat.columns_values(['composer']), {'composer': ''})

        cols = {c.key: c for c in create_common_columns()}
        self.assertEqual(_field_column_key(cols['composer']), 'composer')
        self.assertEqual(_field_column_key(cols['~bitrate']), '~bitrate')
        self.assertEqual(_field_column_key(cols['~filesize']), '~filesize')
        self.assertIsNone(_field_column_key(cols['~fingerprint']))

    def test_columns_values_cache_invalidates_on_mutations(self):
        self.set_config_values(setting={'clear_existing_tags': False})
        t1 = Track('t1')
        f1 = File('1.flac')
        f1.metadata['composer'] = 'Bach'
        f1.orig_metadata['~bitrate'] = '320.0'
        t1.files.append(f1)
        t2 = Track('t2')
        f2 = File('2.flac')
        f2.metadata['composer'] = 'Bach'
        f2.orig_metadata['~bitrate'] = '320.0'
        t2.files.append(f2)
        self.album.tracks.extend([t1, t2])

        keys = ['composer', '~bitrate']
        self.assertEqual(self.album.columns_values(keys), {'composer': 'Bach', '~bitrate': '320 kbps'})

        # Mutating child file metadata directly invalidates the cache
        f2.metadata['composer'] = 'Mozart'
        self.assertEqual(self.album.columns_values(keys), {'composer': '2 values', '~bitrate': '320 kbps'})

        # Mutating child orig_metadata invalidates the cache
        f2.orig_metadata['~bitrate'] = '192.0'
        self.assertEqual(self.album.columns_values(keys), {'composer': '2 values', '~bitrate': '2 values'})

        # Replacing track list invalidates the cache
        self.album.tracks.pop()
        self.assertEqual(self.album.columns_values(keys), {'composer': 'Bach', '~bitrate': '320 kbps'})

    def test_columns_values_cache_invalidates_on_metadata_update_and_images(self):
        t1 = Track('t1')
        f1 = File('1.flac')
        f1.metadata['composer'] = 'Bach'
        t1.files.append(f1)
        t2 = Track('t2')
        f2 = File('2.flac')
        f2.metadata['composer'] = 'Bach'
        t2.files.append(f2)
        self.album.tracks.extend([t1, t2])

        self.assertEqual(self.album.columns_values(['composer']), {'composer': 'Bach'})

        # Same-type Metadata.update(Metadata(...)) fast path must bump _version
        f2.metadata.update(Metadata({'composer': 'Mozart'}))
        self.assertEqual(self.album.columns_values(['composer']), {'composer': '2 values'})

        # Image changes (append, add_images, remove_images, replacing metadata.images)
        # must invalidate cached coverdimensions on Album
        img1 = Mock()
        img1.dimensions_as_string.return_value = '100x100'
        img2 = Mock()
        img2.dimensions_as_string.return_value = '200x200'

        f1.metadata.images.append(img1)
        f2.metadata.images.append(img1)
        self.assertEqual(self.album.columns_values(['coverdimensions']), {'coverdimensions': '100x100'})

        f2.metadata.images = ImageList()
        f2.metadata.add_images({img2})
        self.assertEqual(self.album.columns_values(['coverdimensions']), {'coverdimensions': '2 values'})

        f2.metadata.images = ImageList([img1])
        self.assertEqual(self.album.columns_values(['coverdimensions']), {'coverdimensions': '100x100'})

        f2.metadata.remove_images([], {img1})
        self.assertEqual(self.album.columns_values(['coverdimensions']), {'coverdimensions': ''})

    def test_columns_values_cache_invalidates_on_object_replacements_and_gc(self):
        import copy
        import gc
        import weakref

        self.set_config_values(setting={'clear_existing_tags': False})
        t1 = Track('t1')
        f1 = File('1.flac')
        f1.metadata['composer'] = 'Bach'
        t1.files.append(f1)

        t2 = Track('t2')
        f2 = File('2.flac')
        f2.metadata['composer'] = 'Mozart'
        t2.files.append(f2)
        self.album.tracks.extend([t1, t2])

        self.assertEqual(self.album.columns_values(['composer']), {'composer': '2 values'})

        # Replacing Track.files via pop() and item assignment must invalidate
        removed_file_ref = weakref.ref(f2)
        t2.files.pop()
        self.assertEqual(self.album.columns_values(['composer']), {'composer': ''})
        del f2
        gc.collect()
        self.assertIsNone(removed_file_ref())

        f2_new = File('2b.flac')
        f2_new.metadata['composer'] = 'Bach'
        t2.files.append(f2_new)
        self.assertEqual(self.album.columns_values(['composer']), {'composer': 'Bach'})

        f2_alt = File('2c.flac')
        f2_alt.metadata['composer'] = 'Mozart'
        t2.files[0] = f2_alt
        self.assertEqual(self.album.columns_values(['composer']), {'composer': '2 values'})

        # Replacing File.metadata and Track.metadata must invalidate
        alt_meta = Metadata({'composer': 'Bach'})
        f2_alt.metadata = alt_meta
        self.assertEqual(self.album.columns_values(['composer']), {'composer': 'Bach'})

        alt_tm = Metadata({'composer': 'Vivaldi'})
        t2.metadata = alt_tm
        self.assertEqual(self.album.columns_values(['composer']), {'composer': '2 values'})

        # Replacing metadata.images with a pre-existing ImageList (and copy.copy) must invalidate
        img1 = Mock()
        img1.dimensions_as_string.return_value = '100x100'
        img2 = Mock()
        img2.dimensions_as_string.return_value = '200x200'
        preexisting_il = ImageList([img2])
        copied_il = copy.copy(preexisting_il)
        self.assertNotEqual(copied_il._version, preexisting_il._version)

        f1.metadata.images.append(img1)
        f2_alt.metadata.images.append(img1)
        self.assertEqual(self.album.columns_values(['coverdimensions']), {'coverdimensions': '100x100'})
        f2_alt.metadata.images = preexisting_il
        self.assertEqual(self.album.columns_values(['coverdimensions']), {'coverdimensions': '2 values'})

        # Removed Track must be garbage-collected without another columns_values() call
        removed_track_ref = weakref.ref(t2)
        self.album.tracks.pop()
        del t2, f2_alt, f2_new
        gc.collect()
        self.assertIsNone(removed_track_ref())
        self.assertEqual(self.album.columns_values(['composer']), {'composer': 'Bach'})

    def test_add_album_handles_failing_custom_column_provider(self):
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        failing_provider = Mock()
        failing_provider.evaluate.side_effect = ValueError('boom')
        failing_col = CustomColumn('Failing', 'failing', provider=failing_provider)
        cols = Columns(list(create_common_columns()[:2]) + [failing_col], default_width=100)

        view = QtWidgets.QTreeWidget()
        view.columns = cols
        view.window = Mock()
        view.add_cluster = Mock()
        self.album.metadata['album'] = 'Test Album'
        with patch.object(AlbumItem, 'icon_cd', QtGui.QIcon(), create=True):
            AlbumTreeView.add_album(view, self.album)
        view.add_cluster.assert_called_once()
        self.assertIs(view.add_cluster.call_args.args[0], self.album.unmatched_files)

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
