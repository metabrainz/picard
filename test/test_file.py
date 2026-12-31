# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2018-2026 Philipp Wolfer
# Copyright (C) 2019-2022, 2024-2026 Laurent Monin
# Copyright (C) 2021 Sophist-UK
# Copyright (C) 2021, 2025 Bob Swift
# Copyright (C) 2026 Bryan Roessler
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
import re
import shutil
import time
from types import (
    GeneratorType,
    SimpleNamespace,
)
import unittest
from unittest.mock import (
    MagicMock,
    Mock,
    patch,
)

from test.formats.common import settings as format_settings
from test.picardtestcase import (
    PicardTestCase,
    create_image,
    subtest_cases,
)

from picard import config
from picard.const.defaults import DEFAULT_TIME_FORMAT
from picard.const.sys import (
    IS_MACOS,
    IS_WIN,
)
from picard.file import (
    File,
    FileIdentity,
    FileIdentityError,
    _file_created_time,
)
from picard.metadata import Metadata
from picard.tags import (
    calculated_tag_names,
    file_info_tag_names,
)
from picard.util.filenaming import move_ensure_casing
from picard.util.imagelist import ImageList
from picard.workspace import workspace


class FileTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tagger.acoustid_manager = MagicMock()
        self.file = File('somepath/somefile.mp3')
        self.set_config_values(
            {
                'save_acoustid_fingerprints': True,
            }
        )

    def test_filename(self):
        self.assertEqual('somepath/somefile.mp3', self.file.filename)
        self.assertEqual('somefile.mp3', self.file.base_filename)

    def test_tracknumber(self):
        self.assertEqual(0, self.file.tracknumber)
        self.file.metadata['tracknumber'] = '42'
        self.assertEqual(42, self.file.tracknumber)
        self.file.metadata['tracknumber'] = 'FOURTYTWO'
        self.assertEqual(0, self.file.tracknumber)
        self.file.metadata['tracknumber'] = '3/12'
        self.assertEqual(3, self.file.tracknumber)
        self.file.metadata['tracknumber'] = '3 / 12'
        self.assertEqual(3, self.file.tracknumber)

    def test_discnumber(self):
        self.assertEqual(0, self.file.discnumber)
        self.file.metadata['discnumber'] = '42'
        self.assertEqual(42, self.file.discnumber)
        self.file.metadata['discnumber'] = 'FOURTYTWO'
        self.assertEqual(0, self.file.discnumber)
        self.file.metadata["discnumber"] = '3/12'
        self.assertEqual(3, self.file.discnumber)
        self.file.metadata["discnumber"] = '3 / 12'
        self.assertEqual(3, self.file.discnumber)

    def test_set_acoustid_fingerprint(self):
        fingerprint = 'foo'
        length = 36
        self.file.set_acoustid_fingerprint(fingerprint, length)
        self.assertEqual(fingerprint, self.file.acoustid_fingerprint)
        self.assertEqual(length, self.file.acoustid_length)
        self.tagger.acoustid_manager.add.assert_called_with(self.file, None)
        self.tagger.acoustid_manager.add.reset_mock()
        self.file.set_acoustid_fingerprint(fingerprint, length)
        self.tagger.acoustid_manager.add.assert_not_called()
        self.tagger.acoustid_manager.remove.assert_not_called()
        self.assertEqual(fingerprint, self.file.metadata['acoustid_fingerprint'])

    def test_set_acoustid_fingerprint_no_length(self):
        self.file.metadata.length = 42000
        fingerprint = 'foo'
        self.file.set_acoustid_fingerprint(fingerprint)
        self.assertEqual(fingerprint, self.file.acoustid_fingerprint)
        self.assertEqual(42, self.file.acoustid_length)
        self.assertEqual(fingerprint, self.file.metadata['acoustid_fingerprint'])

    def test_set_acoustid_fingerprint_unset(self):
        self.file.acoustid_fingerprint = 'foo'
        self.file.set_acoustid_fingerprint(None, 42)
        self.tagger.acoustid_manager.add.assert_not_called()
        self.tagger.acoustid_manager.remove.assert_called_with(self.file)
        self.assertEqual(None, self.file.acoustid_fingerprint)
        self.assertEqual(0, self.file.acoustid_length)
        self.assertEqual('', self.file.metadata['acoustid_fingerprint'])

    def format_specific_metadata(self):
        values = ['foo', 'bar']
        self.file.metadata['test'] = values
        self.assertEqual(values, self.file.format_specific_metadata(self.file.metadata, 'test'))

    def test_set_acoustid_fingerprint_no_save(self):
        self.set_config_values(
            {
                'save_acoustid_fingerprints': False,
            }
        )
        fingerprint = 'foo'
        length = 36
        self.file.set_acoustid_fingerprint(fingerprint, length)
        self.assertEqual(fingerprint, self.file.acoustid_fingerprint)
        self.assertEqual(length, self.file.acoustid_length)
        self.assertEqual('', self.file.metadata['acoustid_fingerprint'])

    def test_column(self):
        self.file.metadata['test'] = 'foo'
        self.assertEqual(self.file.column('test'), 'foo')
        self.assertEqual(self.file.column('unknown'), '')

    def test_column_orig_metadata_fallback(self):
        self.set_config_values({'clear_existing_tags': False})
        self.file.orig_metadata['test'] = 'foo'
        self.assertEqual(self.file.column('test'), 'foo')
        self.set_config_values({'clear_existing_tags': True})
        self.assertEqual(self.file.column('test'), '')
        self.file.metadata['test'] = 'bar'
        self.assertEqual(self.file.column('test'), 'bar')

    def test_column_title(self):
        self.assertEqual(self.file.column('title'), self.file.base_filename)
        self.file.metadata['title'] = 'foo'
        self.assertEqual(self.file.column('title'), 'foo')

    def test_column_filesize(self):
        self.assertEqual(self.file.column('~filesize'), '')
        self.file.orig_metadata['~filesize'] = 'notanumber'
        self.assertEqual(self.file.column('~filesize'), 'notanumber')
        self.file.orig_metadata['~filesize'] = '2048'
        self.assertEqual(self.file.column('~filesize'), '2 KiB')
        self.file.metadata['~filesize'] = '4096'
        self.assertEqual(self.file.column('~filesize'), '2 KiB')

    def test_column_bitrate(self):
        self.assertEqual(self.file.column('~bitrate'), '')
        self.file.orig_metadata['~bitrate'] = '320'
        self.assertEqual(self.file.column('~bitrate'), '320 kbps')
        self.file.orig_metadata['~bitrate'] = 'notanumber'
        self.assertEqual(self.file.column('~bitrate'), 'notanumber')

    def test_column_coverart(self):
        image = Mock()
        image.dimensions_as_string.return_value = '100x100'
        self.file.metadata.images.append(image)
        self.assertEqual(self.file.column('covercount'), '1')
        self.assertEqual(self.file.column('coverdimensions'), '100x100')

    def test_info(self):
        class MockInfo:
            length = 4.2
            bitrate = 2000
            sample_rate = 44100
            channels = 2
            bits_per_sample = 160

        metadata = Metadata(length=100)
        mock_file_type = Mock()
        mock_file_type.info = MockInfo()
        self.file._info(metadata, mock_file_type)
        self.assertEqual(4200, metadata.length)
        self.assertEqual('2.0', metadata['~bitrate'])
        self.assertEqual('44100', metadata['~sample_rate'])
        self.assertEqual('2', metadata['~channels'])
        self.assertEqual('160', metadata['~bits_per_sample'])
        self.assertEqual('', metadata['~format'])
        self.assertEqual('somepath/somefile.mp3', metadata['~filepath'])
        self.assertEqual('somepath', metadata['~dirname'])
        self.assertEqual('somefile', metadata['~filename'])
        self.assertEqual('mp3', metadata['~extension'])

    def test_info_name(self):
        class MockInfo:
            pass

        metadata = Metadata()
        mock_file_type = Mock()
        mock_file_type.info = MockInfo()
        self.file.NAME = 'Foo'
        self.file._info(metadata, mock_file_type)
        self.assertEqual('Foo', metadata['~format'])

    def test_info_name_from_class(self):
        class FooFile(File):
            pass

        class MockInfo:
            pass

        metadata = Metadata()
        mock_file_type = Mock()
        mock_file_type.info = MockInfo()
        file_ = FooFile('')
        file_._info(metadata, mock_file_type)
        self.assertEqual('Foo', metadata['~format'])

    def test_info_no_length(self):
        class MockInfo:
            pass

        metadata = Metadata(length=100)
        mock_file_type = Mock()
        mock_file_type.info = MockInfo()
        self.file._info(metadata, mock_file_type)
        self.assertEqual(100, metadata.length)
        mock_file_type.info.length = None
        self.file._info(metadata, mock_file_type)
        self.assertEqual(100, metadata.length)

    def test_info_zero_length(self):
        class MockInfo:
            length = 0

        metadata = Metadata(length=100)
        mock_file_type = Mock()
        mock_file_type.info = MockInfo()
        self.file._info(metadata, mock_file_type)
        self.assertEqual(0, metadata.length)


class TestPreserveTimes(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tmp_directory = self.mktmpdir()
        filepath = os.path.join(self.tmp_directory, 'a.mp3')
        self.file = File(filepath)

    def _create_testfile(self):
        # create a dummy file
        with open(self.file.filename, 'w') as f:
            f.write('xxx')
            f.flush()
            os.fsync(f.fileno())

    def _modify_testfile(self):
        # dummy file modification, append data to it
        with open(self.file.filename, 'a') as f:
            f.write('yyy')
            f.flush()
            os.fsync(f.fileno())

    def _read_testfile(self):
        with open(self.file.filename, 'r') as f:
            return f.read()

    def test_preserve_times(self):
        self._create_testfile()

        # test if times are preserved
        (before_atime_ns, before_mtime_ns) = self.file._preserve_times(self.file.filename, self._modify_testfile)

        # HERE an external access to the file is possible, modifying its access time

        # read times again and compare with original
        st = os.stat(self.file.filename)
        (after_atime_ns, after_mtime_ns) = (st.st_atime_ns, st.st_mtime_ns)

        # on macOS 10.14 and later os.utime only sets the times with second
        # precision see https://tickets.metabrainz.org/browse/PICARD-1516.
        # This also seems to depend on the Python build being used.
        if IS_MACOS:
            before_atime_ns //= 1000
            before_mtime_ns //= 1000
            after_atime_ns //= 1000
            after_mtime_ns //= 1000

        # modification times should be equal
        self.assertEqual(before_mtime_ns, after_mtime_ns)

        # access times may not be equal
        # time difference should be positive and reasonably low (if no access in between, it should be 0)
        delta = after_atime_ns - before_atime_ns
        tolerance = 10**7  # 0.01 seconds
        self.assertTrue(0 <= delta < tolerance, "0 <= %s < %s" % (delta, tolerance))

        # ensure written data can be read back
        # keep it at the end, we don't want to access file before time checks
        self.assertEqual(self._read_testfile(), 'xxxyyy')

    def test_preserve_times_nofile(self):
        with self.assertRaises(self.file.PreserveTimesStatError):
            self.file._preserve_times(self.file.filename, self._modify_testfile)
        with self.assertRaises(FileNotFoundError):
            self._read_testfile()

    def test_preserve_times_nofile_utime(self):
        self._create_testfile()

        def save():
            os.remove(self.file.filename)

        with self.assertRaises(self.file.PreserveTimesUtimeError):
            self.file._preserve_times(self.file.filename, save)


class FakeMp3File(File):
    EXTENSIONS = ('.mp3',)


class FileNamingTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.file = File('/somepath/somefile.mp3')
        self.set_config_values(
            {
                'ascii_filenames': False,
                'clear_existing_tags': False,
                'enabled_plugins': [],
                'move_files_to': '/media/music',
                'move_files': False,
                'rename_files': False,
                'windows_compatibility': True,
                'win_compat_replacements': {},
                'windows_long_paths': False,
                'replace_spaces_with_underscores': False,
                'replace_dir_separator': '_',
                'file_renaming_scripts': {'test_id': {'script': '%album%/%title%'}},
                'active_file_naming_script_id': 'test_id',
            }
        )
        self.metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )

    def test_make_filename_no_move_and_rename(self):
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath(self.file.filename), filename)

    def test_make_filename_rename_only(self):
        config.setting['rename_files'] = True
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/somepath/sometitle.mp3'), filename)

    def test_make_filename_move_only(self):
        config.setting['move_files'] = True
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/media/music/somealbum/somefile.mp3'), filename)

    def test_make_filename_move_and_rename(self):
        config.setting['rename_files'] = True
        config.setting['move_files'] = True
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/media/music/somealbum/sometitle.mp3'), filename)

    def test_make_filename_move_relative_path(self):
        config.setting['move_files'] = True
        config.setting['move_files_to'] = 'subdir'
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/somepath/subdir/somealbum/somefile.mp3'), filename)

    def test_make_filename_without_any_configured_script_uses_the_default(self):
        # A configuration the GUI never saw has no scripts and no active one
        # (e.g. a new one used from the command line): files must still get
        # the default layout instead of a flat name.
        config.setting['move_files'] = True
        config.setting['rename_files'] = True
        config.setting['file_renaming_scripts'] = {}
        config.setting['active_file_naming_script_id'] = ''
        metadata = Metadata(
            {
                'albumartist': 'Some Artist',
                'album': 'Some Album',
                'tracknumber': '1',
                'title': 'Some Title',
            }
        )
        filename = self.file.make_filename(self.file.filename, metadata)
        self.assertEqual(os.path.normpath('/media/music/Some Artist/Some Album/01 Some Title.mp3'), filename)

    def test_make_filename_empty_script(self):
        config.setting['rename_files'] = True
        config.setting['file_renaming_scripts'] = {'test_id': {'script': '$noop()'}}
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/somepath/somefile.mp3'), filename)

    def test_make_filename_empty_basename(self):
        config.setting['move_files'] = True
        config.setting['rename_files'] = True
        config.setting['file_renaming_scripts'] = {'test_id': {'script': '/somedir/$noop()'}}
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/media/music/somedir/somefile.mp3'), filename)

    def test_make_filename_no_extension(self):
        config.setting['rename_files'] = True
        file_ = FakeMp3File('/somepath/_')
        filename = file_.make_filename(file_.filename, self.metadata)
        self.assertEqual(os.path.normpath('/somepath/sometitle.mp3'), filename)

    def test_make_filename_lowercase_extension(self):
        config.setting['rename_files'] = True
        file_ = FakeMp3File('/somepath/somefile.MP3')
        filename = file_.make_filename(file_.filename, self.metadata)
        self.assertEqual(os.path.normpath('/somepath/sometitle.mp3'), filename)

    def test_make_filename_scripted_extension(self):
        config.setting['rename_files'] = True
        config.setting['file_renaming_scripts'] = {'test_id': {'script': '$set(_extension,.foo)%title%'}}
        filename = self.file.make_filename(self.file.filename, self.metadata)
        self.assertEqual(os.path.normpath('/somepath/sometitle.foo'), filename)

    def test_make_filename_replace_trailing_dots(self):
        config.setting['rename_files'] = True
        config.setting['move_files'] = True
        config.setting['windows_compatibility'] = True
        metadata = Metadata(
            {
                'album': 'somealbum.',
                'title': 'sometitle',
            }
        )
        filename = self.file.make_filename(self.file.filename, metadata)
        self.assertEqual(os.path.normpath('/media/music/somealbum_/sometitle.mp3'), filename)

    @unittest.skipUnless(not IS_WIN, "non-windows test")
    def test_make_filename_keep_trailing_dots(self):
        config.setting['rename_files'] = True
        config.setting['move_files'] = True
        config.setting['windows_compatibility'] = False
        metadata = Metadata(
            {
                'album': 'somealbum.',
                'title': 'sometitle',
            }
        )
        filename = self.file.make_filename(self.file.filename, metadata)
        self.assertEqual(os.path.normpath('/media/music/somealbum./sometitle.mp3'), filename)

    def test_make_filename_replace_leading_dots(self):
        config.setting['rename_files'] = True
        config.setting['move_files'] = True
        config.setting['windows_compatibility'] = True
        metadata = Metadata(
            {
                'album': '.somealbum',
                'title': '.sometitle',
            }
        )
        filename = self.file.make_filename(self.file.filename, metadata)
        self.assertEqual(os.path.normpath('/media/music/_somealbum/_sometitle.mp3'), filename)


class FileGuessTracknumberAndTitleTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.set_config_values(
            {
                'guess_tracknumber_and_title': True,
            }
        )

    def test_no_guess(self):
        f = File('/somepath/01 somefile.mp3')
        metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
                'tracknumber': '2',
            }
        )
        f._guess_tracknumber_and_title(metadata)
        self.assertEqual(metadata['tracknumber'], '2')
        self.assertEqual(metadata['title'], 'sometitle')

    def test_guess_title(self):
        f = File('/somepath/01 somefile.mp3')
        metadata = Metadata(
            {
                'album': 'somealbum',
                'tracknumber': '2',
            }
        )
        f._guess_tracknumber_and_title(metadata)
        self.assertEqual(metadata['tracknumber'], '2')
        self.assertEqual(metadata['title'], 'somefile')

    def test_guess_tracknumber(self):
        f = File('/somepath/01 somefile.mp3')
        metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        f._guess_tracknumber_and_title(metadata)
        self.assertEqual(metadata['tracknumber'], '1')

    def test_guess_title_tracknumber(self):
        f = File('/somepath/01 somefile.mp3')
        metadata = Metadata(
            {
                'album': 'somealbum',
            }
        )
        f._guess_tracknumber_and_title(metadata)
        self.assertEqual(metadata['tracknumber'], '1')
        self.assertEqual(metadata['title'], 'somefile')


class FileAdditionalFilesPatternsTest(PicardTestCase):
    def test_empty_patterns(self):
        self.assertEqual(File._compile_move_additional_files_pattern('   '), set())

    def test_simple_patterns(self):
        pattern = 'cover.jpg'
        expected = {(re.compile(r'(?s:cover\.jpg)\Z', re.IGNORECASE), False)}
        self._assert_patterns_match(pattern, expected)

    def test_whitespaces_patterns(self):
        pattern = "  a   \n b   "
        expected = {
            (re.compile(r'(?s:a)\Z', re.IGNORECASE), False),
            (re.compile(r'(?s:b)\Z', re.IGNORECASE), False),
        }
        self._assert_patterns_match(pattern, expected)

    def test_duplicated_patterns(self):
        pattern = 'cover.jpg cover.jpg COVER.JPG'
        expected = {(re.compile(r'(?s:cover\.jpg)\Z', re.IGNORECASE), False)}
        self._assert_patterns_match(pattern, expected)

    def test_simple_hidden_patterns(self):
        pattern = 'cover.jpg .hidden'
        expected = {
            (re.compile(r'(?s:cover\.jpg)\Z', re.IGNORECASE), False),
            (re.compile(r'(?s:\.hidden)\Z', re.IGNORECASE), True),
        }
        self._assert_patterns_match(pattern, expected)

    def test_wildcard_patterns(self):
        pattern = 'c?ver.jpg .h?dden* *.jpg *.JPG'
        expected = {
            (re.compile(r'(?s:c.ver\.jpg)\Z', re.IGNORECASE), False),
            (re.compile(r'(?s:\.h.dden.*)\Z', re.IGNORECASE), True),
            (re.compile(r'(?s:.*\.jpg)\Z', re.IGNORECASE), False),
        }
        self._assert_patterns_match(pattern, expected)

    def _assert_patterns_match(self, pattern, expected):
        compiled = File._compile_move_additional_files_pattern(pattern)
        # With Python 3.14 the \Z regex flag was renamed to \z. Convert the old
        # naming when comparing the patterns.
        expected = {(p.pattern, h) for p, h in expected}
        compiled = {(p.pattern.replace(r'\z', r'\Z'), h) for p, h in compiled}
        self.assertEqual(compiled, expected)


class FileUpdateTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.file = File('/somepath/somefile.mp3')
        self.INVALIDSIMVAL = 666
        self.file.similarity = self.INVALIDSIMVAL  # to check if changed or not
        self.file.supports_tag = lambda x: False if x.startswith('unsupported') else True
        self.set_config_values(
            {
                'clear_existing_tags': False,
                'compare_ignore_tags': [],
                'enabled_plugins': [],
            }
        )

    def _set_unchanged_tags_with_lengths(self, file_length, track_length):
        for m in (self.file.orig_metadata, self.file.metadata):
            m['title'] = 'Song'
            m['tracknumber'] = '3'
        self.file.orig_metadata.length = file_length
        self.file.metadata.length = track_length
        self.file.state = File.State.NORMAL

    def test_unchanged_tags_length_mismatch_lowers_similarity(self):
        # PICARD-3603: swapped audio with unchanged tags must not show as a
        # perfect match. Nothing will be written, so the state stays NORMAL.
        self._set_unchanged_tags_with_lengths(312000, 225000)
        self.file.update(signal=False)
        self.assertLess(self.file.similarity, 1.0)
        self.assertTrue(self.file.length_mismatch)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_changed_tags_length_mismatch_lowers_similarity(self):
        self._set_unchanged_tags_with_lengths(225000, 225000)
        self.file.metadata['title'] = 'Other song'
        self.file.update(signal=False)
        without_mismatch = self.file.similarity
        self.file.metadata.length = 312000
        self.file.update(signal=False)
        self.assertLess(self.file.similarity, without_mismatch)

    def test_length_mismatch_never_raises_similarity(self):
        # The score must never rise when the length difference grows, also
        # when tags changed (a weighted length part would dilute them).
        self.set_config_values({'ignore_track_duration_difference_under': 2})
        for new_title in ('Song', 'Sonk', 'Other song'):
            self._set_unchanged_tags_with_lengths(200000, 200000)
            self.file.metadata['title'] = new_title
            scores = []
            for diff in range(0, 60000, 500):
                self.file.metadata.length = 200000 + diff
                self.file.update(signal=False)
                scores.append(self.file.similarity)
            self.assertEqual(scores, sorted(scores, reverse=True), msg=new_title)

    def test_changed_tags_length_mismatch_sets_flag(self):
        self._set_unchanged_tags_with_lengths(312000, 225000)
        self.file.metadata['title'] = 'Other song'
        self.file.update(signal=False)
        self.assertTrue(self.file.length_mismatch)
        self.assertEqual(self.file.state, File.State.CHANGED)

    def test_unchanged_tags_length_mismatch_is_saved(self):
        # A lower similarity alone must not count as unsaved: saving would
        # write nothing (album "unsaved" count, quit confirmation).
        self._set_unchanged_tags_with_lengths(312000, 225000)
        self.file.update(signal=False)
        self.assertTrue(self.file.is_saved())

    def test_changed_tags_is_not_saved(self):
        self._set_unchanged_tags_with_lengths(225000, 225000)
        self.file.metadata['title'] = 'Other song'
        self.file.update(signal=False)
        self.assertFalse(self.file.is_saved())

    def test_unchanged_tags_length_within_tolerance(self):
        self.set_config_values({'ignore_track_duration_difference_under': 2})
        self._set_unchanged_tags_with_lengths(225000, 226500)
        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertFalse(self.file.length_mismatch)

    def test_unchanged_tags_length_mismatch_ignored(self):
        self.set_config_values({'compare_ignore_tags': ['~length']})
        self._set_unchanged_tags_with_lengths(312000, 225000)
        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertFalse(self.file.length_mismatch)

    def test_same_image(self):
        image = create_image(b'a')
        self.file.metadata.images = ImageList([image])
        self.file.orig_metadata.images = ImageList([image])
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)  # it should be modified
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_same_image_pending(self):
        image = create_image(b'a')
        self.file.metadata.images = [image]
        self.file.orig_metadata.images = [image]

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.PENDING)

    def test_same_image_changed_state(self):
        image = create_image(b'a')
        self.file.metadata.images = ImageList([image])
        self.file.orig_metadata.images = ImageList([image])
        self.file.state = File.State.CHANGED

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_changed_image(self):
        old_image = create_image(b'a')
        new_image = create_image(b'b')
        self.file.metadata.images = ImageList([new_image])
        self.file.orig_metadata.images = ImageList([old_image])
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.CHANGED)

    def test_signal(self):
        #  just for coverage
        self.file.update(signal=True)
        self.assertEqual(self.file.metadata, Metadata())
        self.assertEqual(self.file.orig_metadata, Metadata())

    def test_tags_to_update(self):
        self.file.orig_metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
                'ignoreme_old': 'a',
                '~ignoreme_old': 'b',
                'unsupported_old': 'c',
            }
        )
        self.file.metadata = Metadata(
            {
                'artist': 'someartist',
                'ignoreme_new': 'd',
                '~ignoreme_new': 'e',
                'unsupported_new': 'f',
            }
        )

        ignore_tags = {'ignoreme_old', 'ignoreme_new'}

        expected = {'album', 'title', 'artist'}
        result = self.file._tags_to_update(ignore_tags)
        self.assertIsInstance(result, GeneratorType)
        self.assertEqual(set(result), expected)

    def test_unchanged_metadata(self):
        self.file.orig_metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        self.file.metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_changed_metadata(self):
        self.file.orig_metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        self.file.metadata = Metadata(
            {
                'album': 'somealbum2',
                'title': 'sometitle2',
            }
        )
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertLess(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.CHANGED)

    def test_changed_metadata_pending(self):
        self.file.orig_metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        self.file.metadata = Metadata(
            {
                'album': 'somealbum2',
                'title': 'sometitle2',
            }
        )

        self.file.update(signal=False)
        self.assertLess(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.PENDING)  # it shouldn't be modified

    def test_clear_existing(self):
        self.file.orig_metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        self.file.metadata = Metadata()
        self.file.state = File.State.NORMAL

        config.setting["clear_existing_tags"] = True

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 0.0)
        self.assertEqual(self.file.state, File.State.CHANGED)

    def test_no_new_metadata(self):
        self.file.orig_metadata = Metadata(
            {
                'album': 'somealbum',
                'title': 'sometitle',
            }
        )
        self.file.metadata = Metadata()
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_tilde_tag(self):
        self.file.orig_metadata = Metadata()
        self.file.metadata = Metadata({'~tag': 'value'})
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_ignored_tag(self):
        self.file.orig_metadata = Metadata()
        self.file.metadata = Metadata({'tag': 'value'})
        self.file.state = File.State.NORMAL

        config.setting["compare_ignore_tags"] = ['tag']

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_unsupported_tag(self):
        self.file.orig_metadata = Metadata()
        self.file.metadata = Metadata({'unsupported': 'value'})
        self.file.state = File.State.NORMAL

        self.file.update(signal=False)
        self.assertEqual(self.file.similarity, 1.0)
        self.assertEqual(self.file.state, File.State.NORMAL)

    def test_copy_file_info_tags(self):
        info_tags = {}
        for info in file_info_tag_names():
            info_tags[info] = 'val' + info

        orig_metadata = Metadata(info_tags)
        orig_metadata['a'] = 'vala'
        metadata = Metadata(
            {
                '~bitrate': 'xxx',
                'b': 'valb',
            }
        )
        self.file._copy_file_info_tags(metadata, orig_metadata)
        for info in file_info_tag_names():
            self.assertEqual('val' + info, metadata[info])
        self.assertEqual('valb', metadata['b'])
        self.assertNotIn('a', metadata)


class FileSavingFinishedImagesTest(PicardTestCase):
    """Regression tests for PICARD-3380: orig_metadata.images must reflect
    what actually ended up embedded in tags after a save, not just whatever
    self.metadata.images happened to contain (see ImageList)."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.file = FakeMp3File('somepath/somefile.mp3')
        workspace().files[self.file.filename] = self.file
        self.set_config_values(
            {
                'clear_existing_tags': False,
                'preserve_images': False,
                'embed_only_one_front_image': False,
                'enabled_plugins': [],
            }
        )

    def _finish_saving(self):
        self.file._saving_finished(result=self.file.filename)

    def test_removed_from_tags_with_no_replacement(self):
        """No new image was fetched, only the previously tagged image kept
        for external export: tags end up empty, orig_metadata must match."""
        image = create_image(b'a', types=['front'], support_types=True)
        self.file.orig_metadata.images = ImageList([image])
        self.file.metadata.copy(self.file.orig_metadata)
        self.set_config_values(
            {
                'save_images_to_tags': False,
                'save_images_to_files': True,
                'remove_images_from_tags': True,
            }
        )

        self._finish_saving()

        self.assertEqual(0, len(self.file.orig_metadata.images))

    def test_not_removed_when_remove_disabled(self):
        """Without remove_images_from_tags, an untouched embedded image must
        remain reflected in orig_metadata after saving."""
        image = create_image(b'a', types=['front'], support_types=True)
        self.file.orig_metadata.images = ImageList([image])
        self.file.metadata.copy(self.file.orig_metadata)
        self.set_config_values(
            {
                'save_images_to_tags': False,
                'save_images_to_files': True,
                'remove_images_from_tags': False,
            }
        )

        self._finish_saving()

        self.assertEqual([image], list(self.file.orig_metadata.images))

    def test_replaced_image_reflected_after_save(self):
        """A new embedded image replaces the old one in orig_metadata."""
        old_image = create_image(b'a', types=['front'], support_types=True)
        new_image = create_image(b'b', types=['front'], support_types=True)
        self.file.orig_metadata.images = ImageList([old_image])
        self.file.metadata.images = ImageList([new_image])
        self.set_config_values(
            {
                'save_images_to_tags': True,
                'save_images_to_files': False,
                'remove_images_from_tags': False,
            }
        )

        self._finish_saving()

        self.assertEqual([new_image], list(self.file.orig_metadata.images))

    def test_metadata_images_changed_emitted_on_removal(self):
        """The removal must be signalled even though self.metadata.images
        never differed from self.orig_metadata.images before saving."""
        image = create_image(b'a', types=['front'], support_types=True)
        self.file.orig_metadata.images = ImageList([image])
        self.file.metadata.copy(self.file.orig_metadata)
        self.set_config_values(
            {
                'save_images_to_tags': False,
                'save_images_to_files': True,
                'remove_images_from_tags': True,
            }
        )
        received = []
        self.file.metadata_images_changed.connect(lambda: received.append(True))

        self._finish_saving()

        self.assertEqual([True], received)


class FileBatchSaveCoalesceTest(PicardTestCase):
    """During a batch save the expensive selection/metadata-box refresh must be
    coalesced: only the last file to finish saving triggers a selection-wide
    update, while every file still updates its own tree item."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.set_config_values(
            {
                'clear_existing_tags': False,
                'preserve_images': False,
                'embed_only_one_front_image': False,
                'enabled_plugins': [],
                'enable_tag_saving': False,
                'rename_files': False,
                'move_files': False,
                'save_images_to_files': False,
                'delete_empty_dirs': False,
                'preserve_timestamps': False,
            }
        )

    def _make_file(self, path):
        f = FakeMp3File(path)
        workspace().files[f.filename] = f
        # Observe update_item calls without touching a real UI item.
        f.update_item = MagicMock()
        return f

    def test_only_last_finished_save_refreshes_selection(self):
        f1 = self._make_file('a.mp3')
        f2 = self._make_file('b.mp3')
        # Simulate two saves dispatched (as File.save() would).
        workspace()._saving_files_count = 2

        f1._saving_finished(result=f1.filename)
        # First file finishing must NOT trigger a selection refresh.
        f1.update_item.assert_called_once_with(update_selection=False)
        self.assertEqual(1, workspace()._saving_files_count)

        f2._saving_finished(result=f2.filename)
        # Last file finishing DOES trigger the selection refresh.
        f2.update_item.assert_called_once_with(update_selection=True)
        self.assertEqual(0, workspace()._saving_files_count)

    def test_single_save_refreshes_selection(self):
        f = self._make_file('a.mp3')
        workspace()._saving_files_count = 1

        f._saving_finished(result=f.filename)

        f.update_item.assert_called_once_with(update_selection=True)
        self.assertEqual(0, workspace()._saving_files_count)

    def test_save_that_cannot_queue_its_task_leaves_the_count_balanced(self):
        f = self._make_file('a.mp3')
        self.tagger.save_thread_pool = MagicMock()
        with patch('picard.file.thread.run_task', side_effect=RuntimeError('no pool')):
            with self.assertRaises(RuntimeError):
                f.save()
        # begin_save() was undone: no task will ever call _saving_finished.
        self.assertEqual(0, workspace()._saving_files_count)

    def _make_image_changing_file(self, path):
        """A file whose embedded image changes on save (so _saving_finished
        detects images_changed)."""
        f = self._make_file(path)
        old_image = create_image(b'a', types=['front'], support_types=True)
        new_image = create_image(b'b', types=['front'], support_types=True)
        f.orig_metadata.images = ImageList([old_image])
        f.metadata.images = ImageList([new_image])
        return f

    def test_batch_save_defers_image_aggregation_to_end(self):
        self.set_config_values(
            {
                'save_images_to_tags': True,
                'remove_images_from_tags': False,
            }
        )
        parent = MagicMock()
        f1 = self._make_image_changing_file('a.mp3')
        f2 = self._make_image_changing_file('b.mp3')
        # Both files share a parent container (e.g. a cluster/album).
        f1.parent_item = parent
        f2.parent_item = parent
        # parent_item.album -> None so the chain ends at the parent.
        parent.album = None
        f1_emitted = []
        f2_emitted = []
        f1.metadata_images_changed.connect(lambda: f1_emitted.append(True))
        f2.metadata_images_changed.connect(lambda: f2_emitted.append(True))

        workspace()._saving_files_count = 2

        f1._saving_finished(result=f1.filename)
        # Intermediate save: no per-file image emit, parent marked dirty,
        # parent NOT yet rebuilt.
        self.assertEqual([], f1_emitted)
        self.assertIn(parent, workspace()._saving_dirty_image_parents)
        parent.update_metadata_images.assert_not_called()

        f2._saving_finished(result=f2.filename)
        # Last save flushes: parent rebuilt exactly once, dirty set cleared.
        parent.update_metadata_images.assert_called_once_with()
        self.assertEqual(set(), workspace()._saving_dirty_image_parents)


class FileCopyMetadataTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        metadata = Metadata(
            {
                'album': 'somealbum',
                'artist': 'someartist',
                'title': 'sometitle',
            }
        )
        del metadata['deletedtag']
        metadata.images.append(create_image(b'a'))
        self.file = File('/somepath/somefile.mp3')
        self.file.metadata = metadata
        self.file.orig_metadata = Metadata(
            {
                'album': 'origalbum',
                'artist': 'origartist',
                'title': 'origtitle',
            }
        )
        self.INVALIDSIMVAL = 666
        self.set_config_values(
            {
                'preserved_tags': [],
            }
        )

    def test_copy_metadata_full(self):
        new_metadata = Metadata(
            {
                'title': 'othertitle',
                '~foo': 'bar',
            }
        )
        del new_metadata['foo']
        new_metadata.images.append(create_image(b'b'))
        self.file.copy_metadata(new_metadata, preserve_deleted=False)
        self.assertEqual(self.file.metadata, new_metadata)
        self.assertEqual(self.file.metadata.images, new_metadata.images)
        self.assertEqual(self.file.metadata.deleted_tags, new_metadata.deleted_tags)

    def test_copy_metadata_must_preserve_deleted_tags_by_default(self):
        new_metadata = Metadata(
            {
                'title': 'othertitle',
                '~foo': 'bar',
            }
        )
        del new_metadata['foo']
        self.file.copy_metadata(new_metadata)
        self.assertEqual(self.file.metadata, new_metadata)
        self.assertEqual(self.file.metadata.deleted_tags, {'deletedtag', 'foo'})

    def test_copy_metadata_do_not_preserve_deleted_tags(self):
        new_metadata = Metadata(
            {
                'title': 'othertitle',
                '~foo': 'bar',
            }
        )
        del new_metadata['foo']
        self.file.copy_metadata(new_metadata, preserve_deleted=False)
        self.assertEqual(self.file.metadata, new_metadata)
        self.assertEqual(self.file.metadata.deleted_tags, {'foo'})

    def test_copy_metadata_must_keep_file_content_specific_tags(self):
        for tag in calculated_tag_names():
            self.file.metadata[tag] = 'foo'
        new_metadata = Metadata()
        self.file.copy_metadata(new_metadata)
        for tag in calculated_tag_names():
            self.assertEqual(self.file.metadata[tag], 'foo', f'Tag {tag}: {self.file.metadata[tag]!r} != "foo"')

    def test_copy_metadata_must_remove_deleted_acoustid_id(self):
        self.file.metadata['acoustid_id'] = 'foo'
        new_metadata = Metadata()
        new_metadata.delete('acoustid_id')
        self.file.copy_metadata(new_metadata)
        self.assertEqual(self.file.metadata['acoustid_id'], '')
        self.assertIn('acoustid_id', self.file.metadata.deleted_tags)

    def test_copy_metadata_with_preserved_tags(self):
        self.set_config_values(
            {
                'preserved_tags': ['artist', 'title'],
            }
        )
        new_metadata = Metadata(
            {
                'album': 'otheralbum',
                'artist': 'otherartist',
                'title': 'othertitle',
            }
        )
        self.file.copy_metadata(new_metadata)
        self.assertEqual(self.file.metadata['album'], 'otheralbum')
        self.assertEqual(self.file.metadata['artist'], 'origartist')
        self.assertEqual(self.file.metadata['title'], 'origtitle')

    @subtest_cases(
        'preserved_tag,expected',
        [
            ('rating', '5'),
            ('rating:User@example.com', '5'),
            ('rating:other', '1'),
        ],
    )
    def test_copy_metadata_with_preserved_rating(self, preserved_tag, expected):
        self.set_config_values({'preserved_tags': [preserved_tag]})
        self.file.rating_user_email = 'user@example.com'
        self.file.metadata['~rating'] = '5'
        self.file.orig_metadata['~rating'] = '5'
        self.file.copy_metadata(Metadata({'~rating': '1'}))
        self.assertEqual(expected, self.file.metadata['~rating'])

    def test_copy_metadata_must_always_preserve_technical_variables(self):
        self.file.orig_metadata['~filename'] = 'orig.flac'
        new_metadata = Metadata(
            {
                '~filename': 'new.flac',
            }
        )
        self.file.copy_metadata(new_metadata)
        self.assertEqual(self.file.metadata['~filename'], 'orig.flac')

    def test_score_with_mutagen_file(self):
        mock_mutagen_file = Mock()
        mock_mutagen_file.score.return_value = 3

        class MyFormat(File):
            _File = mock_mutagen_file

        score = MyFormat.score('/somepath/somefile.mp3', Mock(), b"abc")
        self.assertEqual(score, 3)

    def test_score_match_extension(self):
        mock_mutagen_file = Mock()
        mock_mutagen_file.score.return_value = 3

        score = FakeMp3File.score('/somepath/somefile.mp3', Mock(), b"abc")
        self.assertEqual(score, 1)

        score = FakeMp3File.score('/somepath/somefile.MP3', Mock(), b"abc")
        self.assertEqual(score, 1)

        score = FakeMp3File.score('/somepath/somefile.ogg', Mock(), b"abc")
        self.assertEqual(score, 0)


class RetryOnPermissionErrorTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.file = File('somepath/somefile.mp3')

    @patch('picard.file.IS_WIN', False)
    def test_no_retry_on_non_windows(self):
        """On non-Windows, PermissionError propagates immediately."""
        func = Mock(side_effect=PermissionError("locked"))
        with self.assertRaises(PermissionError):
            self.file._retry_on_permission_error(func)
        func.assert_called_once()

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    def test_succeeds_first_try(self, mock_sleep):
        func = Mock(return_value='result')
        result = self.file._retry_on_permission_error(func)
        self.assertEqual('result', result)
        func.assert_called_once()
        mock_sleep.assert_not_called()

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    def test_succeeds_after_retry(self, mock_sleep):
        """Succeeds on second attempt after one PermissionError."""
        func = Mock(side_effect=[PermissionError("locked"), 'result'])
        result = self.file._retry_on_permission_error(func)
        self.assertEqual('result', result)
        self.assertEqual(2, func.call_count)
        mock_sleep.assert_called_once_with(self.file._PERMISSION_ERROR_RETRY_DELAY)

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    def test_raises_after_max_retries(self, mock_sleep):
        """Raises PermissionError after exhausting all retries."""
        func = Mock(side_effect=PermissionError("locked"))
        with self.assertRaises(PermissionError):
            self.file._retry_on_permission_error(func)
        self.assertEqual(self.file._PERMISSION_ERROR_RETRIES, func.call_count)
        self.assertEqual(self.file._PERMISSION_ERROR_RETRIES - 1, mock_sleep.call_count)

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    def test_non_permission_error_not_retried(self, mock_sleep):
        """Other exceptions propagate immediately without retry."""
        func = Mock(side_effect=OSError("other error"))
        with self.assertRaises(OSError):
            self.file._retry_on_permission_error(func)
        func.assert_called_once()
        mock_sleep.assert_not_called()

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    @patch('picard.file.move_ensure_casing')
    def test_move_with_retry_cleans_partial_copy(self, mock_move, mock_sleep):
        """On failed cross-drive move, partial copy at destination is removed before retry."""
        # First call: simulate cross-drive failure (copy exists at dest, source still there)
        # Second call: succeeds
        mock_move.side_effect = [PermissionError("locked"), None]
        with (
            patch('os.path.exists', return_value=True),
            patch('picard.file.samefile', return_value=False),
            patch('os.remove') as mock_remove,
        ):
            self.file._move_with_retry('/src/file.mp3', '/dst/file.mp3')
        mock_remove.assert_called_once_with('/dst/file.mp3')
        self.assertEqual(2, mock_move.call_count)

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    @patch('picard.file.move_ensure_casing')
    def test_move_with_retry_no_cleanup_if_no_partial_copy(self, mock_move, mock_sleep):
        """No cleanup if destination doesn't exist (same-drive move failure)."""
        mock_move.side_effect = [PermissionError("locked"), None]
        with patch('os.path.exists', return_value=False), patch('os.remove') as mock_remove:
            self.file._move_with_retry('/src/file.mp3', '/dst/file.mp3')
        mock_remove.assert_not_called()

    @patch('picard.file.IS_WIN', True)
    @patch('picard.file.time.sleep')
    @patch('picard.file.move_ensure_casing')
    def test_move_with_retry_no_cleanup_if_samefile(self, mock_move, mock_sleep):
        """No cleanup if source and destination resolve to the same file."""
        mock_move.side_effect = [PermissionError("locked"), None]
        with (
            patch('os.path.exists', return_value=True),
            patch('picard.file.samefile', return_value=True),
            patch('os.remove') as mock_remove,
        ):
            self.file._move_with_retry('/src/file.mp3', '/dst/file.mp3')
        mock_remove.assert_not_called()


class FileIdentityLifecycleTest(PicardTestCase):
    """Regression tests ensuring File._file_identity is always set and that a
    failing identity comparison never aborts a save.

    Motivated by the fix moving the _file_identity assignment out of the
    success-only branches of load and save (so it is set even on error) and
    initializing it in __init__ so the save-time comparison never raises
    AttributeError.
    """

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tagger.acoustid_manager = MagicMock()
        self.file = FakeMp3File('somepath/somefile.mp3')
        workspace().files[self.file.filename] = self.file
        self.set_config_values(
            {
                'ignore_existing_acoustid_fingerprints': True,
                'guess_tracknumber_and_title': False,
                'enable_tag_saving': True,
                'preserve_timestamps': False,
                'rename_files': False,
                'move_files': False,
                'delete_empty_dirs': False,
                'save_images_to_files': False,
                'enabled_plugins': [],
            }
        )

    def test_file_identity_none_on_construction(self):
        """A freshly constructed File has _file_identity set to None."""
        self.assertIsNone(self.file._file_identity)

    @patch('picard.file.run_file_post_load_processors')
    def test_file_identity_set_after_failed_load(self, mock_post_load):
        """After a failed load, _file_identity must be set (not None) so a
        later save does not raise AttributeError."""
        # Prevent the format-guessing retry path from doing anything.
        self.tagger.format_registry = MagicMock()
        self.tagger.format_registry.guess_format.return_value = None
        self.tagger.format_registry.supported_extensions.return_value = ('.mp3',)
        callback = Mock()

        self.file._loading_finished(callback, error=OSError("boom"))

        self.assertEqual(File.State.ERROR, self.file.state)
        self.assertIsNotNone(self.file._file_identity)
        self.assertIsInstance(self.file._file_identity, FileIdentity)

    @patch('picard.file.run_file_post_save_processors')
    def test_file_identity_set_after_failed_save(self, mock_post_save):
        """After a failed save, _file_identity must still be updated."""
        self.file._file_identity = None
        self.file.update = Mock()

        self.file._saving_finished(error=OSError("boom"))

        self.assertEqual(File.State.ERROR, self.file.state)
        self.assertIsNotNone(self.file._file_identity)
        self.assertIsInstance(self.file._file_identity, FileIdentity)

    @patch('picard.file.log')
    @patch('picard.file.FileIdentity')
    def test_save_does_not_raise_when_identity_comparison_fails(self, mock_identity_cls, mock_log):
        """A FileIdentityError raised while comparing identities is a
        diagnostic-only failure and must never abort the save."""
        # Make the freshly built "current" identity truthy but raise on compare.
        current = MagicMock()
        current.__bool__.return_value = True
        current.__eq__.side_effect = FileIdentityError("unreadable")
        current.__ne__.side_effect = FileIdentityError("unreadable")
        mock_identity_cls.return_value = current

        # Neutralize the actual save/rename/move side effects.
        self.file._save = Mock()
        self.file._rename = Mock(return_value=self.file.filename)
        self.file._move_additional_files = Mock()
        self.file._retry_on_permission_error = Mock(side_effect=lambda func: func())

        # Must not raise.
        result = self.file._save_and_rename(self.file.filename, self.file.metadata)

        self.assertEqual(self.file.filename, result)
        self.file._save.assert_called_once()
        # The diagnostic warning was logged instead of propagating the error.
        self.assertTrue(mock_log.warning.called)


class FileRemovedWhileLoadingTest(PicardTestCase):
    """A file removed while it loads still reports back to the caller of load().

    The caller counts the file as pending until its callback runs, so not
    calling it left that count above zero for good.
    """

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.file = FakeMp3File('somepath/somefile.mp3')
        self.set_config_values({'enabled_plugins': []})

    def test_callback_is_called_when_removed_before_the_load_finished(self):
        self.file.state = File.State.REMOVED
        callback = Mock()
        self.file._loading_finished(callback, result=None)
        callback.assert_called_once_with(self.file)

    def test_callback_is_not_called_for_a_file_neither_pending_nor_removed(self):
        self.file.state = File.State.NORMAL
        callback = Mock()
        self.file._loading_finished(callback, result=None)
        callback.assert_not_called()


class FileRenameSameFileTest(PicardTestCase):
    """Regression tests for PICARD-3573: different paths to the same file."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.file = File('somepath/somefile.mp3')

    @patch('picard.file.move_ensure_casing')
    @patch('picard.util.filenaming.samefile', return_value=True)
    def test_alias_path_is_not_moved(self, mock_samefile, mock_move):
        self.file.make_filename = Mock(return_value='/mnt/mapped/Music/song.mp3')
        result = self.file._rename('/mnt/share/Music/song.mp3', Metadata(), {})
        self.assertEqual('/mnt/share/Music/song.mp3', result)
        mock_move.assert_not_called()

    @patch('picard.file.os.makedirs')
    @patch('picard.file.get_available_filename', side_effect=lambda new, old, **kwargs: new)
    @patch('picard.file.move_ensure_casing')
    @patch('picard.util.filenaming.samefile', return_value=True)
    def test_case_only_rename_is_still_moved(self, mock_samefile, mock_move, mock_avail, mock_makedirs):
        self.file.make_filename = Mock(return_value='/music/Song.mp3')
        settings = {'move_overwrite_existing_files': False}
        result = self.file._rename('/music/song.mp3', Metadata(), settings)
        self.assertEqual('/music/Song.mp3', result)
        mock_move.assert_called_once_with('/music/song.mp3', '/music/Song.mp3')

    @patch('picard.file.samefile', return_value=True)
    def test_additional_files_not_moved_for_alias_directory(self, mock_samefile):
        self.file._get_additional_files_moves = Mock()
        self.file._apply_additional_files_moves = Mock()
        config = Mock()
        config.setting = {
            'move_files': True,
            'move_additional_files': True,
            'move_additional_files_pattern': '*.jpg',
            'move_overwrite_existing_files': True,
        }
        self.file._move_additional_files('/mnt/share/Music/old.mp3', '/mnt/mapped/Music/new.mp3', config)
        self.file._get_additional_files_moves.assert_not_called()
        self.file._apply_additional_files_moves.assert_not_called()


def _fake_os(stat_result, statx=None):
    """Return a stand-in for the ``os`` module used by ``picard.file``."""
    fake_os = SimpleNamespace(stat=Mock(return_value=stat_result))
    if statx is not None:
        fake_os.statx = statx
        fake_os.STATX_BTIME = 0x800
    return fake_os


class FileCreatedTimeTest(PicardTestCase):
    def test_prefers_st_birthtime(self):
        fake_os = _fake_os(SimpleNamespace(st_birthtime=100.0, st_ctime=200.0))
        with patch('picard.file.os', fake_os):
            self.assertEqual(_file_created_time('song.mp3'), 100.0)

    def test_uses_statx_btime_without_st_birthtime(self):
        statx = Mock(return_value=SimpleNamespace(stx_btime=150.0))
        fake_os = _fake_os(SimpleNamespace(st_ctime=200.0), statx)
        with patch('picard.file.os', fake_os):
            self.assertEqual(_file_created_time('song.mp3'), 150.0)
        statx.assert_called_once_with('song.mp3', 0x800)

    def test_falls_back_to_ctime_without_birthtime_or_statx(self):
        fake_os = _fake_os(SimpleNamespace(st_ctime=200.0))
        with patch('picard.file.os', fake_os):
            self.assertEqual(_file_created_time('song.mp3'), 200.0)

    def test_falls_back_to_ctime_when_statx_has_no_btime(self):
        statx = Mock(return_value=SimpleNamespace(stx_btime=None))
        fake_os = _fake_os(SimpleNamespace(st_ctime=200.0), statx)
        with patch('picard.file.os', fake_os):
            self.assertEqual(_file_created_time('song.mp3'), 200.0)

    def test_falls_back_to_ctime_when_statx_fails(self):
        statx = Mock(side_effect=OSError('unsupported'))
        fake_os = _fake_os(SimpleNamespace(st_ctime=200.0), statx)
        with patch('picard.file.os', fake_os):
            self.assertEqual(_file_created_time('song.mp3'), 200.0)

    def test_update_filesystem_metadata_uses_birth_time(self):
        self.patch_tagger_instance('picard.item')
        file_obj = File('song.mp3')
        metadata = Metadata()
        stat_result = SimpleNamespace(st_birthtime=100.0, st_ctime=200.0)
        with (
            patch('picard.file.os.path.getsize', return_value=123),
            patch('picard.file.os.path.getmtime', return_value=300.0),
            patch('picard.file.os.stat', return_value=stat_result),
        ):
            file_obj._update_filesystem_metadata(metadata)
        expected = time.strftime(DEFAULT_TIME_FORMAT, time.localtime(100.0))
        self.assertEqual(metadata['~file_created_timestamp'], expected)


class FileCompanionFilesTest(PicardTestCase):
    """PICARD-2495: companion files are moved and renamed with the audio file."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.setup_test_format_registry()
        self.src_dir = self.mktmpdir()
        self.dst_dir = self.mktmpdir()
        self.old_filename = os.path.join(self.src_dir, 'track03.mp3')
        self.new_filename = os.path.join(self.dst_dir, '01 - Bohemian Rhapsody.mp3')
        self.file = FakeMp3File(self.old_filename)
        self.addCleanup(File._unmoved_companions.clear)

    @staticmethod
    def _config(extensions=('.lrc',), overwrite=False):
        config = Mock()
        config.setting = {
            'companion_file_extensions': list(extensions),
            'move_overwrite_existing_files': overwrite,
        }
        return config

    @staticmethod
    def _touch(path, content=''):
        with open(path, 'w') as f:
            f.write(content)

    @staticmethod
    def _read(path):
        with open(path) as f:
            return f.read()

    def _src(self, name):
        return os.path.join(self.src_dir, name)

    def _dst(self, name):
        return os.path.join(self.dst_dir, name)

    def test_companion_extensions_normalized(self):
        config = self._config([' lrc ', '.lrc', '..txt', '.', '', '  '])
        self.assertEqual(['.lrc', '.txt'], File._companion_extensions(config))

    def test_companion_extensions_keep_casing(self):
        config = self._config(['.LRC', '.lrc'])
        self.assertEqual(['.LRC', '.lrc'], File._companion_extensions(config))

    def test_lrc_is_moved_and_renamed(self):
        self._touch(self._src('track03.lrc'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config())
        self.assertFalse(os.path.exists(self._src('track03.lrc')))
        self.assertTrue(os.path.isfile(self._dst('01 - Bohemian Rhapsody.lrc')))

    def test_full_filename_companion_is_moved(self):
        self._touch(self._src('track03.mp3.asd'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(['.asd']))
        self.assertFalse(os.path.exists(self._src('track03.mp3.asd')))
        self.assertTrue(os.path.isfile(self._dst('01 - Bohemian Rhapsody.mp3.asd')))

    def test_other_files_are_not_touched(self):
        self._touch(self._src('cover.jpg'))
        self._touch(self._src('track04.lrc'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config())
        self.assertTrue(os.path.isfile(self._src('cover.jpg')))
        self.assertTrue(os.path.isfile(self._src('track04.lrc')))
        self.assertEqual([], os.listdir(self.dst_dir))

    def test_bare_dot_entry_matches_nothing(self):
        self._touch(self._src('track03.'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(['.']))
        self.assertTrue(os.path.exists(self._src('track03.')))
        self.assertEqual([], os.listdir(self.dst_dir))

    def test_audio_extension_is_never_a_companion(self):
        # The audio file still at the old place must not be moved by the companion code
        self._touch(self.old_filename)
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(['.mp3']))
        self.assertTrue(os.path.isfile(self.old_filename))
        self.assertFalse(os.path.exists(self.new_filename))

    def test_existing_target_is_kept_without_overwrite(self):
        self._touch(self._src('track03.lrc'), 'new lyrics')
        self._touch(self._dst('01 - Bohemian Rhapsody.lrc'), 'old lyrics')
        with patch('picard.file.log') as mock_log:
            self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config())
        # Nothing is renamed to "... (1).lrc", our file stays where it was
        self.assertEqual('new lyrics', self._read(self._src('track03.lrc')))
        self.assertEqual('old lyrics', self._read(self._dst('01 - Bohemian Rhapsody.lrc')))
        self.assertEqual(['01 - Bohemian Rhapsody.lrc'], os.listdir(self.dst_dir))
        mock_log.warning.assert_called_once()

    def test_existing_target_is_replaced_with_overwrite(self):
        self._touch(self._src('track03.lrc'), 'new lyrics')
        self._touch(self._dst('01 - Bohemian Rhapsody.lrc'), 'old lyrics')
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(overwrite=True))
        self.assertFalse(os.path.exists(self._src('track03.lrc')))
        self.assertEqual('new lyrics', self._read(self._dst('01 - Bohemian Rhapsody.lrc')))
        self.assertEqual(['01 - Bohemian Rhapsody.lrc'], os.listdir(self.dst_dir))

    def test_follows_numbered_audio_name(self):
        # Without overwrite the audio file got "(1)" appended, the lyrics follow it
        new_filename = self._dst('01 - Bohemian Rhapsody (1).mp3')
        self._touch(self._src('track03.lrc'))
        self._move_companion_files(self.file, self.old_filename, new_filename, self._config())
        self.assertTrue(os.path.isfile(self._dst('01 - Bohemian Rhapsody (1).lrc')))

    def test_case_only_rename(self):
        old_filename = self._src('song.mp3')
        new_filename = self._src('Song.mp3')
        self._touch(self._src('song.lrc'))
        self._move_companion_files(self.file, old_filename, new_filename, self._config())
        self.assertEqual(['Song.lrc'], os.listdir(self.src_dir))

    def test_same_filename_does_nothing(self):
        self._touch(self._src('track03.lrc'))
        with patch('picard.file.move_ensure_casing') as mock_move:
            self._move_companion_files(self.file, self.old_filename, self.old_filename, self._config())
        mock_move.assert_not_called()

    def test_wvc_is_not_handled_for_other_formats(self):
        self._touch(self._src('track03.wvc'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config([]))
        self.assertTrue(os.path.isfile(self._src('track03.wvc')))

    def test_format_companion_extensions(self):
        class FakeWavPackFile(File):
            EXTENSIONS = ('.wv',)
            COMPANION_EXTENSIONS = ('.wvc',)

        old_filename = self._src('track03.wv')
        new_filename = self._dst('01 - Bohemian Rhapsody.wv')
        self._touch(self._src('track03.wvc'))
        f = FakeWavPackFile(old_filename)
        self._move_companion_files(f, old_filename, new_filename, self._config([]))
        self.assertTrue(os.path.isfile(self._dst('01 - Bohemian Rhapsody.wvc')))

    def test_move_error_is_logged(self):
        self._touch(self._src('track03.lrc'))
        with (
            patch('picard.file.move_ensure_casing', side_effect=OSError('locked')),
            patch('picard.file.log') as mock_log,
        ):
            self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config())
        mock_log.error.assert_called_once()

    def test_invalid_companion_extensions_are_rejected(self):
        config = self._config(['a' + os.sep + 'b', '../foo', '. lrc', 'a..b', '.lrc'])
        with patch('picard.file.log') as mock_log:
            self.assertEqual(['.lrc'], File._companion_extensions(config))
        self.assertEqual(4, mock_log.warning.call_count)

    def test_lrc_and_upper_lrc_move_once(self):
        # On case insensitive file systems both entries point to the same file.
        # With a case only rename the second entry would find the already
        # renamed Song.lrc and move it again to Song.LRC.
        old_filename = self._src('song.mp3')
        new_filename = self._src('Song.mp3')
        self._touch(self._src('song.lrc'))
        with patch('picard.file.move_ensure_casing', wraps=move_ensure_casing) as mock_move:
            self._move_companion_files(self.file, old_filename, new_filename, self._config(['.lrc', '.LRC']))
        mock_move.assert_called_once()
        self.assertEqual(['Song.lrc'], os.listdir(self.src_dir))

    def test_lrc_and_upper_lrc_skipped_once(self):
        self._touch(self._src('track03.lrc'))
        self._touch(self._dst('01 - Bohemian Rhapsody.lrc'))
        with patch('picard.file.log') as mock_log:
            self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(['.lrc', '.LRC']))
        mock_log.warning.assert_called_once()

    def test_file_without_extension_moves_once(self):
        old_filename = self._src('track03')
        new_filename = self._dst('01 - Bohemian Rhapsody')
        self._touch(self._src('track03.lrc'))
        with patch('picard.file.move_ensure_casing', wraps=move_ensure_casing) as mock_move:
            self._move_companion_files(self.file, old_filename, new_filename, self._config())
        mock_move.assert_called_once()
        self.assertEqual(['01 - Bohemian Rhapsody.lrc'], os.listdir(self.dst_dir))

    def test_file_without_extension_skipped_once(self):
        old_filename = self._src('track03')
        new_filename = self._dst('01 - Bohemian Rhapsody')
        self._touch(self._src('track03.lrc'))
        self._touch(self._dst('01 - Bohemian Rhapsody.lrc'))
        with patch('picard.file.log') as mock_log:
            self._move_companion_files(self.file, old_filename, new_filename, self._config())
        mock_log.warning.assert_called_once()

    def test_existing_directory_target_is_skipped(self):
        self._touch(self._src('track03.lrc'))
        os.mkdir(self._dst('01 - Bohemian Rhapsody.lrc'))
        with patch('picard.file.log') as mock_log:
            self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(overwrite=True))
        self.assertTrue(os.path.isfile(self._src('track03.lrc')))
        self.assertTrue(os.path.isdir(self._dst('01 - Bohemian Rhapsody.lrc')))
        mock_log.warning.assert_called_once()

    def _move_config(self, pattern, extensions=('.lrc',), overwrite=False):
        config = self._config(extensions, overwrite)
        config.setting.update(
            {
                'move_files': True,
                'move_additional_files': True,
                'move_additional_files_pattern': pattern,
            }
        )
        return config

    def _move_companion_files(self, file, old_filename, new_filename, config):
        extensions = File._companion_extensions(config)
        return file._move_companion_files(old_filename, new_filename, extensions, config)

    def _move_with_additional_files(self, file, old_filename, new_filename, config):
        """The steps of _save_and_rename that move files next to the audio file"""
        extensions = File._companion_extensions(config)
        protected_names = file._move_companion_files(old_filename, new_filename, extensions, config)
        file._move_additional_files(
            old_filename,
            new_filename,
            config,
            excluded_names=protected_names,
            companion_extensions=extensions,
        )

    def test_skipped_companion_is_not_moved_as_additional_file(self):
        self._touch(self._src('track03.lrc'), 'new lyrics')
        self._touch(self._dst('01 - Bohemian Rhapsody.lrc'), 'old lyrics')
        self._touch(self._src('other.lrc'))
        self._move_with_additional_files(self.file, self.old_filename, self.new_filename, self._move_config('*.lrc'))
        self.assertEqual(['track03.lrc'], os.listdir(self.src_dir))
        self.assertEqual(['01 - Bohemian Rhapsody.lrc', 'other.lrc'], sorted(os.listdir(self.dst_dir)))
        self.assertEqual('old lyrics', self._read(self._dst('01 - Bohemian Rhapsody.lrc')))

    def _skip_companion_of_a(self):
        """Saves a.mp3 while its lyrics have a name conflict, returns b.mp3 from the same folder"""
        file_a = self._load('a.mp3')
        file_b = self._load('b.mp3')
        self._touch(self._src('a.lrc'), 'new lyrics')
        self._touch(self._dst('Song A.lrc'), 'old lyrics')
        os.rename(self._src('a.mp3'), self._dst('Song A.mp3'))
        workspace().files.pop(self._src('a.mp3'))
        config = self._move_config('*.lrc')
        self._move_with_additional_files(file_a, self._src('a.mp3'), self._dst('Song A.mp3'), config)
        self.assertTrue(os.path.isfile(self._src('a.lrc')))
        return file_b

    def test_skipped_companion_stays_when_other_files_are_saved(self):
        file_b = self._skip_companion_of_a()
        self._touch(self._src('other.lrc'))
        config = self._move_config('*.lrc')
        os.rename(self._src('b.mp3'), self._dst('Song B.mp3'))
        self._move_with_additional_files(file_b, self._src('b.mp3'), self._dst('Song B.mp3'), config)
        self.assertEqual(['a.lrc'], os.listdir(self.src_dir))
        self.assertEqual('new lyrics', self._read(self._src('a.lrc')))
        self.assertEqual('old lyrics', self._read(self._dst('Song A.lrc')))
        self.assertEqual(
            ['Song A.lrc', 'Song A.mp3', 'Song B.mp3', 'other.lrc'],
            sorted(os.listdir(self.dst_dir)),
        )

    def test_skipped_companion_is_forgotten_when_it_is_gone(self):
        file_b = self._skip_companion_of_a()
        config = self._move_config('*.lrc')
        os.remove(self._src('a.lrc'))
        self._move_with_additional_files(file_b, self._src('b.mp3'), self._dst('Song B.mp3'), config)
        # A new file with the same name has nothing to do with the old conflict
        self._touch(self._src('a.lrc'))
        self._move_with_additional_files(file_b, self._src('b.mp3'), self._dst('Song B.mp3'), config)
        self.assertTrue(os.path.isfile(self._dst('a.lrc')))

    def test_skipped_companion_is_forgotten_when_it_is_moved(self):
        self._touch(self._src('track03.lrc'))
        self._touch(self._dst('01 - Bohemian Rhapsody.lrc'))
        config = self._move_config('*.lrc')
        self._move_with_additional_files(self.file, self.old_filename, self.new_filename, config)
        self.assertTrue(os.path.isfile(self._src('track03.lrc')))
        # Saved again after the conflict was resolved
        os.remove(self._dst('01 - Bohemian Rhapsody.lrc'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, config)
        self.assertFalse(os.path.exists(self._src('track03.lrc')))
        self._touch(self._src('track03.lrc'))
        self._move_with_additional_files(self.file, self._src('b.mp3'), self._dst('Song B.mp3'), config)
        self.assertTrue(os.path.isfile(self._dst('track03.lrc')))

    def test_source_folder_is_listed_once(self):
        self._load('b.mp3')
        self._touch(self._src('b.lrc'))
        self._touch(self._src('cover.jpg'))
        config = self._move_config('*.lrc *.jpg')
        with (
            patch('picard.file.os.listdir', wraps=os.listdir) as mock_listdir,
            patch('picard.file.os.scandir', wraps=os.scandir) as mock_scandir,
        ):
            self._move_with_additional_files(self.file, self.old_filename, self.new_filename, config)
        self.assertEqual(1, mock_listdir.call_count + mock_scandir.call_count)
        self.assertEqual(['cover.jpg'], os.listdir(self.dst_dir))

    def test_source_folder_is_not_listed_without_patterns(self):
        with (
            patch('picard.file.os.listdir', wraps=os.listdir) as mock_listdir,
            patch('picard.file.os.scandir', wraps=os.scandir) as mock_scandir,
        ):
            self._move_with_additional_files(self.file, self.old_filename, self.new_filename, self._move_config(' '))
        mock_listdir.assert_not_called()
        mock_scandir.assert_not_called()

    def test_companion_extensions_are_computed_once(self):
        config = self._move_config('*.lrc')
        with patch.object(File, '_companion_extensions', return_value=['.lrc']) as mock_extensions:
            self._move_with_additional_files(self.file, self.old_filename, self.new_filename, config)
        mock_extensions.assert_called_once()

    def test_ignored_extensions_are_logged_once_per_file(self):
        config = self._move_config('*.lrc', extensions=['a/b', '.flac', '.lrc'])
        with patch('picard.file.log') as mock_log:
            self._move_with_additional_files(self.file, self.old_filename, self.new_filename, config)
        self.assertEqual(2, mock_log.warning.call_count)

    def test_moved_companion_is_not_replaced_by_additional_file(self):
        # An unrelated file already has the new name of the lyrics in the old folder
        self._touch(self._src('track03.lrc'), 'right lyrics')
        self._touch(self._src('01 - Bohemian Rhapsody.lrc'), 'unrelated')
        config = self._move_config('*.lrc', overwrite=True)
        self._move_with_additional_files(self.file, self.old_filename, self.new_filename, config)
        self.assertEqual('right lyrics', self._read(self._dst('01 - Bohemian Rhapsody.lrc')))
        self.assertEqual('unrelated', self._read(self._src('01 - Bohemian Rhapsody.lrc')))

    def test_upper_audio_extension_does_not_touch_audio_file(self):
        # Simulates a case insensitive file system, where track03.XYZ is the
        # audio file itself, so this also runs on case sensitive systems
        old_filename = self._src('track03.xyz')
        new_filename = self._dst('01 - Bohemian Rhapsody.xyz')
        self._touch(new_filename)
        self._touch(self._src('track03.XYZ'))
        real_identity = File._path_identity

        def fake_identity(path):
            if path in {new_filename, self._src('track03.XYZ')}:
                return ('audio', 'file')
            return real_identity(path)

        with (
            patch.object(File, '_path_identity', side_effect=fake_identity),
            patch('picard.file.move_ensure_casing') as mock_move,
        ):
            self._move_companion_files(self.file, old_filename, new_filename, self._config(['.XYZ']))
        mock_move.assert_not_called()
        self.assertTrue(os.path.isfile(self._src('track03.XYZ')))
        self.assertTrue(os.path.isfile(new_filename))

    def test_plugin_track_extensions_are_added(self):
        with patch('picard.file.track_companion_extensions', return_value=['.ttml', '.lrc']):
            self.assertEqual(['.lrc', '.ttml'], File._companion_extensions(self._config()))

    def test_plugin_track_extension_is_moved(self):
        self._touch(self._src('track03.ttml'))
        with patch('picard.file.track_companion_extensions', return_value=['.ttml']):
            self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config([]))
        self.assertTrue(os.path.isfile(self._dst('01 - Bohemian Rhapsody.ttml')))

    def _load(self, name, file_class=FakeMp3File):
        """Creates a file in the source folder that is loaded in Picard"""
        path = self._src(name)
        self._touch(path, name)
        file = file_class(path)
        workspace().files[path] = file
        self.addCleanup(workspace().files.pop, path, None)
        return file

    def test_loaded_audio_file_is_never_a_companion(self):
        # .xyz is not a supported extension, but the file was loaded anyway
        self._load('track03.xyz')
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(['.xyz']))
        self.assertEqual(['track03.xyz'], os.listdir(self.src_dir))
        self.assertEqual([], os.listdir(self.dst_dir))

    def test_supported_audio_extensions_are_rejected(self):
        config = self._config(['.flac', '.FLAC', '.live.mp3', '.lrc'])
        with patch('picard.file.log') as mock_log:
            self.assertEqual(['.lrc'], File._companion_extensions(config))
        self.assertEqual(3, mock_log.warning.call_count)

    def test_supported_audio_extensions_from_plugins_are_rejected(self):
        with patch('picard.file.track_companion_extensions', return_value=['.flac', '.ttml']):
            self.assertEqual(['.ttml'], File._companion_extensions(self._config([])))

    def test_audio_file_with_companion_extension_is_not_renamed(self):
        self._touch(self._src('track03.flac'))
        self._move_companion_files(self.file, self.old_filename, self.new_filename, self._config(['.flac']))
        self.assertEqual(['track03.flac'], os.listdir(self.src_dir))

    def test_companions_of_other_loaded_files_are_not_additional_files(self):
        file_a = self._load('a.mp3')
        file_b = self._load('b.mp3')
        for name in ('a.lrc', 'b.lrc', 'b.mp3.lrc', 'other.lrc'):
            self._touch(self._src(name), name)
        config = self._move_config('*.lrc')
        os.rename(self._src('a.mp3'), self._dst('Song A.mp3'))
        self._move_with_additional_files(file_a, self._src('a.mp3'), self._dst('Song A.mp3'), config)
        self.assertEqual(['b.lrc', 'b.mp3', 'b.mp3.lrc'], sorted(os.listdir(self.src_dir)))
        os.rename(self._src('b.mp3'), self._dst('Song B.mp3'))
        self._move_with_additional_files(file_b, self._src('b.mp3'), self._dst('Song B.mp3'), config)
        self.assertEqual([], os.listdir(self.src_dir))
        self.assertEqual(
            ['Song A.lrc', 'Song A.mp3', 'Song B.lrc', 'Song B.mp3', 'Song B.mp3.lrc', 'other.lrc'],
            sorted(os.listdir(self.dst_dir)),
        )

    def test_companions_of_files_not_loaded_are_additional_files(self):
        self._touch(self._src('b.mp3'))
        self._touch(self._src('b.lrc'))
        config = self._move_config('*.lrc')
        self._move_with_additional_files(self.file, self.old_filename, self.new_filename, config)
        self.assertEqual(['b.lrc'], os.listdir(self.dst_dir))


class FileKeepOriginalsTest(PicardTestCase):
    """PICARD-183: save copies to the destination directory and keep the original files."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tagger.stopping = False
        self.setup_test_format_registry()
        self.src_dir = self.mktmpdir()
        self.dst_dir = self.mktmpdir()
        self.set_config_values(
            {
                **format_settings,
                'companion_file_extensions': ['.lrc'],
                'delete_empty_dirs': True,
                'enable_tag_saving': True,
                'move_additional_files': True,
                'move_additional_files_pattern': '*.jpg',
                'move_files': True,
                'move_files_keep_originals': True,
                'move_files_to': self.dst_dir,
                'move_overwrite_existing_files': False,
                'preserve_timestamps': False,
                'rename_files': True,
                'save_images_to_files': False,
                'windows_compatibility': False,
                'windows_long_paths': False,
            }
        )
        naming_script = patch('picard.file.get_file_naming_script', return_value='%album%/%title%')
        naming_script.start()
        self.addCleanup(naming_script.stop)
        self.addCleanup(File._unmoved_companions.clear)

    def _add_file(self, name, sample='test.mp3', directory=None):
        path = os.path.join(directory or self.src_dir, name)
        shutil.copy(os.path.join('test', 'data', sample), path)
        file = self.format_registry.open(path)
        file._copy_loaded_metadata(file._load(path))
        file._file_identity = FileIdentity(path)
        return file

    @staticmethod
    def _save(file, title):
        return file._save_and_rename(file.filename, Metadata({'album': 'Album', 'title': title}))

    @staticmethod
    def _content(path):
        with open(path, 'rb') as f:
            return f.read()

    def _touch(self, name, content='x'):
        with open(os.path.join(self.src_dir, name), 'w') as f:
            f.write(content)

    def _dst(self, *names):
        return os.path.join(self.dst_dir, 'Album', *names)

    def _title(self, path):
        return self.format_registry.open(path)._load(path)['title']

    def test_original_is_untouched_and_copy_is_tagged(self):
        for sample in ('test.mp3', 'test.flac', 'test.ogg', 'test.m4a', 'test.wma', 'test.wv'):
            with self.subTest(sample=sample):
                file = self._add_file('source' + os.path.splitext(sample)[1], sample)
                original = self._content(file.filename)
                new_filename = self._save(file, 'New title')
                self.assertEqual(self._dst('New title' + os.path.splitext(sample)[1]), new_filename)
                self.assertEqual(original, self._content(file.filename))
                self.assertEqual('New title', self._title(new_filename))

    def test_disabled_option_moves_the_file(self):
        config.setting['move_files_keep_originals'] = False
        # Keep the test directory
        config.setting['delete_empty_dirs'] = False
        file = self._add_file('a.mp3')
        self.assertEqual(self._dst('A.mp3'), self._save(file, 'A'))
        self.assertFalse(os.path.exists(file.filename))

    def test_option_is_ignored_if_files_are_not_moved(self):
        config.setting['move_files'] = False
        file = self._add_file('a.mp3')
        self.assertEqual(os.path.join(self.src_dir, 'A.mp3'), self._save(file, 'A'))
        self.assertEqual(['A.mp3'], os.listdir(self.src_dir))

    def test_file_in_destination_directory_is_saved_in_place(self):
        file = self._add_file('a.mp3')
        file.filename = self._save(file, 'A')
        file.filename = self._save(file, 'B')
        self.assertEqual(self._dst('B.mp3'), file.filename)
        self.assertEqual('B', self._title(file.filename))
        self.assertEqual(['B.mp3'], os.listdir(self._dst()))

    def test_existing_file_is_not_overwritten(self):
        self._save(self._add_file('a.mp3'), 'A')
        new_filename = self._save(self._add_file('b.mp3'), 'A')
        self.assertEqual(self._dst('A (1).mp3'), new_filename)
        self.assertEqual({'A.mp3', 'A (1).mp3'}, set(os.listdir(self._dst())))

    def test_existing_file_is_replaced_with_overwrite(self):
        config.setting['move_overwrite_existing_files'] = True
        self._save(self._add_file('a.mp3'), 'A')
        self.assertEqual(self._dst('A.mp3'), self._save(self._add_file('b.mp3'), 'A'))
        self.assertEqual(['A.mp3'], os.listdir(self._dst()))

    def test_failed_save_leaves_no_copy(self):
        file = self._add_file('a.mp3')
        original = self._content(file.filename)
        with patch.object(file, '_save', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self._save(file, 'A')
        self.assertEqual(original, self._content(file.filename))
        self.assertEqual([], os.listdir(self._dst()))

    def test_without_tag_saving_the_copy_is_identical(self):
        config.setting['enable_tag_saving'] = False
        file = self._add_file('a.mp3')
        self.assertEqual(self._content(file.filename), self._content(self._save(file, 'A')))

    def test_read_only_file(self):
        file = self._add_file('a.mp3')
        os.chmod(file.filename, 0o444)
        self.addCleanup(os.chmod, file.filename, 0o644)
        new_filename = self._save(file, 'A')
        self.assertEqual('A', self._title(new_filename))
        self.assertTrue(os.stat(new_filename).st_mode & 0o200)
        self.assertFalse(os.stat(file.filename).st_mode & 0o200)

    def test_preserve_timestamps(self):
        config.setting['preserve_timestamps'] = True
        file = self._add_file('a.mp3')
        os.utime(file.filename, (1000000000, 1000000000))
        self.assertEqual(1000000000, int(os.stat(self._save(file, 'A')).st_mtime))

    def test_companion_and_additional_files_are_copied(self):
        self._touch('a.lrc')
        self._touch('cover.jpg')
        self._save(self._add_file('a.mp3'), 'A')
        self.assertEqual({'a.mp3', 'a.lrc', 'cover.jpg'}, set(os.listdir(self.src_dir)))
        self.assertEqual({'A.mp3', 'A.lrc', 'cover.jpg'}, set(os.listdir(self._dst())))

    def test_additional_files_are_copied_only_once(self):
        self._touch('cover.jpg')
        files = [self._add_file('a.mp3'), self._add_file('b.mp3')]
        with patch('picard.file.log') as mock_log:
            self._save(files[0], 'A')
            self._save(files[1], 'B')
        mock_log.warning.assert_not_called()
        self.assertEqual({'A.mp3', 'B.mp3', 'cover.jpg'}, set(os.listdir(self._dst())))

    def test_different_additional_file_is_not_replaced(self):
        self._touch('cover.jpg', 'new')
        os.mkdir(self._dst())
        with open(self._dst('cover.jpg'), 'w') as f:
            f.write('old')
        # Same size and time, only the content is different
        for path in (os.path.join(self.src_dir, 'cover.jpg'), self._dst('cover.jpg')):
            os.utime(path, (1000000000, 1000000000))
        with patch('picard.file.log') as mock_log:
            self._save(self._add_file('a.mp3'), 'A')
        mock_log.warning.assert_called_once()
        self.assertEqual(b'old', self._content(self._dst('cover.jpg')))

    def test_additional_directory_is_copied(self):
        config.setting['move_additional_files_pattern'] = 'scans'
        os.mkdir(os.path.join(self.src_dir, 'scans'))
        self._touch(os.path.join('scans', 'back.png'))
        files = [self._add_file('a.mp3'), self._add_file('b.mp3')]
        self._save(files[0], 'A')
        self._save(files[1], 'B')
        self.assertTrue(os.path.isfile(os.path.join(self.src_dir, 'scans', 'back.png')))
        self.assertEqual(['back.png'], os.listdir(self._dst('scans')))
