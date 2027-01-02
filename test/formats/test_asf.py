# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019-2021, 2024-2026 Philipp Wolfer
# Copyright (C) 2020-2022, 2025-2026 Laurent Monin
# Copyright (C) 2024 Suryansh Shakya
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


from types import MappingProxyType

from mutagen.asf import ASFByteArrayAttribute

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
    subtest_cases,
)

from picard.formats import asf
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


# prevent unittest to run tests in those classes
class CommonAsfTests:
    class AsfTestCase(CommonTests.TagFormatsTestCase):
        @skipUnlessTestfile
        def test_lyrics_aliases_preserve_all_values(self):
            cases = (
                (
                    {
                        'lyrics:eng:original': 'English text',
                        'lyrics:spa:translation': 'Spanish text',
                    },
                    ['English text', 'Spanish text'],
                ),
                (
                    {
                        'lyrics:spa:translation': 'Spanish text',
                        'lyrics:eng:original': 'English text',
                    },
                    ['Spanish text', 'English text'],
                ),
                (
                    {
                        'lyrics': 'English text',
                        'lyrics:spa:translation': 'Spanish text',
                    },
                    ['English text', 'Spanish text'],
                ),
                (
                    {
                        'lyrics': ['English text', 'Spanish text'],
                    },
                    ['English text', 'Spanish text'],
                ),
            )

            for tags, expected in cases:
                with self.subTest(tags=tags):
                    metadata = Metadata(tags)

                    for _unused in range(2):
                        loaded = save_and_load_metadata(
                            self.format_registry,
                            self.filename,
                            metadata,
                        )
                        self.assertEqual(
                            loaded.getall('lyrics'),
                            expected,
                        )

        @skipUnlessTestfile
        def test_reapplying_lyrics_tag_after_reload_does_not_duplicate(self):
            metadata = Metadata()

            for i in range(4):
                metadata['lyrics:eng'] = 'English text'

                metadata = save_and_load_metadata(
                    self.format_registry,
                    self.filename,
                    metadata,
                )

                with self.subTest(save=i + 1):
                    self.assertEqual(
                        metadata.getall('lyrics'),
                        ['English text'],
                    )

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

        def test_supports_tag(self):
            fmt = self.format_registry.extension_to_formats(self.testfile_ext)[0]
            self.assertTrue(fmt.supports_tag('copyright'))
            self.assertTrue(fmt.supports_tag('compilation'))
            self.assertTrue(fmt.supports_tag('bpm'))
            self.assertTrue(fmt.supports_tag('djmixer'))
            self.assertTrue(fmt.supports_tag('discnumber'))
            self.assertTrue(fmt.supports_tag('lyrics:lead'))
            for tag in self.replaygain_tags.keys():
                with self.subTest(tag=tag):
                    self.assertTrue(fmt.supports_tag(tag))

        @skipUnlessTestfile
        def test_albumartists(self):
            metadata = Metadata({'albumartists': ['Artist1', 'Artist2']})
            loaded_metadata = save_and_load_metadata(self.format_registry, self.filename, metadata)
            self.assertEqual(loaded_metadata.getall('albumartists'), ['Artist1', 'Artist2'])

        @skipUnlessTestfile
        @subtest_cases(
            'preserved_tags,new_rating,expected',
            [
                (['rating'], '3', [50]),
                (['rating'], '2', [39]),
                (['rating'], None, [50]),
                (['artist'], None, []),
            ],
        )
        def test_preserve_rating(self, preserved_tags, new_rating, expected):
            # PICARD-3088
            filename = self.copy_of_original_testfile()
            self.set_config_values({'clear_existing_tags': True, 'preserved_tags': preserved_tags})
            save_raw(filename, {'WM/SharedUserRating': 50})
            file = self.format_registry.open(filename)
            file._copy_loaded_metadata(file._load(filename))
            self.assertEqual('3', file.metadata['~rating'])
            metadata = Metadata({'title': 'New title'})
            if new_rating:
                metadata['~rating'] = new_rating
            file._save(filename, metadata)
            self.assertEqual(expected, [int(v) for v in load_raw(filename).tags.get('WM/SharedUserRating', [])])

        @skipUnlessTestfile
        @subtest_cases('preserved_tag,expected', [('rating', '3'), ('rating:user@example.com', '1')])
        def test_copy_metadata_preserves_loaded_rating(self, preserved_tag, expected):
            filename = self.copy_of_original_testfile()
            self.set_config_values({'rating_user_email': 'user@example.com', 'preserved_tags': [preserved_tag]})
            save_raw(filename, {'WM/SharedUserRating': 50})
            file = self.format_registry.open(filename)
            file._copy_loaded_metadata(file._load(filename))
            file.copy_metadata(Metadata({'~rating': '1'}))
            self.assertEqual(expected, file.metadata['~rating'])

        @skipUnlessTestfile
        def test_ci_tags_preserve_case(self):
            # Ensure values are not duplicated on repeated save and are saved
            # case preserving.
            tags = {'Replaygain_Album_Peak': '-6.48 dB'}
            save_raw(self.filename, tags)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            loaded_metadata['replaygain_album_peak'] = '1.0'
            save_metadata(self.format_registry, self.filename, loaded_metadata)
            raw_metadata = load_raw(self.filename)
            self.assertIn('Replaygain_Album_Peak', raw_metadata)
            self.assertEqual(raw_metadata['Replaygain_Album_Peak'][0], loaded_metadata['replaygain_album_peak'])
            self.assertEqual(1, len(raw_metadata['Replaygain_Album_Peak']))
            self.assertNotIn('REPLAYGAIN_ALBUM_PEAK', raw_metadata)

        def _test_invalid_picture(self, invalid_picture_data):
            png_data = create_fake_png(b'x')
            tags = {
                'WM/Picture': [
                    ASFByteArrayAttribute(invalid_picture_data),
                    ASFByteArrayAttribute(asf.pack_image("image/png", png_data)),
                ]
            }
            save_raw(self.filename, tags)
            metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(1, len(metadata.images))
            self.assertEqual(png_data, metadata.images[0].data)

        @skipUnlessTestfile
        def test_ignore_invalid_wm_picture(self):
            # A picture that cannot be unpacked
            self._test_invalid_picture(b'notapicture')


class ASFTest(CommonAsfTests.AsfTestCase):
    testfile = 'test.asf'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 92,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bitrate': '128.0',
            '~filesize': '3744',
        }
    )


class WMATest(CommonAsfTests.AsfTestCase):
    testfile = 'test.wma'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 139,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bitrate': '64.0',
            '~filesize': '8164',
        }
    )
    unexpected_info = ('~video',)


class WMVTest(CommonAsfTests.AsfTestCase):
    testfile = 'test.wmv'
    supports_ratings = True
    expected_info = MappingProxyType(
        {
            'length': 565,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bitrate': '128.0',
            '~video': '1',
            '~filesize': '7373',
        }
    )


class AsfUtilTest(PicardTestCase):
    test_cases = (
        # Empty MIME, description and data
        (('', b'', 2, ''), b'\x02\x00\x00\x00\x00\x00\x00\x00\x00'),
        # MIME, description set, 1 byte data
        (('M', b'x', 2, 'D'), b'\x02\x01\x00\x00\x00M\x00\x00\x00D\x00\x00\x00x'),
        # Empty MIME and description, 3 byte data
        (('', b'abc', 0, ''), b'\x00\x03\x00\x00\x00\x00\x00\x00\x00abc'),
    )

    def test_pack_and_unpack_image(self):
        mime = 'image/png'
        image_data = create_fake_png(b'x')
        image_type = 4
        description = 'testing'
        tag_data = asf.pack_image(mime, image_data, image_type, description)
        expected_length = 5 + 2 * len(mime) + 2 + 2 * len(description) + 2 + len(image_data)
        self.assertEqual(tag_data[0], image_type)
        self.assertEqual(len(tag_data), expected_length)
        self.assertEqual(image_data, tag_data[-len(image_data) :])

        unpacked = asf.unpack_image(tag_data)
        self.assertEqual(mime, unpacked[0])
        self.assertEqual(image_data, unpacked[1])
        self.assertEqual(image_type, unpacked[2])
        self.assertEqual(description, unpacked[3])

    def test_pack_image(self):
        for args, expected in self.test_cases:
            self.assertEqual(expected, asf.pack_image(*args))

    def test_unpack_image(self):
        for expected, packed in self.test_cases:
            self.assertEqual(expected, asf.unpack_image(packed))

    def test_unpack_image_value_errors(self):
        self.assertRaisesRegex(ValueError, "unpack_from requires a buffer of at least 5 bytes", asf.unpack_image, b'')
        self.assertRaisesRegex(
            ValueError, "unpack_from requires a buffer of at least 5 bytes", asf.unpack_image, b'\x02\x01\x00\x00'
        )
        self.assertRaisesRegex(ValueError, "mime: missing data", asf.unpack_image, b'\x00\x00\x00\x00\x00')
        self.assertRaisesRegex(ValueError, "mime: missing data", asf.unpack_image, b'\x04\x19\x00\x00\x00a\x00')
        self.assertRaisesRegex(
            ValueError, "desc: missing data", asf.unpack_image, b'\x04\x19\x00\x00\x00a\x00\x00\x00a\x00'
        )
        self.assertRaisesRegex(
            ValueError, "image data size mismatch", asf.unpack_image, b'\x04\x19\x00\x00\x00a\x00\x00\x00a\x00\x00\x00x'
        )


class AsfCoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.asf'


class WmaCoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.wma'
