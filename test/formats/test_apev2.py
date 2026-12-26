# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019, 2021-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2020-2022, 2025-2026 Laurent Monin
# Copyright (C) 2021, 2025 Bob Swift
# Copyright (C) 2024 Suryansh Shakya
# Copyright (C) 2026 Deepak Tiwari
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
from pathlib import Path
from shutil import copyfile
from types import MappingProxyType

from mutagen.apev2 import (
    BINARY,
    APEValue,
)

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
)

from picard import config
from picard.formats import apev2
from picard.metadata import Metadata
from picard.workspace import workspace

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
from .coverart import CommonCoverArtTests


VALID_KEYS = {
    ' valid Key}',
    '{ $ome tag~}',
    'xx',
    'x' * 255,
}

INVALID_KEYS = {
    'invalid\x7fkey',
    'invalid\x19key',
    '',
    'x',
    'x' * 256,
    'ID3',
    'TAG',
    'OggS',
    'MP+',
}


SUPPORTED_TAGS = set(TAGS) - apev2.UNSUPPORTED_TAGS


class CommonApeTests:
    class ApeTestCase(CommonTests.TagFormatsTestCase):
        def setup_tags(self):
            super().setup_tags()
            self.unsupported_tags['r128_album_gain'] = '-2857'
            self.unsupported_tags['r128_track_gain'] = '-2857'

        def test_supports_tags(self):
            supports_tag = self.format.supports_tag
            for key in VALID_KEYS | SUPPORTED_TAGS:
                with self.subTest(key=key):
                    self.assertTrue(supports_tag(key), '%r should be supported' % key)
            for key in INVALID_KEYS | apev2.UNSUPPORTED_TAGS:
                with self.subTest(key=key):
                    self.assertFalse(supports_tag(key), '%r should be unsupported' % key)

        @skipUnlessTestfile
        def test_invalid_coverart(self):
            metadata = {
                'Cover Art (Front)': APEValue(b'filename.png\0NOTPNGDATA', BINARY),
            }
            save_raw(self.filename, metadata)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(0, len(loaded_metadata.images))

        @skipUnlessTestfile
        def test_clear_tags_preserve_images_all(self):
            imagedata = APEValue(b'filename.png\0' + create_fake_png(b'a'), BINARY)
            save_raw(
                self.filename,
                {
                    'Cover Art (Front)': imagedata,
                    'Cover Art': imagedata,
                    'Cover Art (foo)': imagedata,
                    'cover art (bar)': imagedata,
                },
            )
            config.setting['clear_existing_tags'] = True
            config.setting['preserve_images'] = True
            metadata = save_and_load_metadata(self.format_registry, self.filename, Metadata())
            self.assertEqual(4, len(metadata.images))
            config.setting['preserve_images'] = False
            metadata = save_and_load_metadata(self.format_registry, self.filename, Metadata())
            self.assertEqual(0, len(metadata.images))

        def test_supports_extended_tags(self):
            performer_tag = "performer:accordéon clavier « boutons »"
            self.assertTrue(self.format.supports_tag(performer_tag))
            self.assertTrue(self.format.supports_tag('lyrics:foó'))
            self.assertTrue(self.format.supports_tag('comment:foó'))

        def test_case_insensitive_reading(self):
            self._read_case_insensitive_tag('artist', 'Artist')
            self._read_case_insensitive_tag('albumartist', 'Album Artist')
            self._read_case_insensitive_tag('performer:', 'Performer')
            self._read_case_insensitive_tag('tracknumber', 'Track')
            self._read_case_insensitive_tag('discnumber', 'Disc')

        @skipUnlessTestfile
        def test_ci_tags_preserve_case(self):
            # Ensure values are not duplicated on repeated save and are saved
            # case preserving.
            for name in ('CUStom', 'ARtist'):
                tags = {}
                tags[name] = 'foo'
                save_raw(self.filename, tags)
                loaded_metadata = load_metadata(self.format_registry, self.filename)
                loaded_metadata[name.lower()] = 'bar'
                save_metadata(self.format_registry, self.filename, loaded_metadata)
                raw_metadata = dict(load_raw(self.filename))
                self.assertIn(name, raw_metadata)
                self.assertEqual(raw_metadata[name], loaded_metadata[name.lower()])
                self.assertEqual(1, len(raw_metadata[name]))
                self.assertNotIn(name.upper(), raw_metadata)

        def _read_case_insensitive_tag(self, name, ape_name):
            upper_ape_name = ape_name.upper()
            metadata = {upper_ape_name: 'Some value'}
            save_raw(self.filename, metadata)
            loaded_metadata = load_metadata(self.format_registry, self.filename)
            self.assertEqual(metadata[upper_ape_name], loaded_metadata[name])
            save_metadata(self.format_registry, self.filename, loaded_metadata)
            raw_metadata = load_raw(self.filename)
            self.assertIn(upper_ape_name, raw_metadata.keys())
            self.assertEqual(metadata[upper_ape_name], raw_metadata[ape_name])


class MonkeysAudioTest(CommonApeTests.ApeTestCase):
    testfile = 'test.ape'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bits_per_sample': '16',
            '~filesize': '2432',
        }
    )
    unexpected_info = ('~video',)


class WavPackTest(CommonApeTests.ApeTestCase):
    testfile = 'test.wv'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~filesize': '2478',
        }
    )
    unexpected_info = ('~video',)

    def setUp(self):
        super().setUp()
        config.setting['rename_files'] = True
        config.setting['move_files'] = False
        config.setting['ascii_filenames'] = False
        config.setting['windows_compatibility'] = False
        config.setting['windows_long_paths'] = True
        config.setting['enable_tag_saving'] = False
        config.setting['preserve_timestamps'] = False
        config.setting['delete_empty_dirs'] = False
        config.setting['save_images_to_files'] = False
        config.setting['file_renaming_scripts'] = {'test_id': {'script': '%title%'}}
        config.setting['active_file_naming_script_id'] = 'test_id'

    def _save_with_wavpack_correction_file(self, source_file_wvc):
        # Create dummy WavPack correction file
        open(source_file_wvc, 'a').close()
        # Open file and rename it
        f = self.format_registry.open(self.filename)
        f._copy_loaded_metadata(f._load(self.filename))
        f.metadata['title'] = 'renamed_' + os.path.basename(self.filename)
        self.assertTrue(os.path.isfile(self.filename))
        target_file_wv = f._save_and_rename(self.filename, f.metadata)
        target_file_wvc = target_file_wv + 'c'
        # Register cleanups
        self.addCleanup(os.unlink, target_file_wv)
        self.addCleanup(os.unlink, target_file_wvc)
        return (target_file_wv, target_file_wvc)

    def test_save_deleted_file_before_save(self):
        """Saving raises FileNotFoundError if file is deleted after load."""
        f = self.format_registry.open(self.filename)
        f._copy_loaded_metadata(f._load(self.filename))
        f.metadata['title'] = 'deleted_before_save'
        # Delete file externally
        os.unlink(self.filename)
        self.assertFalse(os.path.exists(self.filename))
        # Current behavior: saving raises FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            f._save_and_rename(self.filename, f.metadata)

    @skipUnlessTestfile
    def test_save_wavpack_correction_file(self):
        source_file_wvc = self.filename + 'c'
        (target_file_wv, target_file_wvc) = self._save_with_wavpack_correction_file(source_file_wvc)
        # Check both the WavPack file and the correction file got moved
        self.assertFalse(os.path.isfile(self.filename))
        self.assertFalse(os.path.isfile(source_file_wvc))
        self.assertTrue(os.path.isfile(target_file_wv))
        self.assertTrue(os.path.isfile(target_file_wvc))

    def _check_wavpack_destination(
        self,
        existing_files,
        expected_suffix,
        *,
        overwrite=False,
        with_correction=True,
        move_files=True,
    ):

        source_wv = Path(self.filename)
        original_audio = source_wv.read_bytes()
        source_wvc = source_wv.with_suffix('.wvc')

        if move_files:
            destination = Path(self.mktmpdir())
            title = 'Song'
        else:
            destination = source_wv.parent
            title = source_wv.stem + '_renamed'

        assert config.setting is not None
        config.setting['move_files'] = move_files
        config.setting['move_files_to'] = str(destination)
        config.setting['move_additional_files'] = False
        config.setting['move_overwrite_existing_files'] = overwrite

        if with_correction:
            source_wvc.write_bytes(b'correct companion')
            self.addCleanup(source_wvc.unlink, missing_ok=True)

        for suffix, contents in existing_files.items():
            existing = destination / (title + suffix)
            existing.write_bytes(contents)
            self.addCleanup(existing.unlink, missing_ok=True)

        expected_wv = destination / (title + expected_suffix + '.wv')
        expected_wvc = expected_wv.with_suffix('.wvc')
        self.addCleanup(expected_wv.unlink, missing_ok=True)
        self.addCleanup(expected_wvc.unlink, missing_ok=True)

        f = self.format_registry.open(self.filename)
        assert f is not None
        f._copy_loaded_metadata(f._load(self.filename))
        f.metadata['title'] = title

        target_wv = Path(f._save_and_rename(self.filename, f.metadata))
        target_wvc = target_wv.with_suffix('.wvc')

        self.addCleanup(target_wv.unlink, missing_ok=True)
        self.addCleanup(target_wvc.unlink, missing_ok=True)

        self.assertEqual(target_wv.resolve(), expected_wv.resolve())
        self.assertEqual(target_wv.read_bytes(), original_audio)
        self.assertFalse(source_wv.exists())
        self.assertFalse(source_wvc.exists())

        if with_correction:
            self.assertEqual(target_wvc.read_bytes(), b'correct companion')
        else:
            self.assertFalse(target_wvc.exists())

        for suffix, contents in existing_files.items():
            existing = destination / (title + suffix)
            if existing != expected_wv:
                self.assertEqual(existing.read_bytes(), contents)

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_destination_collision(self):
        self._check_wavpack_destination(
            {'.wvc': b'unrelated companion'},
            ' (1)',
        )

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_audio_collision(self):
        self._check_wavpack_destination(
            {'.wv': b'existing audio'},
            ' (1)',
        )

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_multiple_collisions(self):
        self._check_wavpack_destination(
            {
                '.wvc': b'unrelated companion',
                ' (1).wv': b'existing audio',
                ' (2).wvc': b'another companion',
            },
            ' (3)',
        )

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_overwrite_collision(self):
        self._check_wavpack_destination(
            {
                '.wv': b'existing audio',
                '.wvc': b'existing companion',
                ' (1).wv': b'another audio',
            },
            ' (2)',
            overwrite=True,
        )

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_overwrite_without_collision(self):
        self._check_wavpack_destination(
            {'.wv': b'existing audio'},
            '',
            overwrite=True,
        )

    @skipUnlessTestfile
    def test_save_wavpack_without_source_correction_file(self):
        self._check_wavpack_destination(
            {'.wvc': b'unrelated companion'},
            ' (1)',
            with_correction=False,
        )

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_rename_only_collision(self):
        self._check_wavpack_destination(
            {'.wvc': b'unrelated companion'},
            ' (1)',
            move_files=False,
        )

    def _save_wavpack_fixture(self, audio, destination, pattern=None, overwrite=True):
        assert config.setting is not None
        config.setting['rename_files'] = True
        config.setting['move_files'] = True
        config.setting['move_files_to'] = str(destination)
        config.setting['move_overwrite_existing_files'] = overwrite
        config.setting['move_additional_files'] = pattern is not None
        if pattern is not None:
            config.setting['move_additional_files_pattern'] = pattern

        f = self.format_registry.open(str(audio))
        assert f is not None
        f._copy_loaded_metadata(f._load(str(audio)))
        f.metadata['title'] = 'Song'
        return f._save_and_rename(str(audio), f.metadata)

    @skipUnlessTestfile
    def test_save_wavpack_preserves_pair_during_additional_file_move(self):

        source = Path(self.mktmpdir())
        destination = Path(self.mktmpdir())

        audio = source / 'track.wv'
        copyfile(self.filename, audio)
        original_audio = audio.read_bytes()

        (source / 'track.wvc').write_bytes(b'correct companion')
        (source / 'Song (2).wv').write_bytes(b'unrelated audio')
        (source / 'Song (2).wvc').write_bytes(b'unrelated companion')
        (source / 'cover.jpg').write_bytes(b'cover')
        (source / 'other.wvc').write_bytes(b'other correction')

        (destination / 'Song.wvc').write_bytes(b'existing companion')
        (destination / 'Song (1).wv').write_bytes(b'existing audio')

        target = Path(self._save_wavpack_fixture(audio, destination, '*.wv *.wvc *.jpg'))

        self.assertEqual(target.name, 'Song (2).wv')
        self.assertEqual(target.read_bytes(), original_audio)
        self.assertEqual(target.with_suffix('.wvc').read_bytes(), b'correct companion')

        self.assertEqual((source / 'Song (2).wv').read_bytes(), b'unrelated audio')
        self.assertEqual((source / 'Song (2).wvc').read_bytes(), b'unrelated companion')

        self.assertEqual((destination / 'Song.wvc').read_bytes(), b'existing companion')
        self.assertEqual((destination / 'Song (1).wv').read_bytes(), b'existing audio')

        self.assertEqual((destination / 'cover.jpg').read_bytes(), b'cover')
        self.assertEqual((destination / 'other.wvc').read_bytes(), b'other correction')

    @skipUnlessTestfile
    def test_save_wavpack_does_not_attach_unrelated_additional_correction(self):

        source = Path(self.mktmpdir())
        destination = Path(self.mktmpdir())

        audio = source / 'track.wv'
        copyfile(self.filename, audio)

        unrelated = source / 'Song.wvc'
        unrelated.write_bytes(b'unrelated companion')

        target = Path(self._save_wavpack_fixture(audio, destination, '*.wvc', overwrite=False))

        self.assertEqual(target.name, 'Song.wv')
        self.assertFalse(target.with_suffix('.wvc').exists())
        self.assertEqual(unrelated.read_bytes(), b'unrelated companion')

    @skipUnlessTestfile
    def test_save_wavpack_preserves_dangling_audio_symlink(self):

        source = Path(self.mktmpdir())
        destination = Path(self.mktmpdir())

        audio = source / 'track.wv'
        copyfile(self.filename, audio)
        (source / 'track.wvc').write_bytes(b'correct companion')
        (destination / 'Song.wvc').write_bytes(b'existing companion')

        link = destination / 'Song (1).wv'

        try:
            link.symlink_to(destination / 'missing.wv')
        except (OSError, NotImplementedError):
            self.skipTest('Symbolic links are unavailable')

        target = Path(self._save_wavpack_fixture(audio, destination))

        self.assertTrue(link.is_symlink())
        self.assertEqual(target.name, 'Song (2).wv')
        self.assertEqual(target.with_suffix('.wvc').read_bytes(), b'correct companion')

    @skipUnlessTestfile
    def test_save_wavpack_keeps_correction_file_of_other_loaded_file(self):
        """b.wvc must not be moved under its old name when a.wv is saved."""
        source = Path(self.mktmpdir())
        destination = Path(self.mktmpdir())
        for name in ('a', 'b'):
            audio = source / (name + '.wv')
            copyfile(self.filename, audio)
            audio.with_suffix('.wvc').write_bytes(name.encode())
            workspace().files[str(audio)] = self.format_registry.open(str(audio))
            self.addCleanup(workspace().files.pop, str(audio), None)

        self._save_wavpack_fixture(source / 'a.wv', destination, '*.wvc', overwrite=False)
        self.assertEqual((source / 'b.wvc').read_bytes(), b'b')
        self._save_wavpack_fixture(source / 'b.wv', destination, '*.wvc', overwrite=False)

        self.assertEqual(os.listdir(source), [])
        self.assertEqual((destination / 'Song.wvc').read_bytes(), b'a')
        self.assertEqual((destination / 'Song (1).wvc').read_bytes(), b'b')

    @skipUnlessTestfile
    def test_save_wavpack_correction_file_with_move_additional_files(self):
        config.setting['move_files'] = True
        config.setting['move_files_to'] = self.mktmpdir()
        config.setting['move_additional_files'] = True
        config.setting['move_additional_files_pattern'] = '*.wvc'
        source_file_wvc = self.filename + 'c'
        (target_file_wv, target_file_wvc) = self._save_with_wavpack_correction_file(source_file_wvc)
        # Check both the WavPack file and the correction file got moved
        self.assertFalse(os.path.isfile(self.filename))
        self.assertFalse(os.path.isfile(source_file_wvc))
        self.assertTrue(os.path.isfile(target_file_wv))
        self.assertTrue(os.path.isfile(target_file_wvc))


class MusepackSV7Test(CommonApeTests.ApeTestCase):
    testfile = 'test-sv7.mpc'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 91,
            '~channels': '2',
            '~sample_rate': '44100',
            '~filesize': '1605',
        }
    )
    unexpected_info = ('~video',)


class MusepackSV8Test(CommonApeTests.ApeTestCase):
    testfile = 'test-sv8.mpc'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~filesize': '1569',
        }
    )
    unexpected_info = ('~video',)


class TAKTest(CommonApeTests.ApeTestCase):
    testfile = 'test.tak'
    supports_ratings = False
    unexpected_info = ('~video',)

    def setUp(self):
        super().setUp()
        self.expected_info = {
            'length': 82,
            '~channels': '2',
            '~sample_rate': '44100',
            '~bits_per_sample': '16',
            '~filesize': '2080',
        }


class OptimFROGLosslessTest(CommonApeTests.ApeTestCase):
    testfile = 'test.ofr'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 0,
            '~channels': '2',
            '~sample_rate': '48000',
            '~filesize': '117',
        }
    )
    unexpected_info = ('~video',)

    def test_format(self):
        metadata = load_metadata(self.format_registry, self.filename)
        self.assertEqual(metadata['~format'], 'OptimFROG Lossless Audio')


class OptimFROGDUalStreamTest(CommonApeTests.ApeTestCase):
    testfile = 'test.ofs'
    supports_ratings = False
    expected_info = MappingProxyType(
        {
            'length': 0,
            '~channels': '2',
            '~sample_rate': '48000',
            '~filesize': '117',
        }
    )
    unexpected_info = ('~video',)

    def test_format(self):
        metadata = load_metadata(self.format_registry, self.filename)
        self.assertEqual(metadata['~format'], 'OptimFROG DualStream Audio')


class ApeCoverArtTest(CommonCoverArtTests.CoverArtTestCase):
    testfile = 'test.ape'
    supports_types = False


class Apev2UtilTest(PicardTestCase):
    def test_is_valid_key(self):
        for key in VALID_KEYS:
            with self.subTest(key=key):
                self.assertTrue(apev2.is_valid_key(key), '%r is valid' % key)
        for key in INVALID_KEYS:
            with self.subTest(key=key):
                self.assertFalse(apev2.is_valid_key(key), '%r is invalid' % key)
