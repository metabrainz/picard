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

from importlib.util import find_spec
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest

from test.picardtestcase import PicardTestCase


translations_available = find_spec('tomlkit') is not None

if translations_available:
    from picard.plugin3.translations import (
        extract_from_code,
        extract_from_manifest,
        read_gitignore,
        read_source_locale,
        sync_locale,
        sync_manifest_translations,
        sync_plugin_translations,
        sync_translation_files,
        write_json,
        write_toml,
    )


try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


@unittest.skipUnless(translations_available, 'plugin translation maintenance requires tomlkit')
class TestTranslationExtraction(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.plugin_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()
        super().tearDown()

    def test_extract_tr(self):
        """Extract simple api.tr() calls."""
        source = '''
def enable(api):
    api.tr("greeting", "Hello")
'''
        (self.plugin_dir / "plugin.py").write_text(source)

        translations = extract_from_code(self.plugin_dir, {})

        self.assertEqual(translations["greeting"], "Hello")

    def test_extract_trn(self):
        """Extract singular and plural forms from api.trn()."""
        source = '''
def enable(api):
    api.trn("files", "{n} file", "{n} files", n=5)
'''
        (self.plugin_dir / "plugin.py").write_text(source)

        translations = extract_from_code(self.plugin_dir, {})

        self.assertEqual(
            translations["files"],
            {"one": "{n} file", "other": "{n} files"},
        )

    def test_extract_t_variable(self):
        """Extract t_() strings assigned to variables."""
        source = '''
ERROR_MESSAGE = t_("network.error", "Network error")

def enable(api):
    api.tr(ERROR_MESSAGE)
'''
        (self.plugin_dir / "plugin.py").write_text(source)

        translations = extract_from_code(self.plugin_dir, {})

        self.assertEqual(translations["network.error"], "Network error")
        self.assertEqual(len(translations), 1)

    def test_extract_instance_api_calls(self):
        source = '''
PLURALS = t_("files", "{n} file", "{n} files")

class Action:
    def run(self):
        self.api.tr("greeting", "Hello")
        self.api.trn(*PLURALS, n=2)
        self.api.trn("albums", "{n} album", "{n} albums", n=2)
        self.service.api.tr("nested", "Nested API")
        self.tr("Qt string", "Not a plugin translation")
        self.service.tr("other", "Not a plugin translation")
'''
        (self.plugin_dir / 'plugin.py').write_text(source, encoding='utf-8')
        warnings = []

        self.assertEqual(
            extract_from_code(self.plugin_dir, {}, warnings.append),
            {
                'greeting': 'Hello',
                'files': {'one': '{n} file', 'other': '{n} files'},
                'albums': {'one': '{n} album', 'other': '{n} albums'},
                'nested': 'Nested API',
            },
        )
        self.assertEqual(warnings, [])

    def test_extract_imported_markers(self):
        # The consumer is visited before the module defining the markers.
        (self.plugin_dir / 'a_consumer.py').write_text(
            """
from .z_markers import MESSAGE as TITLE, COUNT

def enable(api):
    api.tr(TITLE)
    api.trn(*COUNT, n=2)

def shadow(api, TITLE):
    api.tr(TITLE)

def unknown(api):
    api.tr(MESSAGE)
""",
            encoding='utf-8',
        )
        (self.plugin_dir / 'z_markers.py').write_text(
            """
MESSAGE = t_("greeting", "Hello")
COUNT = t_("count", "One", "Many")
""",
            encoding='utf-8',
        )
        warnings = []
        self.assertEqual(
            extract_from_code(self.plugin_dir, {}, warnings.append),
            {'greeting': 'Hello', 'count': {'one': 'One', 'other': 'Many'}},
        )
        self.assertEqual(len(warnings), 2)
        self.assertIn('api.tr(TITLE)', warnings[0])
        self.assertIn('api.tr(MESSAGE)', warnings[1])

    def test_extract_marker_attributes(self):
        (self.plugin_dir / 'plugin.py').write_text(
            """
class Action:
    TITLE = t_("title", "Title")

    def __init__(self):
        self.TEXT = t_("text", "Text")

    def run(self):
        self.api.tr(self.TITLE)
        self.api.tr(self.TEXT)

class Other:
    def run(self):
        self.api.tr(self.TITLE)

class Overridden:
    TITLE = t_("other_title", "Other title")

    def __init__(self):
        self.TITLE = dynamic_key()

    def run(self):
        self.api.tr(self.TITLE)
""",
            encoding='utf-8',
        )
        warnings = []
        self.assertEqual(
            extract_from_code(self.plugin_dir, {}, warnings.append),
            {'title': 'Title', 'text': 'Text', 'other_title': 'Other title'},
        )
        self.assertEqual(len(warnings), 2)
        self.assertTrue(all('self.api.tr(self.TITLE)' in warning for warning in warnings))

    def test_extract_marker_containers(self):
        (self.plugin_dir / 'plugin.py').write_text(
            """
from collections import OrderedDict

MESSAGES = {404: t_("not_found", "Not found"), 500: t_("server", "Server error")}
ROWS = OrderedDict([
    ("a", {"name": t_("a", "A"), "handler": dynamic_key()}),
    ("b", {"name": t_("b", "B"), "handler": dynamic_key()}),
])
PLURALS = [t_("count", "One", "Many"), t_("files", "File", "Files")]
MIXED = [t_("known", "Known"), unknown]

def enable(api, key):
    api.tr(MESSAGES[key])
    api.tr(ROWS[key]["name"])
    api.trn(*PLURALS[0], n=2)
    api.tr(MIXED[0])
    api.tr(ROWS[key]["handler"])
    api.tr(MIXED[key])
    api.tr(ROWS["missing"]["name"])
    api.tr(PLURALS[:])
""",
            encoding='utf-8',
        )
        warnings = []
        self.assertEqual(
            extract_from_code(self.plugin_dir, {}, warnings.append),
            {
                'not_found': 'Not found',
                'server': 'Server error',
                'a': 'A',
                'b': 'B',
                'count': {'one': 'One', 'other': 'Many'},
                'files': {'one': 'File', 'other': 'Files'},
                'known': 'Known',
            },
        )
        self.assertEqual(len(warnings), 4)
        self.assertIn('api.tr(ROWS[key]["handler"])', warnings[0])
        self.assertIn('api.tr(MIXED[key])', warnings[1])
        self.assertIn('api.tr(ROWS["missing"]["name"])', warnings[2])
        self.assertIn('api.tr(PLURALS[:])', warnings[3])

    def test_extract_marker_mapping_iteration(self):
        (self.plugin_dir / 'plugin.py').write_text(
            """
ITEMS = {
    "a": {"name": t_("a", "A"), "handler": dynamic_key()},
    "b": {"name": t_("b", "B"), "handler": dynamic_key()},
}

def plain(api):
    for key, value in ITEMS.items():
        api.tr(value["name"])
        api.tr(value["handler"])
        api.tr(key)

def sorted_items(api):
    for key, info in sorted(ITEMS.items(), key=lambda pair: pair[0]):
        api.tr(info["name"])

def reassigned(api):
    for key, info in ITEMS.items():
        info = unknown
        api.tr(info["name"])

def unknown_items(api, mapping):
    for key, info in mapping.items():
        api.tr(info["name"])
""",
            encoding='utf-8',
        )
        warnings = []
        self.assertEqual(extract_from_code(self.plugin_dir, {}, warnings.append), {'a': 'A', 'b': 'B'})
        self.assertEqual(len(warnings), 4)
        self.assertIn('api.tr(value["handler"])', warnings[0])
        self.assertIn('api.tr(key)', warnings[1])
        self.assertTrue(all('api.tr(info["name"])' in warning for warning in warnings[2:]))

    def test_extract_genuine_dynamic_marker_warnings(self):
        (self.plugin_dir / 'plugin.py').write_text(
            """
MESSAGE = t_("message", "Message")
UNKNOWN = t_(dynamic_key(), "Unknown")
ROWS = {"a": t_("row", "Row")}

def enable(api):
    api.tr(UNKNOWN)
    api.tr(dynamic_key())
    api.tr(MESSAGE)
    api.tr("bad_text", dynamic_text())

def mutated(api):
    ROWS["a"] = dynamic_key()
    api.tr(ROWS["a"])

def shadowed(api):
    return [api.tr(MESSAGE) for MESSAGE in dynamic_keys()]
""",
            encoding='utf-8',
        )
        warnings = []
        self.assertEqual(
            extract_from_code(self.plugin_dir, {}, warnings.append),
            {'message': 'Message', 'row': 'Row', 'bad_text': '?bad_text?'},
        )
        self.assertEqual(len(warnings), 6)
        self.assertTrue(any('Cannot extract key from t_()' in warning for warning in warnings))
        self.assertTrue(any('Cannot extract text from tr()' in warning for warning in warnings))

    def test_extract_ignored_marker_import(self):
        (self.plugin_dir / '.gitignore').write_text('ignored.py\n', encoding='utf-8')
        (self.plugin_dir / 'ignored.py').write_text('MESSAGE = t_("ignored", "Ignored")\n', encoding='utf-8')
        (self.plugin_dir / 'plugin.py').write_text(
            'from .ignored import MESSAGE\napi.tr(MESSAGE)\n',
            encoding='utf-8',
        )
        warnings = []
        self.assertEqual(extract_from_code(self.plugin_dir, {}, warnings.append), {})
        self.assertEqual(len(warnings), 1)
        self.assertIn('api.tr(MESSAGE)', warnings[0])

    def test_preserve_existing_qt_translation(self):
        """Reuse existing Qt translation instead of replacing it."""
        source = '''
def enable(api):
    text = _translate("Dialog", "Open")
'''
        (self.plugin_dir / "plugin.py").write_text(source)

        existing = {"qt.Dialog.Open": "Öffnen"}

        translations = extract_from_code(self.plugin_dir, existing)

        self.assertEqual(translations["qt.Dialog.Open"], "Öffnen")

    def test_qt_translation_placeholder(self):
        """Use a placeholder when no existing Qt translation exists."""
        source = '''
def enable(api):
    text = _translate("Dialog", "Open")
'''
        (self.plugin_dir / "plugin.py").write_text(source)

        translations = extract_from_code(self.plugin_dir, {})

        self.assertEqual(translations["qt.Dialog.Open"], "?Open?")

    def test_extract_manifest_metadata(self):
        """Extract plugin metadata into translation keys."""
        manifest = '''
name = "Test Plugin"
description = "Short description"
long_description = "Detailed description"
'''
        (self.plugin_dir / "MANIFEST.toml").write_text(manifest)

        translations = extract_from_manifest(self.plugin_dir)

        self.assertEqual(translations["manifest.name"], "Test Plugin")
        self.assertEqual(translations["manifest.description"], "Short description")
        self.assertEqual(
            translations["manifest.long_description"],
            "Detailed description",
        )

    def test_read_source_locale(self):
        """Read the configured source locale from MANIFEST.toml."""
        manifest = '''
name = "Test Plugin"
source_locale = "de_DE"
'''
        (self.plugin_dir / "MANIFEST.toml").write_text(manifest)

        self.assertEqual(read_source_locale(self.plugin_dir), "de_DE")

    def test_write_json(self):
        """Write translations to a valid JSON file."""
        translations = {
            "greeting": "Hello",
            "files": {"one": "{n} file", "other": "{n} files"},
        }
        output_file = self.plugin_dir / "en.json"

        write_json(translations, output_file)

        with output_file.open(encoding="utf-8") as file:
            result = json.load(file)

        self.assertEqual(result, translations)

    def test_write_toml(self):
        """Write translations to a valid TOML file."""
        translations = {
            "greeting": "Hello",
            "manifest.name": "Test Plugin",
            "files": {"one": "{n} file", "other": "{n} files"},
        }
        output_file = self.plugin_dir / "en.toml"

        write_toml(translations, output_file)

        with output_file.open("rb") as file:
            result = tomllib.load(file)

        self.assertEqual(result, translations)

    def test_read_gitignore(self):
        """Read ignore patterns and skip comments and blank lines."""
        (self.plugin_dir / ".gitignore").write_text(
            "# Generated files\n\nbuild/\n*.generated.py\n",
            encoding="utf-8",
        )

        patterns = read_gitignore(self.plugin_dir)

        self.assertEqual(patterns, ["build/", "*.generated.py"])

    def test_ignore_directory(self):
        """Exclude Python files inside ignored directories."""
        ignored_dir = self.plugin_dir / "build"
        ignored_dir.mkdir()

        (ignored_dir / "generated.py").write_text(
            'api.tr("ignored", "Ignored")',
            encoding="utf-8",
        )
        (self.plugin_dir / "plugin.py").write_text(
            'api.tr("included", "Included")',
            encoding="utf-8",
        )
        (self.plugin_dir / ".gitignore").write_text(
            "build/\n",
            encoding="utf-8",
        )

        translations = extract_from_code(self.plugin_dir, {})

        self.assertIn("included", translations)
        self.assertNotIn("ignored", translations)

    def test_ignore_filename_pattern(self):
        """Exclude files matching a wildcard filename pattern."""
        (self.plugin_dir / "plugin.generated.py").write_text(
            'api.tr("ignored", "Ignored")',
            encoding="utf-8",
        )
        (self.plugin_dir / "plugin.py").write_text(
            'api.tr("included", "Included")',
            encoding="utf-8",
        )
        (self.plugin_dir / ".gitignore").write_text(
            "*.generated.py\n",
            encoding="utf-8",
        )

        translations = extract_from_code(self.plugin_dir, {})

        self.assertIn("included", translations)
        self.assertNotIn("ignored", translations)

    def test_sync_locale_adds_missing_keys(self):
        """Add missing keys without changing existing translations."""
        source = {
            "greeting": "Hello",
            "farewell": "Goodbye",
        }
        target = {
            "greeting": "Hallo",
        }

        updated = sync_locale(source, target)

        self.assertTrue(updated)
        self.assertEqual(target["greeting"], "Hallo")
        self.assertEqual(target["farewell"], "")

    def test_sync_locale_removes_obsolete_keys(self):
        """Remove target keys that no longer exist in the source."""
        source = {"greeting": "Hello"}
        target = {
            "greeting": "Hallo",
            "obsolete": "Old translation",
        }

        updated = sync_locale(source, target)

        self.assertTrue(updated)
        self.assertEqual(target, {"greeting": "Hallo"})

    def test_sync_locale_preserves_plural_structure(self):
        """Create empty plural forms for a missing plural key."""
        source = {
            "files": {
                "one": "{n} file",
                "other": "{n} files",
            }
        }
        target = {}

        updated = sync_locale(source, target)

        self.assertTrue(updated)
        self.assertEqual(
            target["files"],
            {"one": "", "other": ""},
        )

    def test_sync_locale_unchanged(self):
        """Return False when source and target keys already match."""
        source = {"greeting": "Hello"}
        target = {"greeting": "Hallo"}

        updated = sync_locale(source, target)

        self.assertFalse(updated)
        self.assertEqual(target["greeting"], "Hallo")

    def test_sync_translation_files_json(self):
        """Synchronize JSON locale files while preserving translations."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.json').write_text(
            '{"greeting": "Hello", "farewell": "Goodbye"}',
            encoding='utf-8',
        )
        target_file = locale_dir / 'de.json'
        target_file.write_text(
            '{"greeting": "Hallo", "obsolete": "Alt"}',
            encoding='utf-8',
        )

        changed = sync_translation_files(self.plugin_dir)

        self.assertEqual(changed, [target_file])

        result = json.loads(target_file.read_text(encoding='utf-8'))
        self.assertEqual(
            result,
            {"greeting": "Hallo", "farewell": ""},
        )

    def test_sync_translation_files_dry_run(self):
        """Dry run must not modify locale files."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.json').write_text(
            '{"greeting": "Hello", "farewell": "Goodbye"}',
            encoding='utf-8',
        )
        target_file = locale_dir / 'de.json'
        original = '{"greeting": "Hallo"}'
        target_file.write_text(original, encoding='utf-8')

        changed = sync_translation_files(self.plugin_dir, dry_run=True)

        self.assertEqual(changed, [target_file])
        self.assertEqual(target_file.read_text(encoding='utf-8'), original)

    def test_sync_translation_files_mixed_formats(self):
        """Support a JSON source and a TOML target."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.json').write_text(
            '{"greeting": "Hello", "farewell": "Goodbye"}',
            encoding='utf-8',
        )
        target_file = locale_dir / 'de.toml'
        target_file.write_text(
            '"greeting" = "Hallo"\n',
            encoding='utf-8',
        )

        changed = sync_translation_files(self.plugin_dir)

        self.assertEqual(changed, [target_file])

        with target_file.open('rb') as file:
            result = tomllib.load(file)

        self.assertEqual(
            result,
            {
                "greeting": "Hallo",
                "farewell": "",
            },
        )

    def test_sync_manifest_translations(self):
        """Copy translated metadata into MANIFEST.toml."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (self.plugin_dir / 'MANIFEST.toml').write_text(
            'name = "Example Plugin"\n'
            'description = "A plugin for Picard"\n'
            'long_description = "Detailed description"\n'
            '\n'
            '[name_i18n]\n'
            'fr = "Plugin exemple"\n',
            encoding='utf-8',
        )

        (locale_dir / 'en.json').write_text(
            json.dumps(
                {
                    "manifest.name": "Example Plugin",
                    "manifest.description": "A plugin for Picard",
                    "manifest.long_description": "Detailed description",
                }
            ),
            encoding='utf-8',
        )

        (locale_dir / 'de.json').write_text(
            json.dumps(
                {
                    "manifest.name": "Beispiel-Plugin",
                    "manifest.description": "Ein Plugin für Picard",
                    "manifest.long_description": "Eine ausführliche Beschreibung",
                }
            ),
            encoding='utf-8',
        )

        updated = sync_manifest_translations(self.plugin_dir)

        self.assertTrue(updated)

        with (self.plugin_dir / 'MANIFEST.toml').open('rb') as file:
            manifest = tomllib.load(file)

        self.assertEqual(
            manifest['name_i18n']['de'],
            'Beispiel-Plugin',
        )
        self.assertEqual(
            manifest['description_i18n']['de'],
            'Ein Plugin für Picard',
        )
        self.assertEqual(
            manifest['long_description_i18n']['de'],
            'Eine ausführliche Beschreibung',
        )
        self.assertEqual(
            manifest['name_i18n']['fr'],
            'Plugin exemple',
        )

    def test_sync_manifest_translations_skips_base_text(self):
        """Don't add metadata translations identical to base text."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (self.plugin_dir / 'MANIFEST.toml').write_text(
            'name = "Example Plugin"\n',
            encoding='utf-8',
        )

        (locale_dir / 'en.json').write_text(
            json.dumps({"manifest.name": "Example Plugin"}),
            encoding='utf-8',
        )

        (locale_dir / 'de.json').write_text(
            json.dumps({"manifest.name": "Example Plugin"}),
            encoding='utf-8',
        )

        updated = sync_manifest_translations(self.plugin_dir)

        self.assertFalse(updated)

        with (self.plugin_dir / 'MANIFEST.toml').open('rb') as file:
            manifest = tomllib.load(file)

        self.assertNotIn('name_i18n', manifest)

    def test_sync_manifest_translations_dry_run(self):
        """Dry run must not modify MANIFEST.toml."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        manifest_file = self.plugin_dir / 'MANIFEST.toml'
        original = 'name = "Example Plugin"\n'
        manifest_file.write_text(original, encoding='utf-8')

        (locale_dir / 'en.json').write_text(
            json.dumps({"manifest.name": "Example Plugin"}),
            encoding='utf-8',
        )

        (locale_dir / 'de.json').write_text(
            json.dumps({"manifest.name": "Beispiel-Plugin"}),
            encoding='utf-8',
        )

        updated = sync_manifest_translations(
            self.plugin_dir,
            dry_run=True,
        )

        self.assertTrue(updated)
        self.assertEqual(
            manifest_file.read_text(encoding='utf-8'),
            original,
        )

    def test_sync_plugin_translations(self):
        """Synchronize locale files and manifest metadata together."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        manifest_file = self.plugin_dir / 'MANIFEST.toml'
        manifest_file.write_text(
            'name = "Example Plugin"\n',
            encoding='utf-8',
        )

        (locale_dir / 'en.json').write_text(
            json.dumps(
                {
                    'hello': 'Hello',
                    'goodbye': 'Goodbye',
                    'manifest.name': 'Example Plugin',
                }
            ),
            encoding='utf-8',
        )
        (locale_dir / 'de.json').write_text(
            json.dumps(
                {
                    'hello': 'Hallo',
                    'manifest.name': 'Beispiel-Plugin',
                }
            ),
            encoding='utf-8',
        )

        result = sync_plugin_translations(self.plugin_dir)

        self.assertEqual(result['locale_files'], [locale_dir / 'de.json'])
        self.assertTrue(result['manifest_changed'])

        translations = json.loads((locale_dir / 'de.json').read_text(encoding='utf-8'))
        self.assertEqual(translations['goodbye'], '')

        with manifest_file.open('rb') as file:
            manifest = tomllib.load(file)

        self.assertEqual(
            manifest['name_i18n']['de'],
            'Beispiel-Plugin',
        )

    def test_sync_plugin_translations_dry_run(self):
        """Dry-run must not modify locale files or manifest metadata."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        manifest_file = self.plugin_dir / 'MANIFEST.toml'
        original_manifest = 'name = "Example Plugin"\n'
        manifest_file.write_text(original_manifest, encoding='utf-8')

        (locale_dir / 'en.json').write_text(
            json.dumps(
                {
                    'hello': 'Hello',
                    'goodbye': 'Goodbye',
                    'manifest.name': 'Example Plugin',
                }
            ),
            encoding='utf-8',
        )

        target_file = locale_dir / 'de.json'
        original_locale = json.dumps(
            {
                'hello': 'Hallo',
                'manifest.name': 'Beispiel-Plugin',
            }
        )
        target_file.write_text(original_locale, encoding='utf-8')

        result = sync_plugin_translations(
            self.plugin_dir,
            dry_run=True,
        )

        self.assertEqual(result['locale_files'], [target_file])
        self.assertTrue(result['manifest_changed'])
        self.assertEqual(
            target_file.read_text(encoding='utf-8'),
            original_locale,
        )
        self.assertEqual(
            manifest_file.read_text(encoding='utf-8'),
            original_manifest,
        )

    def test_sync_plugin_translations_validates_before_writing(self):
        """Do not update locales when manifest validation fails."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.json').write_text(
            json.dumps({'hello': 'Hello', 'goodbye': 'Goodbye'}),
            encoding='utf-8',
        )

        target_file = locale_dir / 'de.json'
        original_locale = json.dumps({'hello': 'Hallo'})
        target_file.write_text(original_locale, encoding='utf-8')

        with self.assertRaises(FileNotFoundError):
            sync_plugin_translations(self.plugin_dir)

        self.assertEqual(
            target_file.read_text(encoding='utf-8'),
            original_locale,
        )

    def test_sync_translation_files_toml(self):
        """Synchronize TOML locale files."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.toml').write_text(
            'greeting = "Hello"\nfarewell = "Goodbye"\n',
            encoding='utf-8',
        )

        target_file = locale_dir / 'de.toml'
        target_file.write_text(
            'greeting = "Hallo"\n',
            encoding='utf-8',
        )

        changed = sync_translation_files(self.plugin_dir)

        self.assertEqual(changed, [target_file])

        with target_file.open('rb') as file:
            result = tomllib.load(file)

        self.assertEqual(
            result,
            {
                'greeting': 'Hallo',
                'farewell': '',
            },
        )

    def test_sync_translation_files_preserves_toml_comments(self):
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()
        (locale_dir / 'en.toml').write_text(
            'alpha = "Alpha"\nmissing = "Missing"\nzeta = "Zeta"\n',
            encoding='utf-8',
        )
        target_file = locale_dir / 'de.toml'
        original = '# translator note\nzeta = "Zeta"  # inline note\n\n# another note\nalpha = "Alfa"\n'
        target_file.write_text(original, encoding='utf-8')

        self.assertEqual(sync_translation_files(self.plugin_dir), [target_file])
        expected = original + 'missing = ""\n'
        self.assertEqual(target_file.read_text(encoding='utf-8'), expected)
        self.assertEqual(sync_translation_files(self.plugin_dir), [])
        self.assertEqual(target_file.read_text(encoding='utf-8'), expected)

    def test_sync_translation_files_toml_plural(self):
        """Synchronize nested TOML plural translation structures."""
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.toml').write_text(
            '["status.files"]\none = "{n} file"\nother = "{n} files"\n',
            encoding='utf-8',
        )

        target_file = locale_dir / 'de.toml'
        target_file.write_text(
            '["status.files"]\none = "{n} Datei"\n',
            encoding='utf-8',
        )

        changed = sync_translation_files(self.plugin_dir)

        self.assertEqual(changed, [target_file])

        with target_file.open('rb') as file:
            result = tomllib.load(file)

        self.assertEqual(
            result,
            {
                'status.files': {
                    'one': '{n} Datei',
                    'other': '',
                },
            },
        )

    def test_sync_locale_preserves_extra_plural_forms(self):
        source = {
            'files': {
                'one': '{n} file',
                'other': '{n} files',
            },
        }
        target = {
            'files': {
                'one': '{n} Russian singular',
                'few': '{n} Russian few',
                'many': '{n} Russian many',
                'invalid': 'obsolete',
            },
            'obsolete': 'remove me',
        }

        assert sync_locale(source, target)
        assert target == {
            'files': {
                'one': '{n} Russian singular',
                'few': '{n} Russian few',
                'many': '{n} Russian many',
                'other': '',
            },
        }
        assert not sync_locale(source, target)

    def test_sync_translation_files_preserves_russian_plurals(self):
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.toml').write_text(
            '["status.files"]\none = "{n} file"\nother = "{n} files"\n',
            encoding='utf-8',
        )

        target_file = locale_dir / 'ru.toml'
        target_file.write_text(
            '["status.files"]\none = "{n} файл"\nfew = "{n} файла"\nmany = "{n} файлов"\n',
            encoding='utf-8',
        )

        self.assertEqual(
            sync_translation_files(self.plugin_dir),
            [target_file],
        )

        with target_file.open('rb') as file:
            result = tomllib.load(file)

        self.assertEqual(
            result,
            {
                'status.files': {
                    'one': '{n} файл',
                    'few': '{n} файла',
                    'many': '{n} файлов',
                    'other': '',
                },
            },
        )

        self.assertEqual(
            sync_translation_files(self.plugin_dir),
            [],
        )

    def test_sync_ignores_invalid_locale_filenames(self):
        locale_dir = self.plugin_dir / 'locale'
        locale_dir.mkdir()

        (locale_dir / 'en.json').write_text(
            '{"greeting": "Hello"}',
            encoding='utf-8',
        )

        target = locale_dir / 'de.json'
        target.write_text('{}', encoding='utf-8')

        unrelated = locale_dir / 'not_a_valid_locale.json'
        unrelated.write_text('not valid JSON', encoding='utf-8')

        self.assertEqual(
            sync_translation_files(self.plugin_dir),
            [target],
        )

        self.assertEqual(
            unrelated.read_text(encoding='utf-8'),
            'not valid JSON',
        )

    @unittest.skipIf(os.name == 'nt', 'POSIX file permissions')
    def test_write_json_respects_umask(self):
        output_file = self.plugin_dir / 'new.json'

        previous_umask = os.umask(0o027)
        try:
            write_json({'greeting': 'Hello'}, output_file)
        finally:
            os.umask(previous_umask)

        self.assertEqual(
            stat.S_IMODE(output_file.stat().st_mode),
            0o640,
        )

    @unittest.skipIf(os.name == 'nt', 'POSIX file permissions')
    def test_write_json_preserves_existing_permissions(self):
        output_file = self.plugin_dir / 'existing.json'
        output_file.write_text('{}', encoding='utf-8')
        output_file.chmod(0o644)

        previous_umask = os.umask(0o077)
        try:
            write_json({'greeting': 'Hello'}, output_file)
        finally:
            os.umask(previous_umask)

        self.assertEqual(
            stat.S_IMODE(output_file.stat().st_mode),
            0o644,
        )

    def test_sync_locale_replaces_nested_target_with_scalar(self):
        source = {'greeting': 'Hello'}
        target = {'greeting': {'one': 'Bonjour'}}

        assert sync_locale(source, target)
        assert target == {'greeting': ''}

    def test_sync_locale_creates_nested_structure(self):
        source = {
            'messages': {
                'one': 'One item',
                'other': 'Many items',
            }
        }
        target = {}

        assert sync_locale(source, target)
        assert target == {
            'messages': {
                'one': '',
                'other': '',
            }
        }

    def test_extract_api_only_and_plural_marker(self):
        (self.plugin_dir / 'plugin.py').write_text(
            'COUNT = t_("count", "One", "Many")\napi.trn(*COUNT, n=5)\nself.tr("Qt")\napi.tr("missing", variable)\n',
            encoding='utf-8',
        )
        warnings = []
        result = extract_from_code(self.plugin_dir, {}, warnings.append)
        self.assertEqual(result, {'count': {'one': 'One', 'other': 'Many'}, 'missing': '?missing?'})
        self.assertEqual(len(warnings), 1)

    def test_invalid_base_locale(self):
        with self.assertRaises(ValueError):
            sync_translation_files(self.plugin_dir, base_locale='../evil')
