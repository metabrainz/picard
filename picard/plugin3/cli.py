# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2025-2026 Philipp Wolfer
# Copyright (C) 2026 Bob Swift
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


from datetime import datetime
from io import StringIO
import os.path
from pathlib import Path
import shutil

# Additional imports for CLI operations
import tempfile
import traceback
from types import SimpleNamespace

from PyQt6 import QtCore

from picard.cli.base import (
    BaseCLI,
    ExitCode,
)
from picard.config import (
    Option,
    get_config,
)
from picard.git.factory import git_backend
from picard.git.utils import (
    check_local_repo_dirty,
    get_local_repository_path,
    is_local_path,
)
from picard.plugin3.constants import (
    CATEGORIES as VALID_CATEGORIES,
    DEFAULT_SOURCE_LOCALE,
    LICENSES,
)
from picard.plugin3.init_templates import (
    get_git_author,
    get_git_config_author,
    parse_author_string,
    slugify_name,
    write_plugin_project,
)
from picard.plugin3.installable import UrlInstallablePlugin
from picard.plugin3.manager import (
    PluginAlreadyInstalledError,
    PluginBlacklistedError,
    PluginCommitPinnedError,
    PluginDirtyError,
    PluginManifestError,
    PluginManifestInvalidError,
    PluginManifestNotFoundError,
    PluginNoSourceError,
    PluginNoUUIDError,
    PluginRefNotFoundError,
    PluginRefSwitchError,
    PluginSignatureError,
)
from picard.plugin3.manifest import generate_manifest_template
from picard.plugin3.output import PluginCliOutput
from picard.plugin3.plugin import (
    PluginAlreadyDisabledError,
    PluginAlreadyEnabledError,
    PluginSourceGit,
    short_commit_id,
)
from picard.plugin3.plugin_metadata import (
    LOCAL_DEV_MARKER,
    LOCAL_MARKER,
    REF_TYPE_LOCAL_DEV,
    is_local_plugin,
)
from picard.plugin3.project_config import PluginProjectConfig
from picard.plugin3.ref_item import RefItem
from picard.plugin3.registry import (
    RegistryFetchError,
    RegistryParseError,
)
from picard.plugin3.validator import (
    DEFAULT_INTERFACES,
    INTERFACES,
    MAX_NAME_LENGTH,
)
from picard.util.filenaming import replace_extension


def _select_named(values, choices):
    """Return the choices named by option values, in the order of the choices, and the unknown names.

    Each value may be a comma-separated list, as the option may also be given
    several times.
    """
    names = [name.strip() for value in values or () for name in value.split(',') if name.strip()]
    unknown = [name for name in dict.fromkeys(names) if name not in choices]
    return [choice for choice in choices if choice in names], unknown


def _select_numbered(text, choices):
    """Return the choices selected by a string of comma-separated numbers (1 is the first choice).

    What is not a number of a choice is ignored.
    """
    selected = set()
    for part in text.split(','):
        part = part.strip()
        if part.isdigit() and 1 <= int(part) <= len(choices):
            selected.add(choices[int(part) - 1])
    return selected


def get_display_locale(args):
    """Get locale for displaying plugin information.

    Args:
        args: CLI arguments object

    Returns:
        str: Locale string from --locale option, or 'en' as default
    """
    return getattr(args, 'locale', 'en')


def get_localized_registry_field(plugin, field, locale='en'):
    """Get localized field from registry plugin data.

    Args:
        plugin: RegistryPlugin object
        field: Field name ('name', 'description', 'long_description')
        locale: Locale string (e.g., 'en_US', 'de_DE')

    Returns:
        str: Localized field value, or base field value if translation not found
    """
    if field == 'name':
        return plugin.name_i18n(locale)
    elif field == 'description':
        return plugin.description_i18n(locale)
    else:
        # For other fields, return the base field
        return getattr(plugin, field, '')


def newer(file1: Path, file2: Path) -> bool:
    """Returns True, if file1 has been modified after file2"""
    if not file2.exists():
        return True
    return os.path.getmtime(file1) > os.path.getmtime(file2)


def compile_ui(ui_file: Path, py_file: Path) -> None:
    # import locally in case PyQt6 stops shipping uic (happened in the past)
    from PyQt6 import uic

    tmp_out = StringIO()
    uic.compileUi(str(ui_file), tmp_out)
    output = tmp_out.getvalue()
    with open(py_file, "w") as f:
        f.write(output)


DATETIME_FORMAT = '%Y-%m-%d %H:%M:%S'
MAX_VERSIONS = 20

Option('persist', 'cli_plugins_init', {})


class PluginCLI(BaseCLI):
    """Command line interface for managing plugins."""

    # PluginCLI always uses PluginCliOutput, which extends CliOutput with
    # plugin/git-specific display methods (d_commit_old, d_commit_new, ...).
    _out: PluginCliOutput

    def __init__(self, manager, args, output=None):
        super().__init__(args, output or PluginCliOutput())
        self._manager = manager

    def _ensure_registry(self, required=True):
        """Ensure registry is loaded, fetching from remote if needed.

        Args:
            required: If False, a registry that can't be loaded is only
                reported as a warning, for commands that work without it
                but use it to check the signatures of registered plugins.

        Returns:
            bool: True if registry is available, False on failure
        """
        if self._manager._registry.is_registry_loaded():
            return True

        result = {'success': False, 'error': None, 'done': False}

        def callback(success, error):
            result['success'] = success
            result['error'] = error
            result['done'] = True

        self._manager._registry.fetch_registry(callback=callback)

        if not result['done']:
            app = QtCore.QCoreApplication.instance()
            if app is None:
                raise RuntimeError('No QCoreApplication instance available')
            while not result['done']:
                app.processEvents()

        if not result['success'] and not required:
            self._out.warning(
                "Could not load the plugin registry: the signatures of registered plugins can't be checked"
            )
            return False

        if not result['success']:
            if result['error']:
                self._handle_exception(result['error'], 'Failed to fetch registry')
            else:
                self._out.error('Failed to load plugin registry')
            return False
        return True

    def _format_version_info(self, result):
        """Format version info with tags and commits for display.

        Args:
            result: UpdateResult or UpdateCheck with old_commit, new_commit, old_ref, new_ref
                   (and optionally old_version, new_version, commit_date)
        """
        # Show tag with commit ID if available
        old_ref_item = getattr(result, 'old_ref_item', None)
        new_ref_item = getattr(result, 'new_ref_item', None)

        if old_ref_item and new_ref_item and old_ref_item.shortname != new_ref_item.shortname:
            old_short = short_commit_id(result.old_commit)
            new_short = short_commit_id(result.new_commit)

            # Use RefItem.format() for consistent display
            old_display = old_ref_item.format(
                ref_formatter=self._out.d_version, commit_formatter=self._out.d_commit_old
            )
            new_display = new_ref_item.format(
                ref_formatter=self._out.d_version, commit_formatter=self._out.d_commit_new
            )

            version_info = f'{old_display} {self._out.d_arrow()} {new_display}'
        # Show version with commit ID if version changed
        elif (
            hasattr(result, 'old_version')
            and hasattr(result, 'new_version')
            and result.old_version != result.new_version
        ):
            version_info = (
                f'{self._out.d_version(result.old_version)} ({self._out.d_commit_old(short_commit_id(result.old_commit))}) '
                f'{self._out.d_arrow()} '
                f'{self._out.d_version(result.new_version)} ({self._out.d_commit_new(short_commit_id(result.new_commit))})'
            )
        # Show commits (but check if they're actually the same)
        else:
            old_short = short_commit_id(result.old_commit)
            new_short = short_commit_id(result.new_commit)

            # If commits are the same, just show the ref change or "already up to date"
            if old_short == new_short:
                old_ref_item = getattr(result, 'old_ref_item', None)
                new_ref_item = getattr(result, 'new_ref_item', None)

                if old_ref_item and new_ref_item and old_ref_item.shortname != new_ref_item.shortname:
                    version_info = f'{old_ref_item.shortname} {self._out.d_arrow()} {new_ref_item.shortname} ({self._out.d_commit_new(new_short)})'
                else:
                    version_info = f'{self._out.d_commit_new(new_short)}'
            else:
                version_info = (
                    f'{self._out.d_commit_old(old_short)} {self._out.d_arrow()} {self._out.d_commit_new(new_short)}'
                )

        # Append date if available
        if hasattr(result, 'commit_date'):
            date_str = datetime.fromtimestamp(result.commit_date).strftime(DATETIME_FORMAT)
            version_info = f'{version_info} {self._out.d_date(f"({date_str})")}'

        return version_info

    def _handle_dirty_error(self, error, action_callback):
        """Handle PluginDirtyError with user prompt or error.

        Args:
            error: PluginDirtyError exception
            action_callback: Function to call if user confirms (should accept discard_changes=True)

        Returns:
            tuple: (success: bool, result: any) - result is callback return value if success
        """
        self._out.warning(f'Plugin {error.plugin_name} has been modified:')
        for file in error.changes[:5]:
            self._out.warning(f'  - {file}')
        if len(error.changes) > 5:
            self._out.warning(f'  ... and {len(error.changes) - 5} more')

        # With --reinstall --yes, automatically discard changes
        reinstall = getattr(self._args, 'reinstall', False)
        if self._args.yes:
            if reinstall:
                self._out.warning(
                    f'Discarding changes ({self._out.d_option("--reinstall")} {self._out.d_option("--yes")})'
                )
                result = action_callback(discard_changes=True)
                return True, result
            else:
                self._out.error('Cannot modify plugin with uncommitted changes in non-interactive mode')
                return False, None
        elif self._out.yesno('Discard changes and continue?'):
            result = action_callback(discard_changes=True)
            return True, result
        else:
            self._out.print('Operation cancelled')
            return False, None

    def _dispatch(self):
        """Dispatch to the appropriate plugin command."""
        cmd = self._args.verb

        if cmd == 'list':
            return self._cmd_list()
        elif cmd == 'info':
            return self._cmd_info(self._args.plugin)
        elif cmd == 'refs':
            return self._cmd_list_refs(self._args.plugin)
        elif cmd == 'enable':
            return self._cmd_enable(self._args.plugin)
        elif cmd == 'disable':
            return self._cmd_disable(self._args.plugin)
        elif cmd == 'install':
            return self._cmd_install(self._args.source)
        elif cmd in {'remove', 'uninstall'}:
            return self._cmd_remove(self._args.plugin)
        elif cmd == 'update':
            if self._args.update_all or not self._args.plugin:
                return self._cmd_update_all()
            else:
                return self._cmd_update(self._args.plugin)
        elif cmd == 'check-updates':
            return self._cmd_check_updates()
        elif cmd == 'browse':
            return self._cmd_browse()
        elif cmd == 'search':
            return self._cmd_search(self._args.query)
        elif cmd == 'check-blacklist':
            url = self._args.url or None
            uuid = self._args.uuid
            if not url and not uuid:
                self._out.error('check-blacklist requires a URL or --uuid (or both)')
                return ExitCode.ERROR
            return self._cmd_check_blacklist(url, uuid)
        elif cmd == 'refresh-registry':
            return self._cmd_refresh_registry()
        elif cmd == 'switch-ref':
            return self._cmd_switch_ref(self._args.plugin, self._args.ref)
        elif cmd == 'clean-config':
            return self._cmd_clean_config(self._args.plugin)
        elif cmd == 'validate':
            return self._cmd_validate(self._args.source, self._args.ref)
        elif cmd == 'manifest':
            return self._cmd_manifest(self._args.target)
        elif cmd == 'init':
            return self._cmd_init(self._args.name)
        elif cmd == 'compile-ui':
            return self._cmd_compile_ui(self._args.ui_file, self._args.force)
        else:
            self._out.error('No action specified')
            return ExitCode.ERROR

    def _get_registry_plugin_version(self, plugin_data):
        """Get latest version tag for a registry plugin.

        Args:
            plugin_data: Plugin dict from registry

        Returns:
            Version string (latest tag or empty string)
        """
        return self._manager.get_registry_plugin_latest_version(plugin_data)

    def _get_version_display(self, plugin_uuid, manifest_version=''):
        """Get version string for display, preferring git tag over manifest version.

        Args:
            plugin_uuid: Plugin UUID to look up metadata
            manifest_version: Fallback version from manifest

        Returns:
            Version string (tag or manifest version)
        """
        return self._manager.get_preferred_version(plugin_uuid, manifest_version)

    def _format_git_info(self, metadata):
        """Format git ref and commit info compactly.

        Returns string like "(@commit)" for commit info only.
        Returns empty string if no metadata.
        """
        if not metadata:
            return ''

        git_ref = metadata.get_git_ref()
        # Only format if we have both ref and commit
        if git_ref.shortname and git_ref.target:
            # Convert GitRef to RefItem for formatting
            ref_item = RefItem.from_git_ref(git_ref)
            formatted = ref_item.format()
            return f' ({formatted})' if formatted else ''

        return ''

    def _select_ref_for_plugin(self, plugin):
        """Select appropriate ref for plugin based on versioning scheme or Picard API version.

        Args:
            plugin: Plugin data from registry

        Returns:
            str: Selected ref name, or None if no refs specified
        """
        return self._manager.select_ref_for_plugin(plugin)

    def _local_marker(self, metadata) -> str:
        """Return display marker for local non-git plugins."""
        if is_local_plugin(metadata):
            label = LOCAL_DEV_MARKER if metadata.ref_type == REF_TYPE_LOCAL_DEV else LOCAL_MARKER
            return f' [{label}]'
        return ''

    def _cmd_list(self):
        """List all installed plugins with details."""
        if not self._manager.plugins:
            if not self._manager._failed_plugins:
                self._out.print('No plugins installed')
                return ExitCode.SUCCESS
            # Only failed plugins, skip to showing them
        else:
            self._out.print('Installed plugins:')
            self._out.nl()

            # Get system locale for displaying localized plugin info
            locale_str = get_display_locale(self._args)

            # Sort plugins by display name
            sorted_plugins = sorted(
                self._manager.plugins,
                key=lambda p: (p.manifest.name(locale_str) if p.manifest else p.plugin_id).lower(),
            )
            for plugin in sorted_plugins:
                # Get plugin UUID for checking enabled state
                is_enabled = plugin.uuid and plugin.uuid in self._manager._enabled_plugins

                # Show manifest name (human-readable) with localization
                display_name = plugin.manifest.name(locale_str) if plugin.manifest else plugin.plugin_id

                # Check if local non-git plugin
                metadata = self._manager._get_plugin_metadata(plugin.uuid) if plugin.uuid else None
                is_local = is_local_plugin(metadata)

                # Display with semantic methods
                if is_enabled:
                    status = self._out.d_status_enabled()
                else:
                    status = self._out.d_status_disabled()

                local_marker = self._local_marker(metadata)
                self._out.print(f'  {self._out.d_name(display_name)} ({status}){local_marker}')

                if getattr(plugin, 'manifest', None):
                    desc = plugin.manifest.description(locale_str)
                    if desc:
                        self._out.info(f'  {desc}')

                    # UUID
                    self._out.info(f'  UUID: {self._out.d_uuid(plugin.uuid)}')

                    # Registry ID if available
                    registry_id = self._manager.get_plugin_registry_id(plugin)
                    if registry_id:
                        self._out.info(f'  Registry ID: {self._out.d_id(registry_id)}')

                    # State
                    self._out.info(f'  State: {plugin.state.value}')
                    self._out.info(f'  Interfaces: {", ".join(plugin.manifest.interfaces)}')

                    # Version with git info
                    metadata = self._manager._get_plugin_metadata(plugin.uuid) if plugin.uuid else None
                    if metadata:
                        git_ref = metadata.get_git_ref()
                        if git_ref.shortname and git_ref.target:
                            # Convert GitRef to RefItem for formatting
                            ref_item = RefItem.from_git_ref(git_ref)
                            version_display = ref_item.format(
                                ref_formatter=self._out.d_version, commit_formatter=self._out.d_commit_old
                            )
                            self._out.info(f'  Version: {version_display}')
                        else:
                            # Fallback to manifest version
                            version = plugin.manifest._data.get('version', '')
                            self._out.info(f'  Version: {self._out.d_version(version)}')
                    else:
                        # No metadata, use manifest version
                        version = plugin.manifest._data.get('version', '')
                        self._out.info(f'  Version: {self._out.d_version(version)}')

                    # Source URL if available
                    if metadata and metadata.url:
                        if is_local:
                            self._out.info('  Source: local')
                        else:
                            self._out.info(f'  Source: {self._out.d_url(metadata.url)}')

                    self._out.info(f'  Path: {self._out.d_path(plugin.local_path)}')
                self._out.print()

            total = len(self._manager.plugins)
            enabled = sum(1 for p in self._manager.plugins if p.uuid and p.uuid in self._manager._enabled_plugins)
            disabled = total - enabled
            self._out.print(
                f'Total: {self._out.d_number(total)} plugin{"s" if total != 1 else ""} '
                f'({self._out.d_status_enabled(str(enabled))} enabled, '
                f'{self._out.d_status_disabled(str(disabled))} disabled)'
            )

        # Show failed plugins if any
        if self._manager._failed_plugins:
            self._out.nl()
            self._out.error(f'Failed to load {len(self._manager._failed_plugins)} plugin(s):')
            self._out.nl()
            for plugin_dir, plugin_name, error_msg in self._manager._failed_plugins:
                full_path = Path(plugin_dir) / plugin_name
                self._out.print(f'  • {plugin_name}')
                self._out.print(f'    Error: {error_msg}')
                self._out.print(f'    Path: {full_path}')
                self._out.nl()

        return ExitCode.SUCCESS

    def _cmd_info(self, plugin_name):
        """Show detailed information about a plugin."""
        plugin, error = self._find_plugin_or_error(plugin_name)
        if error:
            return error

        is_enabled = plugin.uuid and plugin.uuid in self._manager._enabled_plugins
        metadata = self._manager._get_plugin_metadata(plugin.uuid) if plugin.uuid else None
        is_local = is_local_plugin(metadata)

        local_marker = self._local_marker(metadata)
        self._out.print(f'Plugin: {self._out.d_name(plugin.manifest.name())}{local_marker}')

        # Show short description on one line (required field)
        desc = plugin.manifest.description()
        if desc:
            self._out.print(f'Description: {desc}')

        self._out.print(f'UUID: {self._out.d_uuid(plugin.uuid)}')

        # Show registry ID if available (lookup dynamically from current registry)
        registry_id = self._manager.get_plugin_registry_id(plugin)
        if registry_id:
            self._out.print(f'Registry ID: {self._out.d_id(registry_id)}')

        # Status
        if is_enabled:
            status = self._out.d_status_enabled()
        else:
            status = self._out.d_status_disabled()
        self._out.print(f'Status: {status}')
        self._out.print(f'State: {plugin.state.value}')

        # Version
        if metadata:
            git_ref = metadata.get_git_ref()
            if git_ref.shortname and git_ref.target:
                # Convert GitRef to RefItem for formatting
                ref_item = RefItem.from_git_ref(git_ref)
                version_display = ref_item.format(
                    ref_formatter=self._out.d_version, commit_formatter=self._out.d_commit_old
                )
                self._out.print(f'Version: {version_display}')
            else:
                # Fallback to manifest version
                version = plugin.manifest._data.get('version', '')
                self._out.print(f'Version: {self._out.d_version(version)}')
        else:
            # No metadata, use manifest version
            version = plugin.manifest._data.get('version', '')
            self._out.print(f'Version: {self._out.d_version(version)}')

        # Show source URL if available
        if metadata and metadata.url:
            if is_local:
                self._out.print('Source: local')
            else:
                self._out.print(f'Source: {self._out.d_url(metadata.url)}')

        # Optional fields - only show if present
        if plugin.manifest.authors:
            self._out.print(f'Authors: {", ".join(plugin.manifest.authors)}')

        if plugin.manifest.maintainers:
            self._out.print(f'Maintainers: {", ".join(plugin.manifest.maintainers)}')

        api_versions = plugin.manifest._data.get('api', [])
        self._out.print(f'API Versions: {", ".join(api_versions)}')

        self._out.print(f'Interfaces: {", ".join(plugin.manifest.interfaces)}')

        if plugin.manifest.license:
            self._out.print(f'License: {plugin.manifest.license}')

        if plugin.manifest.license_url:
            self._out.print(f'License URL: {self._out.d_url(plugin.manifest.license_url)}')

        # Optional fields
        categories = plugin.manifest._data.get('categories', [])
        if categories:
            self._out.print(f'Categories: {", ".join(categories)}')

        homepage = plugin.manifest._data.get('homepage')
        if homepage:
            self._out.print(f'Homepage: {self._out.d_url(homepage)}')

        if plugin.manifest.report_bugs_to:
            self._out.print(f'Report Bugs To: {self._out.d_url(plugin.manifest.report_bugs_to)}')

        min_python = plugin.manifest._data.get('min_python_version')
        if min_python:
            self._out.print(f'Min Python: {min_python}')

        self._out.print(f'Path: {self._out.d_path(plugin.local_path)}')

        # Show long description at the end if available
        long_desc = plugin.manifest.long_description()
        if long_desc:
            self._out.nl()
            self._out.print(long_desc)

        return ExitCode.SUCCESS

    def _cmd_list_refs(self, identifier):
        """List available git refs (branches/tags) for a plugin.

        Args:
            identifier: Plugin name, registry ID, or git URL
        """
        # Get plugin info using smart detection
        info = self._manager.get_plugin_refs_info(identifier)
        if not info:
            self._out.error(f'Plugin "{identifier}" not found (not installed and not in registry)')
            return ExitCode.NOT_FOUND

        # Check if this is a local non-git plugin
        plugin = info['plugin']
        if plugin and plugin.uuid:
            metadata = self._manager._get_plugin_metadata(plugin.uuid)
            if is_local_plugin(metadata):
                self._out.error(f'Plugin "{identifier}" is a local plugin and is not managed by git')
                return ExitCode.ERROR

        url = info['url']
        current_ref = info['current_ref']
        current_commit = info['current_commit']
        current_ref_type = info['current_ref_type']
        registry_id = info['registry_id']
        plugin = info['plugin']
        registry_plugin = info['registry_plugin']

        # Display header
        if plugin:
            self._out.print(f'Plugin: {self._out.d_name(plugin.manifest.name())}')
        else:
            self._out.print(f'Plugin: {self._out.d_id(registry_id or url)}')

        self._out.print(f'Source: {self._out.d_url(url)}')

        if current_ref:
            commit_short = short_commit_id(current_commit) if current_commit else ''
            if current_ref_type == 'commit':
                # For commit pins, show as commit hash
                self._out.print(f'Current: commit {self._out.d_commit_new(commit_short)}')
            else:
                # For branches and tags, show the ref name
                self._out.print(
                    f'Current: {self._out.d_version(current_ref)} (@{self._out.d_commit_new(commit_short)})'
                )

        self._out.nl()

        # Show registry refs if available
        if registry_plugin:
            refs = registry_plugin.refs
            if refs:
                self._out.print('Registry Refs:')
                for ref in refs:
                    name = ref['name']
                    desc = ref.get('description', '')
                    min_api = ref.get('min_api_version')
                    max_api = ref.get('max_api_version')

                    is_current = current_ref == name
                    marker = ' (current)' if is_current else ''

                    api_info = ''
                    if min_api and max_api:
                        api_info = f' (API {min_api}-{max_api})'
                    elif min_api:
                        api_info = f' (API {min_api}+)'
                    elif max_api:
                        api_info = f' (API ≤{max_api})'

                    if desc:
                        self._out.print(f'  {self._out.d_version(name)}{marker} - {desc}{api_info}')
                    else:
                        self._out.print(f'  {self._out.d_version(name)}{marker}{api_info}')

                self._out.nl()

            # Show version tags if versioning_scheme exists
            versioning_scheme = registry_plugin.versioning_scheme
            if versioning_scheme:
                try:
                    version_tags = self._manager._fetch_version_tags(url, versioning_scheme)
                    if version_tags:
                        self._out.print(f'Released Versions ({versioning_scheme}):')
                        for tag in version_tags[:MAX_VERSIONS]:  # Limit to most recent
                            is_current = current_ref == tag
                            marker = ' (current)' if is_current else ''
                            self._out.print(f'  {self._out.d_version(tag)}{marker}')

                        if len(version_tags) > MAX_VERSIONS:
                            self._out.print(f'  ... and {len(version_tags) - MAX_VERSIONS} more')

                        self._out.nl()
                except Exception as e:
                    self._out.warning(f'Failed to fetch version tags: {e}')

        # Fetch all branches and tags from git
        git_refs = self._manager.fetch_all_git_refs(url)
        if not git_refs:
            self._out.error('Failed to fetch refs from git')
            if self._is_debug_mode():
                self._out.nl()
                self._out.error('Traceback:')
                for line in traceback.format_exc().splitlines():
                    self._out.error(f'  {line}')
            return ExitCode.ERROR

        branches = git_refs['branches']
        tags = git_refs['tags']

        # Show branches
        if branches:
            self._out.print('Branches:')
            for branch in branches:
                name = branch['name']
                commit = short_commit_id(branch['commit']) if branch.get('commit') else ''
                is_current = current_ref == name
                # Use green for current commit, old color otherwise
                commit_color = self._out.d_commit_new if is_current else self._out.d_commit_old
                commit_display = f' @{commit_color(commit)}' if commit else ''
                self._out.print(f'  {name}{commit_display}')
            self._out.nl()

        # Show tags
        if tags:
            self._out.print('Tags:')
            for tag in tags:
                name = tag['name']
                commit = short_commit_id(tag['commit']) if tag.get('commit') else ''
                is_current = current_ref == name
                # Use green for current commit, old color otherwise
                commit_color = self._out.d_commit_new if is_current else self._out.d_commit_old
                commit_display = f' @{commit_color(commit)}' if commit else ''
                self._out.print(f'  {name}{commit_display}')

        return ExitCode.SUCCESS

    def _cmd_install(self, plugin_urls):
        """Install plugins from URLs or plugin IDs."""
        explicit_ref = getattr(self._args, 'ref', None)
        reinstall = getattr(self._args, 'reinstall', False)
        force_blacklisted = getattr(self._args, 'force_blacklisted', False)
        no_git = getattr(self._args, 'no_git', False)
        allow_unverified = getattr(self._args, 'allow_unverified', False)
        yes = getattr(self._args, 'yes', False)

        if force_blacklisted:
            self._out.warning(self._out.d_warning('WARNING: Bypassing blacklist check - this may be dangerous!'))

        # Warn if using --ref with multiple plugins
        if explicit_ref and len(plugin_urls) > 1:
            self._out.warning(f'Using ref "{explicit_ref}" for all {len(plugin_urls)} plugins')
            if not yes:
                if not self._out.yesno('Continue?'):
                    self._out.print('Installation cancelled')
                    return ExitCode.SUCCESS

        for url_or_id in plugin_urls:
            # Use explicit ref if provided, otherwise may auto-select per plugin
            ref = explicit_ref

            try:
                # Check if it's a plugin ID (no slashes, no protocol)
                if '/' not in url_or_id and '://' not in url_or_id and url_or_id not in {'.', '..'}:
                    if not self._ensure_registry():
                        return ExitCode.ERROR

                    # If reinstalling, check if it's an installed plugin identifier
                    if reinstall:
                        installed_plugin = self._manager.find_plugin(url_or_id)
                        if installed_plugin and installed_plugin != 'multiple':
                            # Get the plugin's registry ID or URL
                            registry_id = self._manager.get_plugin_registry_id(installed_plugin)
                            if registry_id:
                                url_or_id = registry_id
                            else:
                                # Get URL from metadata
                                uuid = self._manager._get_plugin_uuid(installed_plugin)
                                metadata = self._manager._metadata.get_plugin_metadata(uuid)
                                if metadata and metadata.url:
                                    # Use URL directly, skip registry lookup
                                    url = metadata.url
                                    self._out.print(f'Reinstalling {installed_plugin.plugin_id} from {url}')
                                    url_or_id = None  # Skip registry lookup

                    # Try to find in registry (if we didn't already get URL from installed plugin)
                    if url_or_id:
                        plugin = self._manager._registry.find_plugin(plugin_id=url_or_id)
                        if plugin:
                            url = plugin.git_url

                            # Auto-select ref if not explicitly specified
                            if not explicit_ref:
                                selected_ref = self._select_ref_for_plugin(plugin)
                                if selected_ref:
                                    ref = selected_ref
                                    self._out.print(f'Found {plugin.name} in registry (using ref: {ref})')
                                else:
                                    self._out.print(f'Found {plugin.name} in registry')
                            else:
                                self._out.print(f'Found {plugin.name} in registry')
                        else:
                            self._out.error(f'Plugin "{url_or_id}" not found in registry')

                            # Suggest similar plugin IDs
                            matches = self._manager.find_similar_plugin_ids(url_or_id)

                            if matches:
                                self._out.print('\nDid you mean one of these?')
                                for match in matches:
                                    self._out.print(f'  {self._out.d_id(match["id"])} - {match["name"]}')

                            return ExitCode.NOT_FOUND
                else:
                    url = url_or_id
                    if not is_local_path(url):
                        # A registered plugin installed from its URL gets its
                        # signature checked: load the registry, but an
                        # unregistered URL can be installed without it.
                        self._ensure_registry(required=False)

                    # Check if this URL is in the registry (possibly via redirect_from)
                    redirect_plugin = self._manager._registry.resolve_redirect(url=url)
                    if redirect_plugin:
                        self._out.warning(f'URL redirected: {url} → {redirect_plugin.git_url}')
                        url = redirect_plugin.git_url
                        registry_plugin = redirect_plugin
                    else:
                        registry_plugin = self._manager._registry.find_plugin(url=url)
                    if registry_plugin:
                        plugin_id = registry_plugin.id
                        self._out.warning(f'This URL is available in the registry as {self._out.d_id(plugin_id)}')
                        install_cmd = f'picard-cli plugins install {plugin_id}'
                        self._out.warning(
                            f'Consider using {self._out.d_command(install_cmd)} '
                            f'for automatic ref selection and trust verification'
                        )

                    # Check if already installed first (unless reinstalling)
                    if not reinstall:
                        # Check if any loaded plugin has this URL
                        existing_plugin = None
                        for plugin in self._manager.plugins:
                            try:
                                uuid = self._manager._get_plugin_uuid(plugin)
                                metadata = self._manager._metadata.get_plugin_metadata(uuid)
                                if metadata and metadata.url == url:
                                    existing_plugin = plugin
                                    break
                            except Exception:
                                continue

                        if existing_plugin:
                            self._out.info(
                                f'Plugin {self._out.d_id(existing_plugin.plugin_id)} is already installed from this URL'
                            )
                            self._out.info(
                                f'Use {self._out.d_option("--reinstall")} to reinstall: '
                                f'{self._out.d_command(f"picard-cli plugins install {url_or_id} --reinstall")}'
                            )
                            continue

                    # Check blacklist by URL (before prompting user)
                    # UUID-based blacklist will be checked during install after cloning
                    if not force_blacklisted:
                        plugin = UrlInstallablePlugin(url, ref, self._manager._registry)
                        is_blacklisted, blacklist_reason = plugin.is_blacklisted()
                        if is_blacklisted:
                            self._out.error(f'Plugin is blacklisted: {blacklist_reason}')
                            return ExitCode.ERROR

                    # Check trust level and show appropriate warnings
                    # For local non-git directories, skip registry/trust checks
                    local_non_git = Path(url).is_dir() and not (Path(url) / '.git').exists()
                    local_no_git_override = no_git and Path(url).is_dir() and (Path(url) / '.git').exists()
                    if local_non_git:
                        self._out.warning('This plugin is not managed by git.')
                        self._out.warning(
                            '  A git repository is required to distribute a plugin'
                            ' and to have it added to the official registry.'
                        )
                        self._out.warning('  Without git, version management and automatic updates are not available.')

                        if not yes:
                            if not self._out.yesno('Do you want to continue?'):
                                self._out.print('Installation cancelled')
                                return ExitCode.CANCELLED
                    elif local_no_git_override:
                        self._out.warning('This plugin has a git repository.')
                        self._out.warning('  Git features (updates, refs) will be disabled in local mode.')
                        self._out.warning(
                            f'  Use {self._out.d_option("--reinstall")} without'
                            f' {self._out.d_option("--no-git")} to restore them.'
                        )

                        if not yes:
                            if not self._out.yesno('Do you want to continue?'):
                                self._out.print('Installation cancelled')
                                return ExitCode.CANCELLED
                    else:
                        trust_level = self._manager._registry.get_trust_level(url)
                        trust_community = getattr(self._args, 'trust_community', False)

                        if trust_level == 'community' and not trust_community:
                            self._out.warning(self._out.d_warning('WARNING: This is a community plugin'))
                            self._out.warning(
                                self._out.d_warning('  Community plugins are not reviewed by the Picard team')
                            )
                            self._out.warning(self._out.d_warning('  Only install plugins from sources you trust'))

                            if not yes:
                                if not self._out.yesno('Do you want to continue?'):
                                    self._out.print('Installation cancelled')
                                    return ExitCode.CANCELLED

                        elif trust_level == 'unregistered':
                            self._out.warning(
                                self._out.d_warning('WARNING: This plugin is not in the official registry')
                            )
                            self._out.warning(
                                self._out.d_warning('  Installing unregistered plugins may pose security risks')
                            )
                            self._out.warning(self._out.d_warning('  Only install plugins from sources you trust'))

                            if not yes:
                                if not self._out.yesno('Do you want to continue?'):
                                    self._out.print('Installation cancelled')
                                    return ExitCode.CANCELLED

                if ref:
                    self._out.print(f'Installing plugin from {url} (ref: {ref})...')
                else:
                    self._out.print(f'Installing plugin from {url}...')

                # Check if installing from dirty local git repository
                if check_local_repo_dirty(url):
                    self._out.warning('Local repository has uncommitted changes')

                plugin_id = self._manager.install_plugin(
                    url,
                    ref,
                    reinstall,
                    force_blacklisted,
                    enable_after_install=True,
                    no_git=no_git,
                    allow_unverified=allow_unverified,
                )
                self._out.success(f'Plugin {self._out.d_id(plugin_id)} installed successfully')
                self._out.info('Restart Picard to load the plugin')
            except Exception as e:
                if isinstance(e, PluginAlreadyInstalledError):
                    self._out.info(f'Plugin {self._out.d_id(e.plugin_name)} is already installed from this URL')
                    self._out.info(
                        f'Use {self._out.d_option("--reinstall")} to reinstall: '
                        f'{self._out.d_command(f"picard-cli plugins install {url_or_id} --reinstall")}'
                    )
                    continue
                elif isinstance(e, PluginDirtyError):
                    success, result = self._handle_dirty_error(
                        e,
                        lambda **kw: self._manager.install_plugin(
                            url,
                            ref,
                            reinstall,
                            force_blacklisted,
                            enable_after_install=True,
                            no_git=no_git,
                            allow_unverified=allow_unverified,
                            **kw,
                        ),
                    )
                    if not success:
                        return ExitCode.ERROR if yes else ExitCode.SUCCESS
                    plugin_id = result
                    self._out.success(f'Plugin {self._out.d_id(plugin_id)} installed successfully')
                    self._out.info('Restart Picard to load the plugin')
                elif isinstance(e, PluginBlacklistedError):
                    self._out.error(f'Plugin is blacklisted: {e.reason}')
                    self._out.info(
                        f'Use {self._out.d_option("--force-blacklisted")} to install anyway (not recommended)'
                    )
                    return ExitCode.ERROR
                elif isinstance(e, PluginSignatureError):
                    self._out.error(str(e))
                    if e.reason == 'unverifiable':
                        self._out.info(
                            f'Use {self._out.d_option("--allow-unverified")} to install anyway (not recommended)'
                        )
                    return ExitCode.ERROR
                elif isinstance(e, PluginManifestNotFoundError):
                    self._out.error(f'No MANIFEST.toml found in {e.source}')
                    return ExitCode.ERROR
                elif isinstance(e, PluginManifestInvalidError):
                    self._out.error('Invalid MANIFEST.toml:')
                    for error in e.errors:
                        self._out.error(f'  {error}')
                    return ExitCode.ERROR
                else:
                    self._handle_exception(e, 'Failed to install plugin')
                    return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _cmd_remove(self, plugin_names):
        """Uninstall plugins with confirmation."""
        purge = getattr(self._args, 'purge', False)
        yes = getattr(self._args, 'yes', False)

        for plugin_name in plugin_names:
            plugin, error = self._find_plugin_or_error(plugin_name)
            if error:
                return error

            # Check if this is a failed plugin (no manifest)
            is_failed = plugin.manifest is None

            # Confirmation prompt unless --yes flag
            if not yes:
                if not self._out.yesno(f'Uninstall plugin {self._out.d_id(plugin.plugin_id)}?'):
                    self._out.print('Cancelled')
                    continue

                # Ask about config cleanup if not using --purge (skip for failed plugins)
                if not purge and not is_failed:
                    # Only ask if plugin has saved options
                    if self._manager.plugin_has_saved_options(plugin):
                        purge_this = self._out.yesno('Delete plugin saved options?')
                    else:
                        purge_this = False
                else:
                    purge_this = purge
            else:
                purge_this = purge

            try:
                self._out.print(f'Uninstalling {self._out.d_id(plugin.plugin_id)}...')

                if is_failed:
                    # For failed plugins, just remove the directory
                    plugin_path = Path(plugin.local_path)
                    plugins_dir = Path(self._manager._primary_plugin_dir)

                    # Safety check: ensure we're removing a subdirectory of plugins directory
                    if not plugin_path.is_relative_to(plugins_dir) or plugin_path == plugins_dir:
                        self._out.error(f'Invalid plugin path: {plugin_path}')
                        return ExitCode.ERROR

                    shutil.rmtree(plugin_path)
                    self._out.success('Failed plugin directory removed')
                else:
                    self._manager.uninstall_plugin(plugin, purge_this)
                    if purge_this:
                        self._out.success('Plugin and configuration removed')
                    else:
                        self._out.success('Plugin uninstalled (configuration kept)')
            except Exception as e:
                self._handle_exception(e, 'Failed to uninstall plugin')
                return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _cmd_enable(self, plugin_names):
        """Enable plugins."""
        for plugin_name in plugin_names:
            plugin, error = self._find_plugin_or_error(plugin_name)
            if error:
                return error

            try:
                self._out.print(f'Enabling {self._out.d_id(plugin.plugin_id)}...')
                self._manager.enable_plugin(plugin)
                self._out.success(f'Plugin {self._out.d_status_enabled("enabled")}')
                self._out.info('Restart Picard to load the plugin')
            except Exception as e:
                if isinstance(e, PluginAlreadyEnabledError):
                    self._out.info(f'Plugin {self._out.d_id(e.plugin_id)} is already enabled')
                    return ExitCode.SUCCESS
                elif isinstance(e, PluginNoUUIDError):
                    self._out.error(f'Plugin {self._out.d_id(e.plugin_id)} has no UUID in manifest')
                else:
                    self._handle_exception(e, 'Failed to enable plugin')
                return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _cmd_disable(self, plugin_names):
        """Disable plugins."""
        for plugin_name in plugin_names:
            plugin, error = self._find_plugin_or_error(plugin_name)
            if error:
                return error

            try:
                self._out.print(f'Disabling {self._out.d_id(plugin.plugin_id)}...')
                self._manager.disable_plugin(plugin)
                self._out.success(f'Plugin {self._out.d_status_disabled("disabled")}')
                self._out.info('Restart Picard for changes to take effect')
            except Exception as e:
                if isinstance(e, PluginAlreadyDisabledError):
                    self._out.info(f'Plugin {self._out.d_id(e.plugin_id)} is already disabled')
                    return ExitCode.SUCCESS
                elif isinstance(e, PluginNoUUIDError):
                    self._out.error(f'Plugin {self._out.d_id(e.plugin_id)} has no UUID in manifest')
                else:
                    self._handle_exception(e, 'Failed to disable plugin')
                return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _cmd_update(self, plugin_names):
        """Update specific plugins."""
        self._out.print('Updating plugin...')
        # For the signatures of registered plugins
        self._ensure_registry(required=False)
        for plugin_name in plugin_names:
            plugin, error = self._find_plugin_or_error(plugin_name)
            if error:
                return error

            try:
                result = self._manager.update_plugin(plugin)

                if result.old_commit == result.new_commit:
                    # Local non-git plugins: show "reloaded" instead of "up to date"
                    metadata = self._manager._get_plugin_metadata(plugin.uuid) if plugin.uuid else None
                    if is_local_plugin(metadata):
                        self._out.success(f'{self._out.d_name(plugin.plugin_id)}: Plugin reloaded')
                    elif result.new_version:
                        self._out.info(
                            f'{self._out.d_name(plugin.plugin_id)}: Already up to date ({result.new_version})'
                        )
                    else:
                        self._out.info(f'{self._out.d_name(plugin.plugin_id)}: Already up to date')
                else:
                    version_info = self._format_version_info(result)
                    self._out.success(f'{self._out.d_name(plugin.plugin_id)}: {version_info}')
                    self._out.info('Restart Picard to load the updated plugin')
            except Exception as e:
                if isinstance(e, PluginCommitPinnedError):
                    self._out.warning(f'Plugin is pinned to commit {self._out.d_commit_old(e.commit)}')
                    self._out.info(
                        f'To update to a different version, use: {self._out.d_command(f"picard-cli plugins switch-ref {plugin.plugin_id} <branch-or-tag>")}'
                    )
                    continue
                elif isinstance(e, PluginDirtyError):
                    success, result = self._handle_dirty_error(
                        e, lambda **kw: self._manager.update_plugin(plugin, **kw)
                    )
                    if not success:
                        return ExitCode.ERROR if self._args.yes else ExitCode.SUCCESS
                    if result.old_commit != result.new_commit:
                        version_info = self._format_version_info(result)
                        self._out.success(f'{self._out.d_name(plugin.plugin_id)}: {version_info}')
                        self._out.info('Restart Picard to load the updated plugin')
                elif isinstance(e, PluginNoSourceError):
                    self._out.error(f'Plugin {self._out.d_id(e.plugin_id)} has no stored URL, cannot update')
                    self._out.info('This plugin may have been installed from a local directory')
                    return ExitCode.ERROR
                elif isinstance(e, PluginSignatureError):
                    self._out.error(f'{e} The installed version was kept.')
                    return ExitCode.ERROR
                elif isinstance(e, PluginManifestInvalidError):
                    self._out.error('Invalid MANIFEST.toml after update:')
                    for error in e.errors:
                        self._out.error(f'  {error}')
                    return ExitCode.ERROR
                else:
                    self._handle_exception(e, 'Failed to update plugin')
                    return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _cmd_update_all(self):
        """Update all installed plugins."""
        if not self._manager.plugins:
            self._out.print('No plugins installed')
            return ExitCode.SUCCESS

        self._out.print('Updating all plugins...')
        self._out.nl()
        # For the signatures of registered plugins
        self._ensure_registry(required=False)
        results = self._manager.update_all_plugins()

        updated = 0
        unchanged = 0
        failed = 0

        for r in results:
            if r.success:
                if r.result is None:
                    # Commit-pinned plugin (skipped)
                    self._out.info(f'{self._out.d_name(r.plugin_id)}: {r.error}')
                    unchanged += 1
                elif r.result.old_commit == r.result.new_commit:
                    # Local non-git plugins: show "reloaded" instead of "up to date"
                    plugin = self._manager.plugin_id_to_plugin(r.plugin_id)
                    plugin_uuid = plugin.uuid if plugin else None
                    metadata = self._manager._get_plugin_metadata(plugin_uuid) if plugin_uuid else None
                    if is_local_plugin(metadata):
                        self._out.success(f'{self._out.d_name(r.plugin_id)}: Plugin reloaded')
                        updated += 1
                    elif r.result.new_version:
                        self._out.info(f'{self._out.d_name(r.plugin_id)}: Already up to date ({r.result.new_version})')
                        unchanged += 1
                    else:
                        self._out.info(f'{self._out.d_name(r.plugin_id)}: Already up to date')
                        unchanged += 1
                else:
                    version_info = self._format_version_info(r.result)
                    self._out.success(f'{self._out.d_name(r.plugin_id)}: {version_info}')
                    updated += 1
            else:
                self._out.error(f'{self._out.d_name(r.plugin_id)}: {r.error}')
                failed += 1

        self._out.nl()
        # Build summary with semantic display methods
        summary_parts = []
        if updated > 0:
            summary_parts.append(f'{self._out.d_number(updated)} {self._out.d_status_enabled("updated")}')
        else:
            summary_parts.append(f'{updated} updated')

        if unchanged > 0:
            summary_parts.append(f'{self._out.d_number(unchanged)} {self._out.d_status_disabled("unchanged")}')
        else:
            summary_parts.append(f'{unchanged} unchanged')

        if failed > 0:
            summary_parts.append(f'{self._out.d_number(failed)} {self._out.red("failed")}')
        else:
            summary_parts.append(f'{failed} failed')

        self._out.print(f'Summary: {", ".join(summary_parts)}')
        if updated > 0:
            self._out.info('Restart Picard to load updated plugins')

        return ExitCode.SUCCESS if failed == 0 else ExitCode.ERROR

    def _cmd_check_updates(self):
        """Check for available updates without installing."""
        if not self._manager.plugins:
            self._out.print('No plugins installed')
            return ExitCode.SUCCESS

        self._out.print('Checking for updates...')
        self._out.nl()
        updates = self._manager.check_updates()

        if not updates:
            self._out.success('All plugins are up to date')
        else:
            self._out.print('Updates available:')
            self._out.nl()
            for update in updates.values():
                version_info = self._format_version_info(update)
                self._out.info(f'{self._out.d_name(update.plugin_id)}: {version_info}')
            self._out.nl()
            self._out.print(f'Run with {self._out.d_command("picard-cli plugins update --all")} to update all plugins')

        return ExitCode.SUCCESS

    def _cmd_switch_ref(self, plugin_name, ref):
        """Switch plugin to a different git ref."""
        plugin, error = self._find_plugin_or_error(plugin_name)
        if error:
            return error

        try:
            self._out.print(f'Switching {self._out.d_id(plugin.plugin_id)} to ref: {ref}...')
            # For the signatures of registered plugins
            self._ensure_registry(required=False)
            old_git_ref, new_git_ref, old_commit, new_commit = self._manager.switch_ref(plugin, ref)

            self._out.success(f'Switched: {old_git_ref.shortname} {self._out.d_arrow()} {new_git_ref.shortname}')
            self._out.info(
                f'Commit: {self._out.d_commit_old(short_commit_id(old_commit))} {self._out.d_arrow()} {self._out.d_commit_new(short_commit_id(new_commit))}'
            )
            self._out.info('Restart Picard to load the updated plugin')
        except Exception as e:
            if isinstance(e, PluginDirtyError):
                success, result = self._handle_dirty_error(e, lambda **kw: self._manager.switch_ref(plugin, ref, **kw))
                if not success:
                    return ExitCode.ERROR if self._args.yes else ExitCode.SUCCESS
                old_git_ref, new_git_ref, old_commit, new_commit = result
                self._out.success(f'Switched: {old_git_ref.shortname} {self._out.d_arrow()} {new_git_ref.shortname}')
                self._out.info(
                    f'Commit: {self._out.d_commit_old(short_commit_id(old_commit))} {self._out.d_arrow()} {self._out.d_commit_new(short_commit_id(new_commit))}'
                )
                self._out.info('Restart Picard to load the updated plugin')
            elif isinstance(e, PluginRefNotFoundError):
                self._out.error(f"Ref '{ref}' not found")
                self._out.info(
                    f'Use {self._out.d_command(f"picard-cli plugins refs {plugin.plugin_id}")} to see available refs'
                )
                return ExitCode.ERROR
            elif isinstance(e, PluginNoSourceError):
                self._out.error(f'Plugin {self._out.d_id(e.plugin_id)} has no stored URL, cannot switch ref')
                self._out.info('This plugin may have been installed from a local directory')
                return ExitCode.ERROR
            elif isinstance(e, PluginRefSwitchError):
                self._out.error(f'Cannot switch to ref {ref}: {e.original_error}')
                return ExitCode.ERROR
            elif isinstance(e, PluginSignatureError):
                self._out.error(f'{e} The previous ref was kept.')
                return ExitCode.ERROR
            elif isinstance(e, PluginManifestInvalidError):
                self._out.error('Invalid MANIFEST.toml after switching ref:')
                for error in e.errors:
                    self._out.error(f'  {error}')
                return ExitCode.ERROR
            elif isinstance(e, ValueError) and 'not found' in str(e):
                self._out.error(f"Ref '{ref}' not found")
                self._out.info(
                    f'Use {self._out.d_command(f"picard-cli plugins refs {plugin.plugin_id}")} to see available refs'
                )
                return ExitCode.ERROR
            else:
                self._handle_exception(e, 'Failed to switch ref')
                return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _cmd_clean_config(self, plugin_identifier):
        """Clean saved options for a plugin or list orphaned configs."""
        # If no plugin identifier provided, list orphaned configs
        if not plugin_identifier:
            orphaned = self._manager.get_orphaned_plugin_configs()
            if not orphaned:
                self._out.print('No orphaned plugin configurations found')
                return ExitCode.SUCCESS

            self._out.print('Orphaned plugin configurations (no plugin installed):')
            for plugin_uuid in orphaned:
                self._out.print(f'  • {self._out.d_uuid(plugin_uuid)}')
            self._out.nl()
            self._out.print(f'Clean with: {self._out.d_command("picard-cli plugins clean-config <uuid>")}')
            return ExitCode.SUCCESS

        yes = getattr(self._args, 'yes', False)

        # Try to find the plugin first (don't show error yet)
        plugin = self._manager.find_plugin(plugin_identifier)
        if plugin == 'multiple':
            # Find all matches to show to user
            identifier_lower = plugin_identifier.lower()
            matches = [p for p in self._manager.plugins if p.manifest and p.manifest.name().lower() == identifier_lower]
            self._out.error(f'Multiple plugins found with name "{plugin_identifier}":')
            for p in matches:
                self._out.error(f'  - {self._out.d_id(p.plugin_id)} (UUID: {self._out.d_uuid(p.uuid)})')
            self._out.error('Please use the Plugin ID or UUID to be more specific')
            return ExitCode.ERROR

        if plugin and plugin.uuid:
            # Plugin is installed, use its UUID
            plugin_uuid = plugin.uuid
            display_name = plugin.plugin_id
        else:
            # Not installed, assume identifier is a UUID
            plugin_uuid = plugin_identifier
            display_name = plugin_uuid

        # Check if plugin config exists
        config = self._manager._config if hasattr(self._manager, '_config') else get_config()
        config_key = f'plugin.{plugin_uuid}'
        config.beginGroup(config_key)
        has_config = len(config.childKeys()) > 0
        config.endGroup()

        if not has_config:
            self._out.print(f'No saved options found for "{display_name}"')

            # Show orphaned configs
            orphaned = self._manager.get_orphaned_plugin_configs()
            if orphaned:
                self._out.nl()
                self._out.print('Orphaned plugin configurations (no plugin installed):')
                for uuid in orphaned:
                    self._out.print(f'  • {self._out.d_uuid(uuid)}')
                self._out.nl()
                self._out.print(f'Clean with: {self._out.d_command("picard-cli plugins clean-config <uuid>")}')
            return ExitCode.SUCCESS

        if not yes:
            if not self._out.yesno(f'Delete saved options for "{display_name}"?'):
                self._out.print('Cancelled')
                return ExitCode.SUCCESS

        try:
            self._manager._clean_plugin_config(plugin_uuid)
            self._out.success(f'Saved options for {display_name} deleted')
        except Exception as e:
            self._handle_exception(e, 'Failed to clean saved options')
            return ExitCode.ERROR
        return ExitCode.SUCCESS

    def _find_plugin_or_error(self, identifier):
        """Find plugin and handle errors (not found or ambiguous).

        Returns:
            (plugin, error_code) - plugin is None if error, error_code is None if success
        """
        result = self._manager.find_plugin(identifier)

        if result == 'multiple':
            # Find all matches to show to user
            identifier_lower = identifier.lower()
            matches = [p for p in self._manager.plugins if p.manifest and p.manifest.name().lower() == identifier_lower]

            self._out.error(f'Multiple plugins found with name "{identifier}":')
            for plugin in matches:
                self._out.error(f'  - {self._out.d_id(plugin.plugin_id)} (UUID: {self._out.d_uuid(plugin.uuid)})')
            self._out.error('Please use the Plugin ID or UUID to be more specific')
            return None, ExitCode.ERROR

        if not result:
            # Check if it's a failed plugin directory name
            for plugin_dir, plugin_name, _unused in self._manager._failed_plugins:
                if plugin_name == identifier or str(plugin_dir).endswith(identifier):
                    actual_path = Path(plugin_dir) / plugin_name
                    failed_plugin = SimpleNamespace(local_path=actual_path, plugin_id=plugin_name, manifest=None)
                    return failed_plugin, None

            self._out.error(f'Plugin "{identifier}" not found')
            return None, ExitCode.NOT_FOUND

        return result, None

    def _show_manifest_warnings(self, manifest):
        """Show the problems of a valid manifest that are not errors."""
        for warning in manifest.warnings():
            self._out.warning(warning)

    def _cmd_validate(self, url, ref=None):
        """Validate a plugin from git URL or local directory."""

        self._out.print(f'Validating plugin from: {url}')

        # Check if url is a local directory
        local_path = get_local_repository_path(url)
        if local_path:
            # Validate local directory directly
            self._out.success('MANIFEST.toml found')

            try:
                # Read and validate manifest using manager method
                manifest = self._manager._read_and_validate_manifest(local_path, str(local_path))

                # If we get here, validation passed

                # Show plugin info
                self._out.success('Validation passed')
                self._out.nl()
                self._out.print('Plugin Information:')
                self._out.info(f'  Name: {manifest.name()}')

                # Show available name translations
                name_i18n = manifest._data.get('name_i18n', {})
                if name_i18n:
                    self._out.info(f'  Name_i18n: {", ".join(sorted(name_i18n.keys()))}')

                self._out.info(f'  Version: {manifest._data.get("version", "")}')

                # Optional fields - only show if present
                if manifest.authors:
                    self._out.info(f'  Authors: {", ".join(manifest.authors)}')

                if manifest.maintainers:
                    self._out.info(f'  Maintainers: {", ".join(manifest.maintainers)}')

                self._out.info(f'  Description: {manifest.description()}')

                # Show available description translations
                desc_i18n = manifest._data.get('description_i18n', {})
                if desc_i18n:
                    self._out.info(f'  Description_i18n: {", ".join(sorted(desc_i18n.keys()))}')

                # Show long description if available
                long_desc = manifest.long_description()
                if long_desc:
                    self._out.info(f'  Long description: {long_desc}')

                    # Show available long description translations
                    long_desc_i18n = manifest._data.get('long_description_i18n', {})
                    if long_desc_i18n:
                        self._out.info(f'  Long_description_i18n: {", ".join(sorted(long_desc_i18n.keys()))}')

                api_versions = manifest._data.get('api', [])
                self._out.info(f'  API versions: {", ".join(api_versions)}')

                self._out.info(f'  Interfaces: {", ".join(manifest.interfaces)}')

                # Show license fields if present
                if manifest.license:
                    self._out.info(f'  License: {manifest.license}')

                if manifest.license_url:
                    self._out.info(f'  License URL: {manifest.license_url}')

                # Show optional fields
                categories = manifest._data.get('categories', [])
                if categories:
                    self._out.info(f'  Categories: {", ".join(categories)}')

                homepage = manifest._data.get('homepage')
                if homepage:
                    self._out.info(f'  Homepage: {homepage}')

                if manifest.report_bugs_to:
                    self._out.info(f'  Report bugs to: {manifest.report_bugs_to}')

                min_python = manifest._data.get('min_python_version')
                if min_python:
                    self._out.info(f'  Min Python version: {min_python}')

                self._show_manifest_warnings(manifest)
                return ExitCode.SUCCESS

            except PluginManifestNotFoundError:
                self._out.error('No MANIFEST.toml found')
                return ExitCode.ERROR
            except PluginManifestInvalidError as e:
                self._out.nl()
                self._out.error('Validation failed:')
                self._out.nl()
                self._out.error(f'  • {e}')
                return ExitCode.ERROR
            except PluginManifestError as e:
                self._out.error(f'Manifest error: {e}')
                return ExitCode.ERROR
            except Exception as e:
                self._handle_exception(e, 'Validation error')
                return ExitCode.ERROR

        # Handle git URL
        if ref:
            self._out.print(f'Using ref: {ref}')

        temp_path = Path(tempfile.mkdtemp(prefix='picard-validate-'))

        try:
            # Clone repository
            self._out.print('Cloning repository...')
            source = PluginSourceGit(url, ref)
            # Remove the temp directory so git clone can create it
            shutil.rmtree(temp_path)
            source.sync(temp_path, shallow=True)

            # Check for MANIFEST.toml and validate using manager method
            self._out.success('MANIFEST.toml found')

            try:
                manifest = self._manager._read_and_validate_manifest(temp_path, url)
            except PluginManifestNotFoundError:
                self._out.error('No MANIFEST.toml found')
                return ExitCode.ERROR
            except PluginManifestInvalidError as e:
                self._out.nl()
                self._out.error('Validation failed:')
                self._out.nl()
                self._out.error(f'  • {e}')
                return ExitCode.ERROR
            except PluginManifestError as e:
                self._out.error(f'Manifest error: {e}')
                return ExitCode.ERROR

            # Show plugin info
            self._out.success('Validation passed')
            self._out.nl()
            self._out.print('Plugin Information:')
            self._out.info(f'  Name: {self._out.d_name(manifest.name())}')

            # Show available name translations
            name_i18n = manifest._data.get('name_i18n', {})
            if name_i18n:
                self._out.info(f'  Name_i18n: {", ".join(sorted(name_i18n.keys()))}')

            self._out.info(f'  Version: {self._out.d_version(manifest._data.get("version", ""))}')

            # Optional fields - only show if present
            if manifest.authors:
                self._out.info(f'  Authors: {", ".join(manifest.authors)}')

            if manifest.maintainers:
                self._out.info(f'  Maintainers: {", ".join(manifest.maintainers)}')

            self._out.info(f'  Description: {manifest.description()}')

            # Show available description translations
            desc_i18n = manifest._data.get('description_i18n', {})
            if desc_i18n:
                self._out.info(f'  Description_i18n: {", ".join(sorted(desc_i18n.keys()))}')

            # Show long description if available
            long_desc = manifest.long_description()
            if long_desc:
                self._out.info(f'  Long description: {long_desc}')

                # Show available long description translations
                long_desc_i18n = manifest._data.get('long_description_i18n', {})
                if long_desc_i18n:
                    self._out.info(f'  Long_description_i18n: {", ".join(sorted(long_desc_i18n.keys()))}')

            api_versions = manifest._data.get('api', [])
            self._out.info(f'  API versions: {", ".join(api_versions)}')

            self._out.info(f'  Interfaces: {", ".join(manifest.interfaces)}')

            # Show license fields if present
            if manifest.license:
                self._out.info(f'  License: {manifest.license}')

            if manifest.license_url:
                self._out.info(f'  License URL: {self._out.d_url(manifest.license_url)}')

            # Show optional fields
            categories = manifest._data.get('categories', [])
            if categories:
                self._out.info(f'  Categories: {", ".join(categories)}')

            homepage = manifest._data.get('homepage')
            if homepage:
                self._out.info(f'  Homepage: {self._out.d_url(homepage)}')

            min_python = manifest._data.get('min_python_version')
            if min_python:
                self._out.info(f'  Min Python version: {min_python}')

            self._show_manifest_warnings(manifest)
            return ExitCode.SUCCESS

        except Exception as e:
            self._handle_exception(e, 'Validation error')
            return ExitCode.ERROR
        finally:
            # Cleanup
            shutil.rmtree(temp_path, ignore_errors=True)

    def _build_filter_description(self, category=None, trust_level=None, query=None):
        """Build filter description for display.

        Returns:
            list: List of filter strings (e.g. ['query: "test"', 'category: ui'])
        """
        filters = []
        if query:
            filters.append(f'query: "{query}"')
        if category:
            filters.append(f'category: {category}')
        if trust_level:
            filters.append(f'trust: {trust_level}')
        return filters

    def _cmd_browse(self):
        """Browse plugins from registry."""
        if not self._ensure_registry():
            return ExitCode.ERROR

        category = getattr(self._args, 'category', None)
        trust_level = getattr(self._args, 'trust', None)

        try:
            plugins = self._manager.search_registry_plugins(category=category, trust_level=trust_level)

            filters = self._build_filter_description(category=category, trust_level=trust_level)

            if not plugins:
                if filters:
                    self._out.print(f'No plugins found ({", ".join(filters)})')
                else:
                    self._out.print('No plugins found in registry')
                return ExitCode.SUCCESS

            # Show header
            if filters:
                self._out.print(f'Registry plugins ({", ".join(filters)}):')
                self._out.nl()
            else:
                self._out.print('Registry plugins:')
                self._out.nl()

            # Get system locale for displaying localized plugin info
            locale_str = get_display_locale(self._args)

            # Sort plugins by name
            sorted_plugins = sorted(plugins, key=lambda p: p.name.lower())

            # Show plugins
            for plugin in sorted_plugins:
                trust_badge = self._get_trust_badge(plugin.trust_level)
                name = get_localized_registry_field(plugin, 'name', locale_str)
                description = get_localized_registry_field(plugin, 'description', locale_str)

                self._out.print(f'{trust_badge} {self._out.d_name(name)}')
                self._out.info(f'  {description}')

                # Show version if available
                version = self._get_registry_plugin_version(plugin)
                if version:
                    self._out.info(f'  Latest version: {self._out.d_version(version)}')

                categories = plugin.categories
                if categories:
                    self._out.info(f'  Categories: {", ".join(categories)}')
                self._out.info(f'  Registry ID: {self._out.d_id(plugin.id)}')
                self._out.print('')

            self._out.print(f'Total: {self._out.d_number(len(plugins))} plugin(s)')
            self._out.nl()
            self._out.print(f'Install with: {self._out.d_command("picard-cli plugins install <registry-id>")}')

            return ExitCode.SUCCESS

        except Exception as e:
            self._handle_exception(e, 'Failed to browse plugins')
            return ExitCode.ERROR

    def _cmd_search(self, query):
        """Search plugins in registry."""
        if not self._ensure_registry():
            return ExitCode.ERROR

        category = getattr(self._args, 'category', None)
        trust_level = getattr(self._args, 'trust', None)

        try:
            results = self._manager.search_registry_plugins(query=query, category=category, trust_level=trust_level)

            # Build filter description
            filters = self._build_filter_description(category=category, trust_level=trust_level, query=query)

            if not results:
                self._out.print(f'No plugins found ({", ".join(filters)})')
                return ExitCode.SUCCESS

            # Sort results by name
            sorted_results = sorted(results, key=lambda p: p.get('name', '').lower())

            # Show header with filters
            self._out.print(f'Found {self._out.d_number(len(sorted_results))} plugin(s) ({", ".join(filters)}):')
            self._out.nl()

            # Get system locale for displaying localized plugin info
            locale_str = get_display_locale(self._args)

            for plugin in sorted_results:
                trust_badge = self._get_trust_badge(plugin.trust_level)
                name = get_localized_registry_field(plugin, 'name', locale_str)
                description = get_localized_registry_field(plugin, 'description', locale_str)

                self._out.print(f'{trust_badge} {self._out.d_name(name)}')
                self._out.info(f'  {description}')

                # Show version if available
                version = self._get_registry_plugin_version(plugin)
                if version:
                    self._out.info(f'  Latest version: {self._out.d_version(version)}')

                categories = plugin.categories
                if categories:
                    self._out.info(f'  Categories: {", ".join(categories)}')
                self._out.info(f'  Registry ID: {self._out.d_id(plugin.id)}')
                self._out.print('')

            self._out.print('Install with: {}'.format(self._out.d_command("picard-cli plugins install <registry-id>")))

            return ExitCode.SUCCESS

        except Exception as e:
            self._handle_exception(e, 'Failed to search plugins')
            return ExitCode.ERROR

    def _cmd_check_blacklist(self, url, plugin_uuid=None):
        """Check if a URL or UUID is blacklisted."""
        try:
            if url:
                plugin = UrlInstallablePlugin(url, registry=self._manager._registry)
                if plugin_uuid:
                    plugin.plugin_uuid = plugin_uuid
                is_blacklisted, blacklist_reason = plugin.is_blacklisted()
            else:
                is_blacklisted, blacklist_reason = self._manager._registry.is_blacklisted(
                    None,
                    plugin_uuid,
                )

            if is_blacklisted:
                self._out.error(f'Blacklisted: {blacklist_reason}')
                return ExitCode.ERROR
            else:
                self._out.success('Not blacklisted')
                return ExitCode.SUCCESS

        except Exception as e:
            self._handle_exception(e, 'Failed to check blacklist')
            return ExitCode.ERROR

    def _cmd_refresh_registry(self):
        """Force refresh of plugin registry cache."""
        try:
            self._out.print('Refreshing plugin registry...')

            # Track completion
            result = {'success': False, 'error': None, 'done': False}

            def callback(success, error):
                result['success'] = success
                result['error'] = error
                result['done'] = True

            self._manager.refresh_registry_and_caches(callback=callback)

            # Process events until callback is called
            app = QtCore.QCoreApplication.instance()
            if app is None:
                raise RuntimeError('No QCoreApplication instance available')
            while not result['done']:
                app.processEvents()

            if not result['success']:
                if result['error']:
                    raise result['error']
                else:
                    raise Exception('Registry not loaded')

            info = self._manager._registry.get_registry_info()
            self._out.success('Registry refreshed successfully')
            self._out.print(f'Registry URL: {info["registry_url"]}')
            self._out.print(f'Plugins available: {info["plugin_count"]}')

            return ExitCode.SUCCESS

        except RegistryFetchError as e:
            self._out.error(f'Failed to fetch registry from {e.url}')
            self._out.error(f'Error: {e.original_error}')
            return ExitCode.ERROR
        except RegistryParseError as e:
            self._out.error(f'Failed to parse registry from {e.url}')
            self._out.error(f'Error: {e.original_error}')
            return ExitCode.ERROR
        except Exception as e:
            self._handle_exception(e, 'Failed to refresh registry')
            return ExitCode.ERROR

    def _read_manifest(self, path):
        """Read and return manifest content from path."""
        try:
            with open(path / 'MANIFEST.toml', 'rb') as f:
                return f.read().decode('utf-8')
        except FileNotFoundError:
            return None

    def _cmd_init(self, name):
        """Create a new plugin project directory."""
        # Checked first, not to ask questions in vain
        interfaces, unknown = _select_named(getattr(self._args, 'interface', None), INTERFACES)
        if unknown:
            self._out.error(f'Unknown interface: {", ".join(unknown)} (known interfaces: {", ".join(INTERFACES)})')
            return ExitCode.ERROR
        interfaces = interfaces or list(DEFAULT_INTERFACES)

        if not name:
            if self._args.yes:
                self._out.error(f'Plugin name is required in non-interactive mode ({self._out.d_option("--yes")})')
                return ExitCode.ERROR
            return self._cmd_init_interactive(default_interfaces=interfaces)

        return self.create_plugin_project(PluginProjectConfig(name=name, interfaces=interfaces))

    def _cmd_compile_ui(self, ui_file, force):
        """Compile the UI for a plugin."""

        ui_file = Path(ui_file)
        py_file = Path(replace_extension(ui_file, '.py'))

        if not ui_file.exists():
            self._out.error(f"File {self._out.bold(ui_file.name)} does not exist.")
            return ExitCode.NOT_FOUND

        self._out.print(f"Compiling {self._out.bold(ui_file.name)} -> {self._out.bold(py_file.name)}...")
        if newer(ui_file, py_file) or force:
            try:
                compile_ui(ui_file, py_file)
                self._out.success(f"Compiled {self._out.bold(py_file.name)}")
            except Exception as e:
                self._handle_exception(e, f"Failed to compile {self._out.bold(ui_file.name)}")
                return ExitCode.ERROR
        else:
            self._out.info(f"Skipping, {self._out.bold(py_file.name)} is up to date")

        return ExitCode.SUCCESS

    def _cmd_init_interactive(self, default_interfaces):
        """Run interactive plugin project creation.

        Args:
            default_interfaces: The interfaces the plugin works with if the answer gives none
        """
        self._out.print(self._out.bold('Create a new Picard plugin project'))
        self._out.nl()

        # Name (required)
        name = input(f'{self._out.bold("Plugin name")}: ').strip()
        if not name:
            self._out.error('Plugin name is required')
            return ExitCode.ERROR
        if len(name) > MAX_NAME_LENGTH:
            self._out.error(f'Plugin name exceeds maximum length of {MAX_NAME_LENGTH} characters')
            return ExitCode.ERROR

        # Destination directory
        slug = slugify_name(name)
        if not slug:
            self._out.error('Cannot derive directory name from plugin name')
            return ExitCode.ERROR
        parent_dir = getattr(self._args, 'parent_dir', None)
        base = Path(parent_dir) if parent_dir else Path.cwd()
        target_dir = getattr(self._args, 'target_dir', None)
        default_target = base / target_dir if target_dir else base / f'picard-plugin-{slug}'
        target_input = input(
            f'{self._out.bold("Destination directory")} [{self._out.d_path(default_target)}]: '
        ).strip()
        target = Path(target_input) if target_input else default_target

        if target.exists() and any(target.iterdir()):
            self._out.error(f'Directory {target} already exists and is not empty')
            return ExitCode.ERROR

        # Author (optional) - prefer persisted value, then git config
        config = get_config()
        saved = config.persist['cli_plugins_init']
        git_name, git_email = get_git_config_author()
        default_name = saved.get('author_name', '') or git_name
        default_email_val = saved.get('author_email', '') or git_email
        default_author = f' [{self._out.dim(default_name)}]' if default_name else ''
        author = input(f'{self._out.bold("Author name")}{default_author} (optional): ').strip() or default_name
        authors = [author] if author else None

        # Author email (optional, shown only if author was provided)
        author_email = ''
        if author:
            default_email = f' [{self._out.dim(default_email_val)}]' if default_email_val else ''
            author_email = (
                input(f'{self._out.bold("Author email")}{default_email} (optional): ').strip() or default_email_val
            )

        # Description (optional)
        description = input(f'{self._out.bold("Short description")} (optional): ').strip()

        # Category (optional, comma-separated numbers for multiple)
        self._out.print(f'{self._out.bold("Categories")}:')
        for i, cat in enumerate(VALID_CATEGORIES, 1):
            self._out.info(f'{self._out.d_number(i)}. {cat}')
        cat_input = input(f'{self._out.bold("Category numbers")} (comma-separated, optional): ').strip()
        categories = sorted(_select_numbered(cat_input, VALID_CATEGORIES)) or None

        # License (optional, show choices)
        default_license = saved.get('license', '') or 'GPL-2.0-or-later'
        self._out.print(f'{self._out.bold("Licenses")}:')
        license_ids = list(LICENSES.keys())
        for i, lid in enumerate(license_ids, 1):
            self._out.info(f'{self._out.d_number(i)}. {lid}')
        self._out.info(f'{self._out.d_number(len(license_ids) + 1)}. Other (enter SPDX identifier)')
        license_input = input(f'{self._out.bold("License")} [{self._out.dim(default_license)}]: ').strip()
        if license_input.isdigit():
            idx = int(license_input) - 1
            if 0 <= idx < len(license_ids):
                license_id = license_ids[idx]
            else:
                license_id = default_license
        else:
            license_id = license_input or default_license
        license_url = LICENSES.get(license_id, '')

        self._out.nl()

        # Save defaults for next run
        config.persist['cli_plugins_init'] = {
            'author_name': author,
            'author_email': author_email,
            'license': license_id,
        }

        # Interfaces (comma-separated numbers for multiple), the default if none is valid
        self._out.print(f'{self._out.bold("Interfaces")} (the ones the plugin works with):')
        for i, interface in enumerate(INTERFACES, 1):
            self._out.info(f'{self._out.d_number(i)}. {interface}')
        interfaces_input = input(
            f'{self._out.bold("Interface numbers")} (comma-separated) [{self._out.dim(", ".join(default_interfaces))}]: '
        ).strip()
        selected_interfaces = _select_numbered(interfaces_input, INTERFACES)
        # In the order of INTERFACES
        interfaces = [i for i in INTERFACES if i in selected_interfaces] or default_interfaces

        with_i18n = getattr(self._args, 'with_translations', False) or self._out.yesno(
            'Include translation support (i18n)?', default='N'
        )
        source_locale = getattr(self._args, 'source_locale', DEFAULT_SOURCE_LOCALE)
        if with_i18n:
            locale_input = input(f'{self._out.bold("Source locale")} [{self._out.dim(source_locale)}]: ').strip()
            if locale_input:
                source_locale = locale_input

        git_initialization = not getattr(self._args, 'no_git', False) and self._out.yesno(
            'Initialize git repository?', default='Y'
        )

        if git_initialization:
            git_commit = not getattr(self._args, 'no_commit', False) and self._out.yesno(
                'Create initial git commit?', default='Y'
            )
        else:
            git_commit = False

        return self.create_plugin_project(
            PluginProjectConfig(
                name=name,
                description=description,
                authors=authors or [],
                categories=categories or [],
                license_id=license_id,
                license_url=license_url,
                interfaces=interfaces,
                with_i18n=with_i18n,
                source_locale=source_locale,
            ),
            author_email=author_email,
            target=target,
            git_initialization=git_initialization,
            git_commit=git_commit,
        )

    def create_plugin_project(
        self,
        project: PluginProjectConfig,
        *,
        author_email='',
        target=None,
        git_initialization=True,
        git_commit=True,
    ):
        """Create the plugin project directory and files.

        Args:
            project: Plugin project configuration
            author_email: Author email for git commit
            target: Explicit target directory (overrides --parent-dir/--target-dir)
            git_initialization: Whether to initialize a git repository
            git_commit: Whether to create an initial git commit

        Returns:
            ExitCode
        """
        # Validate name length
        if len(project.name) > MAX_NAME_LENGTH:
            self._out.error(f'Plugin name exceeds maximum length of {MAX_NAME_LENGTH} characters')
            return ExitCode.ERROR

        # Collect optional values from CLI flags
        author = getattr(self._args, 'author', None)
        if author and not project.authors:
            parsed_name, parsed_email = parse_author_string(author)
            project.authors = [parsed_name]
            if parsed_email and not author_email:
                author_email = parsed_email
        categories, unknown = _select_named(getattr(self._args, 'category', None), VALID_CATEGORIES)
        if unknown:
            self._out.error(f'Unknown category: {", ".join(unknown)} (known categories: {", ".join(VALID_CATEGORIES)})')
            return ExitCode.ERROR
        if categories and not project.categories:
            project.categories = categories

        # Check --with-translations flag
        if not project.with_i18n:
            project.with_i18n = getattr(self._args, 'with_translations', False)

        # Check --source-locale flag
        if project.source_locale == DEFAULT_SOURCE_LOCALE:
            project.source_locale = getattr(self._args, 'source_locale', DEFAULT_SOURCE_LOCALE)

        # Check --no-git flag
        if git_initialization:
            git_initialization = not getattr(self._args, 'no_git', False)

        # Check --no-commit flag
        if git_commit:
            git_commit = not getattr(self._args, 'no_commit', False)

        # Determine target directory
        if target is None:
            target_dir = getattr(self._args, 'target_dir', None)
            parent_dir = getattr(self._args, 'parent_dir', None)
            base = Path(parent_dir) if parent_dir else Path.cwd()

            if target_dir:
                target = base / target_dir
            else:
                slug = slugify_name(project.name)
                if not slug:
                    self._out.error('Cannot derive directory name from plugin name, use --target-dir to specify one')
                    return ExitCode.ERROR
                target = base / f'picard-plugin-{slug}'

        # Check target directory
        if target.exists() and any(target.iterdir()):
            self._out.error(f'Directory {target} already exists and is not empty')
            return ExitCode.ERROR

        # Create directory and files
        if not project.report_bugs_to and author_email:
            project.report_bugs_to = f'mailto:{author_email}'
        try:
            filenames = write_plugin_project(target, project, git_initialization)
        except OSError as e:
            self._out.error(f'Failed to create plugin project: {e}')
            return ExitCode.ERROR

        self._out.success(f'Created plugin "{self._out.d_name(project.name)}" in {self._out.d_path(target)}')
        for filename in filenames:
            self._out.info(filename)

        # Initialize git repository
        if git_initialization:
            try:
                backend = git_backend()
                repo = backend.init_repository(target)
                try:
                    if git_commit:
                        commit_message = project.commit_message.strip() or 'Initial plugin scaffold'
                        author_name, commit_email = get_git_author(project.authors or None, author_email)
                        backend.add_and_commit_files(
                            repo,
                            commit_message,
                            author_name=author_name,
                            author_email=commit_email,
                        )
                        self._out.success('Git repository initialized with initial commit')
                    else:
                        self._out.success('Git repository initialized')
                finally:
                    repo.free()
            except Exception as e:
                self._out.warning(f'Git initialization failed: {e}')

        self._out.nl()
        self._out.print('Next steps:')
        self._out.info(f'cd {self._out.d_path(target)}')
        self._out.info(f'Edit {self._out.d_path("__init__.py")} to add your plugin code')
        self._out.info(f'Edit {self._out.d_path("MANIFEST.toml")} to update metadata')
        self._out.info(f'Run {self._out.d_command("picard-cli plugins validate .")} to check your plugin')
        if git_initialization and not git_commit:
            commit_cmd = 'git add -A && git commit -m "Initial plugin scaffold"'
            self._out.info(f'Run {self._out.d_command(commit_cmd)} to commit')

        return ExitCode.SUCCESS

    def _cmd_manifest(self, target):
        """Show MANIFEST.toml template or from plugin."""
        # No argument - show template
        if not target:
            template = generate_manifest_template()
            self._out.print(template)
            return ExitCode.SUCCESS

        # Check if it's an installed plugin
        plugin = self._manager.find_plugin(target)
        if plugin:
            content = self._read_manifest(plugin.local_path)
            if content is not None:
                self._out.print(content)
                return ExitCode.SUCCESS
            self._out.error(f'MANIFEST.toml not found for plugin {target}')
            return ExitCode.ERROR

        # Check if it's a local directory
        local_path = get_local_repository_path(target)
        if local_path:
            content = self._read_manifest(local_path)
            if content is not None:
                self._out.print(content)
                return ExitCode.SUCCESS
            self._out.error(f'MANIFEST.toml not found in {target}')
            return ExitCode.ERROR

        # Treat as git URL
        temp_path = Path(tempfile.mkdtemp(prefix='picard-manifest-'))

        try:
            self._out.print(f'Fetching from {target}...')
            source = PluginSourceGit(target, None)
            # Remove temp dir so git can create it
            shutil.rmtree(temp_path)
            source.sync(temp_path, shallow=True)

            content = self._read_manifest(temp_path)
            if content is not None:
                self._out.print(content)
                return ExitCode.SUCCESS
            self._out.error('MANIFEST.toml not found in repository')
            return ExitCode.ERROR

        except Exception as e:
            self._handle_exception(e, 'Failed to fetch manifest')
            return ExitCode.ERROR
        finally:
            shutil.rmtree(temp_path, ignore_errors=True)

    def _get_trust_badge(self, trust_level):
        """Get badge emoji for trust level."""
        badges = {
            'official': '🛡️',
            'trusted': '✓',
            'community': '⚠️',
            'unregistered': '🔓',
        }
        return badges.get(trust_level, '?')
