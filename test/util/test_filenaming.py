# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2013-2014 Ionuț Ciocîrlan
# Copyright (C) 2016 Sambhav Kothari
# Copyright (C) 2018 Wieland Hoffmann
# Copyright (C) 2018-2022, 2025-2026 Laurent Monin
# Copyright (C) 2019-2022, 2025-2026 Philipp Wolfer
# Copyright (C) 2022, 2025 Bob Swift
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


import errno
import os
import os.path
from pathlib import Path
import sys
from tempfile import (
    NamedTemporaryFile,
    TemporaryDirectory,
)
from types import SimpleNamespace
import unittest
from unittest import SkipTest
from unittest.mock import patch

from test.picardtestcase import PicardTestCase

from picard.const.sys import (
    IS_MACOS,
    IS_WIN,
)
from picard.util.filenaming import (
    WINDOWS_FORBIDDEN_NAMES,
    ShortenMode,
    WinPathTooLong,
    _get_filename_limit,
    get_available_filename,
    is_inside_directory,
    make_save_path,
    make_short_filename,
    move_ensure_casing,
    replace_extension,
    replace_windows_forbidden_names,
    samefile_different_casing,
    shorten_filename,
    shorten_path,
    split_unc_path,
)

import pytest


class ShortFilenameTest(PicardTestCase):
    def __init__(self, *args, **kwargs):
        self.maxDiff = None
        self.root = os.path.join(IS_WIN and "X:\\" or "/", "x" * 10)
        if IS_WIN:
            self.max_len = 255
        else:
            self.max_len = os.statvfs("/").f_namemax
        super().__init__(*args, **kwargs)

    @unittest.skipUnless(IS_WIN or IS_MACOS, "windows / macOS test")
    def test_bmp_unicode_on_unicode_fs(self):
        char = "\N{LATIN SMALL LETTER SHARP S}"
        fn = make_short_filename(self.root, os.path.join(*[char * 120] * 2))
        self.assertEqual(fn, os.path.join(*[char * 120] * 2))

    @unittest.skipIf(IS_WIN or IS_MACOS, "non-windows, non-osx test")
    def test_bmp_unicode_on_nix(self):
        char = "\N{LATIN SMALL LETTER SHARP S}"
        max_len = self.max_len
        divisor = len(char.encode(sys.getfilesystemencoding()))
        fn = make_short_filename(self.root, os.path.join(*[char * 200] * 2))
        self.assertEqual(fn, os.path.join(*[char * (max_len // divisor)] * 2))

    @unittest.skipUnless(IS_MACOS, "macOS test")
    def test_precomposed_unicode_on_osx(self):
        char = "\N{LATIN SMALL LETTER A WITH BREVE}"
        max_len = self.max_len
        fn = make_short_filename(self.root, os.path.join(*[char * 200] * 2))
        self.assertEqual(fn, os.path.join(*[char * (max_len // 2)] * 2))

    @unittest.skipUnless(IS_WIN, "windows test")
    def test_nonbmp_unicode_on_windows(self):
        char = "\N{MUSICAL SYMBOL G CLEF}"
        remaining = 259 - (3 + 10 + 1 + 200 + 1)
        fn = make_short_filename(
            self.root,
            os.path.join(*[char * 100] * 2),
            win_shorten_path=True,
        )
        self.assertEqual(fn, os.path.join(char * 100, char * (remaining // 2)))

    @unittest.skipUnless(IS_MACOS, "macOS test")
    def test_nonbmp_unicode_on_osx(self):
        char = "\N{MUSICAL SYMBOL G CLEF}"
        max_len = self.max_len
        fn = make_short_filename(self.root, os.path.join(*[char * 200] * 2))
        self.assertEqual(fn, os.path.join(*[char * (max_len // 2)] * 2))

    @unittest.skipIf(IS_WIN or IS_MACOS, "non-windows, non-osx test")
    def test_nonbmp_unicode_on_nix(self):
        char = "\N{MUSICAL SYMBOL G CLEF}"
        max_len = self.max_len
        divisor = len(char.encode(sys.getfilesystemencoding()))
        fn = make_short_filename(self.root, os.path.join(*[char * 100] * 2))
        self.assertEqual(fn, os.path.join(*[char * (max_len // divisor)] * 2))

    @unittest.skipIf(IS_WIN or IS_MACOS, "non-windows, non-osx test")
    def test_nonbmp_unicode_on_nix_with_windows_compat(self):
        char = "\N{MUSICAL SYMBOL G CLEF}"
        max_len = self.max_len
        remaining = 259 - (3 + 10 + 1 + 200 + 1)
        divisor = len(char.encode(sys.getfilesystemencoding()))
        fn = make_short_filename(
            self.root,
            os.path.join(*[char * 100] * 2),
            win_shorten_path=True,
        )
        self.assertEqual(fn, os.path.join(char * (max_len // divisor), char * (remaining // 2)))

    def test_windows_shortening(self):
        fn = make_short_filename(
            self.root,
            os.path.join("a" * 200, "b" * 200, "c" * 200 + ".ext"),
            win_shorten_path=True,
        )
        self.assertEqual(fn, os.path.join("a" * 116, "b" * 116, "c" * 7 + ".ext"))

    @unittest.skipIf(IS_WIN, "non-windows test")
    def test_windows_shortening_with_ancestor_on_nix(self):
        root = os.path.join(self.root, "w" * 10, "x" * 10, "y" * 9, "z" * 9)
        fn = make_short_filename(
            root,
            os.path.join("b" * 200, "c" * 200, "d" * 200 + ".ext"),
            win_shorten_path=True,
            relative_to=self.root,
        )
        self.assertEqual(fn, os.path.join("b" * 100, "c" * 100, "d" * 7 + ".ext"))

    def test_windows_node_maxlength_shortening(self):
        max_len = 226
        remaining = 259 - (3 + 10 + 1 + max_len + 1)
        fn = make_short_filename(
            self.root,
            os.path.join("a" * 300, "b" * 100 + ".ext"),
            win_shorten_path=True,
        )
        self.assertEqual(fn, os.path.join("a" * max_len, "b" * (remaining - 4) + ".ext"))

    def test_windows_selective_shortening(self):
        root = self.root + "x" * (44 - 10 - 3)
        fn = make_short_filename(
            root,
            os.path.join(os.path.join(*["a" * 9] * 10 + ["b" * 15] * 10), "c" * 10),
            win_shorten_path=True,
        )
        self.assertEqual(fn, os.path.join(os.path.join(*["a" * 9] * 10 + ["b" * 9] * 10), "c" * 10))

    def test_windows_shortening_not_needed(self):
        root = self.root + "x" * 33
        fn = make_short_filename(
            root,
            os.path.join(os.path.join(*["a" * 9] * 20), "b" * 10),
            win_shorten_path=True,
        )
        self.assertEqual(fn, os.path.join(os.path.join(*["a" * 9] * 20), "b" * 10))

    def test_windows_path_too_long(self):
        root = self.root + "x" * 230
        self.assertRaises(
            WinPathTooLong,
            make_short_filename,
            root,
            os.path.join("a", "b", "c", "d"),
            win_shorten_path=True,
        )

    @unittest.skipUnless(IS_WIN, "windows test")
    def test_windows_long_path_allowed(self):
        char = "Ä"
        path = os.path.join(*[char * self.max_len] * 3)
        fn = make_short_filename(self.root, path, win_shorten_path=False)
        self.assertEqual(fn, path)

    @unittest.skipUnless(IS_WIN, "windows test")
    def test_windows_long_path_node_limit(self):
        char = "Ä"
        path = os.path.join(*[char * (self.max_len + 1)] * 3)
        fn = make_short_filename(self.root, path, win_shorten_path=False)
        expected_path = os.path.join(*[char * self.max_len] * 3)
        self.assertEqual(fn, expected_path)

    def test_windows_path_not_too_long(self):
        root = self.root + "x" * 230
        fn = make_short_filename(root, os.path.join("a", "b", "c"), win_shorten_path=True)
        self.assertEqual(fn, os.path.join("a", "b", "c"))

    def test_whitespace(self):
        fn = make_short_filename(self.root, os.path.join("a1234567890   ", "  b1234567890  "))
        self.assertEqual(fn, os.path.join("a1234567890", "b1234567890"))


@unittest.skipIf(IS_WIN, "statvfs is not available on Windows")
class FilenameLimitTest(PicardTestCase):
    def test_unmounted_device_uses_parent_limit(self):
        """An automount point without its device exists, but statvfs fails with ENODEV (PICARD-1508)."""
        with TemporaryDirectory() as mount_point:

            def statvfs_no_device(path):
                if str(path) == mount_point:
                    raise OSError(errno.ENODEV, os.strerror(errno.ENODEV), mount_point)
                return SimpleNamespace(f_namemax=123)

            fake_os = SimpleNamespace(statvfs=statvfs_no_device)
            with patch('picard.util.filenaming.os', fake_os):
                self.assertEqual(123, _get_filename_limit(mount_point))

    def test_path_too_long_uses_parent_limit(self):
        """statvfs() can fail with other errors than for a missing path (PICARD-1508)."""
        with TemporaryDirectory() as directory:
            # statvfs() fails here with ENAMETOOLONG
            target = os.path.join(directory, 'x' * 1000, 'sub')
            self.assertEqual(os.statvfs(directory).f_namemax, _get_filename_limit(target))

    def test_null_byte_uses_parent_limit(self):
        """statvfs() raises ValueError, not OSError, for an embedded null byte (PICARD-1508)."""
        with TemporaryDirectory() as directory:
            target = os.path.join(directory, 'a\0b')
            self.assertEqual(os.statvfs(directory).f_namemax, _get_filename_limit(target))


class SamefileDifferentCasingTest(PicardTestCase):
    @unittest.skipUnless(IS_WIN, "windows test")
    def test_samefile_different_casing(self):
        with NamedTemporaryFile(prefix='Foo') as f:
            real_name = f.name
            lower_name = real_name.lower()
            self.assertFalse(samefile_different_casing(real_name, real_name))
            self.assertFalse(samefile_different_casing(lower_name, lower_name))
            self.assertTrue(samefile_different_casing(real_name, lower_name))

    def test_samefile_different_casing_non_existant_file(self):
        self.assertFalse(samefile_different_casing("/foo/bar", "/foo/BAR"))

    def test_samefile_different_casing_identical_path(self):
        self.assertFalse(samefile_different_casing("/foo/BAR", "/foo/BAR"))


class MoveEnsureCasingTest(PicardTestCase):
    def test_move_ensure_casing(self):
        with TemporaryDirectory() as d:
            file_path = os.path.join(d, 'foo')
            target_path = os.path.join(d, 'FOO')
            open(file_path, 'a').close()
            move_ensure_casing(file_path, target_path)
            files = os.listdir(d)
            self.assertIn('FOO', files)

    def test_move_same_file(self):
        # Having the same source and target path should do nothing.
        # Just make sure the operation completes and nothing got raised.
        path = '/foo/bar'
        move_ensure_casing(path, path)


class SplitUNCPathTest(PicardTestCase):
    def test_split_unc_path(self):
        self.assertEqual((None, ''), split_unc_path(r''))
        self.assertEqual((None, '/foo/bar'), split_unc_path('/foo/bar'))
        self.assertEqual((None, r'C:\foo\bar'), split_unc_path(r'C:\foo\bar'))
        self.assertEqual((None, r'\foo\bar'), split_unc_path(r'\foo\bar'))
        self.assertEqual((r'\\foo\bar', ''), split_unc_path(r'\\foo\bar'))
        self.assertEqual((r'\\host\share', r'\foo\bar'), split_unc_path(r'\\host\share\foo\bar'))
        self.assertEqual((r'\\?\UNC\host\share', r'\foo\bar'), split_unc_path(r'\\?\UNC\host\share\foo\bar'))
        self.assertEqual((None, r'\\?\foo\bar\baz'), split_unc_path(r'\\?\foo\bar\baz'))


class MakeSavePathTest(PicardTestCase):
    def test_replace_trailing_dots(self):
        path = 'foo./bar.'
        self.assertEqual(path, make_save_path(path))
        self.assertEqual('foo_/bar_', make_save_path(path, win_compat=True))

    @unittest.skipUnless(IS_WIN, "Windows test")
    def test_ignores_windows_share(self):
        self.assertEqual(
            r'\\hostname.\sharename.\path', make_save_path(r'\\hostname.\sharename.\path', win_compat=True)
        )
        self.assertEqual(
            r'\\?\UNC\hostname.\sharename.\path', make_save_path(r'\\?\UNC\hostname.\sharename.\path', win_compat=True)
        )
        self.assertEqual(r'\foo_\bar_\path', make_save_path(r'\foo.\bar.\path', win_compat=True))
        self.assertEqual(r'\\?\foo_\bar_\path', make_save_path(r'\\?\foo.\bar.\path', win_compat=True))

    @unittest.skipUnless(not IS_WIN, "non-Windows test")
    def test_ignores_windows_share_not_windows(self):
        self.assertEqual(r'\\foo_\bar_\path', make_save_path(r'\\foo.\bar.\path', win_compat=True))
        self.assertEqual(r'\\?\UNC\foo_\bar_\path', make_save_path(r'\\?\UNC\foo.\bar.\path', win_compat=True))

    def test_replace_leading_dots(self):
        path = '.foo/.bar'
        self.assertEqual('_foo/_bar', make_save_path(path))

    def test_decompose_precomposed_chars(self):
        path = 'foo/\u00e9bar'  # é
        self.assertEqual('foo/\u0065\u0301bar', make_save_path(path, mac_compat=True))

    def test_remove_zero_length_space(self):
        path = 'foo/\u200bbar'
        self.assertEqual('foo/bar', make_save_path(path))

    def test_replace_windows_forbidden_names(self):
        path = 'foo/aux.txt/nul'
        self.assertEqual(path, make_save_path(path))
        self.assertEqual('foo/aux_.txt/nul_', make_save_path(path, win_compat=True))


class GetAvailableFilenameTest(PicardTestCase):
    def _add_number(self, filename, number):
        name, ext = os.path.splitext(filename)
        return '%s (%i)%s' % (name, number, ext)

    def test_append_number(self):
        with NamedTemporaryFile(prefix='foo', suffix='.mp3') as f:
            new_filename = get_available_filename(f.name)
            self.assertEqual(self._add_number(f.name, 1), new_filename)

    def test_do_not_append_number_on_same_file(self):
        with NamedTemporaryFile(prefix='foo', suffix='.mp3') as f:
            new_filename = get_available_filename(f.name, f.name)
            self.assertEqual(f.name, new_filename)

    def test_handle_non_existant_old_path(self):
        with NamedTemporaryFile(prefix='foo', suffix='.mp3') as f:
            new_filename = get_available_filename(f.name, '/foo/old.mp3')
            self.assertEqual(self._add_number(f.name, 1), new_filename)

    def test_append_additional_numbers(self):
        with TemporaryDirectory() as d:
            expected_number = 3
            oldname = os.path.join(d, 'bar.mp3')
            open(oldname, 'a').close()
            filename = os.path.join(d, 'foo.mp3')
            open(filename, 'a').close()
            for i in range(1, expected_number):
                open(self._add_number(filename, i), 'a').close()
            new_filename = get_available_filename(filename, oldname)
            self.assertEqual(self._add_number(filename, expected_number), new_filename)

    def test_reuse_existing_number(self):
        with TemporaryDirectory() as d:
            expected_number = 2
            filename = os.path.join(d, 'foo.mp3')
            open(filename, 'a').close()
            for i in range(1, 3):
                open(self._add_number(filename, i), 'a').close()
            oldname = self._add_number(filename, expected_number)
            new_filename = get_available_filename(filename, oldname)
            self.assertEqual(self._add_number(filename, expected_number), new_filename)


class ReplaceExtensionTest(PicardTestCase):
    def test_replace(self):
        self.assertEqual('foo/bar.wvc', replace_extension('foo/bar.wv', '.wvc'))
        self.assertEqual('foo/bar.wvc', replace_extension('foo/bar.wv', 'wvc'))
        self.assertEqual('foo/bar.wvc', replace_extension('foo/bar', 'wvc'))
        self.assertEqual(os.path.normpath('foo/bar.wvc'), replace_extension(Path('foo/bar.wv'), '.wvc'))


class ShortenFilenameTest(PicardTestCase):
    def test_shorten_bytes(self):
        self.assertEqual(b'a' * 10, shorten_filename(b'a' * 11, 10, None))
        self.assertEqual('a' * 10, shorten_filename('a' * 10, 10, ShortenMode.BYTES))

    def test_shorten_bytes_invalid_mode(self):
        with self.assertRaises(ValueError):
            shorten_filename('a' * 11, 10, None)

    def test_shorten_bytes_multibyte(self):
        # 'ä' is 2 bytes in UTF-8, so 10 bytes fits 5 'ä' characters
        self.assertEqual('ä' * 5, shorten_filename('ä' * 11, 10, ShortenMode.BYTES))
        self.assertEqual('ä' * 2, shorten_filename('ä' * 6, 5, ShortenMode.BYTES))

    def test_shorten_filename_unicode(self):
        self.assertEqual('ä' * 10, shorten_filename('ä' * 11, 10, ShortenMode.UTF16))
        # In NFD mode, each "ä" is represented by two code points. Hence the shortened
        # string is only 5 characters long.
        self.assertEqual('ä' * 5, shorten_filename('ä' * 11, 10, ShortenMode.UTF16_NFD))


class ShortenPathTest(PicardTestCase):
    def test_shorten_path(self):
        self.assertEqual(
            os.path.join('aaaaa', 'bbbbb', 'c.mp3'),
            shorten_path(os.path.join('a' * 6, 'b' * 6, 'cccccc.mp3'), 5, ShortenMode.BYTES),
        )
        self.assertEqual(
            os.path.join('ä' * 255, 'ö' * 255, 'ü' * 251 + '.ext'),
            shorten_path(os.path.join('ä' * 256, 'ö' * 256, 'ü' * 256 + '.ext'), 255, ShortenMode.UTF16),
        )


class ReplaceWindowsForbiddenNamesTest(PicardTestCase):
    """Test replacing Windows forbidden filenames with a trailing underscore."""

    def test_replace_windows_forbidden_names(self):
        for name in WINDOWS_FORBIDDEN_NAMES:
            self.assertEqual(name + '_', replace_windows_forbidden_names(name))
            self.assertEqual(name + '_.txt', replace_windows_forbidden_names(name + '.txt'))
            self.assertEqual(name + '_.txt.foo', replace_windows_forbidden_names(name + '.txt.foo'))

    def test_replace_windows_forbidden_names_lowercase(self):
        for name in WINDOWS_FORBIDDEN_NAMES:
            name = name.lower()
            self.assertEqual(name + '_', replace_windows_forbidden_names(name))
            self.assertEqual(name + '_.txt', replace_windows_forbidden_names(name + '.txt'))
            self.assertEqual(name + '_.txt.foo', replace_windows_forbidden_names(name + '.txt.foo'))

    def test_replace_windows_forbidden_names_with_extension(self):
        for name in WINDOWS_FORBIDDEN_NAMES:
            self.assertEqual(name + '_.txt', replace_windows_forbidden_names(name + '.txt'))
            self.assertEqual(name + '_.txt.foo', replace_windows_forbidden_names(name + '.txt.foo'))

    def test_replace_windows_forbidden_names_in_path(self):
        for name in WINDOWS_FORBIDDEN_NAMES:
            path = os.path.join('foo', name, 'prn.txt')
            expected = os.path.join('foo', name + '_', 'prn_.txt')
            self.assertEqual(expected, replace_windows_forbidden_names(path))

    def test_replace_windows_forbidden_names_allow_valid(self):
        valid_names = (
            'null',
            '_aux',
            'COM⁴',
            os.path.normpath('/foo/bar'),
            os.path.normpath('C:\\null\\aux2'),
        )
        for name in valid_names:
            self.assertEqual(name, replace_windows_forbidden_names(name))


def test_get_available_filename_preserves_dangling_symlink(tmp_path):

    link = tmp_path / 'Song.mp3'
    try:
        link.symlink_to(tmp_path / 'missing.mp3')
    except (OSError, NotImplementedError):
        raise SkipTest('Symbolic links are unavailable') from None

    assert get_available_filename(str(link)) == str(tmp_path / 'Song (1).mp3')
    assert link.is_symlink()


def test_is_inside_directory(tmp_path):
    music = tmp_path / 'music'
    (music / 'artist' / 'album').mkdir(parents=True)
    (tmp_path / 'music-new').mkdir()

    assert is_inside_directory(str(music / 'a.mp3'), str(music))
    assert is_inside_directory(str(music / 'artist' / 'album' / 'a.mp3'), str(music))
    assert is_inside_directory(str(music / 'artist' / '..' / 'a.mp3'), str(music) + os.sep)
    # Only the beginning of the name is the same
    assert not is_inside_directory(str(tmp_path / 'music-new' / 'a.mp3'), str(music))
    assert not is_inside_directory(str(tmp_path / 'a.mp3'), str(music))
    assert not is_inside_directory(str(tmp_path / 'a.mp3'), str(tmp_path / 'missing'))


@pytest.mark.skipif(IS_WIN, reason="Creating symbolic links requires extra privileges on Windows")
def test_is_inside_directory_follows_symlinks(tmp_path):
    music = tmp_path / 'music'
    music.mkdir()
    (music / 'a.mp3').touch()
    (tmp_path / 'link').symlink_to(music)
    (tmp_path / 'a.mp3').symlink_to(music / 'a.mp3')

    assert is_inside_directory(str(tmp_path / 'link' / 'a.mp3'), str(music))
    assert is_inside_directory(str(music / 'a.mp3'), str(tmp_path / 'link'))
    assert is_inside_directory(str(tmp_path / 'a.mp3'), str(music))
