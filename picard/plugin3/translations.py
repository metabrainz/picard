#!/usr/bin/env python3
# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025 Laurent Monin
# Copyright (C) 2025 Philipp Wolfer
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


"""Extract translatable strings from Picard plugin code.
Extracts api.tr() and api.trn() calls from Python files and generates
translation files in JSON or TOML format. Respects .gitignore patterns.

Usage:
    extract_plugin_translations.py <plugin_dir> [options]

Options:
    --format {json,toml}  Output format (default: toml)
    --stdout              Output to stdout instead of file
    --help                Show this help message

Examples:
    # Extract to locale/en.toml
    extract_plugin_translations.py /path/to/plugin

    # Extract to stdout in JSON format
    extract_plugin_translations.py /path/to/plugin --format json --stdout

    # Extract to locale/de.json (if source_locale=de in MANIFEST.toml)
    extract_plugin_translations.py /path/to/plugin --format json
"""

import argparse
import ast
from fnmatch import fnmatch
import json
from pathlib import Path
import sys

import tomlkit


def extract_from_code(plugin_dir, existing_translations):
    """Extract tr() and trn() calls from Python files."""
    translations = {}
    gitignore_patterns = read_gitignore(plugin_dir)

    for py_file in Path(plugin_dir).rglob('*.py'):
        if is_ignored(py_file, plugin_dir, gitignore_patterns):
            continue

        try:
            with open(py_file, encoding='utf-8') as f:
                content = f.read()

            lines = content.split('\n')
            tree = ast.parse(content, filename=str(py_file))

            # Track variables assigned from t_() calls
            t_variables = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    # Check if right side is t_() call
                    if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
                        if node.value.func.id == 't_':
                            # Track all target variable names
                            for target in node.targets:
                                if isinstance(target, ast.Name):
                                    t_variables.add(target.id)

            # Extract translations
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    # Check if it's api.tr(), api.trn(), or t_()
                    if isinstance(node.func, ast.Attribute) and node.func.attr in {'tr', 'trn'}:
                        extract_translation_call(node, translations, py_file, lines, t_variables)
                    elif isinstance(node.func, ast.Name) and node.func.id == 't_':
                        extract_translation_call(node, translations, py_file, lines, t_variables)
                    elif isinstance(node.func, ast.Name) and node.func.id == '_translate':
                        extract_qt_translation_call(node, translations, existing_translations)
        except Exception as e:
            print(f"Warning: Failed to parse {py_file}: {e}", file=sys.stderr)

    return translations


def extract_from_manifest(plugin_dir):
    manifest_path = Path(plugin_dir) / 'MANIFEST.toml'
    if not manifest_path.exists():
        return {}

    try:
        with open(manifest_path, 'rb') as f:
            manifest = tomlkit.load(f)
            translations = {}
            for key in ('name', 'description', 'long_description'):
                if value := manifest.get(key, None):
                    translations[f'manifest.{key}'] = str(value)
            return translations
    except Exception as e:
        print(f"Warning: Failed to read MANIFEST.toml: {e}", file=sys.stderr)
        return {}


def read_gitignore(plugin_dir):
    """Read .gitignore patterns."""
    gitignore_path = Path(plugin_dir) / '.gitignore'
    if not gitignore_path.exists():
        return []

    patterns = []
    try:
        with open(gitignore_path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    patterns.append(line)
    except Exception:
        pass

    return patterns


def is_ignored(file_path, plugin_dir, patterns):
    """Check if file matches any .gitignore pattern."""
    rel_path = file_path.relative_to(plugin_dir)
    rel_str = str(rel_path)

    for pattern in patterns:
        # Handle directory patterns
        if pattern.endswith('/'):
            if any(part == pattern.rstrip('/') for part in rel_path.parts):
                return True
        # Handle file patterns
        elif fnmatch(rel_str, pattern) or fnmatch(file_path.name, pattern):
            return True
        # Handle ** patterns
        elif '**' in pattern:
            glob_pattern = pattern.replace('**/', '**/').replace('**', '*')
            if fnmatch(rel_str, glob_pattern):
                return True

    return False


def extract_translation_call(node, translations, py_file, lines, t_variables):
    """Extract key and text from tr(), trn(), or t_() call."""
    if not node.args:
        return

    def warn(msg):
        line = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ''
        print(f"Warning: {msg} at {py_file}:{node.lineno}: {line}", file=sys.stderr)

    # Determine function name
    if isinstance(node.func, ast.Attribute):
        func_name = node.func.attr
    elif isinstance(node.func, ast.Name):
        func_name = node.func.id
    else:
        return

    # First arg is the key
    key = get_string_value(node.args[0])
    if not key:
        # Check if it's a variable from t_() - if so, skip warning
        if func_name in {'tr', 'trn'}:
            first_arg = node.args[0]
            # Handle direct variable: api.tr(ERROR_MSG)
            if isinstance(first_arg, ast.Name) and first_arg.id in t_variables:
                return  # Variable from t_(), already extracted
            # Handle unpacked variable: api.trn(*FILE_COUNT, n=5)
            if isinstance(first_arg, ast.Starred) and isinstance(first_arg.value, ast.Name):
                if first_arg.value.id in t_variables:
                    return  # Unpacked variable from t_(), already extracted
        warn(f"Cannot extract key from {func_name}() call")
        return

    # Handle tr() and t_() with single text
    if func_name in {'tr', 't_'}:
        text = get_string_value(node.args[1]) if len(node.args) > 1 else None
        plural = get_string_value(node.args[2]) if len(node.args) > 2 else None

        # Check if it's actually a plural form (has 3 args)
        if plural is not None:
            # t_() with plural form
            if text is None or plural is None:
                warn(f"Cannot extract singular/plural from {func_name}() call")
            translations[key] = {'one': text or f"?{key}?", 'other': plural or f"?{key}?"}
        else:
            # Simple translation
            if text is None and len(node.args) > 1:
                warn(f"Cannot extract text from {func_name}() call")
            translations[key] = text or f"?{key}?"

    elif func_name == 'trn':
        # api.trn(key, singular, plural, n=..., **kwargs)
        singular = get_string_value(node.args[1]) if len(node.args) > 1 else None
        plural = get_string_value(node.args[2]) if len(node.args) > 2 else None

        if (singular is None or plural is None) and len(node.args) > 1:
            warn("Cannot extract singular/plural from trn() call")

        translations[key] = {'one': singular or f"?{key}?", 'other': plural or f"?{key}?"}


def extract_qt_translation_call(node, translations, existing_translations):
    if len(node.args) == 2:
        context = get_string_value(node.args[0])
        value = get_string_value(node.args[1])
        key = f"qt.{context}.{value}"

        # For Qt the values often will be only keys. Hence use existing translation,
        # if available, and otherwise mark the value as a placeholder.
        translations[key] = existing_translations.get(key, f"?{value}?")


def get_string_value(node):
    """Extract string value from AST node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _empty_translation_structure(source):
    """Create an empty translation structure matching the source."""
    if isinstance(source, dict):
        return {key: _empty_translation_structure(value) for key, value in source.items()}
    return ''


def sync_locale(source, target):
    """Synchronize target translation keys with the source locale.

    Preserve existing translated values, add missing keys, and remove
    obsolete keys. Nested plural-form dictionaries retain their structure.
    """
    updated = False

    # Remove obsolete keys.
    for key in list(target):
        if key not in source:
            del target[key]
            updated = True

    # Add missing keys and synchronize nested structures.
    for key, source_value in source.items():
        if key not in target:
            target[key] = _empty_translation_structure(source_value)
            updated = True
            continue

        target_value = target[key]

        if isinstance(source_value, dict):
            if not isinstance(target_value, dict):
                target[key] = _empty_translation_structure(source_value)
                updated = True
            elif sync_locale(source_value, target_value):
                updated = True

        elif isinstance(target_value, dict):
            # The source is now a scalar, so the old nested structure
            # is no longer valid.
            target[key] = ''
            updated = True

    return updated


def sync_translation_files(plugin_dir, base_locale='en', dry_run=False):
    """Synchronize existing locale files with the base locale.

    Supports JSON and TOML files independently. Existing translations
    are preserved, missing keys are added, and obsolete keys are removed.

    Returns:
        list[Path]: Locale files that were changed or would be changed
            during a dry run.
    """
    plugin_dir = Path(plugin_dir)
    locale_dir = plugin_dir / 'locale'

    if not locale_dir.is_dir():
        raise FileNotFoundError(f"Locale directory not found: {locale_dir}")

    # Prefer TOML, matching the runtime translation loader.
    source_file = next(
        (
            locale_dir / f'{base_locale}.{extension}'
            for extension in ('toml', 'json')
            if (locale_dir / f'{base_locale}.{extension}').is_file()
        ),
        None,
    )

    if source_file is None:
        raise FileNotFoundError(f"Base locale file not found for '{base_locale}' in {locale_dir}")

    source_format = source_file.suffix.lstrip('.')
    source = read_translations(source_file, source_format)

    if not isinstance(source, dict):
        raise ValueError(f"Base translation file must contain a top-level object: {source_file}")

    pending_updates = []

    # Phase 1: Read, validate and calculate all changes.
    for target_file in sorted(locale_dir.iterdir()):
        if not target_file.is_file():
            continue

        if target_file.suffix not in ('.toml', '.json'):
            continue

        if target_file.stem == base_locale:
            continue

        target_format = target_file.suffix.lstrip('.')
        target = read_translations(target_file, target_format)

        if not isinstance(target, dict):
            raise ValueError(f"Translation file must contain a top-level object: {target_file}")

        if sync_locale(source, target):
            pending_updates.append((target_file, target, target_format))

    # Phase 2: Write only after all target files have been validated.
    if not dry_run:
        for target_file, target, target_format in pending_updates:
            writer = write_json if target_format == 'json' else write_toml
            writer(target, target_file)

    return [target_file for target_file, _, _ in pending_updates]


def _get_preferred_locale_files(locale_dir):
    """Return one translation file per locale, preferring TOML over JSON."""
    locale_files = {}

    for locale_file in sorted(locale_dir.iterdir()):
        if not locale_file.is_file():
            continue

        if locale_file.suffix not in ('.toml', '.json'):
            continue

        locale = locale_file.stem
        current = locale_files.get(locale)

        if current is None or locale_file.suffix == '.toml':
            locale_files[locale] = locale_file

    return [locale_files[locale] for locale in sorted(locale_files)]


def sync_manifest_translations(plugin_dir, base_locale='en', dry_run=False):
    """Synchronize translated plugin metadata in MANIFEST.toml.

    Metadata translations are read from locale files and copied into
    the corresponding MANIFEST.toml translation tables.
    """
    plugin_dir = Path(plugin_dir)
    manifest_file = plugin_dir / 'MANIFEST.toml'
    locale_dir = plugin_dir / 'locale'

    if not manifest_file.is_file():
        raise FileNotFoundError(f"MANIFEST.toml not found: {manifest_file}")

    if not locale_dir.is_dir():
        raise FileNotFoundError(f"Locale directory not found: {locale_dir}")

    with manifest_file.open('rb') as file:
        manifest = tomlkit.load(file)

    metadata_fields = {
        'name': 'name_i18n',
        'description': 'description_i18n',
        'long_description': 'long_description_i18n',
    }

    source_values = {key: manifest.get(key) for key in metadata_fields}

    changed = False

    for locale_file in _get_preferred_locale_files(locale_dir):
        locale = locale_file.stem

        if locale == base_locale:
            continue

        file_format = locale_file.suffix.lstrip('.')
        translations = read_translations(locale_file, file_format)

        if not isinstance(translations, dict):
            raise ValueError(f"Translation file must contain a top-level object: {locale_file}")

        for metadata_key, manifest_table in metadata_fields.items():
            translation = translations.get(f'manifest.{metadata_key}')
            base_value = source_values[metadata_key]

            if not isinstance(translation, str) or not translation.strip():
                continue

            if translation == base_value:
                continue

            if manifest_table not in manifest:
                manifest[manifest_table] = tomlkit.table()

            if manifest[manifest_table].get(locale) != translation:
                manifest[manifest_table][locale] = translation
                changed = True

    if changed and not dry_run:
        with manifest_file.open('w', encoding='utf-8', newline='') as file:
            tomlkit.dump(manifest, file)

    return changed


def sync_plugin_translations(plugin_dir, base_locale='en', dry_run=False):
    """Synchronize plugin locale files and manifest metadata.

    Validate both synchronization operations before writing either one.
    This prevents malformed translation files or manifest data from
    causing partial updates.

    Returns:
        dict: Changed locale files and whether manifest metadata changes.
    """
    plugin_dir = Path(plugin_dir)

    # Preflight: calculate changes and validate all inputs without writing.
    changed_locale_files = sync_translation_files(
        plugin_dir,
        base_locale=base_locale,
        dry_run=True,
    )
    manifest_changed = sync_manifest_translations(
        plugin_dir,
        base_locale=base_locale,
        dry_run=True,
    )

    if not dry_run:
        # Both operations have passed validation. Apply the changes.
        sync_translation_files(
            plugin_dir,
            base_locale=base_locale,
            dry_run=False,
        )
        sync_manifest_translations(
            plugin_dir,
            base_locale=base_locale,
            dry_run=False,
        )

    return {
        'locale_files': changed_locale_files,
        'manifest_changed': manifest_changed,
    }


def read_source_locale(plugin_dir):
    """Read source_locale from MANIFEST.toml."""
    manifest_path = Path(plugin_dir) / 'MANIFEST.toml'
    if not manifest_path.exists():
        return 'en'

    try:
        with open(manifest_path, 'rb') as f:
            manifest = tomlkit.load(f)
            return manifest.get('source_locale', 'en')
    except Exception as e:
        print(f"Warning: Failed to read MANIFEST.toml: {e}", file=sys.stderr)
        return 'en'


def read_translations(locale_file, format):
    if not locale_file.exists():
        return {}

    with open(locale_file, 'r') as f:
        if format == 'json':
            return json.load(f)
        else:
            return tomlkit.load(f)


def write_json(translations, output_file):
    """Write translations to JSON file."""
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(translations, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write('\n')


def write_toml(translations, output_file):
    """Write translations to TOML file."""
    with open(output_file, 'w', encoding='utf-8', newline='') as f:
        tomlkit.dump(translations, f, sort_keys=True)


def extract_plugin_translations(plugin_dir, output_format='toml', stdout=False):
    """Extract plugin translations and write them to the source locale file."""
    plugin_dir = Path(plugin_dir)

    if not plugin_dir.exists() or not plugin_dir.is_dir():
        print(f"Error: Plugin directory not found: {plugin_dir}", file=sys.stderr)
        return 1

    source_locale = read_source_locale(plugin_dir)
    locale_dir = plugin_dir / 'locale'
    locale_file = locale_dir / f'{source_locale}.{output_format}'

    translations = read_translations(locale_file, output_format)
    translations = {
        **extract_from_code(plugin_dir, translations),
        **extract_from_manifest(plugin_dir),
    }

    if not translations:
        print("No translatable strings found", file=sys.stderr)
        return 1

    if stdout:
        output = (
            json.dumps(translations, indent=2, ensure_ascii=False, sort_keys=True)
            if output_format == 'json'
            else tomlkit.dumps(translations)
        )
        print(output)
    else:
        locale_dir.mkdir(exist_ok=True)
        (write_json if output_format == 'json' else write_toml)(translations, locale_file)
        print(f"Extracted {len(translations)} strings to {locale_file}")

    return 0


def main(argv=None):
    """Standalone command-line entry point for translation extraction."""
    parser = argparse.ArgumentParser(description='Extract translatable strings from Picard plugin')
    parser.add_argument('plugin_dir', help='Path to plugin directory')
    parser.add_argument(
        '--format',
        choices=['json', 'toml'],
        default='toml',
        help='Output format',
    )
    parser.add_argument(
        '--stdout',
        action='store_true',
        help='Output to stdout instead of file',
    )
    args = parser.parse_args(argv)

    return extract_plugin_translations(
        args.plugin_dir,
        output_format=args.format,
        stdout=args.stdout,
    )


if __name__ == '__main__':
    sys.exit(main())
