# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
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
import os
import re
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import (
    Mock,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.const.defaults import DEFAULT_COVER_IMAGE_FILENAME
from picard.const.sys import (
    IS_MACOS,
    IS_WIN,
)
from picard.coverart.image import LocalFileCoverArtImage
from picard.coverart.providers.local import CoverArtProviderLocal
from picard.coverart.setters import (
    CoverArtSetter,
    CoverArtSetterMode,
)
from picard.metadata import Metadata


def _make_fake_gif(payload: bytes) -> bytes:
    """Create minimal fake GIF bytes recognized by imageinfo.identify."""
    return b'GIF89a' + struct.pack('<HH', 100, 100) + payload


class LocalCoverArtTestBase(PicardTestCase):
    def setUp(self):
        super().setUp()
        coverart = Mock()
        coverart.metadata = Metadata()
        self.provider = CoverArtProviderLocal(coverart)
        self.tmpdir = self.mktmpdir()

    def _write_binary_file(self, name, data, base_dir=None):
        path = os.path.join(base_dir or self.tmpdir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def _create_files(self, filenames, base_dir=None):
        for name in filenames:
            path = os.path.join(base_dir or self.tmpdir, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, 'w').close()

    def _filenames(self, results):
        return sorted(os.path.basename(r.url.toLocalFile()) for r in results)

    def _is_front_map(self, results):
        return {os.path.basename(r.url.toLocalFile()): r.is_front for r in results}

    def _load_image_data(self, images):
        for image in images:
            with open(image.url.toLocalFile(), 'rb') as f:
                image.set_data(f.read())

    def _apply_replace(self, images):
        obj = Mock()
        obj.can_show_coverart = True
        # Non-empty so CoverArtSetter._set_image's `if not metadata:` check does not skip it.
        obj.metadata = Metadata({'album': 'Test Album'})
        obj.metadata_images_changed = Mock()
        for image in images:
            CoverArtSetter(CoverArtSetterMode.REPLACE, image, obj)._set_image(obj)
        return obj.metadata.images

    def _save_images(self, images, base_dir=None):
        metadata = Metadata()
        counters = Counter()
        for image in images:
            image.save(base_dir or self.tmpdir, metadata, counters)


class FindLocalImagesRegexTest(LocalCoverArtTestBase):
    def _find(self, regex):
        match_re = re.compile(regex, re.IGNORECASE)
        return list(self.provider.find_local_images(self.tmpdir, match_re))

    def test_simple_match(self):
        self._create_files(['cover.jpg', 'back.jpg'])
        results = self._find(r'cover')
        self.assertEqual(['cover.jpg'], self._filenames(results))

    def test_case_insensitive(self):
        self._create_files(['Cover.JPG', 'FRONT.png'])
        results = self._find(r'front')
        self.assertEqual(['FRONT.png'], self._filenames(results))

    def test_no_match(self):
        self._create_files(['song.mp3', 'notes.txt'])
        results = self._find(r'cover')
        self.assertEqual([], self._filenames(results))

    def test_type_extraction_from_group(self):
        self._create_files(['front.jpg'])
        results = self._find(r'(front)\.jpg')
        self.assertEqual(['front.jpg'], self._filenames(results))
        self.assertIn('front', results[0].types)

    def test_type_extraction_back(self):
        self._create_files(['back.png'])
        results = self._find(r'(back)\.')
        self.assertEqual(['back.png'], self._filenames(results))
        self.assertIn('back', results[0].types)

    def test_no_group_uses_default_types(self):
        self._create_files(['cover.jpg'])
        results = self._find(r'cover\.jpg')
        self.assertEqual(['cover.jpg'], self._filenames(results))
        self.assertEqual(('front',), results[0].types)

    def test_multiple_matches(self):
        self._create_files(['cover.jpg', 'cover.png', 'back.jpg'])
        results = self._find(r'cover\.')
        self.assertEqual(['cover.jpg', 'cover.png'], self._filenames(results))

    def test_match_in_subdirectory(self):
        self._create_files([os.path.join('sub', 'cover.jpg')])
        results = self._find(r'cover')
        self.assertEqual(['cover.jpg'], self._filenames(results))
        self.assertTrue(os.path.exists(results[0].url.toLocalFile()))

    def test_match_with_relative_start_dir(self):
        # Regression: os.walk(current_dir) yields a root that already includes
        # current_dir. The returned filepath must be os.path.join(root,
        # filename); joining current_dir + root + filename double-prepends the
        # base directory when current_dir is relative, producing a path that
        # never exists (so the image is silently dropped).
        self._create_files([os.path.join('sub', 'cover.jpg')])
        match_re = re.compile(r'cover', re.IGNORECASE)
        cwd = os.getcwd()
        try:
            os.chdir(self.tmpdir)
            results = list(self.provider.find_local_images('sub', match_re))
        finally:
            os.chdir(cwd)
        self.assertEqual(['cover.jpg'], self._filenames(results))
        self.assertTrue(os.path.exists(os.path.join(self.tmpdir, results[0].url.toLocalFile())))


class DefaultTypesTest(PicardTestCase):
    def test_default_types_is_single_front(self):
        # Regression: _default_types must be the single-element tuple
        # ('front',), not tuple('front') which explodes into
        # ('f', 'r', 'o', 'n', 't').
        self.assertEqual(('front',), CoverArtProviderLocal._default_types)


class PrimaryFrontCoverTest(LocalCoverArtTestBase):
    def setUp(self):
        super().setUp()
        self.set_config_values(
            {
                'cover_image_filename': 'folder',
                'image_type_as_filename': True,
                'save_images_overwrite': False,
                'save_images_to_files': True,
                'save_images_to_tags': False,
                'windows_compatibility': False,
                'win_compat_replacements': {},
                'windows_long_paths': False,
                'replace_spaces_with_underscores': False,
                'replace_dir_separator': '_',
                'ascii_filenames': False,
            }
        )

    @subtest_cases(
        "overwrite,reverse_order",
        {
            'overwrite off, forward order': (False, False),
            'overwrite off, reverse order': (False, True),
            'overwrite on, reverse order': (True, True),
        },
    )
    def test_folder_and_front_replace_and_save(self, overwrite, reverse_order):
        folder_bytes = _make_fake_gif(b'F' * 200)
        front_bytes = _make_fake_gif(b'R' * 100)
        self.set_config_values({'save_images_overwrite': overwrite})
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        with TemporaryDirectory() as tmpdir:
            folder_path = self._write_binary_file('folder.gif', folder_bytes, base_dir=tmpdir)
            front_path = self._write_binary_file('front.gif', front_bytes, base_dir=tmpdir)

            images = list(self.provider.find_local_images(tmpdir, match_re))

            self.assertEqual(
                ['folder.gif', 'front.gif'],
                [os.path.basename(img.url.toLocalFile()) for img in images],
            )
            self.assertEqual({'folder.gif': True, 'front.gif': False}, self._is_front_map(images))

            self._load_image_data(images)
            ordered_images = list(reversed(images)) if reverse_order else images
            saved_list = self._apply_replace(ordered_images)
            self.assertEqual(2, len(saved_list))
            self._save_images(saved_list, base_dir=tmpdir)
            self.assertEqual(['folder.gif', 'front.gif'], sorted(os.listdir(tmpdir)))
            with open(folder_path, 'rb') as f:
                self.assertEqual(folder_bytes, f.read())
            with open(front_path, 'rb') as f:
                self.assertEqual(front_bytes, f.read())

    def test_non_capturing_regex_marks_primary_and_secondary(self):
        self._create_files(['folder.gif', 'front.gif'])
        match_re = re.compile(r'^(?:folder|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual({'folder.gif': True, 'front.gif': False}, self._is_front_map(images))

    def test_lone_front_file_remains_front_and_saves_as_cover_filename(self):
        front_bytes = _make_fake_gif(b'R' * 100)
        self._write_binary_file('front.gif', front_bytes)
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual(['front.gif'], self._filenames(images))
        self.assertIsNone(images[0].is_front)
        self.assertTrue(images[0].is_front_image())

        self._load_image_data(images)
        self._save_images(images)
        expected_folder_path = os.path.join(self.tmpdir, 'folder.gif')
        self.assertTrue(os.path.exists(expected_folder_path))
        with open(expected_folder_path, 'rb') as f:
            self.assertEqual(front_bytes, f.read())

    def test_folder_and_back(self):
        self._create_files(['folder.gif', 'back.gif'])
        match_re = re.compile(r'^(folder|back)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))
        by_name = {os.path.basename(img.url.toLocalFile()): img for img in images}

        self.assertEqual({'folder.gif': True, 'back.gif': None}, self._is_front_map(images))
        self.assertTrue(by_name['folder.gif'].is_front_image())
        self.assertFalse(by_name['back.gif'].is_front_image())

    def test_empty_cover_image_filename_falls_back_to_default(self):
        self.set_config_values({'cover_image_filename': ''})
        self._create_files([f'{DEFAULT_COVER_IMAGE_FILENAME}.jpg', 'front.jpg'])
        match_re = re.compile(r'^(cover|front)\.jpg$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual(
            {f'{DEFAULT_COVER_IMAGE_FILENAME}.jpg': True, 'front.jpg': False},
            self._is_front_map(images),
        )

    def test_scripted_cover_image_filename_uses_provider_metadata(self):
        self.set_config_values({'cover_image_filename': '%album%'})
        self.provider.metadata = Metadata({'album': 'MyAlbum'})
        self._create_files(['MyAlbum.jpg', 'front.jpg'])
        match_re = re.compile(r'^(myalbum|front)\.jpg$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual({'MyAlbum.jpg': True, 'front.jpg': False}, self._is_front_map(images))

    def test_scripted_parent_dir_with_empty_album_matches_save_target(self):
        self.set_config_values({'cover_image_filename': '../covers/%album%'})
        album_dir = os.path.join(self.tmpdir, 'album')
        self._create_files([f'{DEFAULT_COVER_IMAGE_FILENAME}.jpg', 'front.jpg'], base_dir=album_dir)
        match_re = re.compile(r'^(cover|front)\.jpg$', re.IGNORECASE)

        candidate = LocalFileCoverArtImage(os.path.join(album_dir, 'front.jpg'), types=['front'], support_types=True)
        self.assertEqual(
            os.path.join(self.tmpdir, 'covers'),
            candidate.get_save_filename(album_dir, self.provider.metadata),
        )

        images = list(self.provider.find_local_images(album_dir, match_re))

        self.assertEqual(
            {f'{DEFAULT_COVER_IMAGE_FILENAME}.jpg': None, 'front.jpg': None},
            self._is_front_map(images),
        )

    def test_invalid_script_logs_warning_once_and_leaves_is_front_none(self):
        self.set_config_values({'cover_image_filename': '$unknown('})
        self._create_files([f'{DEFAULT_COVER_IMAGE_FILENAME}.jpg', 'front.jpg'])
        match_re = re.compile(r'^(cover|front)\.jpg$', re.IGNORECASE)

        with patch('picard.coverart.providers.local.log.warning') as mock_warning:
            images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual(
            {f'{DEFAULT_COVER_IMAGE_FILENAME}.jpg': None, 'front.jpg': None},
            self._is_front_map(images),
        )
        mock_warning.assert_called_once()

    def test_win_path_too_long_logs_warning_once_and_leaves_is_front_none(self):
        self.set_config_values(
            {
                'cover_image_filename': '/'.join(['d'] * 200),
                'windows_compatibility': True,
                'windows_long_paths': False,
            }
        )
        self._create_files(['folder.gif', 'front.gif'])
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        with patch('picard.coverart.providers.local.log.warning') as mock_warning:
            images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual({'folder.gif': None, 'front.gif': None}, self._is_front_map(images))
        mock_warning.assert_called_once()

    @subtest_cases(
        "setting,filenames,expected",
        {
            'trailing spaces': ('folder   ', ['folder.gif', 'front.gif'], {'folder.gif': True, 'front.gif': False}),
            # On Windows, ntpath.relpath() calls abspath()/GetFullPathNameW, which strips
            # trailing dots before make_save_path() runs, so save() writes folder.gif.
            'trailing dot': (
                ('folder.', ['folder.gif', 'front.gif'], {'folder.gif': True, 'front.gif': False})
                if IS_WIN
                else ('folder.', ['folder_.gif', 'front.gif'], {'folder_.gif': True, 'front.gif': False})
            ),
        },
    )
    def test_cover_image_filename_windows_compat_normalization(self, setting, filenames, expected):
        self.set_config_values({'cover_image_filename': setting, 'windows_compatibility': True})
        match_re = re.compile(r'^(folder_?|front)\.gif$', re.IGNORECASE)

        with TemporaryDirectory() as tmpdir:
            self._create_files(filenames, base_dir=tmpdir)
            images = list(self.provider.find_local_images(tmpdir, match_re))

        self.assertEqual(expected, self._is_front_map(images))

    @subtest_cases(
        "filenames,expected",
        {
            'root folder.gif does not match covers/folder': (
                ['folder.gif', 'front.gif'],
                {'folder.gif': None, 'front.gif': None},
            ),
            'covers/folder.gif matches covers/folder': (
                [os.path.join('covers', 'folder.gif'), 'front.gif'],
                {os.path.join('covers', 'folder.gif'): True, 'front.gif': None},
            ),
        },
    )
    def test_cover_image_filename_with_directory_prefix(self, filenames, expected):
        self.set_config_values({'cover_image_filename': 'covers/folder'})
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        with TemporaryDirectory() as tmpdir:
            self._create_files(filenames, base_dir=tmpdir)
            images = list(self.provider.find_local_images(tmpdir, match_re))
            by_relpath = {os.path.relpath(img.url.toLocalFile(), tmpdir): img.is_front for img in images}

        self.assertEqual(expected, by_relpath)

    def test_cover_image_filename_non_front_type_not_promoted(self):
        self.set_config_values({'cover_image_filename': 'back'})
        self._create_files(['back.gif', 'front.gif'])
        match_re = re.compile(r'^(back|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual({'back.gif': None, 'front.gif': None}, self._is_front_map(images))

    def test_primary_yielded_before_secondary_prevents_overwrite(self):
        self.set_config_values(
            {
                'cover_image_filename': 'front',
                'image_type_as_filename': True,
                'save_images_overwrite': True,
            }
        )
        cover_bytes = _make_fake_gif(b'C' * 200)
        front_bytes = _make_fake_gif(b'R' * 100)
        self._write_binary_file('cover.gif', cover_bytes)
        front_path = self._write_binary_file('front.gif', front_bytes)
        match_re = re.compile(r'^(cover|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual(['front.gif', 'cover.gif'], [os.path.basename(img.url.toLocalFile()) for img in images])
        self.assertEqual({'front.gif': True, 'cover.gif': False}, self._is_front_map(images))

        self._load_image_data(images)
        saved_list = self._apply_replace(images)
        self._save_images(saved_list)
        with open(front_path, 'rb') as f:
            self.assertEqual(front_bytes, f.read())

    def test_subdirectory_independence(self):
        self._create_files(['folder.gif', os.path.join('sub', 'front.gif')])
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        by_relpath = {os.path.relpath(img.url.toLocalFile(), self.tmpdir): img.is_front for img in images}
        self.assertEqual({'folder.gif': True, os.path.join('sub', 'front.gif'): None}, by_relpath)

    def test_subdirectory_without_audio_does_not_match_root_target(self):
        self._create_files([os.path.join('sub', 'folder.gif'), os.path.join('sub', 'front.gif')])
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        by_relpath = {os.path.relpath(img.url.toLocalFile(), self.tmpdir): img.is_front for img in images}
        self.assertEqual(
            {
                os.path.join('sub', 'folder.gif'): None,
                os.path.join('sub', 'front.gif'): None,
            },
            by_relpath,
        )

    def test_multiple_primary_files_in_same_dir(self):
        self._create_files(['folder.png', 'folder.jpg'])
        match_re = re.compile(r'^(folder)\.(?:jpg|png)$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual(['folder.jpg', 'folder.png'], [os.path.basename(img.url.toLocalFile()) for img in images])
        self.assertEqual({'folder.jpg': True, 'folder.png': False}, self._is_front_map(images))

    @unittest.skipUnless(IS_MACOS, "macOS NFD normalization test")
    def test_cover_image_filename_macos_nfc_matches_nfd_via_samefile(self):
        self.set_config_values({'cover_image_filename': 'caf\xe9'})
        self._create_files(['cafe\u0301.jpg', 'front.jpg'])
        match_re = re.compile(r'^(caf\xe9|cafe\u0301|front)\.jpg$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        self.assertEqual({'cafe\u0301.jpg': True, 'front.jpg': False}, self._is_front_map(images))

    def test_cover_image_filename_case_matches_filesystem(self):
        self.set_config_values({'cover_image_filename': 'FoLdEr'})
        self._create_files(['folder.gif', 'front.gif'])
        case_insensitive = os.path.exists(os.path.join(self.tmpdir, 'FOLDER.GIF'))
        match_re = re.compile(r'^(folder|front)\.gif$', re.IGNORECASE)

        images = list(self.provider.find_local_images(self.tmpdir, match_re))

        expected = (
            {'folder.gif': True, 'front.gif': False} if case_insensitive else {'folder.gif': None, 'front.gif': None}
        )
        self.assertEqual(expected, self._is_front_map(images))
