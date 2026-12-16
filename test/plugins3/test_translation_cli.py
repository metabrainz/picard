#
# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 iron-prog(Deepak Tiwari)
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

# -*- coding: utf-8 -*-
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import ANY, patch

from test.picardtestcase import PicardTestCase

from picard.cli import build_root_parser
from picard.cli.plugins import _run_translation_sync


translations_available = find_spec('tomlkit') is not None


class TestTranslationCLI(PicardTestCase):
    def test_extract_command_registration(self):
        """Register the translations extract command."""
        parser = build_root_parser()

        args = parser.parse_args(
            [
                'plugins',
                'translations',
                'extract',
                '/tmp/example-plugin',
                '--format',
                'json',
                '--stdout',
            ]
        )

        self.assertEqual(args.command, 'plugins')
        self.assertEqual(args.verb, 'translations')
        self.assertEqual(args.translation_command, 'extract')
        self.assertEqual(args.plugin_dir, '/tmp/example-plugin')
        self.assertEqual(args.format, 'json')
        self.assertTrue(args.stdout)

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_extract_command_dispatch(self):
        """Dispatch extraction directly without plugin manager initialization."""
        parser = build_root_parser()
        args = parser.parse_args(
            [
                'plugins',
                'translations',
                'extract',
                '/tmp/example-plugin',
            ]
        )

        with patch(
            'picard.plugin3.translations.extract_plugin_translations',
            return_value=0,
        ) as extract:
            result = args.run_command(args)

        self.assertEqual(result, 0)
        extract.assert_called_once_with(
            '/tmp/example-plugin',
            output_format='toml',
            stdout=False,
            output=ANY,
        )

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_command_missing_locale_directory(self):
        """Return a useful error when the plugin has no locale directory."""
        with TemporaryDirectory() as plugin_dir:
            args = Namespace(
                plugin_dir=plugin_dir,
                base_locale='en',
                dry_run=False,
            )
            stderr = StringIO()

            with redirect_stderr(stderr):
                result = _run_translation_sync(args)

        self.assertEqual(result, 1)
        self.assertIn('Locale directory not found', stderr.getvalue())

    def test_sync_command_registration(self):
        """Register the translations sync command."""
        parser = build_root_parser()

        args = parser.parse_args(
            [
                'plugins',
                'translations',
                'sync',
                '/tmp/example-plugin',
                '--base-locale',
                'fr',
                '--dry-run',
            ]
        )

        self.assertEqual(args.command, 'plugins')
        self.assertEqual(args.verb, 'translations')

        self.assertEqual(args.translation_command, 'sync')
        self.assertEqual(args.plugin_dir, '/tmp/example-plugin')
        self.assertEqual(args.base_locale, 'fr')
        self.assertTrue(args.dry_run)

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_command_default_locale(self):
        """Use the source locale from the plugin manifest."""
        parser = build_root_parser()
        args = parser.parse_args(
            [
                'plugins',
                'translations',
                'sync',
                '/tmp/example-plugin',
            ]
        )

        self.assertIsNone(args.base_locale)

        with (
            patch(
                'picard.plugin3.translations.read_source_locale',
                return_value='fr',
            ) as read_locale,
            patch(
                'picard.plugin3.translations.sync_plugin_translations',
                return_value={
                    'locale_files': [],
                    'manifest_changed': False,
                },
            ) as sync,
        ):
            result = args.run_command(args)

        self.assertEqual(result, 0)
        read_locale.assert_called_once_with('/tmp/example-plugin')
        sync.assert_called_once_with(
            '/tmp/example-plugin',
            base_locale='fr',
            dry_run=False,
        )

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_command_explicit_locale_overrides_manifest(self):
        """An explicitly supplied locale takes precedence."""
        parser = build_root_parser()
        args = parser.parse_args(
            [
                'plugins',
                'translations',
                'sync',
                '/tmp/example-plugin',
                '--base-locale',
                'de',
            ]
        )

        with (
            patch(
                'picard.plugin3.translations.read_source_locale',
            ) as read_locale,
            patch(
                'picard.plugin3.translations.sync_plugin_translations',
                return_value={
                    'locale_files': [],
                    'manifest_changed': False,
                },
            ) as sync,
        ):
            result = args.run_command(args)

        self.assertEqual(result, 0)
        read_locale.assert_not_called()
        sync.assert_called_once_with(
            '/tmp/example-plugin',
            base_locale='de',
            dry_run=False,
        )

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_command_invalid_manifest(self):
        """Return a useful error when the plugin manifest is invalid."""
        with TemporaryDirectory() as plugin_dir:
            manifest = Path(plugin_dir) / 'MANIFEST.toml'
            manifest.write_text('invalid = [', encoding='utf-8')

            args = Namespace(
                plugin_dir=plugin_dir,
                base_locale=None,
                dry_run=False,
            )
            stderr = StringIO()

            with redirect_stderr(stderr):
                result = _run_translation_sync(args)

        self.assertEqual(result, 1)
        self.assertIn('Error:', stderr.getvalue())

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_extract_failure_preserves_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'locale').mkdir()
            source = root / 'locale' / 'en.toml'
            source.write_text('hello = "Hello"', encoding='utf-8')
            (root / 'broken.py').write_text('def broken(', encoding='utf-8')
            args = build_root_parser().parse_args(['plugins', 'translations', 'extract', directory])
            with redirect_stderr(StringIO()):
                self.assertEqual(args.run_command(args), 1)
            self.assertEqual(source.read_text(encoding='utf-8'), 'hello = "Hello"')

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_real_directory(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'locale').mkdir()
            (root / 'MANIFEST.toml').write_text('name = "Example"', encoding='utf-8')
            (root / 'locale' / 'en.toml').write_text('hello = "Hello"', encoding='utf-8')
            target = root / 'locale' / 'de.toml'
            target.write_text('', encoding='utf-8')
            parser = build_root_parser()
            command = ['plugins', 'translations', 'sync', directory]
            for flags, message in [(['--dry-run'], 'Would update:'), ([], 'Updated:'), ([], 'already synchronized')]:
                args = parser.parse_args(command + flags)
                args.no_color = True
                stream = StringIO()
                with redirect_stdout(stream):
                    self.assertEqual(args.run_command(args), 0)
                self.assertIn(message, stream.getvalue())
                self.assertNotIn('\x1b', stream.getvalue())
                if flags:
                    self.assertEqual(target.read_text(encoding='utf-8'), '')

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_extract_failure_cases(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            locale = root / 'locale'
            locale.mkdir()
            source = locale / 'en.toml'
            source.write_text('broken = [', encoding='utf-8')
            parser = build_root_parser()
            for path, message in [(root / 'missing', 'Plugin directory not found'), (root, 'Error:')]:
                args = parser.parse_args(['plugins', 'translations', 'extract', str(path)])
                stderr = StringIO()
                with redirect_stderr(stderr):
                    self.assertEqual(args.run_command(args), 1)
                self.assertIn(message, stderr.getvalue())
            self.assertEqual(source.read_text(encoding='utf-8'), 'broken = [')
            source.unlink()
            args = parser.parse_args(['plugins', 'translations', 'extract', directory])
            stderr = StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(args.run_command(args), 1)
            self.assertIn('No translatable strings found', stderr.getvalue())
            self.assertFalse(source.exists())

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_extract_stdout_keeps_warnings_separate(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'plugin.py').write_text('api.tr("missing", variable)\n', encoding='utf-8')
            args = build_root_parser().parse_args(
                ['plugins', 'translations', 'extract', directory, '--format', 'json', '--stdout']
            )
            stdout, stderr = StringIO(), StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(args.run_command(args), 0)
            self.assertEqual(json.loads(stdout.getvalue()), {'missing': '?missing?'})
            self.assertIn('missing', stderr.getvalue())
            self.assertFalse((root / 'locale').exists())

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_extract_toml_is_deterministic(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'MANIFEST.toml').write_text('name = "Example"\ndescription = "Test plugin"\n', encoding='utf-8')
            plugin_file = root / 'plugin.py'
            plugin_file.write_text('api.tr("zeta", "Zeta")\napi.tr("alpha", "Alpha")\n', encoding='utf-8')
            args = build_root_parser().parse_args(['plugins', 'translations', 'extract', directory])
            locale_file = root / 'locale' / 'en.toml'

            with redirect_stdout(StringIO()):
                self.assertEqual(args.run_command(args), 0)
                original = locale_file.read_bytes()
                self.assertEqual(args.run_command(args), 0)
                self.assertEqual(locale_file.read_bytes(), original)

                # Moving calls in the source must not reorder the generated keys.
                plugin_file.write_text('api.tr("alpha", "Alpha")\napi.tr("zeta", "Zeta")\n', encoding='utf-8')
                self.assertEqual(args.run_command(args), 0)
                self.assertEqual(locale_file.read_bytes(), original)

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_extract_warns_about_missing_source_keys(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'locale').mkdir()
            source = root / 'locale' / 'en.json'
            existing = {'keep': 'Keep', 'removed.key': 'Removed'}
            (root / 'plugin.py').write_text('api.tr("keep", "Keep")\n', encoding='utf-8')
            parser = build_root_parser()
            for flags in (['--stdout'], []):
                with self.subTest(flags=flags):
                    source.write_text(json.dumps(existing), encoding='utf-8')
                    args = parser.parse_args(
                        ['plugins', 'translations', 'extract', directory, '--format', 'json', *flags]
                    )
                    stdout, stderr = StringIO(), StringIO()
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        self.assertEqual(args.run_command(args), 0)
                    self.assertIn('removed.key', stderr.getvalue())
                    self.assertIn('before synchronizing', stderr.getvalue())
                    if flags:
                        self.assertEqual(json.loads(stdout.getvalue()), {'keep': 'Keep'})
                        self.assertEqual(json.loads(source.read_text(encoding='utf-8')), existing)
                    else:
                        self.assertEqual(json.loads(source.read_text(encoding='utf-8')), {'keep': 'Keep'})

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_malformed_locale_preserves_files(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            locale = root / 'locale'
            locale.mkdir()
            (root / 'MANIFEST.toml').write_text('name = "Example"', encoding='utf-8')
            (locale / 'en.toml').write_text('hello = "Hello"', encoding='utf-8')
            target = locale / 'de.toml'
            target.write_text('', encoding='utf-8')
            (locale / 'fr.toml').write_text('broken = [', encoding='utf-8')
            args = build_root_parser().parse_args(['plugins', 'translations', 'sync', directory])
            stderr = StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(args.run_command(args), 1)
            self.assertIn('Error:', stderr.getvalue())
            self.assertEqual(target.read_text(encoding='utf-8'), '')

    @unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
    def test_sync_color_options(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'locale').mkdir()
            (root / 'MANIFEST.toml').write_text('name = "Example"', encoding='utf-8')
            (root / 'locale' / 'en.toml').write_text('hello = "Hello"', encoding='utf-8')
            (root / 'locale' / 'de.toml').write_text('', encoding='utf-8')
            command = ['plugins', 'translations', 'sync', directory, '--dry-run']
            parser = build_root_parser()
            for flags, env, colored in [([], {}, True), (['--no-color'], {}, False), ([], {'NO_COLOR': '1'}, False)]:
                args = parser.parse_args(flags + command)
                stdout = StringIO()
                with (
                    patch.dict(os.environ, env, clear=True),
                    patch.object(stdout, 'isatty', return_value=True),
                    redirect_stdout(stdout),
                ):
                    self.assertEqual(args.run_command(args), 0)
                self.assertIn(f'Would update: {Path("locale") / "de.toml"}', stdout.getvalue())
                self.assertEqual('\x1b' in stdout.getvalue(), colored)
