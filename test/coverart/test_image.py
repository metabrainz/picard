# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019, 2021-2024, 2026 Philipp Wolfer
# Copyright (C) 2019-2026 Laurent Monin
# Copyright (C) 2024 Giorgio Fontanive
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


from collections import Counter
import os.path
from tempfile import TemporaryDirectory
import unittest

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
    create_image,
    subtest_cases,
)

from picard.const.defaults import DEFAULT_COVER_IMAGE_FILENAME
from picard.const.sys import IS_WIN
from picard.coverart.image import (
    CoverArtImage,
    LocalFileCoverArtImage,
    TagCoverArtImage,
)
from picard.coverart.utils import (
    Id3ImageType,
    types_from_id3,
)
from picard.file import File
from picard.metadata import Metadata
from picard.util.filenaming import WinPathTooLong


class TagCoverArtImageTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')

    def test_repr_str_1(self):
        image_type = Id3ImageType.COVER_FRONT
        image = TagCoverArtImage(
            file='testfilename',
            tag='tag',
            types=types_from_id3(image_type),
            comment='description',
            support_types=True,
            data=None,
            id3_type=image_type,
            is_front=True,
        )
        expected = "TagCoverArtImage('testfilename', tag='tag', types=['front'], support_types=True, support_multi_types=False, is_front=True, comment='description')"
        self.assertEqual(expected, repr(image))
        expected = "TagCoverArtImage from 'testfilename' of type front and comment 'description'"
        self.assertEqual(expected, str(image))


class CoverArtImageTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')

    def test_repr_str_1(self):
        image = CoverArtImage(
            url='url',
            types=["booklet", "front"],
            comment='comment',
            support_types=True,
            support_multi_types=True,
        )
        expected = "CoverArtImage(url='url', types=['booklet', 'front'], support_types=True, support_multi_types=True, comment='comment')"
        self.assertEqual(expected, repr(image))
        expected = "CoverArtImage from url of type booklet,front and comment 'comment'"
        self.assertEqual(expected, str(image))

    def test_repr_str_2(self):
        image = CoverArtImage()
        expected = "CoverArtImage(support_types=False, support_multi_types=False)"
        self.assertEqual(expected, repr(image))
        expected = "CoverArtImage"
        self.assertEqual(expected, str(image))

    def test_is_front_image_no_types(self):
        image = create_image(b'a')
        self.assertTrue(image.is_front_image())
        self.assertEqual(Id3ImageType.COVER_FRONT, image.id3_type)
        image.can_be_saved_to_metadata = False
        self.assertFalse(image.is_front_image())

    def test_is_front_image_types_supported(self):
        image = create_image(b'a', types=["booklet", "front"], support_types=True)
        self.assertTrue(image.is_front_image())
        image.is_front = False
        self.assertFalse(image.is_front_image())
        image = create_image(b'a', support_types=True)
        self.assertFalse(image.is_front_image())

    def test_is_front_image_no_types_supported(self):
        image = create_image(b'a', types=["back"], support_types=False)
        self.assertTrue(image.is_front_image())
        self.assertEqual(Id3ImageType.COVER_FRONT, image.id3_type)

    def test_is_front_override_image_types(self):
        image = create_image(b'a', types=["booklet", "back"], support_types=True, is_front=True)
        self.assertTrue(image.is_front_image())
        image.is_front = False
        self.assertFalse(image.is_front_image())

    def test_maintype(self):
        self.assertEqual("front", create_image(b'a').maintype)
        self.assertEqual("front", create_image(b'a', support_types=True).maintype)
        self.assertEqual("front", create_image(b'a', types=["back", "front"], support_types=True).maintype)
        self.assertEqual("back", create_image(b'a', types=["back", "medium"], support_types=True).maintype)
        self.assertEqual("front", create_image(b'a', types=["back", "medium"], support_types=False).maintype)

    def test_normalized_types(self):
        self.assertEqual(("front",), create_image(b'a').normalized_types())
        self.assertEqual(("-",), create_image(b'a', support_types=True).normalized_types())
        self.assertEqual(("front",), create_image(b'a', types=["front"], support_types=True).normalized_types())
        self.assertEqual(
            (
                "front",
                "back",
            ),
            create_image(b'a', types=["back", "front"], support_types=True).normalized_types(),
        )
        self.assertEqual(
            (
                "back",
                "medium",
            ),
            create_image(b'a', types=["medium", "back"], support_types=True).normalized_types(),
        )
        self.assertEqual(
            ("front",),
            create_image(b'a', types=["back", "medium"], support_types=False).normalized_types(),
        )

    def test_id3_type_derived(self):
        self.assertEqual(Id3ImageType.COVER_FRONT, create_image(b'a').id3_type)
        self.assertEqual(Id3ImageType.COVER_FRONT, create_image(b'a', support_types=True).id3_type)
        self.assertEqual(
            Id3ImageType.COVER_FRONT,
            create_image(b'a', types=["back", "front"], support_types=True).id3_type,
        )
        self.assertEqual(
            Id3ImageType.COVER_BACK,
            create_image(b'a', types=["back", "medium"], support_types=True).id3_type,
        )
        self.assertEqual(
            Id3ImageType.COVER_FRONT,
            create_image(b'a', types=["back", "medium"], support_types=False).id3_type,
        )
        self.assertEqual(Id3ImageType.MEDIA, create_image(b'a', types=["medium"], support_types=True).id3_type)
        self.assertEqual(Id3ImageType.LEAFLET_PAGE, create_image(b'a', types=["booklet"], support_types=True).id3_type)
        self.assertEqual(Id3ImageType.OTHER, create_image(b'a', types=["spine"], support_types=True).id3_type)
        self.assertEqual(Id3ImageType.OTHER, create_image(b'a', types=["sticker"], support_types=True).id3_type)

    def test_id3_type_explicit(self):
        image = create_image(b'a', types=["back"], support_types=True)
        for id3_type in Id3ImageType:
            image.id3_type = id3_type
            self.assertEqual(id3_type, image.id3_type)
        image.id3_type = None
        self.assertEqual(Id3ImageType.COVER_BACK, image.id3_type)

    def test_id3_type_value_error(self):
        image = create_image(b'a')
        for invalid_value in ('foo', 200, -1):
            with self.assertRaises(ValueError):
                image.id3_type = invalid_value

    def test_init_invalid_id3_type(self):
        cases = (
            (CoverArtImage, []),
            (TagCoverArtImage, [File('test.mp3')]),
        )
        for image_class, args in cases:
            image = image_class(*args, id3_type=255)
            self.assertEqual(image.id3_type, Id3ImageType.OTHER)

    def test_compare_without_type(self):
        image1 = create_image(b'a', types=["front"])
        image2 = create_image(b'a', types=["back"])
        image3 = create_image(b'a', types=["back"], support_types=True)
        image4 = create_image(b'b', types=["front"])

        self.assertEqual(image1, image2)
        self.assertEqual(image1, image3)
        self.assertNotEqual(image1, image4)

    def test_compare_with_primary_type(self):
        image1 = create_image(b'a', types=["front"], support_types=True)
        image2 = create_image(b'a', types=["front", "booklet"], support_types=True, support_multi_types=True)
        image3 = create_image(b'a', types=["back"], support_types=True)
        image4 = create_image(b'b', types=["front"], support_types=True)
        image5 = create_image(b'a', types=[], support_types=True)
        image6 = create_image(b'a', types=[], support_types=True)

        self.assertEqual(image1, image2)
        self.assertNotEqual(image1, image3)
        self.assertNotEqual(image1, image4)
        self.assertNotEqual(image3, image5)
        self.assertEqual(image5, image6)

    def test_compare_with_multiple_types(self):
        image1 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True)
        image2 = create_image(b'a', types=["front", "booklet"], support_types=True, support_multi_types=True)
        image3 = create_image(b'a', types=["front", "booklet"], support_types=True, support_multi_types=True)
        image4 = create_image(b'b', types=["front", "booklet"], support_types=True, support_multi_types=True)

        self.assertNotEqual(image1, image2)
        self.assertEqual(image2, image3)
        self.assertNotEqual(image2, image4)

    def test_lt_type1(self):
        image1 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True)
        image2 = create_image(b'b', types=["booklet"], support_types=True, support_multi_types=True)
        self.assertLess(image1, image2)

    def test_lt_type2(self):
        image1 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True)
        image2 = create_image(b'b', types=["booklet", "front"], support_types=True, support_multi_types=True)
        self.assertLess(image1, image2)

    def test_lt_type3(self):
        image1 = create_image(b'a', types=["back"], support_types=True, support_multi_types=True)
        image2 = create_image(b'b', types=["-"], support_types=True, support_multi_types=True)
        self.assertLess(image1, image2)

    def test_lt_comment1(self):
        image1 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True)
        image2 = create_image(b'b', types=["front"], support_types=True, support_multi_types=True, comment='b')
        self.assertLess(image1, image2)

    def test_lt_comment2(self):
        image1 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True, comment='a')
        image2 = create_image(b'b', types=["front"], support_types=True, support_multi_types=True, comment='b')
        self.assertLess(image1, image2)

    def test_lt_comment3(self):
        image1 = create_image(b'b', types=["back"], support_types=False, comment='a')  # not supporting types = front
        image2 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True, comment='b')
        self.assertLess(image1, image2)

    def test_lt_datahash(self):
        image1 = create_image(b'zz', types=["front"], support_types=True, support_multi_types=True, comment='a')
        image2 = create_image(b'xx', types=["front"], support_types=True, support_multi_types=True, comment='a')
        self.assertLess(image1, image2)

    def test_sorted_images(self):
        image1 = create_image(b'a', types=["front"], support_types=True, support_multi_types=True)
        image2 = create_image(b'a', types=["booklet"], support_types=True, support_multi_types=True)
        image3 = create_image(
            b'a', types=["front", "booklet"], support_types=True, support_multi_types=True, comment='a'
        )
        image4 = create_image(
            b'b', types=["front", "booklet"], support_types=True, support_multi_types=True, comment='b'
        )

        result = sorted([image4, image3, image2, image1])
        self.maxDiff = None
        self.assertEqual(result, [image1, image3, image4, image2])

    def test_set_data(self):
        imgdata = create_fake_png(b'a')
        imgdata2 = create_fake_png(b'xxx')
        # set data once
        coverartimage = CoverArtImage(data=imgdata2)
        tmp_file = coverartimage.tempfile_filename
        filesize = os.path.getsize(tmp_file)
        # ensure file was written, and check its length
        self.assertEqual(filesize, len(imgdata2))
        self.assertEqual(coverartimage.data, imgdata2)

        # set data again, with another payload
        coverartimage.set_data(imgdata)

        tmp_file = coverartimage.tempfile_filename
        filesize = os.path.getsize(tmp_file)
        # check file length again
        self.assertEqual(filesize, len(imgdata))
        self.assertEqual(coverartimage.data, imgdata)

    def test_data(self):
        data = create_fake_png(b'a')
        image = CoverArtImage(data=data)
        self.assertEqual(image.data, data)

    def test_data_is_none(self):
        image = CoverArtImage(data=None)
        self.assertIsNone(image.data)

    def test_save(self):
        self.set_config_values(
            {
                'image_type_as_filename': True,
                'windows_compatibility': True,
                'win_compat_replacements': {},
                'windows_long_paths': False,
                'replace_spaces_with_underscores': False,
                'replace_dir_separator': '_',
                'enabled_plugins': [],
                'ascii_filenames': False,
                'save_images_overwrite': False,
            }
        )
        metadata = Metadata()
        counters = Counter()
        with TemporaryDirectory() as d:
            image1 = create_image(b'a', types=['back'], support_types=True)
            expected_filename = os.path.join(d, 'back.png')
            counter_filename = os.path.join(d, 'back')
            image1.save(d, metadata, counters)
            self.assertTrue(os.path.exists(expected_filename))
            self.assertEqual(len(image1.data), os.path.getsize(expected_filename))
            self.assertEqual(1, counters[counter_filename])
            image2 = create_image(b'bb', types=['back'], support_types=True)
            image2.save(d, metadata, counters)
            expected_filename_2 = os.path.join(d, 'back (1).png')
            self.assertTrue(os.path.exists(expected_filename_2))
            self.assertEqual(len(image2.data), os.path.getsize(expected_filename_2))
            self.assertEqual(2, counters[counter_filename])

    def test_set_external_file_data(self):
        image = CoverArtImage(
            comment='Foo', types=['back', 'spine'], support_types=True, support_multi_types=True, is_front=True
        )
        self.assertIsNone(image.external_file_coverart)
        image.set_external_file_data(create_fake_png())
        self.assertIsNotNone(image.external_file_coverart)
        self.assertEqual(image.external_file_coverart.comment, image.comment)
        self.assertEqual(image.external_file_coverart.types, image.types)
        self.assertEqual(image.external_file_coverart.support_types, image.support_types)
        self.assertEqual(image.external_file_coverart.support_multi_types, image.support_multi_types)
        self.assertEqual(image.external_file_coverart.is_front, image.is_front)


class CoverArtImageMakeFilenameTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.image = create_image(b'a', types=['back'], support_types=True)
        self.metadata = Metadata()
        self.set_config_values(
            {
                'windows_compatibility': False,
                'win_compat_replacements': {},
                'enabled_plugins': [],
                'ascii_filenames': False,
                'replace_spaces_with_underscores': False,
                'replace_dir_separator': '_',
            }
        )

    def compare_paths(self, path1, path2):
        self.assertEqual(
            os.path.normpath(path1),
            os.path.normpath(path2),
        )

    @subtest_cases(
        "tags,name,dirpath,expected",
        {
            'plain name': ({}, 'AlbumArt', '/music/albumart', '/music/albumart/AlbumArt'),
            'script producing nothing falls back to the default name': (
                {},
                '$noop()',
                '/music/albumart',
                os.path.join('/music/albumart/', DEFAULT_COVER_IMAGE_FILENAME),
            ),
            'relative path with a variable': (
                {'album': 'TheAlbum'},
                "../covers/%album%",
                "/music/album",
                '/music/covers/TheAlbum',
            ),
            'absolute path ignores the directory': (
                {},
                '/foo/bar/AlbumArt',
                '/music/albumart',
                '/foo/bar/AlbumArt',
            ),
        },
    )
    def test_make_image_filename(self, tags, name, dirpath, expected):
        filename = self.image._make_image_filename(
            name,
            dirpath,
            Metadata(tags),
            win_compat=False,
            win_shorten_path=False,
        )
        self.compare_paths(expected, filename)

    @unittest.skipUnless(IS_WIN, "windows test")
    def test_make_image_filename_absolute_path_no_common_base(self):
        filename = self.image._make_image_filename(
            'D:/foo/AlbumArt',
            'C:/music',
            self.metadata,
            win_compat=False,
            win_shorten_path=False,
        )
        self.compare_paths('D:\\foo\\AlbumArt', filename)

    def test_make_image_filename_script(self):
        cover_script = '%album%-$if($eq(%coverart_maintype%,front),cover,%coverart_maintype%)'
        self.metadata['album'] = 'TheAlbum'
        filename = self.image._make_image_filename(
            cover_script,
            "/music/",
            self.metadata,
            win_compat=False,
            win_shorten_path=False,
        )
        self.compare_paths('/music/TheAlbum-back', filename)

    def test_make_image_filename_save_path(self):
        self.set_config_values({'windows_compatibility': True})
        filename = self.image._make_image_filename(
            ".co:ver",
            "/music/albumart",
            self.metadata,
            win_compat=True,
            win_shorten_path=False,
        )
        self.compare_paths('/music/albumart/_co_ver', filename)

    def test_make_image_filename_win_shorten_path(self):
        requested_path = "/" + 300 * "a" + "/cover"
        expected_path = "/" + 226 * "a" + "/cover"
        filename = self.image._make_image_filename(
            requested_path,
            "/music/albumart",
            self.metadata,
            win_compat=False,
            win_shorten_path=True,
        )
        self.compare_paths(expected_path, filename)

    def test_make_image_filename_win_shorten_path_too_long_base_path(self):
        base_path = '/' + 244 * 'a'
        with self.assertRaises(WinPathTooLong):
            self.image._make_image_filename(
                "cover",
                base_path,
                self.metadata,
                win_compat=False,
                win_shorten_path=True,
            )


class LocalFileCoverArtImageTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')

    def test_set_file_url(self):
        path = '/some/path/image.jpeg'
        image = LocalFileCoverArtImage(path)
        self.assertEqual(image.url.toString(), 'file://' + path)

    def test_support_types(self):
        path = '/some/path/image.jpeg'
        image = LocalFileCoverArtImage(path)
        self.assertFalse(image.support_types)
        self.assertFalse(image.support_multi_types)
        image = LocalFileCoverArtImage(path, support_types=True)
        self.assertTrue(image.support_types)
        self.assertFalse(image.support_multi_types)
        image = LocalFileCoverArtImage(path, support_multi_types=True)
        self.assertFalse(image.support_types)
        self.assertTrue(image.support_multi_types)

    @subtest_cases(
        "is_front,expected_is_front,expected_is_front_image",
        {
            'explicit true': (True, True, True),
            'explicit false overrides front type': (False, False, False),
            'none falls back to front type': (None, None, True),
        },
    )
    def test_is_front(self, is_front, expected_is_front, expected_is_front_image):
        path = '/some/path/image.jpeg'
        image = LocalFileCoverArtImage(path, types=['front'], support_types=True, is_front=is_front)
        self.assertIs(image.is_front, expected_is_front)
        self.assertIs(image.is_front_image(), expected_is_front_image)

    def test_is_front_default_is_none(self):
        image = LocalFileCoverArtImage('/some/path/image.jpeg', types=['front'], support_types=True)
        self.assertIsNone(image.is_front)
        self.assertTrue(image.is_front_image())

    @unittest.skipUnless(IS_WIN, "windows test")
    def test_windows_path(self):
        path = 'C:\\Music\\somefile.mp3'
        image = LocalFileCoverArtImage(path)
        self.assertEqual(image.url.toLocalFile(), 'C:/Music/somefile.mp3')


class SecondLocalFrontImageSaveTest(PicardTestCase):
    """PICARD-3664: a second local front image is not saved again next to its own file"""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.set_config_values(
            {
                'windows_compatibility': False,
                'win_compat_replacements': {},
                'windows_long_paths': False,
                'enabled_plugins': [],
                'ascii_filenames': False,
                'replace_spaces_with_underscores': False,
                'replace_dir_separator': '_',
            }
        )

    @subtest_cases(
        "cover_image_filename,image_type_as_filename,overwrite,second,external,source_dir",
        {
            'numbered target file name': ('folder', False, False, 'front.png', False, ''),
            'both settings enabled, similar file name': ('cover', True, True, 'cover2.png', False, ''),
            'cover file name, only overwrite enabled': ('cover', False, True, 'cover.png', False, ''),
            'cover file name, only image types enabled': ('cover', True, False, 'cover.png', False, ''),
            'year in parentheses': ('cover', False, False, 'folder (1997).png', False, ''),
            'separate data for external files': ('cover', True, False, 'folder.png', True, ''),
            'files moved before the save': ('cover', True, False, 'folder.png', False, 'old'),
        },
    )
    def test_only_original_files_remain(
        self, cover_image_filename, image_type_as_filename, overwrite, second, external, source_dir
    ):
        self.set_config_values(
            {
                'cover_image_filename': cover_image_filename,
                'image_type_as_filename': image_type_as_filename,
                'save_images_overwrite': overwrite,
            }
        )
        primary = cover_image_filename + '.gif'
        counters = Counter()
        with TemporaryDirectory() as d:
            for name, data, is_front in ((primary, b'GIF89a' + bytes(10), True), (second, create_fake_png(), False)):
                with open(os.path.join(d, name), 'wb') as f:
                    f.write(data)
                source = os.path.join(d, source_dir, name)
                image = LocalFileCoverArtImage(source, types=['front'], support_types=True, is_front=is_front)
                image.set_data(data)
                if external:
                    image.set_external_file_data(data)
                image.save(d, Metadata(), counters)
            self.assertEqual(sorted(os.listdir(d)), [primary, second])
        # The skipped image still takes its number
        self.assertEqual(sum(counters.values()), 2)

    @subtest_cases(
        "url,is_front,extra,settings,saved",
        {
            'is_front not set': ('file:///old/folder.png', None, b'bb', {}, 'cover.png'),
            'changed image data': ('file:///old/folder.png', False, b'changed', {}, 'cover.png'),
            'numbered source file': ('file:///old/folder (1).png', False, b'bb', {}, 'cover.png'),
            'two-digit number': ('file:///old/folder (12).png', False, b'bb', {}, 'cover.png'),
            'cover file name, both settings enabled': (
                'file:///old/Folder.png',
                False,
                b'bb',
                {'cover_image_filename': 'FOLDER', 'image_type_as_filename': True, 'save_images_overwrite': True},
                'front.png',
            ),
            'default cover file name, both settings enabled': (
                'file:///old/cover.png',
                False,
                b'bb',
                {'cover_image_filename': '', 'image_type_as_filename': True, 'save_images_overwrite': True},
                'front.png',
            ),
            'file is not in the target folder': (
                'file:///old/folder.png',
                False,
                b'bb',
                {'cover_image_filename': 'art/cover'},
                'art/cover.png',
            ),
            'not a local file': ('https://example.com/folder.png', False, b'bb', {}, 'cover.png'),
            'no URL': (None, False, b'bb', {}, 'cover.png'),
        },
    )
    def test_image_is_still_saved(self, url, is_front, extra, settings, saved):
        defaults = {'cover_image_filename': 'cover', 'image_type_as_filename': False, 'save_images_overwrite': False}
        self.set_config_values(defaults | settings)
        with TemporaryDirectory() as d:
            if url:
                with open(os.path.join(d, os.path.basename(url)), 'wb') as f:
                    f.write(create_fake_png(b'bb'))
            create_image(extra, types=['front'], support_types=True, url=url, is_front=is_front).save(
                d, Metadata(), Counter()
            )
            with open(os.path.join(d, saved), 'rb') as f:
                self.assertEqual(f.read(), create_fake_png(extra))
