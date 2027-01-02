# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024-2026 Philipp Wolfer
# Copyright (C) 2025-2026 Laurent Monin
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


from pathlib import Path
import re
import shutil
import tempfile

from picard import log
from picard.git.factory import git_backend
from picard.git.ops import GitOperations
from picard.git.utils import (
    get_local_path,
    get_local_repository_path,
)
from picard.plugin3.installable import (
    LocalInstallablePlugin,
    UrlInstallablePlugin,
)
from picard.plugin3.manager.errors import (
    PluginAlreadyInstalledError,
    PluginBlacklistedError,
    PluginDirtyError,
    PluginInterfaceIncompatibleError,
    PluginSignatureError,
    PluginUUIDConflictError,
)
from picard.plugin3.plugin import (
    Plugin,
    PluginSourceGit,
    PluginState,
    hash_string,
)
from picard.plugin3.plugin_metadata import (
    REF_TYPE_LOCAL,
    REF_TYPE_LOCAL_DEV,
    PluginMetadata,
)
from picard.plugin3.signature import (
    VerifyResult,
    verify as verify_signature,
)
from picard.plugin3.validation import PluginValidation


def get_plugin_directory_name(manifest) -> str:
    """Get plugin directory name from manifest (sanitized name + full UUID).

    Args:
        manifest: PluginManifest instance

    Returns:
        Directory name: <sanitized_name>_<uuid>
        Example: my_plugin_f8bf81d7-c5e2-472b-ba96-62140cefc9e1
    """
    # Sanitize name: lowercase, alphanumeric + underscore
    name = manifest.name()
    sanitized = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')
    sanitized = sanitized[:50] if sanitized else 'plugin'

    uuid_str = manifest.uuid if manifest.uuid else 'no_uuid'
    return f'{sanitized}_{uuid_str}'


class PluginInstaller:
    """Handles plugin installation operations."""

    def __init__(self, manager):
        self.manager = manager

    def install_plugin(
        self,
        url,
        ref=None,
        reinstall=False,
        force_blacklisted=False,
        discard_changes=False,
        enable_after_install=False,
        no_git=False,
        allow_unverified=False,
    ):
        """Install a plugin from a git URL or local directory."""
        # Check if url is a local directory (git or plain)
        local_path = get_local_repository_path(url)
        if not local_path:
            # Also check for plain local directory (non-git)
            plain_path = get_local_path(url)
            if plain_path and plain_path.is_dir():
                local_path = plain_path

        # For remote URLs, check if registry redirects to a different URL
        if not local_path:
            url = self._resolve_redirect(url)

        # Initial blacklist check
        if not force_blacklisted:
            self._check_blacklist(url, ref, local_path)

        # Install from local directory or remote URL
        if local_path:
            return self._install_from_local_directory(
                local_path,
                reinstall,
                force_blacklisted,
                ref,
                discard_changes,
                enable_after_install,
                no_git=no_git,
                allow_unverified=allow_unverified,
            )

        return self._install_from_remote_url(
            url, ref, reinstall, force_blacklisted, discard_changes, enable_after_install, allow_unverified
        )

    def _resolve_redirect(self, url):
        """Resolve URL redirect from registry. Returns redirected URL or original."""
        plugin = self.manager._registry.resolve_redirect(url=url)
        if plugin:
            log.info('Install URL redirected: %s -> %s', url, plugin.git_url)
            return plugin.git_url
        return url

    def _check_blacklist(self, url, ref, local_path=None, plugin_uuid=None):
        """Check if a plugin is blacklisted by URL and optionally UUID."""
        if local_path:
            plugin = LocalInstallablePlugin(str(local_path), ref, self.manager._registry)
        else:
            plugin = UrlInstallablePlugin(url, ref, self.manager._registry)
        plugin.plugin_uuid = plugin_uuid
        is_blacklisted, blacklist_reason = plugin.is_blacklisted()
        if is_blacklisted:
            raise PluginBlacklistedError(url, blacklist_reason, plugin_uuid)

    def _check_uuid_conflict(self, manifest, source_url, reinstall):
        """Check for UUID conflicts with existing plugins."""
        has_conflict, existing_plugin = self.manager._check_uuid_conflict(manifest, source_url)
        if has_conflict and not reinstall:
            existing_metadata = self.manager._metadata.get_plugin_metadata(existing_plugin.uuid)
            existing_source = existing_metadata.url if existing_metadata else str(existing_plugin.local_path)

            raise PluginUUIDConflictError(manifest.uuid, existing_plugin.plugin_id, existing_source, source_url)

    def _sync_plugin_source(self, source_url, ref, is_local=False):
        """Sync plugin source to temporary directory and return sync info."""
        url_hash = hash_string(str(source_url))

        if is_local:
            temp_path = Path(tempfile.gettempdir()) / f'picard-plugin-{url_hash}'
        else:
            temp_path = self.manager._primary_plugin_dir / f'.tmp-plugin-{url_hash}'
        # Always start from an empty directory: the directory is verified and
        # installed as a whole, so files left by an earlier run must not end up
        # next to the synced commit.
        self._clear_temp_directory(temp_path)

        try:
            source = PluginSourceGit(str(source_url), ref)
            commit_id = source.sync(temp_path, single_branch=True)
            return temp_path, source, commit_id
        except Exception as e:
            # For reinstalls with preserved ref, try fallback to default
            if ref and not is_local:
                log.warning('Failed to sync with preserved ref "%s": %s. Falling back to default ref.', ref, e)
                # The failed sync may have written files: start again empty
                self._clear_temp_directory(temp_path)
                source = PluginSourceGit(str(source_url), None)
                commit_id = source.sync(temp_path, single_branch=True)
                return temp_path, source, commit_id
            else:
                self.manager._safe_remove_directory(temp_path, "temp directory after sync failure")
                raise

    def _clear_temp_directory(self, temp_path):
        """Remove temp_path if it exists, failing if it can't be removed."""
        if temp_path.exists():
            self.manager._safe_remove_directory(temp_path, "temp directory before sync")
            if temp_path.exists():
                raise OSError(f"Could not remove the temporary directory {temp_path}")

    def _find_registry_plugin(self, source_url, plugin_uuid):
        """Return the registry entry governing the signature policy, or None.

        The entry is looked up by the URL being fetched first, and only then by
        the manifest UUID. The manifest comes from the repository being
        verified, so its UUID must not be able to select another plugin's
        registry entry (and thereby another plugin's, possibly empty, policy).
        """
        registry = getattr(self.manager, '_registry', None)
        if registry is None:
            return None

        try:
            registry_plugin = registry.find_plugin(url=source_url) or registry.find_plugin(uuid=plugin_uuid)
        except Exception as e:
            # Fail open, like the trust-level and blacklist checks, but say so:
            # a plugin requiring a signature is installed unchecked here.
            log.warning("Signature check skipped for %s: registry lookup failed: %s", source_url, e)
            return None
        if registry_plugin is None and not registry.is_registry_loaded():
            # Same fail open, the lookup found nothing because there was
            # nothing to look in
            log.warning("Signature check skipped for %s: the plugin registry is not loaded", source_url)
        return registry_plugin

    @staticmethod
    def _signature_rev(repo, commit_id, tag):
        """Return the revision whose signature vouches for commit_id.

        A tag is checked in preference to its commit; the backend falls back to
        the commit's own signature when the tag is not signed. The tag is
        resolved as ``refs/tags/<tag>`` only, so a branch with the same name
        can't stand in for it, and it only counts if it points at commit_id.
        Otherwise the commit itself is checked.
        """
        if not tag:
            return commit_id
        tag_ref = tag if tag.startswith('refs/tags/') else f'refs/tags/{tag}'
        try:
            tagged_commit = repo.revparse_to_commit(tag_ref).id
        except Exception as e:
            log.warning("Signature check: could not resolve tag %s: %s", tag, e)
            return commit_id
        if str(tagged_commit) != str(commit_id):
            log.warning("Signature check: tag %s does not point at %s, checking the commit", tag, commit_id)
            return commit_id
        return tag_ref

    def _verify_signature(self, repo_path, commit_id, source_url, plugin_uuid, allow_unverified=False, tag=None):
        """Verify the commit's (or tag's) signature against the registry's keys.

        Looks up the registry entry for this plugin (by URL, falling back to
        UUID). If it lists ``signing_keys``, the tag the commit was resolved from
        (or else the commit) is verified against them. Behaviour follows the
        signature policy:

        - No registry keys: nothing to verify, returns silently.
        - Keys present, verification succeeds: returns silently.
        - Keys present, verification fails and ``require_signature`` is false:
          logs a warning and allows the install.
        - Keys present, verification fails and ``require_signature`` is true:
          raises PluginSignatureError. The 'unverifiable' case (verifier tool
          missing) can be bypassed with ``allow_unverified``; 'no_match',
          'unsigned' and 'unsupported' can never be overridden.

        Args:
            repo_path: Path to the repository holding the commit.
            commit_id: Resolved commit the plugin will be installed at.
            source_url: Install URL (used for registry lookup / messages).
            plugin_uuid: Plugin UUID from the manifest (fallback registry key).
            allow_unverified: If True, permit installation when a required
                signature is merely unverifiable (not when it is wrong/missing).
            tag: Name of the tag the commit was resolved from, if any.
        """
        registry_plugin = self._find_registry_plugin(source_url, plugin_uuid)

        # No registry entry or no trusted keys: unchanged behaviour.
        if registry_plugin is None:
            return
        if not registry_plugin.signing_keys:
            if registry_plugin.require_signature:
                # A registry mistake: nothing could ever verify, fail closed
                raise PluginSignatureError(source_url, 'no_keys')
            return

        allowed_keys = registry_plugin.signing_keys
        required = registry_plugin.require_signature

        try:
            with git_backend().create_repository(repo_path.absolute()) as repo:
                rev = self._signature_rev(repo, commit_id, tag)
                extracted = repo.get_signature(rev)
        except Exception as e:
            log.warning("Signature check: could not read signature: %s", e)
            extracted = None

        signature, payload = extracted if extracted else (None, None)
        result = verify_signature(signature, payload, allowed_keys)

        if result == VerifyResult.VERIFIED:
            log.info("Plugin signature verified for %s", source_url)
            return

        if not required:
            log.warning(
                "Plugin signature not verified for %s (%s); installing anyway (signature not required)",
                source_url,
                result.value,
            )
            return

        # require_signature is set: a verification failure blocks the install,
        # except the 'unverifiable' case may be bypassed with an explicit opt-in.
        if result == VerifyResult.UNVERIFIABLE and allow_unverified:
            log.warning("Plugin signature for %s could not be verified; installing with explicit override", source_url)
            return

        raise PluginSignatureError(source_url, result.value)

    def _finalize_installation(self, temp_path, final_path, plugin_name, manifest, source, commit_id, source_url):
        """Complete plugin installation after validation."""
        # Atomic move from temp to final location
        if temp_path != final_path:
            try:
                if temp_path.is_dir():
                    temp_path.rename(final_path)
                else:
                    shutil.move(str(temp_path), str(final_path))
            except OSError:
                # Cross-filesystem move - use shutil.move as fallback
                shutil.move(str(temp_path), str(final_path))

        # Store plugin metadata
        self.manager._metadata.save_plugin_metadata(
            PluginMetadata(
                name=plugin_name,
                url=str(source_url),
                ref=source.resolved_ref,
                commit=commit_id,
                uuid=manifest.uuid,
                ref_type=source.resolved_ref_type,
            )
        )

        return plugin_name

    def _create_and_register_plugin(self, plugin_name, manifest, enable_after_install):
        """Create plugin instance and register it with manager."""
        plugin = Plugin(self.manager._primary_plugin_dir, plugin_name, uuid=manifest.uuid)
        self.manager._plugins.append(plugin)
        self.manager.plugin_installed.emit(plugin)

        if enable_after_install:
            try:
                self.manager.enable_plugin(plugin)
            except PluginInterfaceIncompatibleError as e:
                # Not a failure: the plugin just can't be used with this interface
                log.warning('%s, it is installed but not enabled', e)
            except Exception as e:
                log.error('Plugin installation failed during enable: %s', e)
                final_path = self.manager._primary_plugin_dir / plugin_name
                self.manager._cleanup_failed_plugin_install(plugin, plugin_name, final_path)
                raise

        return plugin

    def _check_already_installed(self, final_path, plugin_name, source_url, reinstall, discard_changes):
        """Check if plugin is already installed and handle reinstall."""
        if final_path.exists():
            if not reinstall:
                raise PluginAlreadyInstalledError(plugin_name, source_url)
            self._handle_existing_plugin_reinstall(final_path, plugin_name, discard_changes)

    def _install_local_non_git(
        self, local_path, reinstall, force_blacklisted, enable_after_install, ref_type=REF_TYPE_LOCAL
    ):
        """Install a non-git local plugin loaded in-place."""
        # Validate manifest directly from source
        manifest = PluginValidation.read_and_validate_manifest(local_path, str(local_path))

        # Check if already installed from this path
        if not reinstall:
            resolved_path = local_path.resolve()
            for existing in self.manager._plugins:
                if existing.local_path.resolve() == resolved_path:
                    raise PluginAlreadyInstalledError(manifest.name(), str(local_path))

        # Blacklist + UUID conflict check
        if not force_blacklisted:
            self._check_blacklist(str(local_path), None, local_path, manifest.uuid)
        self._check_uuid_conflict(manifest, str(local_path), reinstall)

        # Handle reinstall: remove existing plugin from list
        if reinstall:
            for existing in list(self.manager._plugins):
                if existing.uuid and existing.uuid == manifest.uuid:
                    if existing.state != PluginState.DISABLED:
                        try:
                            existing.disable()
                        except Exception:
                            pass
                        self.manager.plugin_state_changed.emit(existing)
                    self.manager._enabled_plugins.discard(existing.uuid)
                    self.manager._plugins.remove(existing)
                    break

        # Save metadata with ref_type
        self.manager._metadata.save_plugin_metadata(
            PluginMetadata(
                name=manifest.name(),
                url=str(local_path),
                ref=REF_TYPE_LOCAL,
                commit='',
                uuid=manifest.uuid,
                ref_type=ref_type,
            )
        )

        # Create Plugin pointing directly at the local path
        plugin = Plugin(local_path.parent, local_path.name, uuid=manifest.uuid)
        plugin.read_manifest()
        self.manager._plugins.append(plugin)
        self.manager.plugin_installed.emit(plugin)

        if enable_after_install:
            try:
                self.manager.enable_plugin(plugin)
            except PluginInterfaceIncompatibleError as e:
                # Not a failure: the plugin just can't be used with this interface
                log.warning('%s, it is installed but not enabled', e)
            except Exception as e:
                log.error('Local plugin installation failed during enable: %s', e)
                self.manager._plugins.remove(plugin)
                raise

        log.info('Local plugin %s installed from %s', plugin.plugin_id, local_path)
        return plugin.plugin_id

    def _install_common(
        self,
        source_url,
        ref,
        reinstall,
        force_blacklisted,
        discard_changes,
        enable_after_install,
        is_local=False,
        no_git=False,
        allow_unverified=False,
    ):
        """Common installation logic for both remote and local sources."""
        # Preserve original ref if reinstalling and no ref specified
        ref = self.manager._preserve_original_ref_if_needed(source_url, ref, reinstall)

        # Handle local-specific pre-sync operations
        if is_local:
            local_path = Path(source_url)
            has_git = (local_path / '.git').exists()
            # --no-git flag or no .git directory: install in-place
            if no_git or not has_git:
                ref_type = REF_TYPE_LOCAL_DEV if no_git and has_git else REF_TYPE_LOCAL
                return self._install_local_non_git(
                    local_path, reinstall, force_blacklisted, enable_after_install, ref_type=ref_type
                )

            # Check source repository status and get current ref if needed
            try:

                def check_status(source_repo):
                    if source_repo.get_status():
                        log.warning('Installing from local repository with uncommitted changes: %s', local_path)
                    # If no ref specified, use the current branch
                    if not ref and not source_repo.is_head_detached():
                        current_ref = source_repo.get_head_shorthand()
                        log.debug('Using current branch from local repo: %s', current_ref)
                        return current_ref
                    return ref

                ref = self.manager._with_plugin_repo(local_path, check_status)
            except Exception as e:
                log.debug("Failed to check local repository status: %s", e)
                # Ignore errors checking status

        try:
            # Sync plugin source to temporary location
            temp_path, source, commit_id = self._sync_plugin_source(source_url, ref, is_local=is_local)

            # Read and validate manifest
            manifest = PluginValidation.read_and_validate_manifest(temp_path, source_url)
            plugin_name = get_plugin_directory_name(manifest)

            # Perform validation checks
            if not force_blacklisted:
                local_path = Path(source_url) if is_local else None
                self._check_blacklist(source_url, ref, local_path, manifest.uuid)
            self._check_uuid_conflict(manifest, str(source_url), reinstall)

            # Verify the signature of the resolved commit against registry keys
            # before anything is moved into place or loaded. Local paths have
            # no registry-provided keys: their manifest UUID must not pull in
            # a registry policy, so they are not verified.
            if not is_local:
                self._verify_signature(
                    temp_path,
                    commit_id,
                    str(source_url),
                    manifest.uuid,
                    allow_unverified=allow_unverified,
                    tag=source.resolved_ref if source.resolved_ref_type == 'tag' else None,
                )

            final_path = self.manager._primary_plugin_dir / plugin_name

            # Handle existing installation
            self._check_already_installed(final_path, plugin_name, source_url, reinstall, discard_changes)

            # Complete installation
            self._finalize_installation(temp_path, final_path, plugin_name, manifest, source, commit_id, source_url)
            self._create_and_register_plugin(plugin_name, manifest, enable_after_install)

            if is_local:
                log.info('Plugin %s installed from local directory %s', plugin_name, source_url)
            return plugin_name

        except Exception:
            # Clean up temp directory on failure
            if 'temp_path' in locals():
                self.manager._safe_remove_directory(temp_path, "temp directory after installation failure")
            raise

    def _install_from_remote_url(
        self, url, ref, reinstall, force_blacklisted, discard_changes, enable_after_install, allow_unverified=False
    ):
        """Install a plugin from a remote git URL."""
        return self._install_common(
            url,
            ref,
            reinstall,
            force_blacklisted,
            discard_changes,
            enable_after_install,
            is_local=False,
            allow_unverified=allow_unverified,
        )

    def _install_from_local_directory(
        self,
        local_path: Path,
        reinstall=False,
        force_blacklisted=False,
        ref=None,
        discard_changes=False,
        enable_after_install=False,
        no_git=False,
        allow_unverified=False,
    ):
        """Install a plugin from a local directory."""
        return self._install_common(
            local_path,
            ref,
            reinstall,
            force_blacklisted,
            discard_changes,
            enable_after_install,
            is_local=True,
            no_git=no_git,
            allow_unverified=allow_unverified,
        )

    def _handle_existing_plugin_reinstall(self, final_path, plugin_name, discard_changes):
        """Handle reinstalling over existing plugin."""
        # Find and unload existing plugin before reinstall
        existing_plugin = None
        for plugin in self.manager._plugins:
            if plugin.local_path == final_path:
                existing_plugin = plugin
                break

        if existing_plugin:
            # Force disable the plugin to ensure all extensions are unregistered
            # This is needed even if plugin is not in enabled list
            if existing_plugin.state != PluginState.DISABLED:
                try:
                    existing_plugin.disable()
                except Exception as e:
                    # If disable fails, continue anyway
                    log.debug("Failed to disable existing plugin during reinstall: %s", e)
                self.manager.plugin_state_changed.emit(existing_plugin)

            # Remove from enabled plugins list if present
            if existing_plugin.plugin_id in self.manager._enabled_plugins:
                self.manager._enabled_plugins.discard(existing_plugin.plugin_id)

            # Remove plugin from plugins list
            if existing_plugin in self.manager.plugins:
                self.manager.plugins.remove(existing_plugin)

        # Check for uncommitted changes before removing
        if not discard_changes:
            changes = GitOperations.check_dirty_working_dir(final_path)
            if changes:
                raise PluginDirtyError(plugin_name, changes)

        self.manager._safe_remove_directory(final_path, f"existing plugin directory for {plugin_name}")
