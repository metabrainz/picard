# -*- coding: utf-8 -*-
from argparse import Namespace
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test.picardtestcase import PicardTestCase

from picard.cli import build_root_parser
from picard.cli.plugins import _run_translation_sync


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
        )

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
