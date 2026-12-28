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


from typing import NamedTuple

from picard import log
from picard.debug_opts import DebugOpt
from picard.git.backend import (
    GitRef,
    GitRefType,
)
from picard.git.factory import git_backend
from picard.git.ops import GitOperations
from picard.git.ref_utils import find_git_ref
from picard.plugin3 import GitReferenceError
from picard.plugin3.manager.errors import (
    PluginBlacklistedError,
    PluginCommitPinnedError,
    PluginDirtyError,
    PluginInterfaceIncompatibleError,
    PluginNoSourceError,
    PluginSignatureError,
)
from picard.plugin3.plugin import (
    PluginSourceGit,
    PluginState,
    short_commit_id,
)
from picard.plugin3.plugin_metadata import (
    PluginMetadata,
    is_local_plugin,
)
from picard.plugin3.ref_item import RefItem


class UpdateResult(NamedTuple):
    """Result of a plugin update operation."""

    old_version: str
    new_version: str
    old_commit: str
    new_commit: str
    old_ref_item: RefItem
    new_ref_item: RefItem
    commit_date: int


class UpdateCheck(NamedTuple):
    """Result of checking for plugin updates."""

    plugin_id: str
    old_commit: str
    new_commit: str
    commit_date: int
    old_ref: str
    new_ref: str | None
    new_ref_type: str | None = None


class UpdateAllResult(NamedTuple):
    """Result of updating a plugin in update_all operation."""

    plugin_id: str
    success: bool
    result: UpdateResult | None = None
    error: str | None = None


class PluginUpdater:
    """Handles plugin update operations."""

    def __init__(self, manager):
        self.manager = manager

    def _with_plugin_state_management(self, plugin, operation):
        """Execute operation with plugin enable/disable state management."""
        was_enabled = plugin.state == PluginState.ENABLED
        if was_enabled:
            try:
                self.manager.disable_plugin(plugin)
            except Exception:
                log.warning(
                    "Failed to disable plugin %s before operation, proceeding anyway", plugin.plugin_id, exc_info=True
                )

        def try_reenable():
            if was_enabled:
                try:
                    self.manager.enable_plugin(plugin)
                except PluginInterfaceIncompatibleError as e:
                    # The new version does not support this interface: it is not loaded, but
                    # stays enabled, as the flag is shared by all the interfaces
                    log.warning('%s, it stays enabled for the other interfaces', e)
                    self.manager._enabled_plugins.add(plugin.uuid)
                    self.manager._save_config()
                    self.manager.plugin_reenable_failed.emit(plugin, e)
                except Exception as e:
                    log.warning("Failed to re-enable plugin %s", plugin.plugin_id, exc_info=True)
                    self.manager.plugin_reenable_failed.emit(plugin, e)

        try:
            result = operation()
            try_reenable()
            self.manager.plugin_ref_switched.emit(plugin)
            return result
        except Exception as e:
            # A plugin removed after a failed rollback must not be loaded again:
            # what is left on disk may be the refused code.
            if not getattr(e, 'plugin_removed', False):
                try_reenable()
            raise

    def _reload_local_plugin(self, plugin):
        """Reload a local non-git plugin (disable → re-read manifest → enable)."""

        def perform_reload():
            plugin.read_manifest()
            return UpdateResult(
                old_version='',
                new_version='',
                old_commit='',
                new_commit='',
                old_ref_item=RefItem('local'),
                new_ref_item=RefItem('local'),
                commit_date=0,
            )

        return self._with_plugin_state_management(plugin, perform_reload)

    def _check_dirty_working_dir(self, plugin, discard_changes):
        """Check for uncommitted changes if not discarding."""
        if not discard_changes:
            assert plugin.local_path is not None
            changes = GitOperations.check_dirty_working_dir(plugin.local_path)
            if changes:
                raise PluginDirtyError(plugin.plugin_id, changes)

    def _check_commit_pinned(self, plugin, metadata):
        """Check if plugin is pinned to a specific commit."""
        old_ref = metadata.ref if metadata else None

        if old_ref:
            ref_type, _ = GitOperations.check_ref_type(plugin.local_path, old_ref)
            if ref_type == 'commit':
                raise PluginCommitPinnedError(plugin.plugin_id, old_ref)
        else:
            # No stored ref, check current HEAD state
            ref_type, ref_name = GitOperations.check_ref_type(plugin.local_path)
            if ref_type == 'commit':
                raise PluginCommitPinnedError(plugin.plugin_id, ref_name)

        return ref_type if old_ref else 'commit'

    @staticmethod
    def _head_target(repo):
        """Return what HEAD points at: the branch reference, or the commit if detached."""
        return repo.get_head_target() if repo.is_head_detached() else repo.get_head_name()

    def _enforce_signature(self, plugin, old_commit, new_commit, source_url, plugin_uuid, tag=None, restore_head=None):
        """Verify the new commit's signature, rolling back to old_commit on failure.

        The update has already been checked out in the plugin directory. If the
        registry policy refuses it, the previous commit is restored so that the
        unverified code is never loaded. If the rollback itself fails, the plugin
        is removed rather than left with unverified code.

        If ``restore_head`` is given (a branch reference, or a commit for a
        detached HEAD), HEAD is moved back to it before the rollback. A ref
        switch moves HEAD, and resetting while HEAD is still on the refused
        branch would move that branch instead.

        Raises:
            PluginSignatureError: If the new commit does not satisfy the signature policy
        """
        try:
            self.manager._verify_signature(plugin.local_path, new_commit, source_url, plugin_uuid, tag=tag)
        except PluginSignatureError as e:
            log.error('Signature check failed for %s, rolling back to %s', plugin.plugin_id, old_commit)
            if restore_head is not None:
                try:
                    self.manager._with_plugin_repo(plugin.local_path, lambda repo: repo.set_head(restore_head))
                except Exception as head_error:
                    log.error('Failed to restore HEAD of %s to %s: %s', plugin.plugin_id, restore_head, head_error)
            if self.manager._rollback_or_remove(plugin, old_commit):
                # The rollback failed and the plugin was removed, possibly only
                # partly: it must not be re-enabled, and callers must not
                # report it as kept.
                e.plugin_removed = True
            raise

    def update_plugin(self, plugin, discard_changes=False):
        """Update a single plugin to latest version."""
        uuid, metadata = self.manager._get_plugin_uuid_and_metadata(plugin)

        # Local non-git plugins: reload instead of git update
        if is_local_plugin(metadata):
            return self._reload_local_plugin(plugin)

        self.manager._ensure_plugin_url(plugin, 'update')

        # Check for uncommitted changes and commit pinning
        self._check_dirty_working_dir(plugin, discard_changes)
        ref_type = self._check_commit_pinned(plugin, metadata)

        def perform_update():
            old_version = str(plugin.manifest.version) if plugin.manifest and plugin.manifest.version else None
            old_url = metadata.url
            old_uuid = metadata.uuid
            old_ref = metadata.ref

            # Check registry for redirects
            current_url, current_uuid, redirected = self.manager._metadata.check_redirects(old_url, old_uuid)

            # Check if plugin is blacklisted (by current or redirected URL/UUID)
            is_blacklisted, reason = self.manager._registry.is_blacklisted(current_url, current_uuid)
            if is_blacklisted:
                raise PluginBlacklistedError(current_url, reason, current_uuid)

            # Check if plugin has versioning_scheme and current ref is a version tag
            new_ref = old_ref
            if ref_type == 'tag' and plugin.has_versioning(self.manager._registry, True):
                versioning_scheme = plugin.get_versioning_scheme(self.manager._registry)
                newer_tag = self.manager._find_newer_version_tag(current_url, old_ref, versioning_scheme)
                if newer_tag:
                    new_ref = newer_tag
                    log.info('Found newer version: %s -> %s', old_ref, new_ref)

            source = PluginSourceGit(current_url, new_ref)
            # Set resolved_ref_type if we updated to a newer tag
            if new_ref != old_ref and ref_type == 'tag':
                source.resolved_ref_type = 'tag'

            assert plugin.local_path is not None
            old_commit, new_commit = source.update(plugin.local_path, single_branch=True)

            # Get commit date and resolve annotated tags to actual commit
            def get_commit_info(repo):
                commit = repo.revparse_to_commit(new_commit)
                actual_commit_id = commit.id
                commit_date = repo.get_commit_date(commit.id)
                return actual_commit_id, commit_date

            new_commit, commit_date = self.manager._with_plugin_repo(plugin.local_path, get_commit_info)

            # Refuse (and roll back) an update that violates the signature policy.
            # A plugin following a tag is checked against that tag, also when
            # no newer tag was found and it stays on the same one.
            follows_tag = source.resolved_ref_type == 'tag' or ref_type == 'tag'
            self._enforce_signature(
                plugin,
                old_commit,
                new_commit,
                current_url,
                current_uuid,
                tag=source.ref if follows_tag else None,
            )

            # Reload manifest to get new version
            self.manager._validate_manifest_or_rollback(plugin, old_commit)

            new_version = str(plugin.manifest.version) if plugin.manifest and plugin.manifest.version else None
            new_ref = source.ref

            # Update metadata
            original_url, original_uuid = self.manager._metadata.get_original_metadata(redirected, old_url, old_uuid)
            self.manager._metadata.save_plugin_metadata(
                PluginMetadata(
                    name=plugin.plugin_id,
                    url=current_url,
                    ref=new_ref or '',
                    commit=new_commit,
                    uuid=current_uuid,
                    original_url=original_url,
                    original_uuid=original_uuid,
                )
            )

            return UpdateResult(
                old_version or '',
                new_version or '',
                old_commit,
                new_commit,
                self._create_ref_item(old_ref, old_commit, ref_type),
                self._create_ref_item(source.ref, new_commit, source.resolved_ref_type),
                commit_date,
            )

        return self._with_plugin_state_management(plugin, perform_update)

    def _create_ref_item(self, ref_name, commit, ref_type_str):
        """Create RefItem from ref information."""
        if not ref_name and not commit:
            return RefItem('')

        if ref_type_str == 'tag':
            item_ref_type = RefItem.Type.TAG
            shortname = ref_name if ref_name else commit
        elif ref_type_str == 'branch':
            item_ref_type = RefItem.Type.BRANCH
            shortname = ref_name if ref_name else commit
        else:  # commit or None
            item_ref_type = RefItem.Type.COMMIT
            shortname = commit or ref_name

        return RefItem(shortname=shortname, ref_type=item_ref_type, commit=commit)

    def update_all_plugins(self):
        """Update all installed plugins."""
        results = []
        for plugin in self.manager._plugins:
            try:
                result = self.update_plugin(plugin)
                results.append(UpdateAllResult(plugin_id=plugin.plugin_id, success=True, result=result, error=None))
            except Exception as e:
                if isinstance(e, PluginCommitPinnedError):
                    # Commit-pinned plugins are skipped, not failed
                    results.append(UpdateAllResult(plugin_id=plugin.plugin_id, success=True, result=None, error=str(e)))
                else:
                    results.append(
                        UpdateAllResult(plugin_id=plugin.plugin_id, success=False, result=None, error=str(e))
                    )
        return results

    def switch_ref(self, plugin, ref, discard_changes=False):
        """Switch plugin to a different git ref."""
        # Local non-git plugins cannot switch refs
        metadata = self.manager._get_plugin_metadata(plugin.uuid) if plugin.uuid else None
        if is_local_plugin(metadata):
            raise PluginNoSourceError(plugin.plugin_id, 'switch ref')

        self.manager._ensure_plugin_url(plugin, 'switch ref')

        # Convert GitRef to string for GitOperations (which still expects strings)
        ref_str = ref.shortname if isinstance(ref, GitRef) else ref

        def perform_switch():
            # Read these before the checkout: the UUID selects the registry
            # policy and must come from the installed version, not from the
            # unverified one, and a refused switch puts HEAD back.
            uuid, metadata = self.manager._get_plugin_uuid_and_metadata(plugin)
            try:
                old_head = self.manager._with_plugin_repo(plugin.local_path, self._head_target)
            except Exception as e:
                # The switch itself reports a broken repository
                log.debug('Could not read HEAD of %s before switching: %s', plugin.plugin_id, e)
                old_head = None

            old_git_ref, new_git_ref, old_commit, new_commit = GitOperations.switch_ref(
                plugin, ref_str, discard_changes
            )

            # Refuse (and roll back) a switch that violates the signature policy
            self._enforce_signature(
                plugin,
                old_commit,
                new_commit,
                metadata.url if metadata else '',
                uuid,
                tag=new_git_ref.shortname if new_git_ref.ref_type == GitRefType.TAG else None,
                restore_head=old_head,
            )

            # Validate manifest after ref switch
            self.manager._validate_manifest_or_rollback(plugin, old_commit)

            # Update metadata with new ref
            uuid, metadata = self.manager._get_plugin_uuid_and_metadata(plugin)
            if metadata:
                metadata.ref = new_git_ref.shortname
                metadata.commit = new_commit
                metadata.ref_type = new_git_ref.ref_type.value if new_git_ref.ref_type else 'commit'
                self.manager._metadata.save_plugin_metadata(metadata)

            return old_git_ref, new_git_ref, old_commit, new_commit

        return self._with_plugin_state_management(plugin, perform_switch)

    def check_updates(self, skip_fetch=False, include_plugins=None):
        """Check which plugins have updates available without installing."""
        updates = {}
        for plugin in self.manager._plugins:
            if include_plugins is not None and plugin not in include_plugins:
                continue
            metadata = self.manager._metadata.get_plugin_metadata(plugin.uuid) if plugin.uuid else None
            if not self.manager._should_fetch_plugin_refs(plugin, metadata):
                continue

            # Skip blacklisted plugins
            url = metadata.url if metadata else None
            is_blacklisted, _reason = self.manager._registry.is_blacklisted(url, plugin.uuid)
            if is_blacklisted:
                log.debug('Skipping update check for blacklisted plugin %s', plugin.plugin_id)
                continue

            # Resolve redirects and update remote URL before fetching
            if metadata and metadata.url and metadata.uuid:
                current_url, _current_uuid, redirected = self.manager._metadata.check_redirects(
                    metadata.url, metadata.uuid
                )
                if redirected:
                    try:
                        self.manager._with_plugin_repo(
                            plugin.local_path, lambda repo: repo.update_remote_url_if_changed('origin', current_url)
                        )
                    except Exception as e:
                        log.debug('Failed to update remote URL for %s: %s', plugin.plugin_id, e)

            update_check = self._check_single_plugin_update(plugin, metadata, skip_fetch)
            if update_check:
                updates[plugin.plugin_id] = update_check

        return updates

    def _fetch_plugin_refs(self, repo, skip_fetch):
        """Fetch remote refs for plugin repository."""
        if not skip_fetch:
            backend = git_backend()
            callbacks = backend.create_remote_callbacks()
            for remote in repo.get_remotes():
                repo.fetch_remote_with_tags(remote, None, callbacks._callbacks)

    def _detect_installation_type(self, plugin, metadata, repo, current_commit):
        """Detect whether plugin was installed from tag, branch, or commit."""
        is_tag_installation = False
        resolved_ref_info = ""

        if metadata.ref_type == 'tag':
            is_tag_installation = True
            resolved_ref_info = f"tag {metadata.ref}"
        elif metadata.ref_type == 'branch':
            resolved_ref_info = f"branch {metadata.ref}"
        elif metadata.ref_type is None and metadata.ref:
            log.debug_if(
                DebugOpt.PLUGIN_UPDATES,
                "Plugin %s: resolving ref %s to determine installation type",
                plugin.plugin_id,
                metadata.ref,
            )

            for r in repo.list_references():
                if r.ref_type == GitRefType.TAG and metadata.ref in {r.shortname, r.name}:
                    is_tag_installation = True
                    resolved_ref_info = f"tag {metadata.ref}"
                    break

            if not is_tag_installation:
                for r in repo.list_references():
                    if r.ref_type == GitRefType.TAG:
                        try:
                            tag_commit = repo.revparse_to_commit(r.name)
                            if tag_commit.id == current_commit:
                                is_tag_installation = True
                                resolved_ref_info = f"commit {metadata.ref} (resolves to tag {r.shortname})"
                                break
                        except Exception:
                            continue

            if not is_tag_installation:
                resolved_ref_info = f"commit/branch {metadata.ref}"

        if is_tag_installation and not plugin.has_versioning(self.manager._registry, is_tag_installation):
            log.debug(
                "Plugin %s: originally installed from %s, but no versioning support - skipping tag-based updates",
                plugin.plugin_id,
                resolved_ref_info,
            )
            is_tag_installation = False

        return is_tag_installation, resolved_ref_info

    def _check_tag_updates(self, plugin, metadata, repo, current_commit, is_tag_installation, resolved_ref_info, ref):
        """Check for tag-based updates and find current tag."""
        current_is_tag = False
        current_tag = None
        new_ref = None

        if is_tag_installation:
            log.debug_if(
                DebugOpt.PLUGIN_UPDATES,
                "Plugin %s: originally installed from %s, checking if current commit matches any tag",
                plugin.plugin_id,
                resolved_ref_info,
            )
            for r in repo.list_references():
                if r.ref_type == GitRefType.TAG:
                    try:
                        tag_commit = repo.revparse_to_commit(r.name)
                        if tag_commit.id == current_commit:
                            current_is_tag = True
                            current_tag = r.shortname
                            log.debug_if(
                                DebugOpt.PLUGIN_UPDATES,
                                "Plugin %s: found matching tag %s for current commit",
                                plugin.plugin_id,
                                current_tag,
                            )
                            break
                    except Exception as e:
                        log.debug("Failed to check tag %s for commit match: %s", r.name, e)
                        continue
        else:
            log.debug_if(
                DebugOpt.PLUGIN_UPDATES,
                "Plugin %s: originally installed from %s, skipping tag-based updates",
                plugin.plugin_id,
                resolved_ref_info,
            )

        if current_is_tag and current_tag:
            log.debug_if(
                DebugOpt.PLUGIN_UPDATES,
                "Plugin %s is on tag %s, checking for newer tags",
                plugin.plugin_id,
                current_tag,
            )
            source = PluginSourceGit(metadata.url, ref)
            latest_tag = source._find_latest_tag(repo, current_tag)
            if latest_tag and latest_tag != current_tag:
                log.debug("Plugin %s: update available %s → %s", plugin.plugin_id, current_tag, latest_tag)
                new_ref = latest_tag
            else:
                log.debug_if(DebugOpt.PLUGIN_UPDATES, "Plugin %s: no newer tag found, skipping", plugin.plugin_id)

        return current_is_tag, current_tag, new_ref

    def _resolve_ref_to_commit(self, repo, ref):
        """Resolve a git reference to commit ID and date."""
        try:
            git_ref = find_git_ref(repo, f'origin/{ref}')
            if not git_ref:
                git_ref = find_git_ref(repo, ref)

            if git_ref:
                obj = repo.revparse_single(git_ref.name)
            elif not ref.startswith('origin/') and not ref.startswith('refs/'):
                try:
                    obj = repo.revparse_single(f'refs/tags/{ref}')
                except GitReferenceError:
                    try:
                        obj = repo.revparse_single(f'origin/{ref}')
                    except GitReferenceError:
                        obj = repo.revparse_single(ref)
            elif ref.startswith('origin/'):
                obj = repo.revparse_single(ref)
            else:
                obj = repo.revparse_single(ref)

            commit = repo.peel_to_commit(obj)
            return commit.id, repo.get_commit_date(commit.id)
        except GitReferenceError:
            return None, None

    def _create_update_check(
        self,
        plugin,
        current_commit,
        latest_commit,
        latest_commit_date,
        current_is_tag,
        current_tag,
        is_detached,
        old_ref,
        new_ref,
    ):
        """Create UpdateCheck result for plugin update."""
        if current_is_tag and current_tag:
            display_old_ref = current_tag
        elif is_detached:
            display_old_ref = short_commit_id(current_commit)
        else:
            display_old_ref = old_ref

        if new_ref:
            display_new_ref = new_ref
            new_ref_type = 'tag'
        elif is_detached:
            display_new_ref = short_commit_id(latest_commit)
            new_ref_type = 'commit'
        else:
            display_new_ref = None
            new_ref_type = 'branch'

        return UpdateCheck(
            plugin_id=plugin.plugin_id,
            old_commit=current_commit,
            new_commit=latest_commit,
            commit_date=latest_commit_date,
            old_ref=display_old_ref,
            new_ref=display_new_ref,
            new_ref_type=new_ref_type,
        )

    def _check_single_plugin_update(self, plugin, metadata, skip_fetch):
        """Check update status for a single plugin."""
        try:

            def analyze_update(repo):
                current_commit = repo.get_head_target()

                self._fetch_plugin_refs(repo, skip_fetch)

                old_ref, is_detached = self.manager._get_current_ref_for_updates(repo, metadata)
                ref = old_ref

                is_tag_installation, resolved_ref_info = self._detect_installation_type(
                    plugin, metadata, repo, current_commit
                )

                if self.manager._is_commit_pin(metadata):
                    log.debug("Plugin %s: pinned to commit %s - skipping updates", plugin.plugin_id, metadata.ref)
                    return None

                current_is_tag, current_tag, new_ref = self._check_tag_updates(
                    plugin, metadata, repo, current_commit, is_tag_installation, resolved_ref_info, ref
                )
                if new_ref:
                    ref = new_ref
                elif current_is_tag and not new_ref:
                    return None

                latest_commit, latest_commit_date = self._resolve_ref_to_commit(repo, ref)
                if not latest_commit:
                    return None

                if current_commit != latest_commit:
                    return self._create_update_check(
                        plugin,
                        current_commit,
                        latest_commit,
                        latest_commit_date,
                        current_is_tag,
                        current_tag,
                        is_detached,
                        old_ref,
                        new_ref,
                    )

                return None

            return self.manager._with_plugin_repo(plugin.local_path, analyze_update)
        except KeyError:
            return None
        except Exception as e:
            log.warning("Failed to check updates for plugin %s: %s", plugin.plugin_id, e, exc_info=True)
            return None
