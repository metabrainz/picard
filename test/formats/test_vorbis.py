# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019-2026 Philipp Wolfer
# Copyright (C) 2020, 2025-2026 Laurent Monin
# Copyright (C) 2024 Suryansh Shakya
# Copyright (C) 2025 Bob Swift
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


import base64
from functools import partial
import os
from types import MappingProxyType
from unittest.mock import patch

from mutagen.flac import (
    Padding,
    Picture,
    SeekPoint,
    SeekTable,
    VCFLACDict,
)

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
    subtest_cases,
)

from picard import config
from picard.coverart.image import CoverArtImage
from picard.formats import vorbis
from picard.metadata import Metadata

from .common import (
    TAGS,
    CommonTests,
    load_metadata,
    load_raw,
    save_and_load_metadata,
    save_metadata,
    save_raw,
    skipUnlessTestfile,
)
from .coverart import (
    CommonCoverArtTests,
    file_save_image,
    load_coverart_file,
)


VALID_KEYS = [
    ' valid Key}',
    '{ $ome tag}',
]

INVALID_KEYS = [
    '',
    'invalid=key',
    'invalid\x19key',
    'invalid~key',
]

PNG_BASE64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVQI12P4//8/AAX+Av7czFnnAAAAAElFTkSuQmCC'


# prevent unittest to run tests in those classes
class CommonVorbisTests:
    class VorbisTestCase(CommonTests.TagFormatsTestCase):
        def test_invalid_rating(self):
            filename = os.path.join('test', 'data', 'test-invalid-rating.ogg')
            metadata = load_metadata(self.format_registry, filename)
            self.assertEqual(metadata["~rating"], "THERATING")

        @skipUnlessTestfile
        @subtest_cases('email', ['', 'users@musicbrainz.org'])
        def test_preserve_bare_rating_when_ratings_disabled(self, email):
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'enable_ratings': False,
                    'rating_user_email': email,
                    'clear_existing_tags': True,
                    'preserved_tags': ['~rating'],
                }
            )
            save_raw(filename, {'rating': '1', 'artist': 'Old artist'})
            file = self.format_registry.open(filename)
            assert file is not None
            file._copy_loaded_metadata(file._load(filename))
            self.assertEqual('5', file.metadata['~rating'])
            file.copy_metadata(Metadata({'title': 'Matched title'}))
            file._save(filename, file.metadata)

            tags = load_raw(filename)
            self.assertEqual([1.0], [float(value) for value in tags['rating']])
            self.assertEqual(['Matched title'], tags['title'])
            self.assertNotIn('artist', tags)

        @skipUnlessTestfile
        @subtest_cases(
            'preserved_tags,expected',
            [
                (['rating'], {'rating': ['0.85'], 'rating:user@example.com': ['80'], 'rating:other': ['Clean']}),
                (['Rating:User@Example.com'], {'rating:user@example.com': ['80']}),
                (['rating:other', 'rating:unknown'], {'rating:other': ['Clean']}),
                (['rating:'], {}),
                (['artist'], {}),
            ],
        )
        def test_preserve_rating_tags(self, preserved_tags, expected):
            # PICARD-3088
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'enable_ratings': False,
                    'rating_user_email': '',
                    'clear_existing_tags': True,
                    'preserved_tags': preserved_tags,
                }
            )
            save_raw(filename, {'RATING': '0.85', 'RaTiNg:User@Example.com': '80', 'RATING:other': 'Clean'})
            save_metadata(self.format_registry, filename, Metadata({'title': 'Matched title'}))
            tags = load_raw(filename)
            self.assertEqual(expected, {name: tags[name] for name in tags.keys() if name.startswith('rating')})

        @skipUnlessTestfile
        @subtest_cases(
            'email,tag,new_rating,expected',
            [
                ('', 'rating', ['4', '2'], ['0.85', '0.35']),
                ('', 'rating', ['2'], ['0.4']),
                ('User@Example.com', 'rating:User@Example.com', ['4', '2'], ['0.85', '0.35']),
            ],
        )
        def test_preserved_rating_is_only_rewritten_if_changed(self, email, tag, new_rating, expected):
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {'rating_user_email': email, 'clear_existing_tags': True, 'preserved_tags': ['rating']}
            )
            save_raw(filename, {tag: ['0.85', '0.35']})
            file = self.format_registry.open(filename)
            file._copy_loaded_metadata(file._load(filename))
            self.assertEqual(['4', '2'], file.metadata.getall('~rating'))
            file.metadata['~rating'] = new_rating
            file._save(filename, file.metadata)
            self.assertEqual(expected, load_raw(filename)[tag])

        @skipUnlessTestfile
        @subtest_cases(
            'enabled,email,tag,preserved_tag,expected',
            [
                (True, 'User@Example.com', 'rating:user@example.com', 'rating:user@example.com', '4'),
                # Vorbis comment names can't contain "="
                (True, 'us=er@example.com', 'rating:user@example.com', 'rating:user@example.com', '4'),
                # The rating without a user is loaded instead of the configured one
                (False, 'user@example.com', 'rating', 'rating:user@example.com', '1'),
                (False, 'user@example.com', 'rating', 'rating', '4'),
            ],
        )
        def test_copy_metadata_preserves_loaded_rating(self, enabled, email, tag, preserved_tag, expected):
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {'enable_ratings': enabled, 'rating_user_email': email, 'preserved_tags': [preserved_tag]}
            )
            save_raw(filename, {tag: '0.85'})
            file = self.format_registry.open(filename)
            file._copy_loaded_metadata(file._load(filename))
            self.assertEqual('4', file.metadata['~rating'])
            file.copy_metadata(Metadata({'~rating': '1'}))
            self.assertEqual(expected, file.metadata['~rating'])

        @skipUnlessTestfile
        def test_script_can_replace_preserved_rating(self):
            filename = self.copy_of_original_testfile()
            self.set_config_values({'clear_existing_tags': True, 'preserved_tags': ['rating']})
            save_raw(filename, {'rating': '0.85'})
            save_metadata(self.format_registry, filename, Metadata({'rating': '80'}))
            self.assertEqual(['80'], load_raw(filename)['rating'])

        @skipUnlessTestfile
        @subtest_cases(
            'enabled,email,selected,other,expected',
            [
                (False, 'user@example.com', 'rating:user@example.com', 'rating', '3'),
                (True, 'user@example.com', 'rating:user@example.com', 'rating', '3'),
                (False, 'User@Example.com', 'rating:user@example.com', 'rating', '3'),
                (True, 'User@Example.com', 'rating:user@example.com', 'rating', '3'),
                (False, 'other@example.com', 'rating', 'rating:user@example.com', '5'),
            ],
        )
        def test_rating_selection_when_bare_and_qualified(self, enabled, email, selected, other, expected):
            filename = self.copy_of_original_testfile()
            self.set_config_values(
                {
                    'enable_ratings': enabled,
                    'rating_user_email': email,
                    'clear_existing_tags': True,
                }
            )
            save_raw(filename, {'rating': '1', 'RaTiNg:User@Example.com': '0.6'})
            metadata = load_metadata(self.format_registry, filename)
            self.assertEqual(expected, metadata['~rating'])
            save_metadata(self.format_registry, filename, metadata)
            tags = load_raw(filename)
            self.assertEqual([float(expected) / 5], [float(value) for value in tags[selected]])
            self.assertNotIn(other, tags)

        @skipUnlessTestfile
        @subtest_cases(
            'email,selected,other',
            [
                ('user@example.com', 'rating:user@example.com', 'rating'),
                ('other@example.com', 'rating', 'rating:user@example.com'),
            ],
        )
        def test_delete_selected_rating_when_ratings_disabled(self, email, selected, other):
            filename = self.copy_of_original_testfile()
            self.set_config_values({'enable_ratings': False, 'rating_user_email': email})
            save_raw(filename, {'rating': '1', 'rating:user@example.com': '0.6'})
            metadata = Metadata()
            del metadata['~rating']
            save_metadata(self.format_registry, filename, metadata)
            tags = load_raw(filename)
            self.assertNotIn(selected, tags)
            self.assertIn(other, tags)

        def test_supports_tags(self):
            supports_tag = self.format.supports_tag
            for key in VALID_KEYS + list(TAGS.keys()):
                with self.subTest(key=key):
                    self.assertTrue(supports_tag(key), '%r should be supported' % key)
            for key in INVALID_KEYS:
                with self.subTest(key=key):
                    self.assertFalse(supports_tag(key), '%r should be unsupported' % key)

        @skipUnlessTestfile
        def test_r128_replaygain_tags(self):
            # Vorbis files other then Opus must not support the r128_* tags
            tags = {
                'r128_album_gain': '-2857',
                'r128_track_gain': '-2857',
            }
            self._test_unsupported_tags(tags)

        @skipUnlessTestfile
        def test_albumartists(self):
            metadata = Metadata({'albumartists': ['Artist1', 'Artist2']})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(loaded_metadata.getall('albumartists'), ['Artist1', 'Artist2'])

        @skipUnlessTestfile
        def test_invalid_metadata_block_picture_nobase64(self):
            metadata = {'metadata_block_picture': 'notbase64'}
            save_raw(self.filename, metadata)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(0, len(loaded_metadata.images))

        @skipUnlessTestfile
        def test_invalid_metadata_block_picture_noflacpicture(self):
            metadata = {'metadata_block_picture': base64.b64encode(b'notaflacpictureblock').decode('ascii')}
            save_raw(self.filename, metadata)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(0, len(loaded_metadata.images))

        @skipUnlessTestfile
        def test_legacy_coverart(self):
            save_raw(self.filename, {'coverart': PNG_BASE64})
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(1, len(loaded_metadata.images))
            first_image = loaded_metadata.images[0]
            self.assertEqual('image/png', first_image.mimetype)
            self.assertEqual(69, first_image.datalength)

        @skipUnlessTestfile
        def test_clear_tags_preserve_legacy_coverart(self):
            save_raw(self.filename, {'coverart': PNG_BASE64})
            config.setting['clear_existing_tags'] = True
            config.setting['preserve_images'] = True
            metadata = save_and_load_metadata(self.format_registry, self.filename, Metadata())
            self.assertEqual(1, len(metadata.images))
            config.setting['preserve_images'] = False
            metadata = save_and_load_metadata(self.format_registry, self.filename, Metadata())
            self.assertEqual(0, len(metadata.images))

        @skipUnlessTestfile
        def test_invalid_legacy_coverart_nobase64(self):
            metadata = {'coverart': 'notbase64'}
            save_raw(self.filename, metadata)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(0, len(loaded_metadata.images))

        @skipUnlessTestfile
        def test_invalid_legacy_coverart_noimage(self):
            metadata = {'coverart': base64.b64encode(b'invalidimagedata').decode('ascii')}
            save_raw(self.filename, metadata)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(0, len(loaded_metadata.images))

        def test_supports_extended_tags(self):
            performer_tag = "performer:accordéon clavier « boutons »"
            self.assertTrue(self.format.supports_tag(performer_tag))
            self.assertTrue(self.format.supports_tag('lyrics:foó'))
            self.assertTrue(self.format.supports_tag('comment:foó'))

        @skipUnlessTestfile
        def test_delete_totaldiscs_totaltracks(self):
            # Create a test file that contains only disctotal / tracktotal,
            # but not totaldiscs and totaltracks
            save_raw(
                self.filename,
                {
                    'disctotal': '3',
                    'tracktotal': '2',
                },
            )
            metadata = Metadata()
            del metadata['totaldiscs']
            del metadata['totaltracks']
            save_metadata(self.format_registry, self.filename, metadata)
            loaded_metadata = load_raw(self.filename)
            self.assertNotIn('disctotal', loaded_metadata)
            self.assertNotIn('totaldiscs', loaded_metadata)
            self.assertNotIn('tracktotal', loaded_metadata)
            self.assertNotIn('totaltracks', loaded_metadata)

        @skipUnlessTestfile
        def test_delete_totals_without_aliases(self):
            raw = load_raw(self.filename)
            for alias in ('tracktotal', 'disctotal'):
                if alias in raw:
                    del raw[alias]
            raw['totaltracks'] = '12'
            raw['totaldiscs'] = '2'
            raw.save()

            metadata = load_metadata(self.format_registry, self.filename)
            del metadata['totaltracks']
            del metadata['totaldiscs']
            save_metadata(self.format_registry, self.filename, metadata)

            raw = load_raw(self.filename)
            self.assertNotIn('totaltracks', raw)
            self.assertNotIn('totaldiscs', raw)

        @skipUnlessTestfile
        def test_delete_typed_tags_consecutive_entries(self):
            # Deleting a typed performer / comment must remove all matching
            # entries, even when they are consecutive in the file
            for name in ('performer', 'comment'):
                with self.subTest(name=name):
                    save_raw(
                        self.filename,
                        {
                            name: [
                                'A (guitar)',
                                'B (guitar)',
                                'C (guitar)',
                                'D (guitar)',
                                'E (bass)',
                            ],
                        },
                    )
                    metadata = Metadata()
                    del metadata[f'{name}:guitar']
                    save_metadata(self.format_registry, self.filename, metadata)
                    raw = load_raw(self.filename)
                    self.assertEqual(['E (bass)'], list(raw[name]))

        @skipUnlessTestfile
        def test_delete_untyped_tags_consecutive_entries(self):
            # Deleting a plain performer / comment must remove all entries
            # without a type, even when they are consecutive in the file
            for name in ('performer', 'comment'):
                with self.subTest(name=name):
                    save_raw(self.filename, {name: ['A', 'B', 'C', 'D (bass)']})
                    metadata = Metadata()
                    del metadata[name]
                    save_metadata(self.format_registry, self.filename, metadata)
                    raw = load_raw(self.filename)
                    self.assertEqual(['D (bass)'], list(raw[name]))

        @skipUnlessTestfile
        def test_delete_invalid_tagname(self):
            # Deleting tags that are not valid Vorbis tag names must not trigger
            # an error
            for invalid_tag in INVALID_KEYS:
                metadata = Metadata()
                del metadata[invalid_tag]
                save_metadata(self.format_registry, self.filename, metadata)

        @skipUnlessTestfile
        def test_load_strip_trailing_null_char(self):
            save_raw(
                self.filename,
                {
                    'date': '2023-04-18\0',
                    'title': 'foo\0',
                },
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual('2023-04-18', metadata['date'])
            self.assertEqual('foo', metadata['title'])

        @skipUnlessTestfile
        def test_unsyncedlyrics_mapped_to_lyrics(self):
            # UNSYNCEDLYRICS is a de facto Vorbis comment tag used by Mp3tag
            # and Bandcamp.  It should be read as lyrics.
            # See https://tickets.metabrainz.org/browse/PICARD-3199
            save_raw(
                self.filename,
                {
                    'unsyncedlyrics': 'Plain text lyrics',
                },
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual('Plain text lyrics', metadata['lyrics'])

        @skipUnlessTestfile
        def test_unsyncedlyrics_with_description_mapped_to_lyrics(self):
            save_raw(
                self.filename,
                {
                    'unsyncedlyrics:desc': 'Lyrics with description',
                },
            )
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual('Lyrics with description', metadata['lyrics:desc'])

        @skipUnlessTestfile
        def test_delete_lyrics_preserves_remaining_values(self):
            cases = (
                ('lyrics:eng:original', 'lyrics:spa:translation'),
                ('lyrics:eng:original', 'lyrics'),
                ('lyrics', 'lyrics:eng:original'),
            )
            for deleted, remaining in cases:
                with self.subTest(deleted=deleted, remaining=remaining):
                    metadata = Metadata({deleted: 'Deleted text', remaining: 'Remaining text'})
                    save_metadata(self.format_registry, self.filename, metadata)

                    del metadata[deleted]
                    save_metadata(self.format_registry, self.filename, metadata)
                    loaded = load_metadata(self.format_registry, self.filename)
                    self.assertEqual(['Remaining text'], loaded.getall('lyrics'))

                    del metadata[remaining]
                    save_metadata(self.format_registry, self.filename, metadata)
                    loaded = load_metadata(self.format_registry, self.filename)
                    self.assertEqual([], loaded.getall('lyrics'))

        @skipUnlessTestfile
        def test_delete_qualified_lyrics_after_reload(self):
            metadata = Metadata({'lyrics:eng:original': 'English text', 'lyrics:spa:translation': 'Spanish text'})
            save_metadata(self.format_registry, self.filename, metadata)

            # The qualifiers are not stored, both values load as plain `lyrics`
            loaded = load_metadata(self.format_registry, self.filename)
            del loaded['lyrics:eng:original']
            save_metadata(self.format_registry, self.filename, loaded)

            reloaded = load_metadata(self.format_registry, self.filename)
            self.assertEqual(['English text', 'Spanish text'], reloaded.getall('lyrics'))

        @skipUnlessTestfile
        def test_unsyncedlyrics_saved_as_lyrics(self):
            # After loading UNSYNCEDLYRICS and re-saving with clear_existing_tags,
            # the tag should be written as LYRICS (the Hydrogenaudio standard
            # name) and the old UNSYNCEDLYRICS tag should be removed.
            save_raw(
                self.filename,
                {
                    'unsyncedlyrics': 'Test lyrics',
                },
            )
            config.setting['clear_existing_tags'] = True
            metadata = load_metadata(self.format_registry, self.filename)
            save_metadata(self.format_registry, self.filename, metadata)
            raw = load_raw(self.filename)
            self.assertIn('LYRICS', raw)
            self.assertNotIn('UNSYNCEDLYRICS', raw)
            self.assertEqual('Test lyrics', raw['LYRICS'][0])


class FLACTest(CommonVorbisTests.VorbisTestCase):
    testfile = 'test.flac'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~format': 'FLAC',
            '~filesize': '6546',
        }
    )
    unexpected_info = ('~video',)

    @skipUnlessTestfile
    def test_preserve_waveformatextensible_channel_mask(self):
        config.setting['clear_existing_tags'] = True
        original_metadata = load_metadata(self.format_registry, self.filename)
        self.assertEqual(original_metadata['~waveformatextensible_channel_mask'], '0x3')
        new_metadata = save_and_load_metadata(self.format_registry, self.filename, original_metadata)
        self.assertEqual(new_metadata['~waveformatextensible_channel_mask'], '0x3')

    @skipUnlessTestfile
    def test_clear_tags_preserve_legacy_coverart(self):
        # FLAC does not use the cover art tags but has its separate image implementation
        pic = Picture()
        pic.data = load_coverart_file('mb.png')
        save_raw(
            self.filename,
            {
                'coverart': PNG_BASE64,
                'metadata_block_picture': base64.b64encode(pic.write()).decode('ascii'),
            },
        )
        config.setting['clear_existing_tags'] = True
        config.setting['preserve_images'] = True
        metadata = save_and_load_metadata(self.format_registry, self.filename, Metadata())
        self.assertEqual(0, len(metadata.images))

    @skipUnlessTestfile
    def test_sort_pics_after_tags(self):
        # First save file with pic block before tags
        pic = Picture()
        pic.data = load_coverart_file('mb.png')
        f = load_raw(self.filename)
        f.metadata_blocks.insert(1, pic)
        f.save()

        # Save the file with Picard
        metadata = Metadata()
        save_metadata(self.format_registry, self.filename, metadata)

        # Load raw file and verify picture block position
        f = load_raw(self.filename)
        tagindex = f.metadata_blocks.index(f.tags)
        haspics = False
        for b in f.metadata_blocks:
            if b.code == Picture.code:
                haspics = True
                self.assertGreater(f.metadata_blocks.index(b), tagindex)
        self.assertTrue(haspics, "Picture block expected, none found")

    @patch.object(vorbis, 'flac_remove_empty_seektable')
    def test_setting_fix_missing_seekpoints_flac(self, mock_flac_remove_empty_seektable):
        save_metadata(self.format_registry, self.filename, Metadata())
        mock_flac_remove_empty_seektable.assert_not_called()
        self.set_config_values({'fix_missing_seekpoints_flac': True})
        save_metadata(self.format_registry, self.filename, Metadata())
        mock_flac_remove_empty_seektable.assert_called_once()

    @skipUnlessTestfile
    def test_flac_remove_empty_seektable_remove_empty(self):
        f = load_raw(self.filename)
        # Add an empty seek table
        seektable = SeekTable(None)
        f.seektable = seektable
        f.metadata_blocks.append(seektable)
        # This is a zero length file. The empty seektable should get removed
        vorbis.flac_remove_empty_seektable(f)
        self.assertIsNone(f.seektable)
        self.assertNotIn(seektable, f.metadata_blocks)

    @skipUnlessTestfile
    def test_flac_remove_empty_seektable_keep_existing(self):
        f = load_raw(self.filename)
        # Add an non-empty seek table
        seektable = SeekTable(None)
        seekpoint = SeekPoint(0, 0, 0)
        seektable.seekpoints.append(seekpoint)
        f.seektable = seektable
        f.metadata_blocks.append(seektable)
        # Existing non-empty seektable should be kept
        vorbis.flac_remove_empty_seektable(f)
        self.assertEqual(seektable, f.seektable)
        self.assertIn(seektable, f.metadata_blocks)
        self.assertEqual([seekpoint], f.seektable.seekpoints)


class OggVorbisTest(CommonVorbisTests.VorbisTestCase):
    testfile = 'test.ogg'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~filesize': '5221',
        }
    )


class OggSpxTest(CommonVorbisTests.VorbisTestCase):
    testfile = 'test.spx'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 89,
            '~channels': '2',
            '~bitrate': '29.6',
            '~filesize': '608',
        }
    )
    unexpected_info = ('~video',)


class OggOpusTest(CommonVorbisTests.VorbisTestCase):
    testfile = 'test.opus'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~filesize': '1637',
        }
    )
    unexpected_info = ('~video',)

    @skipUnlessTestfile
    def test_r128_replaygain_tags(self):
        tags = {
            'r128_album_gain': '-2857',
            'r128_track_gain': '-2857',
        }
        self._test_supported_tags(tags)

    def test_leave_picture_dimensions_empty(self):
        cover = CoverArtImage(data=load_coverart_file('mb.jpg'))
        file_save_image(self.format_registry, self.filename, cover)
        raw_metadata = load_raw(self.filename)
        data = raw_metadata['metadata_block_picture'][0]
        image = Picture(base64.standard_b64decode(data))
        self.assertEqual(0, image.width)
        self.assertEqual(0, image.height)
        self.assertEqual(0, image.depth)


class OggTheoraTest(CommonVorbisTests.VorbisTestCase):
    testfile = 'test.ogv'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 520,
            '~bitrate': '200.0',
            '~video': '1',
            '~filesize': '5298',
        }
    )


class OggFlacTest(CommonVorbisTests.VorbisTestCase):
    testfile = 'test-oggflac.oga'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~filesize': '2573',
        }
    )
    unexpected_info = ('~video',)


class VorbisUtilTest(PicardTestCase):
    def test_sanitize_key(self):
        sanitized = vorbis.sanitize_key(' \x1f=}~')
        self.assertEqual(sanitized, ' }')

    def test_is_valid_key(self):
        for key in VALID_KEYS:
            with self.subTest(key=key):
                self.assertTrue(vorbis.is_valid_key(key), '%r is valid' % key)
        for key in INVALID_KEYS:
            with self.subTest(key=key):
                self.assertFalse(vorbis.is_valid_key(key), '%r is invalid' % key)

    def test_flac_sort_pics_after_tags(self):
        pic1 = Picture()
        pic2 = Picture()
        pic3 = Picture()
        tags = VCFLACDict()
        pad = Padding()

        blocks = []
        vorbis.flac_sort_pics_after_tags(blocks)
        self.assertEqual([], blocks)

        blocks = [tags]
        vorbis.flac_sort_pics_after_tags(blocks)
        self.assertEqual([tags], blocks)

        blocks = [tags, pad, pic1]
        vorbis.flac_sort_pics_after_tags(blocks)
        self.assertEqual([tags, pad, pic1], blocks)

        blocks = [pic1, pic2, tags, pad, pic3]
        vorbis.flac_sort_pics_after_tags(blocks)
        self.assertEqual([tags, pic1, pic2, pad, pic3], blocks)

        blocks = [pic1, pic2, pad, pic3]
        vorbis.flac_sort_pics_after_tags(blocks)
        self.assertEqual([pic1, pic2, pad, pic3], blocks)


class FlacCoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.flac'

    @subtest_cases(
        "image_data_attr",
        [
            'jpegdata',
            'pngdata',
        ],
    )
    def test_set_picture_dimensions(self, image_data_attr):
        test = CoverArtImage(data=getattr(self, image_data_attr))
        file_save_image(self.format_registry, self.filename, test)
        raw_metadata = load_raw(self.filename)
        pic = raw_metadata.pictures[0]
        self.assertNotEqual(pic.width, 0)
        self.assertEqual(pic.width, test.width)
        self.assertNotEqual(pic.height, 0)
        self.assertEqual(pic.height, test.height)

    def test_save_large_pics(self):
        # 16 MB image
        data = create_fake_png(b"a" * 1024 * 1024 * 16)
        image = CoverArtImage(data=data)
        file_save_image(self.format_registry, self.filename, image)
        raw_metadata = load_raw(self.filename)
        # Images with more than 16 MB cannot be saved to FLAC
        self.assertEqual(0, len(raw_metadata.pictures))


class OggAudioVideoFileTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.setup_test_format_registry()

    def test_ogg_audio(self):
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test-oggflac.oga', '.oga'),
            vorbis.OggFLACFile,
        )
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test.spx', '.oga'),
            vorbis.OggSpeexFile,
        )
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test.ogg', '.oga'),
            vorbis.OggVorbisFile,
        )
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test.ogg', '.ogx'),
            vorbis.OggVorbisFile,
        )

    def test_ogg_opus(self):
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test.opus', '.oga'),
            vorbis.OggOpusFile,
        )
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test.opus', '.ogg'),
            vorbis.OggOpusFile,
        )

    def test_ogg_video(self):
        self._test_file_is_type(
            self.format_registry.open,
            self._copy_file_tmp('test.ogv', '.ogv'),
            vorbis.OggTheoraFile,
        )

    def test_guess_format_with_factory_classes(self):
        options = (
            vorbis.OggAudioFile,
            vorbis.OggVideoFile,
            vorbis.OggContainerFile,
        )

        guess_format = partial(self.format_registry.guess_format, options=options)

        self._test_file_is_type(
            guess_format,
            self._copy_file_tmp('test.ogv', '.unknown'),
            vorbis.OggTheoraFile,
        )
        self._test_file_is_type(
            guess_format,
            self._copy_file_tmp('test.ogg', '.unknown'),
            vorbis.OggVorbisFile,
        )
        self._test_file_is_type(
            guess_format,
            self._copy_file_tmp('test.spx', '.oga'),
            vorbis.OggSpeexFile,
        )
        self._test_file_is_type(
            guess_format,
            self._copy_file_tmp('test.mp3', '.ogg'),
            None,
        )

    def _test_file_is_type(self, factory, filename, expected_type):
        f = factory(filename)
        if expected_type is None:
            self.assertIsNone(f)
        else:
            self.assertIsInstance(f, expected_type)

    def _copy_file_tmp(self, filename, ext):
        path = os.path.join('test', 'data', filename)
        return self.copy_file_tmp(path, ext)


class OggCoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.ogg'
