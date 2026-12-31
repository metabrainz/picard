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


"""Extract and synchronize plugin translations."""

import ast
from fnmatch import fnmatch
import json
import os
from pathlib import Path
import stat
import tempfile

from picard.plugin3.i18n import Plural
from picard.plugin3.validator import is_valid_locale

import tomlkit


def _reference_name(node):
    """Return the name underlying a starred, indexed or attribute reference."""
    while isinstance(node, (ast.Starred, ast.Subscript)):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _contains_marker(value):
    """Recognize t_() calls and literal containers holding them."""
    if isinstance(value, (ast.Dict, ast.List, ast.Tuple, ast.Set)):
        return any(_contains_marker(child) for child in ast.iter_child_nodes(value))
    if isinstance(value, ast.Call):
        name = _reference_name(value.func)
        if isinstance(value.func, ast.Name) and name == 't_':
            return bool(value.args and get_string_value(value.args[0]))
        if name == 'OrderedDict':
            return any(_contains_marker(arg) for arg in value.args)
    return False


def _collect_marker_names(files):
    # This is deliberately a plugin-wide heuristic, not Python name resolution.
    # Warnings are advisory: favor avoiding noise over tracking scopes and mutations.
    names = set()
    for _unused, _unused, tree in files:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and _contains_marker(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names.update(name for target in targets if (name := _reference_name(target)))

    # Also recognize loop variables over marked containers, including sorted(mapping.items()).
    loop_names = set()
    for _unused, _unused, tree in files:
        for node in ast.walk(tree):
            if not isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                continue
            iterator = node.iter
            target = node.target
            if isinstance(iterator, ast.Call) and _reference_name(iterator.func) == 'sorted' and iterator.args:
                iterator = iterator.args[0]
            if isinstance(iterator, ast.Call) and isinstance(iterator.func, ast.Attribute):
                if iterator.func.attr not in {'items', 'values'}:
                    continue
                if (
                    iterator.func.attr == 'items'
                    and isinstance(target, (ast.Tuple, ast.List))
                    and len(target.elts) == 2
                ):
                    target = target.elts[1]
                iterator = iterator.func.value
            if _reference_name(iterator) in names:
                loop_names.update(
                    name
                    for child in ast.walk(target)
                    if isinstance(child, (ast.Name, ast.Attribute))
                    and isinstance(child.ctx, ast.Store)
                    and (name := _reference_name(child))
                )
    return names | loop_names


def extract_from_code(plugin_dir, existing_translations, warn=lambda message: None):
    """Extract tr() and trn() calls from Python files."""
    translations = {}
    gitignore_patterns = read_gitignore(plugin_dir)

    plugin_dir = Path(plugin_dir)
    files = []
    for py_file in iter_python_files(plugin_dir, gitignore_patterns):
        if is_ignored(py_file, plugin_dir, gitignore_patterns):
            continue

        try:
            content = py_file.read_text(encoding='utf-8')
            lines = content.split('\n')
            tree = ast.parse(content, filename=str(py_file))
        except (SyntaxError, UnicodeError, OSError) as e:
            raise ValueError(f"Failed to parse {py_file}: {e}") from e

        files.append((py_file, lines, tree))

    # Collect names across all files before extracting calls.
    marker_names = _collect_marker_names(files)
    for py_file, lines, tree in files:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr in {'tr', 'trn'}
                    and (
                        (isinstance(node.func.value, ast.Name) and node.func.value.id == 'api')
                        or (isinstance(node.func.value, ast.Attribute) and node.func.value.attr == 'api')
                    )
                ):
                    extract_translation_call(node, translations, py_file, lines, marker_names, warn)
                elif isinstance(node.func, ast.Name) and node.func.id == 't_':
                    extract_translation_call(node, translations, py_file, lines, marker_names, warn)
                elif isinstance(node.func, ast.Name) and node.func.id == '_translate':
                    extract_qt_translation_call(node, translations, existing_translations)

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
    except (OSError, ValueError) as e:
        raise ValueError(f"Failed to read MANIFEST.toml: {e}") from e


def read_gitignore(plugin_dir):
    """Read .gitignore patterns."""
    gitignore_path = Path(plugin_dir) / '.gitignore'
    if not gitignore_path.exists():
        return []

    return [
        line.strip()
        for line in gitignore_path.read_text(encoding='utf-8').splitlines()
        if line.strip() and not line.lstrip().startswith('#')
    ]


def is_ignored(file_path, plugin_dir, patterns):
    """Match root ignore patterns (not a complete gitignore implementation)."""
    rel = file_path.relative_to(plugin_dir)
    ignored = False
    for pattern in patterns:
        negate = pattern.startswith('!')
        pattern = pattern.removeprefix('!')
        directory = pattern.endswith('/')
        anchored = pattern.startswith('/')
        pattern = pattern.strip('/')
        for index in range(1, len(rel.parts) + 1):
            if directory and index == len(rel.parts) and not file_path.is_dir():
                continue
            candidate = '/'.join(rel.parts[:index]) if anchored or '/' in pattern else rel.parts[index - 1]
            if fnmatch(candidate, pattern):
                ignored = not negate
    return ignored


def iter_python_files(plugin_dir, patterns):
    def raise_error(error):
        raise error

    for root, dirs, files in os.walk(plugin_dir, onerror=raise_error):
        root = Path(root)
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in {'.git', '__pycache__', '.venv', 'venv', 'virtualenv'}
            and not (root / name / 'pyvenv.cfg').is_file()
            and not is_ignored(root / name, plugin_dir, patterns)
        )
        yield from (root / name for name in sorted(files) if name.endswith('.py'))


def extract_translation_call(node, translations, py_file, lines, marker_names, warn):
    """Extract key and text from tr(), trn(), or t_() call."""
    if not node.args:
        return

    def warn_at(msg):
        line = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ''
        warn(f"{msg} at {py_file}:{node.lineno}: {line}")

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
        # A previously extracted t_() reference needs no additional warning.
        if func_name in {'tr', 'trn'} and _reference_name(node.args[0]) in marker_names:
            return
        warn_at(f"Cannot extract key from {func_name}() call")
        return

    # Handle tr() and t_() with single text
    if func_name in {'tr', 't_'}:
        text = get_string_value(node.args[1]) if len(node.args) > 1 else None
        plural = get_string_value(node.args[2]) if len(node.args) > 2 else None

        # Check if it's actually a plural form (has 3 args)
        if func_name == 't_' and len(node.args) > 2:
            # t_() with plural form
            if text is None or plural is None:
                warn_at(f"Cannot extract singular/plural from {func_name}() call")
            translations[key] = {'one': text or f"?{key}?", 'other': plural or f"?{key}?"}
        else:
            # Simple translation
            if text is None and len(node.args) > 1:
                warn_at(f"Cannot extract text from {func_name}() call")
            translations[key] = text or f"?{key}?"

    elif func_name == 'trn':
        # api.trn(key, singular, plural, n=..., **kwargs)
        singular = get_string_value(node.args[1]) if len(node.args) > 1 else None
        plural = get_string_value(node.args[2]) if len(node.args) > 2 else None

        if (singular is None or plural is None) and len(node.args) > 1:
            warn_at("Cannot extract singular/plural from trn() call")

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


def sync_locale(source, target, *, _is_plural=False):
    """Synchronize target translation keys with the source locale.

    Preserve existing translated values, add missing keys, and remove
    obsolete keys. Nested plural-form dictionaries retain their structure.
    """
    updated = False

    # Preserve valid language-specific plural forms.
    plural_forms = {form.value for form in Plural}

    # Remove obsolete keys.
    for key in list(target):
        if key not in source:
            if _is_plural and key in plural_forms:
                continue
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
            elif sync_locale(
                source_value,
                target_value,
                _is_plural=(
                    bool(source_value)
                    and source_value.keys() <= plural_forms
                    and all(isinstance(value, str) for value in source_value.values())
                ),
            ):
                updated = True

        elif isinstance(target_value, dict):
            # The source is now a scalar, so the old nested structure
            # is no longer valid.
            target[key] = ''
            updated = True

    return updated


def _plan_locale_updates(plugin_dir, base_locale):
    """Synchronize existing locale files with the base locale.

    Supports JSON and TOML files independently. Existing translations
    are preserved, missing keys are added, and obsolete keys are removed.

    Return pending writes and preferred locale data for manifest synchronization.
    """
    validate_locale(base_locale)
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
    locales = {}

    # Phase 1: Read, validate and calculate all changes.
    for target_file in sorted(locale_dir.iterdir()):
        if not target_file.is_file():
            continue

        if target_file.suffix not in {'.toml', '.json'}:
            continue

        if not is_valid_locale(target_file.stem):
            continue

        if target_file.stem == base_locale:
            continue

        target_format = target_file.suffix.lstrip('.')
        target = read_translations(target_file, target_format)

        if not isinstance(target, dict):
            raise ValueError(f"Translation file must contain a top-level object: {target_file}")

        if target_file.stem not in locales or target_format == 'toml':
            locales[target_file.stem] = target

        if sync_locale(source, target):
            pending_updates.append((target_file, target, target_format))

    return pending_updates, locales


def _apply_locale_updates(updates):
    for path, target, fmt in updates:
        (write_json if fmt == 'json' else write_toml)(target, path)


def sync_translation_files(plugin_dir, base_locale='en', dry_run=False):
    updates, _unused = _plan_locale_updates(plugin_dir, base_locale)
    if not dry_run:
        _apply_locale_updates(updates)
    return [path for path, _unused, _unused in updates]


def _get_preferred_locale_files(locale_dir):
    """Return one translation file per locale, preferring TOML over JSON."""
    locale_files = {}

    for locale_file in sorted(locale_dir.iterdir()):
        if not locale_file.is_file():
            continue

        if locale_file.suffix not in {'.toml', '.json'}:
            continue

        if not is_valid_locale(locale_file.stem):
            continue

        locale = locale_file.stem
        current = locale_files.get(locale)

        if current is None or locale_file.suffix == '.toml':
            locale_files[locale] = locale_file

    return [locale_files[locale] for locale in sorted(locale_files)]


def _plan_manifest(plugin_dir, base_locale, locales=None):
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

    validate_locale(base_locale)
    if locales is None:
        locales = {}
        for locale_file in _get_preferred_locale_files(locale_dir):
            if locale_file.stem != base_locale:
                locales[locale_file.stem] = read_translations(locale_file, locale_file.suffix[1:])
    for locale, translations in locales.items():
        if not isinstance(translations, dict):
            raise ValueError(f"Translation file must contain a top-level object: {locale}")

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

    return manifest if changed else None


def sync_manifest_translations(plugin_dir, base_locale='en', dry_run=False):
    manifest = _plan_manifest(plugin_dir, base_locale)
    if manifest is not None and not dry_run:
        atomic_write(Path(plugin_dir) / 'MANIFEST.toml', tomlkit.dumps(manifest))
    return manifest is not None


def sync_plugin_translations(plugin_dir, base_locale='en', dry_run=False):
    updates, locales = _plan_locale_updates(plugin_dir, base_locale)
    manifest = _plan_manifest(plugin_dir, base_locale, locales)
    if not dry_run:
        _apply_locale_updates(updates)
        if manifest is not None:
            atomic_write(Path(plugin_dir) / 'MANIFEST.toml', tomlkit.dumps(manifest))
    return {'locale_files': [path for path, _unused, _unused in updates], 'manifest_changed': manifest is not None}


def validate_locale(locale):
    if not isinstance(locale, str) or not is_valid_locale(locale):
        raise ValueError(f"Invalid locale: {locale!r}")
    return locale


def read_source_locale(plugin_dir):
    """Read source_locale from MANIFEST.toml."""
    manifest_path = Path(plugin_dir) / 'MANIFEST.toml'
    if not manifest_path.exists():
        return 'en'

    with manifest_path.open('rb') as f:
        return validate_locale(tomlkit.load(f).get('source_locale', 'en'))


def read_translations(locale_file, format):
    if format not in {'json', 'toml'}:
        raise ValueError(f'Unsupported translation format: {format}')
    if not locale_file.exists():
        return {}

    with open(locale_file, encoding='utf-8') as f:
        if format == 'json':
            return json.load(f)
        else:
            return tomlkit.load(f)


def atomic_write(path, content):
    path = Path(path)

    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name

        with temporary.open('w', encoding='utf-8', newline='') as file:
            file.write(content)

        if path.exists():
            temporary.chmod(stat.S_IMODE(path.stat().st_mode))

        os.replace(temporary, path)


def write_json(translations, output_file):
    atomic_write(output_file, json.dumps(translations, indent=2, ensure_ascii=False, sort_keys=True) + '\n')


def write_toml(translations, output_file):
    # Sort extracted dictionaries, but preserve the order and comments of parsed TOML documents.
    atomic_write(output_file, tomlkit.dumps(translations, sort_keys=not isinstance(translations, tomlkit.TOMLDocument)))


def extract_plugin_translations(plugin_dir, output_format='toml', stdout=False, *, output):
    plugin_dir = Path(plugin_dir)
    if not plugin_dir.is_dir():
        raise ValueError(f'Plugin directory not found: {plugin_dir}')
    if output_format not in {'json', 'toml'}:
        raise ValueError(f'Unsupported translation format: {output_format}')
    locale_dir = plugin_dir / 'locale'
    locale_file = locale_dir / f'{read_source_locale(plugin_dir)}.{output_format}'
    existing = read_translations(locale_file, output_format)
    if not isinstance(existing, dict):
        raise ValueError(f'Translation file must contain a top-level object: {locale_file}')
    translations = {**extract_from_code(plugin_dir, existing, output.warning), **extract_from_manifest(plugin_dir)}
    if not translations:
        raise ValueError('No translatable strings found')
    missing_keys = existing.keys() - translations.keys()
    if missing_keys:
        output.warning(
            f'Translation keys no longer found in the extraction for {locale_file.name}: '
            f'{", ".join(sorted(missing_keys))}. Review these keys before synchronizing translations.'
        )
    if stdout:
        output.print(
            json.dumps(translations, indent=2, ensure_ascii=False, sort_keys=True)
            if output_format == 'json'
            else tomlkit.dumps(translations)
        )
    else:
        locale_dir.mkdir(exist_ok=True)
        (write_json if output_format == 'json' else write_toml)(translations, locale_file)
        output.success(f'Extracted {len(translations)} strings to {locale_file.relative_to(plugin_dir)}')
    return 0
