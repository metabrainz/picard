# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019 Zenara Daley
# Copyright (C) 2019-2021, 2023-2026 Philipp Wolfer
# Copyright (C) 2019-2022, 2025-2026 Laurent Monin
# Copyright (C) 2020 raingloom
# Copyright (C) 2021 Sophist-UK
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024 Suryansh Shakya
# Copyright (C) 2024 Yohay
# Copyright (C) 2024 YohayAiTe
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2026 metaisfacil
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


import io
import os.path
import struct
from types import MappingProxyType
from unittest.mock import patch

import mutagen
import mutagen.id3

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard import config
from picard.file import File
from picard.formats import id3
from picard.metadata import Metadata

from .common import (
    CommonTests,
    load_metadata,
    load_raw,
    save_and_load_metadata,
    save_metadata,
    save_raw,
    skipUnlessTestfile,
)
from .coverart import CommonCoverArtTests


# Tags MusicBrainz commonly sets with several values (PICARD-3621)
MULTI_VALUE_TAGS = MappingProxyType(
    {
        'artists': ['Artist 1', 'Artist 2'],
        'musicbrainz_artistid': [
            '00000000-0000-0000-0000-000000000001',
            '00000000-0000-0000-0000-000000000002',
        ],
        'musicbrainz_albumartistid': [
            '00000000-0000-0000-0000-000000000001',
            '00000000-0000-0000-0000-000000000002',
        ],
        'releasetype': ['album', 'soundtrack'],
    }
)


# prevent unittest to run tests in those classes
class CommonId3Tests:
    class Id3TestCase(CommonTests.TagFormatsTestCase):
        supports_ratings: bool

        def setup_tags(self):
            # Note: in ID3v23, the original date can only be stored as a year.
            super().setup_tags()
            self.set_tags({'originaldate': '1980'})
            self.unsupported_tags['r128_album_gain'] = '-2857'
            self.unsupported_tags['r128_track_gain'] = '-2857'

        @skipUnlessTestfile
        def test_id3_freeform_delete(self):
            metadata = Metadata(self.tags)
            metadata['Foo'] = 'Foo'
            original_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            del metadata['Foo']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertIn('Foo', original_metadata)
            self.assertNotIn('Foo', new_metadata)

        @skipUnlessTestfile
        def test_id3_ufid_delete(self):
            metadata = Metadata(self.tags)
            metadata['musicbrainz_recordingid'] = "Foo"
            original_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            del metadata['musicbrainz_recordingid']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertIn('musicbrainz_recordingid', original_metadata)
            self.assertNotIn('musicbrainz_recordingid', new_metadata)

        @skipUnlessTestfile
        def test_id3_multiple_freeform_delete(self):
            metadata = Metadata(self.tags)
            metadata['Foo'] = 'Foo'
            metadata['Bar'] = 'Foo'
            metadata['FooBar'] = 'Foo'
            original_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            del metadata['Foo']
            del metadata['Bar']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertIn('Foo', original_metadata)
            self.assertIn('Bar', original_metadata)
            self.assertIn('FooBar', original_metadata)
            self.assertNotIn('Foo', new_metadata)
            self.assertNotIn('Bar', new_metadata)
            self.assertIn('FooBar', new_metadata)

        @skipUnlessTestfile
        def test_id3_rename_freetext_delete(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.TXXX(desc='Work', text='foo'))
            save_raw(self.filename, tags)
            raw_metadata = load_raw(self.filename)
            self.assertIn('TXXX:Work', raw_metadata)

            metadata = Metadata()
            metadata.delete('work')
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('work', new_metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('TXXX:Work', raw_metadata)
            self.assertNotIn('TXXX:WORK', raw_metadata)

        @skipUnlessTestfile
        def test_id3_freetext_ci_delete(self):
            # No matter which of the names below gets deleted it always
            # should remove all of them
            tag_name_variants = [
                'replaygain_album_gain',
                'REPLAYGAIN_ALBUM_GAIN',
                'Replaygain_Album_Gain',
            ]

            for tag_in_test in tag_name_variants:
                with self.subTest(deleted_tag=tag_in_test):
                    tags = mutagen.id3.ID3Tags()
                    for tag in tag_name_variants:
                        tags.add(mutagen.id3.TXXX(desc=tag, text='foo'))
                    save_raw(self.filename, tags)
                    raw_metadata = load_raw(self.filename)
                    for tag in tag_name_variants:
                        self.assertIn('TXXX:' + tag, raw_metadata)

                    metadata = Metadata()
                    metadata.delete(tag_in_test)
                    save_metadata(self.format_registry, self.filename, metadata)
                    raw_metadata = load_raw(self.filename)
                    for tag in tag_name_variants:
                        self.assertNotIn('TXXX:' + tag, raw_metadata)

        @skipUnlessTestfile
        def test_id3_metadata_tofn(self):
            metadata = Metadata(self.tags)
            metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertIn('originalfilename', metadata)
            self.assertEqual(metadata['originalfilename'], "Foo")

        @skipUnlessTestfile
        def test_performer_duplication(self):
            config.setting['write_id3v23'] = True
            metadata = Metadata(
                {
                    'album': 'Foo',
                    'artist': 'Foo',
                    'performer:piano': 'Foo',
                    'title': 'Foo',
                }
            )
            original_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, original_metadata)

            self.assertEqual(len(new_metadata['performer:piano']), len(original_metadata['performer:piano']))

        @skipUnlessTestfile
        def test_performer_no_role_tmcl(self):
            metadata = Metadata(
                {
                    'performer': 'Performer',
                    'performer:piano': 'Performer Piano',
                }
            )
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertIn(['piano', 'Performer Piano'], raw_metadata['TMCL'].people)
            self.assertIn(['performer', 'Performer'], raw_metadata['TMCL'].people)
            self.assertNotIn('TXXX:performer', raw_metadata)

        @skipUnlessTestfile
        def test_performer_no_role_tipl(self):
            config.setting['write_id3v23'] = True
            metadata = Metadata(
                {
                    'performer': 'Performer',
                    'performer:piano': 'Performer Piano',
                }
            )
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertIn(['piano', 'Performer Piano'], raw_metadata['TIPL'].people)
            self.assertIn(['performer', 'Performer'], raw_metadata['TIPL'].people)
            self.assertNotIn('TXXX:performer', raw_metadata)

        @skipUnlessTestfile
        def test_comment_delete(self):
            metadata = Metadata(self.tags)
            metadata['comment::bar'] = 'Foo'
            metadata['comment:XXX:withlang'] = 'Foo'
            original_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            del metadata['comment::bar']
            del metadata['comment:XXX:withlang']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertIn('comment', original_metadata)
            self.assertIn('comment::bar', original_metadata)
            self.assertIn('comment:XXX:withlang', original_metadata)
            self.assertIn('comment', new_metadata)
            self.assertNotIn('comment::bar', new_metadata)
            self.assertNotIn('comment:XXX:withlang', new_metadata)

        def _add_raw_frames(self, *frames):
            raw_metadata = load_raw(self.filename)
            if raw_metadata.tags is None:
                raw_metadata.add_tags()
            for frame in frames:
                raw_metadata.tags.add(frame)
            raw_metadata.save()

        @skipUnlessTestfile
        def test_comment_delete_default_language_any_case(self):
            # 'ENG' loads as the default language, so deleting the
            # tag must remove the frame as well.
            self._add_raw_frames(
                mutagen.id3.COMM(encoding=3, lang='ENG', desc='', text=['Foo']),
                mutagen.id3.COMM(encoding=3, lang='Eng', desc='MusicMatch_Preference', text=['Bar']),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(metadata['comment'], 'Foo')
            self.assertEqual(metadata['comment::MusicMatch_Preference'], 'Bar')
            del metadata['comment']
            del metadata['comment::MusicMatch_Preference']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertNotIn('comment', new_metadata)
            self.assertNotIn('comment::MusicMatch_Preference', new_metadata)
            self.assertEqual(load_raw(self.filename).tags.getall('COMM'), [])

        @skipUnlessTestfile
        def test_comment_edit_default_language_any_case(self):
            # changing the value must replace the 'ENG' frame,
            # not add a second 'eng' frame.
            self._add_raw_frames(mutagen.id3.COMM(encoding=3, lang='ENG', desc='foo', text=['old']))
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['comment::foo'] = 'new'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('comment::foo'), ['new'])

        @skipUnlessTestfile
        def test_comment_delete_other_language_keeps_case(self):
            # Only the default language matches in any case.
            self._add_raw_frames(
                mutagen.id3.COMM(encoding=3, lang='SPA', desc='', text=['upper']),
                mutagen.id3.COMM(encoding=3, lang='spa', desc='', text=['lower']),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            del metadata['comment:SPA']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertNotIn('comment:SPA', new_metadata)
            self.assertEqual(new_metadata['comment:spa'], 'lower')

        @skipUnlessTestfile
        def test_lyrics_delete_default_language_any_case(self):
            # lyrics in 'XXX' load as the default language.
            self._add_raw_frames(
                mutagen.id3.USLT(encoding=3, lang='XXX', desc='', text='Lyrics'),
                mutagen.id3.USLT(encoding=3, lang='Xxx', desc='foo', text='More lyrics'),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(metadata['lyrics'], 'Lyrics')
            self.assertEqual(metadata['lyrics::foo'], 'More lyrics')
            del metadata['lyrics']
            del metadata['lyrics::foo']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertNotIn('lyrics', new_metadata)
            self.assertNotIn('lyrics::foo', new_metadata)
            self.assertEqual(load_raw(self.filename).tags.getall('USLT'), [])

        @skipUnlessTestfile
        def test_lyrics_edit_default_language_any_case(self):
            self._add_raw_frames(mutagen.id3.USLT(encoding=3, lang='XXX', desc='foo', text='old'))
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['lyrics::foo'] = 'new'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('lyrics::foo'), ['new'])
            self.assertEqual(len(load_raw(self.filename).tags.getall('USLT')), 1)

        @skipUnlessTestfile
        def test_comment_edit_default_language_any_case_plain_tag(self):
            # the plain 'comment' tag must replace the 'ENG' frame.
            self._add_raw_frames(mutagen.id3.COMM(encoding=3, lang='ENG', desc='', text=['old']))
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['comment'] = 'new'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('comment'), ['new'])
            self.assertEqual(len(load_raw(self.filename).tags.getall('COMM')), 1)

        @skipUnlessTestfile
        def test_lyrics_edit_default_language_any_case_plain_tag(self):
            # the plain 'lyrics' tag must replace the 'XXX' frame.
            self._add_raw_frames(mutagen.id3.USLT(encoding=3, lang='XXX', desc='', text='old'))
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['lyrics'] = 'new'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('lyrics'), ['new'])
            self.assertEqual(len(load_raw(self.filename).tags.getall('USLT')), 1)

        @skipUnlessTestfile
        def test_lyrics_delete_other_language_keeps_case(self):
            self._add_raw_frames(
                mutagen.id3.USLT(encoding=3, lang='SPA', desc='', text='upper'),
                mutagen.id3.USLT(encoding=3, lang='spa', desc='', text='lower'),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            del metadata['lyrics:SPA']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertNotIn('lyrics:SPA', new_metadata)
            self.assertEqual(new_metadata['lyrics:spa'], 'lower')

        @skipUnlessTestfile
        def test_syncedlyrics_delete_default_language_any_case(self):
            self._add_raw_frames(
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=[('foo', 0)]),
                mutagen.id3.SYLT(encoding=3, lang='Xxx', format=2, type=1, desc='bar', text=[('foo', 0)]),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertIn('syncedlyrics', metadata)
            self.assertIn('syncedlyrics::bar', metadata)
            del metadata['syncedlyrics']
            del metadata['syncedlyrics::bar']
            save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(load_raw(self.filename).tags.getall('SYLT'), [])

        @skipUnlessTestfile
        def test_syncedlyrics_edit_default_language_any_case(self):
            self._add_raw_frames(mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=[('old', 0)]))
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['syncedlyrics'] = '[00:00.000]<00:00.000>new'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(len(new_metadata.getall('syncedlyrics')), 1)
            self.assertIn('new', new_metadata['syncedlyrics'])
            self.assertEqual(len(load_raw(self.filename).tags.getall('SYLT')), 1)

        @skipUnlessTestfile
        def test_syncedlyrics_delete_keeps_other_sylt_types(self):
            # Only SYLT frames of type 1 (lyrics) are managed by Picard.
            self._add_raw_frames(
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=[('foo', 0)]),
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=2, desc='other', text=[('foo', 0)]),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            del metadata['syncedlyrics']
            save_and_load_metadata(self.format_registry, self.filename, metadata)

            frames = load_raw(self.filename).tags.getall('SYLT')
            self.assertEqual([f.desc for f in frames], ['other'])

        @skipUnlessTestfile
        def test_default_language_case_preserved_on_save(self):
            # Saving unchanged tags must not rewrite the language of the frames.
            self._add_raw_frames(
                mutagen.id3.COMM(encoding=3, lang='ENG', desc='foo', text=['comment']),
                mutagen.id3.USLT(encoding=3, lang='XXX', desc='foo', text='lyrics'),
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='foo', text=[('sync', 0)]),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            save_and_load_metadata(self.format_registry, self.filename, metadata)

            tags = load_raw(self.filename).tags
            self.assertEqual([f.lang for f in tags.getall('COMM')], ['ENG'])
            self.assertEqual([f.lang for f in tags.getall('USLT')], ['XXX'])
            self.assertEqual([f.lang for f in tags.getall('SYLT')], ['XXX'])

        @skipUnlessTestfile
        def test_default_language_case_preserved_on_edit(self):
            self._add_raw_frames(
                mutagen.id3.COMM(encoding=3, lang='ENG', desc='foo', text=['old']),
                mutagen.id3.USLT(encoding=3, lang='XXX', desc='foo', text='old'),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['comment::foo'] = 'new'
            metadata['lyrics::foo'] = 'new'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata['comment::foo'], 'new')
            self.assertEqual(new_metadata['lyrics::foo'], 'new')
            tags = load_raw(self.filename).tags
            self.assertEqual([f.lang for f in tags.getall('COMM')], ['ENG'])
            self.assertEqual([f.lang for f in tags.getall('USLT')], ['XXX'])

        @skipUnlessTestfile
        def test_default_language_case_variants_keep_all_values(self):
            # Frames differing only in the case of the default language load as
            # several values of the same tag. None of them must get lost on save.
            self._add_raw_frames(
                mutagen.id3.COMM(encoding=3, lang='ENG', desc='', text=['comment 1']),
                mutagen.id3.COMM(encoding=3, lang='eng', desc='', text=['comment 2']),
                mutagen.id3.USLT(encoding=3, lang='XXX', desc='', text='lyrics 1'),
                mutagen.id3.USLT(encoding=3, lang='xxx', desc='', text='lyrics 2'),
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=[('sync 1', 0)]),
                mutagen.id3.SYLT(encoding=3, lang='xxx', format=2, type=1, desc='', text=[('sync 2', 0)]),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(len(metadata.getall('comment')), 2)
            self.assertEqual(len(metadata.getall('lyrics')), 2)
            self.assertEqual(len(metadata.getall('syncedlyrics')), 2)
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('comment'), metadata.getall('comment'))
            self.assertEqual(new_metadata.getall('lyrics'), metadata.getall('lyrics'))
            self.assertEqual(new_metadata.getall('syncedlyrics'), metadata.getall('syncedlyrics'))

        @skipUnlessTestfile
        def test_default_language_more_values_than_frames(self):
            # Values without a frame to replace use the language of the tag.
            self._add_raw_frames(
                mutagen.id3.USLT(encoding=3, lang='XXX', desc='', text='lyrics 1'),
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=[('sync 1', 0)]),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['lyrics'] = ['lyrics 1', 'lyrics 2']
            metadata['syncedlyrics'] = ['[00:00.000]sync 1', '[00:01.000]sync 2']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('lyrics'), ['lyrics 1', 'lyrics 2'])
            self.assertEqual(len(new_metadata.getall('syncedlyrics')), 2)
            tags = load_raw(self.filename).tags
            self.assertEqual([f.lang for f in tags.getall('USLT')], ['XXX', 'xxx'])
            self.assertEqual([f.lang for f in tags.getall('SYLT')], ['XXX', 'xxx'])

        @skipUnlessTestfile
        def test_default_language_fewer_values_than_frames(self):
            # Frames left without a value are removed.
            self._add_raw_frames(
                mutagen.id3.USLT(encoding=3, lang='XXX', desc='', text='lyrics 1'),
                mutagen.id3.USLT(encoding=3, lang='xxx', desc='', text='lyrics 2'),
                mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=[('sync 1', 0)]),
                mutagen.id3.SYLT(encoding=3, lang='xxx', format=2, type=1, desc='', text=[('sync 2', 0)]),
            )
            metadata = load_metadata(self.format_registry, self.filename)
            metadata['lyrics'] = 'only lyrics'
            metadata['syncedlyrics'] = '[00:00.000]only sync'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(new_metadata.getall('lyrics'), ['only lyrics'])
            self.assertEqual(len(new_metadata.getall('syncedlyrics')), 1)
            tags = load_raw(self.filename).tags
            self.assertEqual([f.lang for f in tags.getall('USLT')], ['XXX'])
            self.assertEqual([f.lang for f in tags.getall('SYLT')], ['XXX'])

        @skipUnlessTestfile
        def test_id3v23_simple_tags(self):
            config.setting['write_id3v23'] = True
            metadata = Metadata(self.tags)
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            for key, value in self.tags.items():
                with self.subTest(tag=key):
                    self.assertEqual(loaded_metadata[key], value, '%s: %r != %r' % (key, loaded_metadata[key], value))

        @property
        def itunes_grouping_metadata(self):
            metadata = Metadata()
            metadata['grouping'] = 'The Grouping'
            metadata['work'] = 'The Work'
            return metadata

        @skipUnlessTestfile
        def test_standard_grouping(self):
            metadata = self.itunes_grouping_metadata

            config.setting['itunes_compatible_grouping'] = False
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(loaded_metadata['grouping'], metadata['grouping'])
            self.assertEqual(loaded_metadata['work'], metadata['work'])

        @skipUnlessTestfile
        def test_itunes_compatible_grouping(self):
            metadata = self.itunes_grouping_metadata

            config.setting['itunes_compatible_grouping'] = True
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

            self.assertEqual(loaded_metadata['grouping'], metadata['grouping'])
            self.assertEqual(loaded_metadata['work'], metadata['work'])

        @skipUnlessTestfile
        def test_always_read_grp1(self):
            metadata = self.itunes_grouping_metadata

            config.setting['itunes_compatible_grouping'] = True
            save_metadata(self.format_registry, self.filename, metadata)
            config.setting['itunes_compatible_grouping'] = False
            loaded_metadata = load_metadata(self.format_registry, self.filename)

            self.assertIn(metadata['grouping'], loaded_metadata['grouping'])
            self.assertIn(metadata['work'], loaded_metadata['grouping'])
            self.assertEqual(loaded_metadata['work'], '')

        @skipUnlessTestfile
        def test_delete_grouping(self):
            config.setting['itunes_compatible_grouping'] = False
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.GRP1(encoding=id3.Id3Encoding.UTF8, text=('Foo')))
            tags.add(mutagen.id3.TIT1(encoding=id3.Id3Encoding.UTF8, text=('Bar')))
            save_raw(self.filename, tags)
            metadata = Metadata()
            metadata.delete('grouping')
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('TIT1', raw_metadata)
            self.assertEqual(['Foo'], raw_metadata['GRP1'].text)

        @skipUnlessTestfile
        def test_delete_grouping_itunes_compatible(self):
            config.setting['itunes_compatible_grouping'] = True
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.GRP1(encoding=id3.Id3Encoding.UTF8, text=('Foo')))
            tags.add(mutagen.id3.TIT1(encoding=id3.Id3Encoding.UTF8, text=('Bar')))
            save_raw(self.filename, tags)
            metadata = Metadata()
            metadata.delete('grouping')
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('GRP1', raw_metadata)
            self.assertEqual(['Bar'], raw_metadata['TIT1'].text)

        @skipUnlessTestfile
        def test_always_read_txxx_work(self):
            metadata = self.itunes_grouping_metadata

            config.setting['itunes_compatible_grouping'] = False
            save_metadata(self.format_registry, self.filename, metadata)
            config.setting['itunes_compatible_grouping'] = True
            loaded_metadata = load_metadata(self.format_registry, self.filename)

            self.assertIn(metadata['grouping'], loaded_metadata['work'])
            self.assertIn(metadata['work'], loaded_metadata['work'])
            self.assertEqual(loaded_metadata['grouping'], '')

        @skipUnlessTestfile
        def test_save_itunnorm_tag(self):
            config.setting['clear_existing_tags'] = True
            iTunNORM = '00001E86 00001E86 0000A2A3 0000A2A3 000006A6 000006A6 000078FA 000078FA 00000211 00000211'
            metadata = Metadata()
            metadata['comment::iTunNORM'] = iTunNORM
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(new_metadata['comment::iTunNORM'], iTunNORM)

        @skipUnlessTestfile
        def test_delete_itun_tags(self):
            metadata = Metadata()
            metadata['comment::iTunNORM'] = (
                '00001E86 00001E86 0000A2A3 0000A2A3 000006A6 000006A6 000078FA 000078FA 00000211 00000211'
            )
            metadata['comment::iTunPGAP'] = '1'
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertIn('comment::iTunNORM', new_metadata)
            self.assertIn('comment::iTunPGAP', new_metadata)
            del metadata['comment::iTunNORM']
            del metadata['comment::iTunPGAP']
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('comment::iTunNORM', new_metadata)
            self.assertNotIn('comment::iTunPGAP', new_metadata)

        @skipUnlessTestfile
        def test_itunes_cddb_1_comm_frame(self):
            """Test that iTunes_CDDB_1 tag is correctly loaded from and saved to COMM frames."""
            config.setting['clear_existing_tags'] = True
            cddb_value = '62038207+67542+7+150+30720+46665+64227+64527+64827+65140'

            # Create a COMM frame with iTunes_CDDB_1 descriptor
            tags = mutagen.id3.ID3Tags()
            tags.add(
                mutagen.id3.COMM(encoding=id3.Id3Encoding.LATIN1, lang='eng', desc='iTunes_CDDB_1', text=[cddb_value])
            )
            save_raw(self.filename, tags)

            # Load and verify the metadata
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(loaded_metadata['itunes_cddb_1'], cddb_value)

            # Ensure it's not loaded as a comment tag
            self.assertNotIn('comment::iTunes_CDDB_1', loaded_metadata)

            # Now verify that saving the tag keeps it in COMM frame
            new_metadata = save_and_load_metadata(self.format_registry, self.filename, loaded_metadata)
            self.assertEqual(new_metadata['itunes_cddb_1'], cddb_value)

            # Verify it's stored as COMM, not TXXX
            raw_metadata = load_raw(self.filename)
            self.assertIn('COMM:iTunes_CDDB_1:eng', raw_metadata)
            self.assertNotIn('TXXX:iTunes_CDDB_1', raw_metadata)

        def test_rename_txxx_tags(self):
            file_path = os.path.join('test', 'data', 'test-id3-rename-tags.mp3')
            filename = self.copy_file_tmp(file_path, '.mp3')
            raw_metadata = load_raw(filename)
            self.assertIn('TXXX:Artists', raw_metadata)
            self.assertNotIn('TXXX:ARTISTS', raw_metadata)
            self.assertIn('TXXX:Work', raw_metadata)
            self.assertNotIn('TXXX:WORK', raw_metadata)
            metadata = load_metadata(self.format_registry, filename)
            self.assertEqual(metadata['artists'], 'Artist1; Artist2')
            self.assertNotIn('Artists', metadata)
            self.assertEqual(metadata['work'], 'The Work')
            self.assertNotIn('Work', metadata)
            save_metadata(self.format_registry, filename, metadata)
            raw_metadata = load_raw(filename)
            self.assertNotIn('TXXX:Artists', raw_metadata)
            self.assertIn('TXXX:ARTISTS', raw_metadata)
            self.assertNotIn('TXXX:Work', raw_metadata)
            self.assertIn('TXXX:WORK', raw_metadata)

        @skipUnlessTestfile
        def test_albumartists_txxx(self):
            metadata = Metadata({'albumartists': ['Artist1', 'Artist2']})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(loaded_metadata.getall('albumartists'), ['Artist1', 'Artist2'])
            raw_metadata = load_raw(self.filename)
            self.assertIn('TXXX:ALBUMARTISTS', raw_metadata)

        @skipUnlessTestfile
        def test_remove_invalid_link_frame_v23(self):
            # PICARD-2750: a LINK frame without a valid frame ID can't be
            # converted to ID3v2.3, so it is removed with a warning naming the file.
            config.setting['write_id3v23'] = True
            # mutagen refuses to create such a frame, so parse it from a raw tag
            link = b'LINK' + struct.pack('>I', 30) + b'\x00\x00' + b'\x00http://archive.org/details/x\x00'
            raw_tag = b'ID3\x04\x00\x00' + bytes([0, 0, 0, len(link)]) + link
            invalid_link = mutagen.id3.ID3(fileobj=io.BytesIO(raw_tag)).getall('LINK')[0]
            self._add_raw_frames(invalid_link)
            metadata = Metadata(self.tags)
            with self.assertLogs('main', level='WARNING') as logs:
                save_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(len(logs.output), 1)
            self.assertIn(repr(self.filename), logs.output[0])
            raw_metadata = load_raw(self.filename)
            self.assertEqual(raw_metadata.tags.version[:2], (2, 3))
            self.assertEqual(raw_metadata.tags.getall('LINK'), [])

        def test_preserve_unchanged_tags_v23(self):
            config.setting['write_id3v23'] = True
            self.test_preserve_unchanged_tags()

        # PICARD-3621: with write_id3v23 on, a multi-value tag read from an ID3v2.4 file
        # must not mark the file as changed. The metadata box already shows no difference.
        @skipUnlessTestfile
        @subtest_cases(
            'join_with,tags',
            {
                'joined with "/"': ('/', MULTI_VALUE_TAGS),
                'joined with "; "': ('; ', MULTI_VALUE_TAGS),
                'value contains separator': ('/', {**MULTI_VALUE_TAGS, 'artists': ['AC/DC', 'Artist 2']}),
            },
        )
        def test_id3v23_unchanged_multi_value_tags_after_reload(self, join_with, tags):
            filename = self.copy_of_original_testfile()
            self.set_config_values({'write_id3v23': False})
            save_metadata(self.format_registry, filename, Metadata(tags))

            self.set_config_values({'write_id3v23': True, 'id3v23_join_with': join_with})
            file = self.format(filename)
            file._copy_loaded_metadata(file._load(filename))
            file.state = File.State.NORMAL
            file.update(signal=False)

            self.assertEqual(File.State.NORMAL, file.state)

        # PICARD-3621: ID3v2.3 keeps only the year of originaldate, and of a date shorter
        # than YYYY-MM-DD. A date that only differs by that must not mark the file as changed.
        @skipUnlessTestfile
        @subtest_cases(
            'tags',
            {
                'full originaldate': {'originaldate': '2020-05-06'},
                'partial date': {'date': '2020-05'},
                'full date': {'date': '2020-05-06'},
            },
        )
        def test_id3v23_unchanged_dates_after_reload(self, tags):
            filename = self.copy_of_original_testfile()
            self.set_config_values({'write_id3v23': False})
            save_metadata(self.format_registry, filename, Metadata(tags))

            self.set_config_values({'write_id3v23': True})
            file = self.format(filename)
            file._copy_loaded_metadata(file._load(filename))
            file.state = File.State.NORMAL
            file.update(signal=False)

            self.assertEqual(File.State.NORMAL, file.state)

        # Guards against over-suppression: a real edit must still mark the file as changed.
        @skipUnlessTestfile
        def test_id3v23_changed_multi_value_tag_after_reload(self):
            filename = self.copy_of_original_testfile()
            self.set_config_values({'write_id3v23': False})
            save_metadata(self.format_registry, filename, Metadata(MULTI_VALUE_TAGS))

            self.set_config_values({'write_id3v23': True})
            file = self.format(filename)
            file._copy_loaded_metadata(file._load(filename))
            file.state = File.State.NORMAL
            file.metadata['artists'] = ['Artist 1', 'Artist 3']
            file.update(signal=False)

            self.assertEqual(File.State.CHANGED, file.state)

        @skipUnlessTestfile
        def test_replaygain_tags_case_insensitive(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.TXXX(desc='replaygain_album_gain', text='-6.48 dB'))
            tags.add(mutagen.id3.TXXX(desc='Replaygain_Album_Peak', text='0.978475'))
            tags.add(mutagen.id3.TXXX(desc='replaygain_album_range', text='7.84 dB'))
            tags.add(mutagen.id3.TXXX(desc='replaygain_track_gain', text='-6.16 dB'))
            tags.add(mutagen.id3.TXXX(desc='REPLAYGAIN_track_peak', text='0.976991'))
            tags.add(mutagen.id3.TXXX(desc='REPLAYGAIN_TRACK_RANGE', text='8.22 dB'))
            tags.add(mutagen.id3.TXXX(desc='replaygain_reference_loudness', text='-18.00 LUFS'))
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            for key, value in self.replaygain_tags.items():
                with self.subTest(tag=key):
                    self.assertEqual(loaded_metadata[key], value, '%s: %r != %r' % (key, loaded_metadata[key], value))

        @skipUnlessTestfile
        def test_ci_tags_save(self):
            tag_name_variants = [
                'replaygain_album_gain',
                'REPLAYGAIN_ALBUM_GAIN',
                'Replaygain_Album_Gain',
            ]

            for tag in tag_name_variants:
                with self.subTest(tag=tag):
                    metadata = Metadata({tag: 'foo'})
                    loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
                    self.assertEqual('foo', loaded_metadata['replaygain_album_gain'])

        @skipUnlessTestfile
        def test_ci_tags_preserve_case(self):
            # Ensure values are not duplicated on repeated save and are saved
            # case preserving.
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.TXXX(desc='Replaygain_Album_Peak', text='0.978475'))
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            loaded_metadata['replaygain_album_peak'] = '1.0'
            save_metadata(self.format_registry, self.filename, loaded_metadata)
            raw_metadata = load_raw(self.filename)
            self.assertIn('TXXX:Replaygain_Album_Peak', raw_metadata)
            self.assertEqual(
                raw_metadata['TXXX:Replaygain_Album_Peak'].text[0], loaded_metadata['replaygain_album_peak']
            )
            self.assertEqual(1, len(raw_metadata['TXXX:Replaygain_Album_Peak'].text))
            self.assertNotIn('TXXX:REPLAYGAIN_ALBUM_PEAK', raw_metadata)

        @skipUnlessTestfile
        def test_lyrics_with_language(self):
            metadata = Metadata({'lyrics:jpn': 'bar'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertIn('lyrics:jpn', loaded_metadata)
            self.assertEqual(metadata['lyrics:jpn'], loaded_metadata['lyrics:jpn'])

        @skipUnlessTestfile
        def test_lyrics_with_description(self):
            metadata = Metadata({'lyrics::foo': 'bar'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertIn('lyrics::foo', loaded_metadata)
            self.assertEqual(metadata['lyrics::foo'], loaded_metadata['lyrics::foo'])

        @skipUnlessTestfile
        def test_lyrics_with_language_and_description(self):
            metadata = Metadata({'lyrics:fra:foo': 'bar'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertIn('lyrics:fra:foo', loaded_metadata)
            self.assertEqual(metadata['lyrics:fra:foo'], loaded_metadata['lyrics:fra:foo'])

        @skipUnlessTestfile
        def test_lyrics_with_description_containing_colon(self):
            metadata = Metadata({'lyrics:eng:foo:bar': 'baz'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertIn('lyrics:eng:foo:bar', loaded_metadata)
            self.assertEqual(metadata['lyrics:eng:foo:bar'], loaded_metadata['lyrics:eng:foo:bar'])

        @skipUnlessTestfile
        def test_syncedlyrics_preserve_language_and_description(self):
            metadata = Metadata({'syncedlyrics': '[00:00.000]<00:00.000>foo1'})
            metadata.add('syncedlyrics:deu:desc', '[00:00.000]<00:00.000>foo2')
            metadata.add('syncedlyrics:ita', '[00:00.000]<00:00.000>foo3')
            metadata.add('syncedlyrics::desc', '[00:00.000]<00:00.000>foo4')
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['syncedlyrics'], loaded_metadata['syncedlyrics'])
            self.assertEqual(metadata['syncedlyrics:deu:desc'], loaded_metadata['syncedlyrics:deu:desc'])
            self.assertEqual(metadata['syncedlyrics:ita'], loaded_metadata['syncedlyrics:ita'])
            self.assertEqual(metadata['syncedlyrics::desc'], loaded_metadata['syncedlyrics::desc'])

        @skipUnlessTestfile
        def test_syncedlyrics_delete(self):
            metadata = Metadata({'syncedlyrics': '[00:00.000]<00:00.000>foo1'})
            metadata.delete('syncedlyrics:eng')
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('syncedlyrics:eng', raw_metadata)

        @skipUnlessTestfile
        def test_invalid_track_and_discnumber(self):
            metadata = Metadata(
                {
                    'discnumber': 'notanumber',
                    'tracknumber': 'notanumber',
                }
            )
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('discnumber', loaded_metadata)
            self.assertNotIn('tracknumber', loaded_metadata)

        @skipUnlessTestfile
        def test_save_explicit_id3_frames(self):
            metadata = Metadata(
                {
                    '~id3:TXXX:foo': 'bar',
                    '~id3:TOWN': 'owner',
                }
            )
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertIn('TXXX:foo', raw_metadata)
            self.assertEqual('bar', raw_metadata['TXXX:foo'])
            self.assertEqual('owner', raw_metadata['TOWN'])

        @skipUnlessTestfile
        def test_delete_explicit_id3_frames(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.TOWN(text='bar'))
            tags.add(mutagen.id3.TXXX(desc='foo', text='bar1'))
            tags.add(mutagen.id3.TXXX(desc='foo', text='bar2'))
            save_raw(self.filename, tags)
            raw_metadata = load_raw(self.filename)
            self.assertIn('TOWN', raw_metadata)
            self.assertIn('TXXX:foo', raw_metadata)
            metadata = Metadata()
            metadata.delete('~id3:TOWN')
            metadata.delete('~id3:TXXX:foo')
            metadata.delete('~id3:NOTAFRAME')
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('TOWN', raw_metadata)
            self.assertNotIn('TXXX:foo', raw_metadata)

        @skipUnlessTestfile
        def test_delete_tipl(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(
                mutagen.id3.TIPL(
                    people=[
                        ['mix', 'mixer1'],
                        ['mix', 'mixer2'],
                        ['producer', 'producer1'],
                    ]
                )
            )
            save_raw(self.filename, tags)
            metadata = Metadata()
            metadata.delete('mixer')
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            people = raw_metadata['TIPL'].people
            self.assertIn(['producer', 'producer1'], people)
            self.assertNotIn(['mix', 'mixer1'], people)
            self.assertNotIn(['mix', 'mixer2'], people)
            self.assertEqual(1, len(people))

        @skipUnlessTestfile
        def test_load_conflicting_txxx_tags(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.TXXX(desc='title', text='foo'))
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual('foo', loaded_metadata['~id3:TXXX:title'])

        @skipUnlessTestfile
        def test_license_single_url(self):
            metadata = Metadata({'license': 'http://example.com'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['license'], loaded_metadata['license'])
            raw_metadata = load_raw(self.filename)
            self.assertEqual(metadata['license'], raw_metadata['WCOP'])

        @skipUnlessTestfile
        def test_license_single_non_url(self):
            metadata = Metadata({'license': 'foo'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['license'], loaded_metadata['license'])
            raw_metadata = load_raw(self.filename)
            self.assertEqual(metadata['license'], raw_metadata['TXXX:LICENSE'])

        @skipUnlessTestfile
        def test_license_multi_url(self):
            metadata = Metadata(
                {
                    'license': [
                        'http://example.com/1',
                        'http://example.com/2',
                    ]
                }
            )
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['license'], loaded_metadata['license'])
            raw_metadata = load_raw(self.filename)
            self.assertEqual(set(metadata.getall('license')), set(raw_metadata.get('TXXX:LICENSE').text))

        @skipUnlessTestfile
        def test_license_wcop_and_txxx(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.WCOP(url='http://example.com/1'))
            tags.add(mutagen.id3.TXXX(desc='license', text='http://example.com/2'))
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            loaded_licenses = loaded_metadata.getall('license')
            self.assertEqual(2, len(loaded_licenses))
            self.assertIn('http://example.com/1', loaded_licenses)
            self.assertIn('http://example.com/2', loaded_licenses)

        @skipUnlessTestfile
        def test_license_upgrade_wcop(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.WCOP(url='http://example.com/1'))
            save_raw(self.filename, tags)
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual('http://example.com/1', metadata['license'])
            metadata.add('license', 'http://example.com/2')
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('WCOP', raw_metadata)
            loaded_licenses = [url for url in raw_metadata['TXXX:LICENSE']]
            self.assertEqual(['http://example.com/1', 'http://example.com/2'], loaded_licenses)

        @skipUnlessTestfile
        def test_license_downgrade_wcop(self):
            tags = mutagen.id3.ID3Tags()
            licenses = ['http://example.com/1', 'http://example.com/2']
            tags.add(mutagen.id3.TXXX(desc='LICENSE', text=licenses))
            save_raw(self.filename, tags)
            raw_metadata = load_raw(self.filename)
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(licenses, metadata.getall('license'))
            metadata['license'] = 'http://example.com/1'
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertEqual('http://example.com/1', raw_metadata['WCOP'])
            self.assertNotIn('TXXX:LICENSE', raw_metadata)

        @skipUnlessTestfile
        def test_license_delete(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.WCOP(url='http://example.com/1'))
            tags.add(mutagen.id3.TXXX(desc='LICENSE', text='http://example.com/2'))
            save_raw(self.filename, tags)
            metadata = load_metadata(self.format_registry, self.filename)
            del metadata['license']
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('license', loaded_metadata)

        @skipUnlessTestfile
        def test_woar_not_duplicated(self):
            metadata = Metadata({'website': 'http://example.com/1'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['website'], loaded_metadata['website'])
            metadata['website'] = 'http://example.com/2'
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['website'], loaded_metadata['website'])

        @skipUnlessTestfile
        def test_woar_delete(self):
            metadata = Metadata({'website': 'http://example.com/1'})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(metadata['website'], loaded_metadata['website'])
            del metadata['website']
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertNotIn('website', loaded_metadata)

        @skipUnlessTestfile
        @subtest_cases(
            'configured_email,ratings,selected,expected',
            [
                ('user@example.com', [('', 255)], '', '5'),
                ('user@example.com', [('', 255), ('user@example.com', 153)], 'user@example.com', '3'),
                ('', [('other@example.com', 153)], 'other@example.com', '3'),
            ],
        )
        def test_preserve_rating_when_ratings_disabled(self, configured_email, ratings, selected, expected):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'enable_ratings': False,
                    'rating_user_email': configured_email,
                    'clear_existing_tags': True,
                    'preserved_tags': ['~rating'],
                }
            )
            tags = mutagen.id3.ID3Tags()
            for email, rating in ratings:
                tags.add(mutagen.id3.POPM(email=email, rating=rating))
            save_raw(filename, tags)
            file = self.format_registry.open(filename)
            assert file is not None
            file._copy_loaded_metadata(file._load(filename))
            self.assertEqual(expected, file.metadata['~rating'])
            file.copy_metadata(Metadata({'title': 'Matched title'}))
            file._save(filename, file.metadata)
            frames = load_raw(filename).tags.getall('POPM')
            self.assertEqual([(selected, int(expected) * 51)], [(frame.email, frame.rating) for frame in frames])

        @skipUnlessTestfile
        @subtest_cases(
            'enabled,configured_email,emails',
            [
                (True, 'user@example.com', ['']),
                (True, '', ['other@example.com']),
                (False, 'user@example.com', ['other@example.com']),
                (False, '', ['other@example.com', 'third@example.com']),
            ],
        )
        def test_unmatched_rating_not_selected(self, enabled, configured_email, emails):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values({'enable_ratings': enabled, 'rating_user_email': configured_email})
            tags = mutagen.id3.ID3Tags()
            for email in emails:
                tags.add(mutagen.id3.POPM(email=email, rating=255))
            save_raw(filename, tags)
            self.assertNotIn('~rating', load_metadata(self.format_registry, filename))

        @skipUnlessTestfile
        def test_clear_tags_removes_unpreserved_rating(self):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            self.set_config_values(
                {
                    'enable_ratings': False,
                    'rating_user_email': 'user@example.com',
                    'clear_existing_tags': True,
                }
            )
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.POPM(email='user@example.com', rating=153))
            save_raw(self.filename, tags)
            save_metadata(self.format_registry, self.filename, Metadata({'title': 'Matched title'}))
            self.assertEqual([], load_raw(self.filename).tags.getall('POPM'))

        @skipUnlessTestfile
        @subtest_cases('matching,remaining', [(False, 'other@example.com'), (True, '')])
        def test_delete_selected_rating_when_ratings_disabled(self, matching, remaining):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values({'enable_ratings': False, 'rating_user_email': 'user@example.com'})
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.POPM(email='', rating=255))
            tags.add(mutagen.id3.POPM(email='user@example.com' if matching else 'other@example.com', rating=153))
            save_raw(filename, tags)
            metadata = Metadata()
            del metadata['~rating']
            save_metadata(self.format_registry, filename, metadata)
            self.assertEqual([remaining], [frame.email for frame in load_raw(filename).tags.getall('POPM')])

        @skipUnlessTestfile
        @subtest_cases(
            'enabled,preserved,clear,expected',
            [
                (False, True, True, []),
                (False, False, True, []),
                (True, True, True, []),
                (False, True, False, [('other@example.com', 153), ('third@example.com', 204)]),
            ],
        )
        def test_clear_unmatched_ratings(self, enabled, preserved, clear, expected):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'enable_ratings': enabled,
                    'rating_user_email': 'user@example.com',
                    'clear_existing_tags': clear,
                    'preserved_tags': ['~rating'] if preserved else [],
                }
            )
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.POPM(email='other@example.com', rating=153))
            tags.add(mutagen.id3.POPM(email='third@example.com', rating=204))
            save_raw(filename, tags)
            self.assertNotIn('~rating', load_metadata(self.format_registry, filename))
            metadata = Metadata({'title': 'Matched title'})
            save_metadata(self.format_registry, filename, metadata)
            frames = load_raw(filename).tags.getall('POPM')
            self.assertEqual(expected, sorted((frame.email, frame.rating) for frame in frames))

        @skipUnlessTestfile
        @subtest_cases(
            'enabled,email,preserved_tags,expected',
            [
                (
                    False,
                    'users@musicbrainz.org',
                    ['rating'],
                    [('', 1, 0), ('User@example.com', 128, 7), ('other', 200, 3)],
                ),
                (False, 'users@musicbrainz.org', ['rating:user@example.com'], [('User@example.com', 128, 7)]),
                (False, 'users@musicbrainz.org', ['artist'], []),
                (True, 'User@example.com', ['rating:other'], [('other', 200, 3)]),
                (True, '', ['rating:other'], [('other', 200, 3)]),
                (False, 'users@musicbrainz.org', ['rating:'], []),
            ],
        )
        def test_preserve_rating_tags(self, enabled, email, preserved_tags, expected):
            # PICARD-3088
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'enable_ratings': enabled,
                    'rating_user_email': email,
                    'clear_existing_tags': True,
                    'preserved_tags': preserved_tags,
                }
            )
            tags = mutagen.id3.ID3Tags()
            for popm_email, rating, count in [('', 1, 0), ('User@example.com', 128, 7), ('other', 200, 3)]:
                tags.add(mutagen.id3.POPM(email=popm_email, rating=rating, count=count))
            save_raw(filename, tags)
            save_metadata(self.format_registry, filename, Metadata({'title': 'Matched title'}))
            frames = load_raw(filename).tags.getall('POPM')
            self.assertEqual(expected, sorted((frame.email, frame.rating, frame.count) for frame in frames))

        @skipUnlessTestfile
        @subtest_cases('clear,new_rating,expected', [(True, '3', 128), (True, '2', 102), (False, '3', 153)])
        def test_preserved_rating_is_only_rewritten_if_changed(self, clear, new_rating, expected):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'rating_user_email': 'user@example.com',
                    'clear_existing_tags': clear,
                    'preserved_tags': ['rating'],
                }
            )
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.POPM(email='user@example.com', rating=128, count=7))
            save_raw(filename, tags)
            file = self.format_registry.open(filename)
            file._copy_loaded_metadata(file._load(filename))
            self.assertEqual('3', file.metadata['~rating'])
            file.metadata['~rating'] = new_rating
            file._save(filename, file.metadata)
            frames = load_raw(filename).tags.getall('POPM')
            self.assertEqual([(expected, 7)], [(frame.rating, frame.count) for frame in frames])

        @skipUnlessTestfile
        @subtest_cases(
            'enabled,email,preserved_tag,expected',
            [
                (True, 'user@example.com', 'rating:user@example.com', '3'),
                # The only rating in the file is loaded if no email is configured
                (False, '', 'rating:user@example.com', '3'),
                (False, '', 'rating:other', '1'),
            ],
        )
        def test_copy_metadata_preserves_loaded_rating(self, enabled, email, preserved_tag, expected):
            if not self.supports_ratings:
                self.skipTest('Ratings not supported')
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {'enable_ratings': enabled, 'rating_user_email': email, 'preserved_tags': [preserved_tag]}
            )
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.POPM(email='user@example.com', rating=128))
            save_raw(filename, tags)
            file = self.format_registry.open(filename)
            file._copy_loaded_metadata(file._load(filename))
            file.copy_metadata(Metadata({'~rating': '1'}))
            self.assertEqual(expected, file.metadata['~rating'])

        @skipUnlessTestfile
        def test_rating_email_non_latin1(self):
            config.setting['rating_user_email'] = 'foo€'
            for rating in range(6):
                with self.subTest(rating=rating):
                    metadata = Metadata({'~rating': str(rating)})
                    loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
                    self.assertEqual(
                        loaded_metadata['~rating'],
                        str(rating),
                        '~rating: %r != %r' % (loaded_metadata['~rating'], rating),
                    )

        @skipUnlessTestfile
        def test_unchanged_metadata(self):
            self.set_config_values(
                {
                    'compare_ignore_tags': [],
                    'write_id3v23': True,
                }
            )
            file = self.format_registry.open(self.filename)
            file.orig_metadata = Metadata(
                {
                    'album': 'somealbum',
                    'title': 'sometitle',
                    'date': '2021',
                    'originaldate': '2021',
                    'artists': 'foo/bar',
                }
            )
            file.metadata = Metadata(
                {
                    'album': 'somealbum',
                    'title': 'sometitle',
                    'date': '2021-12',
                    'originaldate': '2021-12-04',
                    'artists': ['foo', 'bar'],
                }
            )
            file.state = File.State.NORMAL
            file.update(signal=False)
            self.assertEqual(file.similarity, 1.0)
            self.assertEqual(file.state, File.State.NORMAL)

        @skipUnlessTestfile
        def test_releasedate_v23(self):
            config.setting['write_id3v23'] = True
            metadata = Metadata({'releasedate': '2023-04-28'})
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertEqual(metadata['releasedate'], raw_metadata['TXXX:RELEASEDATE'])

        @skipUnlessTestfile
        def test_releasedate_v24(self):
            config.setting['write_id3v23'] = False
            metadata = Metadata({'releasedate': '2023-04-28'})
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertEqual(metadata['releasedate'], raw_metadata['TDRL'])

        @skipUnlessTestfile
        @subtest_cases(
            "write_id3v23",
            [False, True],
        )
        def test_podcast_tags_frames(self, write_id3v23):
            config.setting['write_id3v23'] = write_id3v23
            metadata = Metadata(
                {
                    'podcast': '1',
                    'podcastcategory': 'Technology',
                    'podcastdesc': 'Foo description',
                    'podcastid': 'foo-guid',
                    'podcastkeywords': 'foo',
                    'podcasturl': 'http://example.com/feed.xml',
                }
            )
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            for name, value in metadata.items():
                with self.subTest(tag=name):
                    self.assertEqual(value, loaded_metadata[name])
            raw_metadata = load_raw(self.filename)
            self.assertIn('PCST', raw_metadata)
            self.assertEqual(['Technology'], raw_metadata['TCAT'].text)
            self.assertEqual(['Foo description'], raw_metadata['TDES'].text)
            self.assertEqual(['foo-guid'], raw_metadata['TGID'].text)
            self.assertEqual(['foo'], raw_metadata['TKWD'].text)
            self.assertEqual('http://example.com/feed.xml', raw_metadata['WFED'].url)
            for name in metadata:
                self.assertNotIn('TXXX:' + name, raw_metadata)

        @skipUnlessTestfile
        def test_podcast_flag_presence(self):
            tags = mutagen.id3.ID3Tags()
            tags.add(mutagen.id3.PCST(value=0))
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual('1', loaded_metadata['podcast'])

            metadata = Metadata({'podcast': '0'})
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            self.assertNotIn('PCST', raw_metadata)

        @skipUnlessTestfile
        def test_delete_podcast_tags(self):
            metadata = Metadata(
                {
                    'podcast': '1',
                    'podcastcategory': 'Technology',
                    'podcastdesc': 'Foo description',
                    'podcastid': 'foo-guid',
                    'podcastkeywords': 'foo',
                    'podcasturl': 'http://example.com/feed.xml',
                }
            )
            save_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            for frameid in ('PCST', 'TCAT', 'TDES', 'TGID', 'TKWD', 'WFED'):
                self.assertIn(frameid, raw_metadata)

            metadata = Metadata()
            for name in (
                'podcast',
                'podcastcategory',
                'podcastdesc',
                'podcastid',
                'podcastkeywords',
                'podcasturl',
            ):
                metadata.delete(name)
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            raw_metadata = load_raw(self.filename)
            for frameid in ('PCST', 'TCAT', 'TDES', 'TGID', 'TKWD', 'WFED'):
                self.assertNotIn(frameid, raw_metadata)
            for name in metadata.deleted_tags:
                self.assertNotIn(name, loaded_metadata)


class MP3Test(CommonId3Tests.Id3TestCase):
    testfile = 'test.mp3'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 156,
            '~channels': '2',
            '~sample_rate': '44100',
            '~filesize': '2760',
        }
    )
    unexpected_info = ('~video',)

    def _assert_syncedlyrics_after_title_edit(self, lyrics, expected):
        self._add_raw_frames(mutagen.id3.SYLT(encoding=3, lang='eng', format=2, type=1, desc='', text=lyrics))
        metadata = load_metadata(self.format_registry, self.filename)
        self.assertIn('syncedlyrics:eng', metadata)
        metadata['title'] = 'Updated title'
        loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)

        frames = load_raw(self.filename).tags.getall('SYLT')
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].text, expected)
        self.assertEqual(loaded_metadata['title'], 'Updated title')

    @skipUnlessTestfile
    def test_syncedlyrics_duplicate_timestamps_do_not_prevent_save(self):
        self._assert_syncedlyrics_after_title_edit(
            [('', 1000), ('First', 1000), ('', 2000), ('Second', 2000)],
            [('First', 1000), ('Second', 2000)],
        )

    @skipUnlessTestfile
    def test_syncedlyrics_duplicate_timestamps_preserve_text(self):
        self._assert_syncedlyrics_after_title_edit(
            [('', 1000), ('First', 1000), ('', 2000), ('Second', 2000), ('Third', 2000)],
            [('First', 1000), ('Second', 2000), ('Third', 2000)],
        )

    @skipUnlessTestfile
    def test_remove_apev2(self):
        # Add APEv2 tags
        apev2_tags = mutagen.apev2.APEv2()
        apev2_tags['Title'] = 'foo'
        apev2_tags.save(self.filename)
        self.assertEqual('foo', mutagen.apev2.APEv2(self.filename)['Title'])
        config.setting['remove_ape_from_mp3'] = False
        save_metadata(self.format_registry, self.filename, Metadata())
        self.assertEqual('foo', mutagen.apev2.APEv2(self.filename)['Title'])
        config.setting['remove_ape_from_mp3'] = True
        save_metadata(self.format_registry, self.filename, Metadata())
        self.assertRaises(mutagen.apev2.APENoHeaderError, mutagen.apev2.APEv2, self.filename)

    @skipUnlessTestfile
    def test_remove_apev2_no_existing_tags(self):
        self.assertRaises(mutagen.apev2.APENoHeaderError, mutagen.apev2.APEv2, self.filename)
        config.setting['remove_ape_from_mp3'] = True
        save_metadata(self.format_registry, self.filename, Metadata())
        self.assertRaises(mutagen.apev2.APENoHeaderError, mutagen.apev2.APEv2, self.filename)

    @skipUnlessTestfile
    def test_mixed_lrc_save_preserves_line_after_initial_enhanced_line(self):
        metadata = load_metadata(self.format_registry, self.filename)
        metadata['syncedlyrics:eng'] = "[00:02.000]<00:02.000>B\n[00:03.000]C"
        save_metadata(self.format_registry, self.filename, metadata)
        frames = load_raw(self.filename).tags.getall('SYLT')
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].text, [('B\n', 2000), ('C', 3000)])

    @skipUnlessTestfile
    def test_mixed_lrc_estimates_are_specific_to_each_lyrics_value(self):
        original = [('B\nC', 20), ('D', 100)]
        self._add_raw_frames(mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=original))
        metadata = load_metadata(self.format_registry, self.filename)
        # Shift the original value and reuse its estimated time as an explicit one.
        metadata['syncedlyrics'] = [
            'no timestamps here',
            *metadata.getall('syncedlyrics'),
            '[00:00.020]<00:00.020>X\n[00:00.060]Y',
        ]
        save_metadata(self.format_registry, self.filename, metadata)
        frames = {frame.lang: frame.text for frame in load_raw(self.filename).tags.getall('SYLT')}
        self.assertEqual(frames['XXX'], original)
        self.assertEqual(frames['xxx'], [('X\n', 20), ('Y', 60)])

    @skipUnlessTestfile
    def test_mixed_lrc_replacement_preserves_explicit_time_on_repeated_saves(self):
        original = [('B\nC', 20), ('D', 100)]
        self._add_raw_frames(mutagen.id3.SYLT(encoding=3, lang='eng', format=2, type=1, desc='', text=original))
        file = self.format(self.filename)
        file._copy_loaded_metadata(file._load(self.filename))
        file.metadata['syncedlyrics:eng'] = '[00:00.020]<00:00.020>X\n[00:00.060]Y'
        for save in (1, 2):
            with self.subTest(save=save):
                file._save(self.filename, file.metadata)
                frames = load_raw(self.filename).tags.getall('SYLT')
                self.assertEqual(len(frames), 1)
                self.assertEqual(frames[0].text, [('X\n', 20), ('Y', 60)])

    @skipUnlessTestfile
    def test_mixed_lrc_reordered_values_preserve_sylt(self):
        first = [('B\nC', 20), ('D', 100)]
        second = [('E\nF', 20), ('G', 60)]
        self._add_raw_frames(
            mutagen.id3.SYLT(encoding=3, lang='XXX', format=2, type=1, desc='', text=first),
            mutagen.id3.SYLT(encoding=3, lang='xxx', format=2, type=1, desc='', text=second),
        )
        metadata = load_metadata(self.format_registry, self.filename)
        metadata['syncedlyrics'] = metadata.getall('syncedlyrics')[::-1]
        save_metadata(self.format_registry, self.filename, metadata)
        frames = {frame.lang: frame.text for frame in load_raw(self.filename).tags.getall('SYLT')}
        self.assertEqual(frames, {'XXX': second, 'xxx': first})

    @skipUnlessTestfile
    def test_mixed_lrc_preserves_sylt_when_encoding_as_latin1(self):
        original = [('B\nC', 20), ('D', 100)]
        self._add_raw_frames(
            mutagen.id3.SYLT(encoding=3, lang='eng', format=2, type=1, desc='café☃', text=original),
            mutagen.id3.SYLT(encoding=3, lang='eng', format=2, type=1, desc='', text=[('B\n☃', 20), ('D', 100)]),
        )
        metadata = load_metadata(self.format_registry, self.filename)
        self.set_config_values({'id3v2_encoding': 'iso-8859-1'})
        save_metadata(self.format_registry, self.filename, metadata)
        frames = {frame.desc: frame.text for frame in load_raw(self.filename).tags.getall('SYLT')}
        self.assertEqual(frames['café?'], original)
        self.assertEqual(frames[''], [('B\n?', 20), ('D', 100)])

    @skipUnlessTestfile
    def test_mixed_lrc_save_preserves_first_line(self):
        metadata = load_metadata(self.format_registry, self.filename)
        metadata['syncedlyrics:eng'] = "[00:01.000]First line\n[00:02.000]<00:02.000>Second line"
        save_and_load_metadata(self.format_registry, self.filename, metadata)
        frames = load_raw(self.filename).tags.getall('SYLT')
        self.assertEqual(len(frames), 1)
        self.assertEqual(
            frames[0].text,
            [('First line\n', 1000), ('Second line', 2000)],
        )


class TTATest(CommonId3Tests.Id3TestCase):
    testfile = 'test.tta'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~sample_rate': '44100',
            '~filesize': '2300',
        }
    )
    unexpected_info = ('~video',)


class DSFTest(CommonId3Tests.Id3TestCase):
    testfile = 'test.dsf'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 10,
            '~channels': '2',
            '~sample_rate': '5644800',
            '~bitrate': '11289.6',
            '~bits_per_sample': '1',
            '~filesize': '112988',
        }
    )
    unexpected_info = ('~video',)


class DSDIFFTest(CommonId3Tests.Id3TestCase):
    testfile = 'test-dsd.dff'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 10,
            '~channels': '2',
            '~sample_rate': '5644800',
            '~bitrate': '11289.6',
            '~bits_per_sample': '1',
            '~filesize': '14242',
        }
    )
    unexpected_info = ('~video',)


class DSDIFFDSTTest(CommonId3Tests.Id3TestCase):
    testfile = 'test-dst.dff'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 0,
            '~channels': '2',
            '~sample_rate': '5644800',
            '~bits_per_sample': '1',
            '~filesize': '2214',
        }
    )
    unexpected_info = ('~video',)


class AIFFTest(CommonId3Tests.Id3TestCase):
    testfile = 'test.aiff'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bitrate': '1411.2',
            '~filesize': '14662',
        }
    )
    unexpected_info = ('~video',)


class Id3UtilTest(PicardTestCase):
    def test_id3encoding_from_config(self):
        self.assertEqual(id3.Id3Encoding.LATIN1, id3.Id3Encoding.from_config('iso-8859-1'))
        self.assertEqual(id3.Id3Encoding.UTF16, id3.Id3Encoding.from_config('utf-16'))
        self.assertEqual(id3.Id3Encoding.UTF8, id3.Id3Encoding.from_config('utf-8'))

    def test_id3text(self):
        teststring = '日本語testÖäßŌš…'
        self.assertEqual(id3.id3text(teststring, id3.Id3Encoding.LATIN1), '???testÖäßOs...')
        self.assertEqual(id3.id3text(teststring, id3.Id3Encoding.UTF16), teststring)
        self.assertEqual(id3.id3text(teststring, id3.Id3Encoding.UTF16BE), teststring)
        self.assertEqual(id3.id3text(teststring, id3.Id3Encoding.UTF8), teststring)


class Mp3CoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.mp3'


class ID3FileTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        # Ensure setting exists and mock get_config to return our test config
        config.setting['disable_date_sanitization_formats'] = []
        self._get_config_patcher = patch('picard.config.get_config', return_value=config.config)
        self._get_config_patcher.start()
        self.addCleanup(self._get_config_patcher.stop)
        self.file = id3.ID3File('somepath/somefile.mp3')
        config.setting['write_id3v23'] = False
        config.setting['id3v23_join_with'] = ' / '
        self.file.metadata['artist'] = ['foo', 'bar']
        self.file.metadata['originaldate'] = '2020-04-01'
        self.file.metadata['date'] = '2021-04-01'

    def test_format_specific_metadata_v24(self):
        metadata = self.file.metadata
        for name, values in metadata.rawitems():
            with self.subTest(tag=name):
                self.assertEqual(values, self.file.format_specific_metadata(metadata, name))

    def test_format_specific_metadata_v23(self):
        config.setting['write_id3v23'] = True
        metadata = self.file.metadata
        self.assertEqual(['foo / bar'], self.file.format_specific_metadata(metadata, 'artist'))
        self.assertEqual(['2020'], self.file.format_specific_metadata(metadata, 'originaldate'))
        self.assertEqual(['2021-04-01'], self.file.format_specific_metadata(metadata, 'date'))

    def test_format_specific_metadata_v23_incomplete_date(self):
        config.setting['write_id3v23'] = True
        metadata = self.file.metadata
        metadata['date'] = '2021-04'
        self.assertEqual(['2021'], self.file.format_specific_metadata(metadata, 'date'))

    def test_format_specific_metadata_v23_saved_per_value_not_joined(self):
        # Saved as one entry or frame per value: performers as IPLS entries, with or
        # without a role, and website as one WOAR frame per URL
        config.setting['write_id3v23'] = True
        metadata = self.file.metadata
        for tag, values in (
            ('performer', ['Alice', 'Bob']),
            ('performer:vocals', ['Alice', 'Bob']),
            ('website', ['https://a.example/', 'https://b.example/']),
        ):
            with self.subTest(tag=tag):
                metadata[tag] = values
                self.assertEqual(values, self.file.format_specific_metadata(metadata, tag))

    def test_format_specific_metadata_override_settings(self):
        settings = {
            'write_id3v23': True,
            'id3v23_join_with': '; ',
        }
        metadata = self.file.metadata
        self.assertEqual(['foo; bar'], self.file.format_specific_metadata(metadata, 'artist', settings))

    def test_syncedlyrics_converting_to_lrc(self):
        sylts = (
            [("Test", 0), ("normal\n", 500), ("behaviour", 1000)],
            [("Test", 0), ("syl", 10), ("la", 20), ("bles", 30)],
            [("Test newline\nin the middle", 0), ("of the text", 1000)],
            [("Test empty lyrics at the end\n", 0), ("", 1000)],
            [("Test timestamp estimation", 0), ("in the\nlast phrase", 1000)],
            [("start", 54940), ("\n", 60000), ("end", 119680)],
            [],
        )
        correct_lrcs = (
            "[00:00.000]<00:00.000>Test<00:00.500>normal\n[00:01.000]<00:01.000>behaviour",
            "[00:00.000]<00:00.000>Test<00:00.010>syl<00:00.020>la<00:00.030>bles",
            "[00:00.000]<00:00.000>Test newline\n[00:00.480]in the middle<00:01.000>of the text",
            "[00:00.000]<00:00.000>Test empty lyrics at the end\n[00:01.000]<00:01.000>",
            "[00:00.000]<00:00.000>Test timestamp estimation<00:01.000>in the\n[00:01.352]last phrase",
            "[00:54.940]<00:54.940>start<01:00.000>\n[01:00.000]<01:59.680>end",
            "",
        )
        for sylt, correct_lrc in zip(sylts, correct_lrcs, strict=True):
            with self.subTest(sylt=sylt):
                lrc = self.file._parse_sylt_text(sylt, 2)
                self.assertEqual(lrc, correct_lrc)

    def test_syncedlyrics_keeps_distinct_empty_timestamps(self):
        lrc = '<00:01.000><00:01.000>First<00:02.000><00:03.000>Second<00:04.000>'
        self.assertEqual(
            self.file._parse_lrc_text(lrc),
            [('First', 1000), ('', 2000), ('Second', 3000), ('', 4000)],
        )

    def test_syncedlyrics_converting_to_sylt(self):
        lrcs = (
            "[00:00.000]<00:00.000>Test<00:00.500>normal\n[00:00.750]<00:01.000>behaviour",
            "[00:00.000]Test lyrics with\n[01:00.000]only line time stamps",
            "<00:00.000>Test lyrics with<01:00.000>only syllable time stamps",
            "[00:00.000]<00:00.000>Test extra\n<00:00.750>[00:00.750]<00:00.750>timestamp<00:01.500>",
            "[00:01.00]<00:01.00>Test lyrics with two\n[00:01.75]<00:01.75>digit ms",
            "[01:01.0]<01:01.000>Test lyrics with different\n[01:01.8]<01:01.7506>digit ms",
            "[2:1.0]<2:1.0>Test lyrics with single digits\n[2:2]<2:2>or no ms",
            "[300:1.000]<300:1.000>Test lyrics with long minutes",
            "[00:01:50]Test lyrics with colon\n[00:02:25]as separator",
            "[00:02.01]Test lyrics without\n[00:04.02]float rounding errors",
            "Test invalid[00:00.000]input\nTest invalid[00:01.000]input",
            "Test lyrics with no timestamps",
        )
        correct_sylts = (
            [("Test", 0), ("normal\n", 500), ("behaviour", 1000)],
            [("Test lyrics with\n", 0), ("only line time stamps", 60 * 1000)],
            [("Test lyrics with", 0), ("only syllable time stamps", 60 * 1000)],
            [("Test extra\n", 0), ("timestamp", 750), ("", 1500)],
            [("Test lyrics with two\n", 1000), ("digit ms", 1750)],
            [("Test lyrics with different\n", 61000), ("digit ms", 61750)],
            [("Test lyrics with single digits\n", 121000), ("or no ms", 122000)],
            [("Test lyrics with long minutes", (300 * 60 + 1) * 1000)],
            [("Test lyrics with colon\n", 1500), ("as separator", 2250)],
            [("Test lyrics without\n", 2010), ("float rounding errors", 4020)],
            [("input\nTest invalid", 0), ("input", 1000)],
            [],
        )
        for lrc, correct_sylt in zip(lrcs, correct_sylts, strict=True):
            with self.subTest(lrc=lrc):
                sylt = self.file._parse_lrc_text(lrc)
                self.assertEqual(sylt, correct_sylt)

    def test_mixed_lrc_preserves_first_line(self):
        lrc = "[00:01.000]First line\n[00:02.000]<00:02.000>Second line"
        self.assertEqual(
            self.file._parse_lrc_text(lrc),
            [('First line\n', 1000), ('Second line', 2000)],
        )

    def test_mixed_lrc_preserves_text_before_first_syllable(self):
        cases = (
            (
                "[00:02.000]Hello <00:02.500>world",
                [('Hello ', 2000), ('world', 2500)],
            ),
            (
                "[00:01.000]A\n[00:02.000]Hello <00:02.500>world",
                [('A\n', 1000), ('Hello ', 2000), ('world', 2500)],
            ),
        )
        for lrc, expected in cases:
            with self.subTest(lrc=lrc):
                self.assertEqual(
                    self.file._parse_lrc_text(lrc),
                    expected,
                )

    def test_mixed_lrc_preserves_multiple_leading_lines(self):
        lrc = "[00:01.000]First\n[00:02.000]Second\n[00:02.900]<00:03.000>Third<00:03.500> fourth"
        self.assertEqual(
            self.file._parse_lrc_text(lrc),
            [
                ('First\n', 1000),
                ('Second\n', 2000),
                ('Third', 3000),
                (' fourth', 3500),
            ],
        )

    def test_mixed_lrc_preserves_line_after_enhanced_line(self):
        lrc = "[00:01.000]A\n[00:02.000]<00:02.000>B\n[00:03.000]C"
        self.assertEqual(
            self.file._parse_lrc_text(lrc),
            [('A\n', 1000), ('B\n', 2000), ('C', 3000)],
        )

    def test_mixed_lrc_preserves_lines_between_enhanced_lines(self):
        lrc = "[00:01.900]<00:02.000>B\r\n[00:03.000]C\r\n[00:04.000]D\r\n[00:05.000]E <00:05.500>F"
        self.assertEqual(
            self.file._parse_lrc_text(lrc),
            [('B\r\n', 2000), ('C\r\n', 3000), ('D\r\n', 4000), ('E ', 5000), ('F', 5500)],
        )

    def test_mixed_lrc_ignores_estimates_only_for_unchanged_text(self):
        lrc = self.file._parse_sylt_text([('B\nC', 2000)], 4)
        self.assertEqual(lrc, "[00:02.000]<00:02.000>B\n[00:03.000]C")
        cases = (
            (lrc, [('B\nC', 2000)]),
            (lrc.replace('C', 'D'), [('B\n', 2000), ('D', 3000)]),
            (lrc.replace('03.000', '03.500'), [('B\n', 2000), ('C', 3500)]),
            ('\n' + lrc, [('B\n', 2000), ('C', 3000)]),
            ('[00:01.000]A\n' + lrc, [('A\n', 1000), ('B\n', 2000), ('C', 3000)]),
            (lrc + '\n[00:04.000]D', [('B\n', 2000), ('C\n', 3000), ('D', 4000)]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(self.file._parse_lrc_text(text), expected)

    def test_mixed_lrc_ignores_line_timestamp_after_syllable_on_same_line(self):
        lrc = '[00:01.000]<00:01.000>A [00:02.000]B'
        self.assertEqual(self.file._parse_lrc_text(lrc), [('A B', 1000)])

    def test_mixed_lrc_preserves_multiline_sylt_roundtrip(self):
        frames = [('Alpha\nBravo\n', 1000), ('Charlie', 3000)]
        lrc = self.file._parse_sylt_text(frames, 4)
        self.assertEqual(self.file._parse_lrc_text(lrc), frames)
