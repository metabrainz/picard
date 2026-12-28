# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
# Copyright (C) 2026 Philipp Wolfer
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
import shutil
import tempfile
from unittest.mock import (
    Mock,
    patch,
)

from test.picardtestcase import PicardTestCase
from test.plugins3.helpers import (
    MockPluginTagger,
    backend_add_and_commit,
    backend_create_tag,
    backend_set_detached_head,
    create_git_repo_with_backend,
    skip_if_no_git_backend,
)

from picard.git.factory import git_backend
from picard.plugin3.manager import PluginManager
from picard.plugin3.manager.errors import (
    PluginCommitPinnedError,
    PluginSignatureError,
)
from picard.plugin3.manager.update import (
    PluginUpdater,
    UpdateCheck,
)
from picard.plugin3.plugin import (
    Plugin,
    PluginSourceGit,
    PluginState,
)
from picard.plugin3.plugin_metadata import PluginMetadata
from picard.plugin3.ref_item import RefItem


MANIFEST_TOML = """\
uuid = "test-uuid-1234"
name = "Test Plugin"
authors = ["Test"]
description = "Test"
api = ["3.0"]
license = "GPL-2.0-or-later"
license_url = "https://www.gnu.org/licenses/gpl-2.0.html"
version = "{version}"
"""


PLUGIN_UUID = '8a2f4b6c-1d3e-4f5a-9b7c-0e1d2c3b4a59'


def _create_plugin_repo(tmpdir, version="1.0.0", plugin_id="test-plugin"):
    """Create a git repo with a valid MANIFEST.toml and return (repo_path, commit_id).

    The repo is created at tmpdir/plugin_id so that Plugin(tmpdir, plugin_id)
    will have local_path pointing to the repo.
    """
    repo_path = Path(tmpdir) / plugin_id
    commit_id = create_git_repo_with_backend(
        repo_path,
        {
            "MANIFEST.toml": MANIFEST_TOML.format(version=version),
            "__init__.py": "",
        },
    )
    return repo_path, commit_id


def _create_updater():
    """Create a PluginUpdater with a real PluginManager."""
    manager = PluginManager(MockPluginTagger())
    return PluginUpdater(manager)


class TestCreateRefItem(PicardTestCase):
    """Test PluginUpdater._create_ref_item()."""

    def setUp(self):
        super().setUp()
        self.updater = _create_updater()

    def test_empty_ref_and_commit(self):
        item = self.updater._create_ref_item(None, None, None)
        self.assertEqual(item.shortname, '')

    def test_tag_ref(self):
        item = self.updater._create_ref_item('v1.0', 'abc123', 'tag')
        self.assertEqual(item.shortname, 'v1.0')
        self.assertEqual(item.ref_type, RefItem.Type.TAG)
        self.assertEqual(item.commit, 'abc123')

    def test_branch_ref(self):
        item = self.updater._create_ref_item('main', 'abc123', 'branch')
        self.assertEqual(item.shortname, 'main')
        self.assertEqual(item.ref_type, RefItem.Type.BRANCH)

    def test_commit_ref(self):
        item = self.updater._create_ref_item(None, 'abc123', 'commit')
        self.assertEqual(item.shortname, 'abc123')
        self.assertEqual(item.ref_type, RefItem.Type.COMMIT)

    def test_none_type_defaults_to_commit(self):
        item = self.updater._create_ref_item('some-ref', 'abc123', None)
        self.assertEqual(item.ref_type, RefItem.Type.COMMIT)
        self.assertEqual(item.shortname, 'abc123')


class TestUpdateAllPlugins(PicardTestCase):
    """Test PluginUpdater.update_all_plugins()."""

    def setUp(self):
        super().setUp()
        self.updater = _create_updater()

    def test_empty_plugin_list(self):
        self.updater.manager._plugins = []
        results = self.updater.update_all_plugins()
        self.assertEqual(results, [])

    def test_commit_pinned_skipped_as_success(self):
        """Commit-pinned plugins should be reported as success with error message."""
        self.updater.update_plugin = Mock(side_effect=PluginCommitPinnedError('test', 'abc123'))
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'
        self.updater.manager._plugins = [plugin]

        results = self.updater.update_all_plugins()

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].success)
        self.assertIsNone(results[0].result)
        self.assertIn('abc123', results[0].error)

    def test_other_error_reported_as_failure(self):
        self.updater.update_plugin = Mock(side_effect=RuntimeError('network error'))
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'
        self.updater.manager._plugins = [plugin]

        results = self.updater.update_all_plugins()

        self.assertEqual(len(results), 1)
        self.assertFalse(results[0].success)
        self.assertIn('network error', results[0].error)

    def test_successful_update(self):
        mock_result = Mock()
        self.updater.update_plugin = Mock(return_value=mock_result)
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'
        self.updater.manager._plugins = [plugin]

        results = self.updater.update_all_plugins()

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].success)
        self.assertEqual(results[0].result, mock_result)
        self.assertIsNone(results[0].error)


class TestCheckCommitPinned(PicardTestCase):
    """Test PluginUpdater._check_commit_pinned()."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):

        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def test_tag_ref_not_pinned(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(name='test-plugin', url='', ref='v1.0', commit=commit_id, uuid='test-uuid')

        # check_ref_type('v1.0') should find the tag and return 'tag'
        result = self.updater._check_commit_pinned(plugin, metadata)
        self.assertEqual(result, 'tag')

    def test_commit_ref_raises(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        # Metadata ref is a commit hash — check_ref_type resolves it as 'commit'
        metadata = PluginMetadata(name='test-plugin', url='', ref=commit_id, commit=commit_id, uuid='test-uuid')

        with self.assertRaises(PluginCommitPinnedError):
            self.updater._check_commit_pinned(plugin, metadata)

    def test_no_metadata_detached_head_raises(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_set_detached_head(repo_path, commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        # No metadata ref — falls through to check HEAD state
        metadata = PluginMetadata(name='test-plugin', url='', ref='', commit=commit_id, uuid='test-uuid')

        with self.assertRaises(PluginCommitPinnedError):
            self.updater._check_commit_pinned(plugin, metadata)


class TestDetectInstallationType(PicardTestCase):
    """Test PluginUpdater._detect_installation_type()."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):

        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def _detect(self, plugin, metadata, repo_path, commit_id):
        """Run _detect_installation_type within a repo context."""

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            return self.updater._detect_installation_type(plugin, metadata, repo, commit_id)

    def test_explicit_tag_ref_type(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='v1.0',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='tag',
        )

        # Mock has_versioning to return True
        with patch.object(Plugin, 'has_versioning', return_value=True):
            is_tag, info = self._detect(plugin, metadata, repo_path, commit_id)

        self.assertTrue(is_tag)
        self.assertIn('tag', info)

    def test_explicit_branch_ref_type(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='main',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='branch',
        )

        is_tag, info = self._detect(plugin, metadata, repo_path, commit_id)

        self.assertFalse(is_tag)
        self.assertIn('branch', info)

    def test_unknown_ref_type_resolves_tag(self):
        """When ref_type is None but ref matches a tag, detect as tag."""
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='v1.0',
            commit=commit_id,
            uuid='test-uuid',
            ref_type=None,
        )

        with patch.object(Plugin, 'has_versioning', return_value=True):
            is_tag, info = self._detect(plugin, metadata, repo_path, commit_id)

        self.assertTrue(is_tag)
        self.assertIn('tag', info)

    def test_unknown_ref_type_commit_resolves_to_tag(self):
        """When ref_type is None and ref is a commit that matches a tag."""
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref=commit_id,
            commit=commit_id,
            uuid='test-uuid',
            ref_type=None,
        )

        with patch.object(Plugin, 'has_versioning', return_value=True):
            is_tag, info = self._detect(plugin, metadata, repo_path, commit_id)

        self.assertTrue(is_tag)
        self.assertIn('tag', info)

    def test_tag_without_versioning_falls_back(self):
        """Tag installation without versioning support should not be treated as tag."""
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='v1.0',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='tag',
        )

        with patch.object(Plugin, 'has_versioning', return_value=False):
            is_tag, info = self._detect(plugin, metadata, repo_path, commit_id)

        self.assertFalse(is_tag)


class TestCheckTagUpdates(PicardTestCase):
    """Test PluginUpdater._check_tag_updates()."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):

        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def test_non_tag_installation_skips(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(name='test-plugin', url='', ref='main', commit=commit_id, uuid='test-uuid')

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            current_is_tag, current_tag, new_ref = self.updater._check_tag_updates(
                plugin,
                metadata,
                repo,
                commit_id,
                is_tag_installation=False,
                resolved_ref_info="branch main",
                ref='main',
            )

        self.assertFalse(current_is_tag)
        self.assertIsNone(current_tag)
        self.assertIsNone(new_ref)

    def test_tag_installation_finds_current_tag(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(name='test-plugin', url='', ref='v1.0', commit=commit_id, uuid='test-uuid')

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            current_is_tag, current_tag, new_ref = self.updater._check_tag_updates(
                plugin,
                metadata,
                repo,
                commit_id,
                is_tag_installation=True,
                resolved_ref_info="tag v1.0",
                ref='v1.0',
            )

        self.assertTrue(current_is_tag)
        self.assertEqual(current_tag, 'v1.0')
        # No newer tag, so new_ref should be None
        self.assertIsNone(new_ref)

    def test_tag_installation_finds_newer_tag(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir, version="1.0.0")
        backend_create_tag(repo_path, 'v1.0.0', commit_id)

        # Add a new commit with v2.0.0
        (repo_path / "MANIFEST.toml").write_text(MANIFEST_TOML.format(version="2.0.0"))
        commit2 = backend_add_and_commit(repo_path, "v2.0.0")
        backend_create_tag(repo_path, 'v2.0.0', commit2)

        # Go back to v1.0.0
        backend_set_detached_head(repo_path, commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        metadata = PluginMetadata(name='test-plugin', url='', ref='v1.0.0', commit=commit_id, uuid='test-uuid')

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            current_is_tag, current_tag, new_ref = self.updater._check_tag_updates(
                plugin,
                metadata,
                repo,
                commit_id,
                is_tag_installation=True,
                resolved_ref_info="tag v1.0.0",
                ref='v1.0.0',
            )

        self.assertTrue(current_is_tag)
        self.assertEqual(current_tag, 'v1.0.0')
        self.assertEqual(new_ref, 'v2.0.0')


class TestResolveRefToCommit(PicardTestCase):
    """Test PluginUpdater._resolve_ref_to_commit()."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):

        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def test_resolve_branch(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            resolved_commit, commit_date = self.updater._resolve_ref_to_commit(repo, 'main')

        self.assertEqual(resolved_commit, commit_id)
        self.assertIsNotNone(commit_date)

    def test_resolve_tag(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)
        backend_create_tag(repo_path, 'v1.0', commit_id)

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            resolved_commit, commit_date = self.updater._resolve_ref_to_commit(repo, 'v1.0')

        self.assertEqual(resolved_commit, commit_id)

    def test_resolve_nonexistent_ref(self):
        repo_path, _ = _create_plugin_repo(self.tmpdir)

        backend = git_backend()
        with backend.create_repository(repo_path) as repo:
            resolved_commit, commit_date = self.updater._resolve_ref_to_commit(repo, 'nonexistent')

        self.assertIsNone(resolved_commit)
        self.assertIsNone(commit_date)


class TestCreateUpdateCheck(PicardTestCase):
    """Test PluginUpdater._create_update_check()."""

    def setUp(self):
        super().setUp()
        self.updater = _create_updater()

    def test_tag_based_update(self):
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'

        result = self.updater._create_update_check(
            plugin,
            current_commit='aaa',
            latest_commit='bbb',
            latest_commit_date=1234567890,
            current_is_tag=True,
            current_tag='v1.0',
            is_detached=False,
            old_ref='v1.0',
            new_ref='v2.0',
        )

        self.assertIsInstance(result, UpdateCheck)
        self.assertEqual(result.old_ref, 'v1.0')
        self.assertEqual(result.new_ref, 'v2.0')
        self.assertEqual(result.new_ref_type, 'tag')
        self.assertEqual(result.old_commit, 'aaa')
        self.assertEqual(result.new_commit, 'bbb')

    def test_detached_head_uses_short_commit(self):
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'

        result = self.updater._create_update_check(
            plugin,
            current_commit='aabbccdd11223344',
            latest_commit='eeff0011',
            latest_commit_date=1234567890,
            current_is_tag=False,
            current_tag=None,
            is_detached=True,
            old_ref='main',
            new_ref=None,
        )

        # Detached head should show short commit IDs
        self.assertEqual(result.old_ref, 'aabbccd')
        self.assertEqual(result.new_ref_type, 'commit')

    def test_branch_based_update(self):
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'

        result = self.updater._create_update_check(
            plugin,
            current_commit='aaa',
            latest_commit='bbb',
            latest_commit_date=1234567890,
            current_is_tag=False,
            current_tag=None,
            is_detached=False,
            old_ref='main',
            new_ref=None,
        )

        self.assertEqual(result.old_ref, 'main')
        self.assertIsNone(result.new_ref)
        self.assertEqual(result.new_ref_type, 'branch')


class TestFormatUpdateVersion(PicardTestCase):
    """Test PluginListWidget._format_update_version() logic."""

    def _format(self, update):
        """Call the formatting logic directly without instantiating the widget."""
        from picard.ui.widgets.pluginlistwidget import PluginListWidget

        return PluginListWidget._format_update_version(update)

    def test_tag_update(self):
        update = UpdateCheck(
            plugin_id='test',
            old_commit='aaa',
            new_commit='bbb1234',
            commit_date=0,
            old_ref='v1.0',
            new_ref='v2.0',
            new_ref_type='tag',
        )
        result = self._format(update)
        self.assertIn('v2.0', result)

    def test_commit_update(self):
        update = UpdateCheck(
            plugin_id='test',
            old_commit='aaa1234',
            new_commit='bbb1234',
            commit_date=0,
            old_ref='aaa1234',
            new_ref='bbb1234',
            new_ref_type='commit',
        )
        result = self._format(update)
        self.assertIn('bbb1234', result)

    def test_branch_update_no_new_ref(self):
        update = UpdateCheck(
            plugin_id='test',
            old_commit='aaa',
            new_commit='bbb1234',
            commit_date=0,
            old_ref='main',
            new_ref=None,
            new_ref_type='branch',
        )
        result = self._format(update)
        # Falls back to new_commit
        self.assertIn('bbb1234', result)

    def test_no_ref_no_commit(self):
        update = UpdateCheck(
            plugin_id='test',
            old_commit='aaa',
            new_commit='',
            commit_date=0,
            old_ref='main',
            new_ref=None,
            new_ref_type='branch',
        )
        result = self._format(update)
        self.assertEqual(result, 'Available')

    def test_legacy_update_check_without_new_ref_type(self):
        """Test backward compat with persisted UpdateCheck missing new_ref_type."""
        update = UpdateCheck(
            plugin_id='test',
            old_commit='aaa',
            new_commit='bbb1234',
            commit_date=0,
            old_ref='main',
            new_ref='v2.0',
        )
        self.assertIsNone(update.new_ref_type)
        result = self._format(update)
        # Falls through to BRANCH type since new_ref_type is None
        self.assertIn('v2.0', result)


class TestCheckSinglePluginUpdate(PicardTestCase):
    """Test PluginUpdater._check_single_plugin_update()."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):

        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def test_no_update_when_up_to_date(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        plugin._uuid = 'test-uuid'
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='main',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='branch',
        )

        result = self.updater._check_single_plugin_update(plugin, metadata, skip_fetch=True)
        self.assertIsNone(result)

    def test_update_available_on_branch(self):
        """Test that an update is detected when HEAD is behind the tracked ref."""
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        # Create a new commit on main
        (repo_path / "MANIFEST.toml").write_text(MANIFEST_TOML.format(version="2.0.0"))
        commit2 = backend_add_and_commit(repo_path, "Update")

        # Detach HEAD at the old commit to simulate "behind main"
        backend_set_detached_head(repo_path, commit_id)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        plugin._uuid = 'test-uuid'
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='main',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='branch',
        )

        result = self.updater._check_single_plugin_update(plugin, metadata, skip_fetch=True)
        self.assertIsNotNone(result)
        self.assertEqual(result.old_commit, commit_id)
        self.assertEqual(result.new_commit, commit2)

        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='main',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='branch',
        )

        result = self.updater._check_single_plugin_update(plugin, metadata, skip_fetch=True)
        self.assertIsNotNone(result)
        self.assertEqual(result.old_commit, commit_id)

    def test_commit_pinned_returns_none(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        plugin._uuid = 'test-uuid'
        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref=commit_id,
            commit=commit_id,
            uuid='test-uuid',
            ref_type='commit',
        )

        result = self.updater._check_single_plugin_update(plugin, metadata, skip_fetch=True)
        self.assertIsNone(result)

    def test_exception_returns_none(self):
        """Errors during update check should be caught and return None."""
        plugin = Mock()
        plugin.plugin_id = 'test-plugin'
        plugin.uuid = 'test-uuid'
        plugin.local_path = Path('/nonexistent/path')

        metadata = PluginMetadata(
            name='test-plugin',
            url='',
            ref='main',
            commit='abc',
            uuid='test-uuid',
            ref_type='branch',
        )

        result = self.updater._check_single_plugin_update(plugin, metadata, skip_fetch=True)
        self.assertIsNone(result)


class TestCheckUpdates(PicardTestCase):
    """Test PluginUpdater.check_updates()."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):

        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def test_empty_plugin_list(self):
        self.updater.manager._plugins = []
        updates = self.updater.check_updates(skip_fetch=True)
        self.assertEqual(updates, {})

    def test_skips_plugins_without_uuid(self):
        plugin = Mock()
        plugin.uuid = None
        self.updater.manager._plugins = [plugin]

        updates = self.updater.check_updates(skip_fetch=True)
        self.assertEqual(updates, {})

    def test_skips_blacklisted_plugins(self):
        repo_path, commit_id = _create_plugin_repo(self.tmpdir)

        plugin = Plugin(repo_path.parent, 'test-plugin')
        plugin._uuid = 'test-uuid'
        self.updater.manager._plugins = [plugin]

        metadata = PluginMetadata(
            name='test-plugin',
            url='https://example.com/plugin.git',
            ref='main',
            commit=commit_id,
            uuid='test-uuid',
            ref_type='branch',
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._registry.is_blacklisted = Mock(return_value=(True, 'security'))

        updates = self.updater.check_updates(skip_fetch=True)
        self.assertEqual(updates, {})

    def test_include_plugins_filter(self):
        plugin1 = Mock()
        plugin1.uuid = 'uuid1'
        plugin1.plugin_id = 'plugin1'
        plugin2 = Mock()
        plugin2.uuid = 'uuid2'
        plugin2.plugin_id = 'plugin2'
        self.updater.manager._plugins = [plugin1, plugin2]

        # Only include plugin1
        self.updater._check_single_plugin_update = Mock(return_value=None)
        self.updater.check_updates(skip_fetch=True, include_plugins=[plugin1])

        # plugin2 should not have been checked
        calls = self.updater._check_single_plugin_update.call_args_list
        plugin_ids = [c[0][0].plugin_id for c in calls]
        self.assertNotIn('plugin2', plugin_ids)


class TestUpdateSignatureEnforcement(PicardTestCase):
    """Updates and ref switches must not leave unverified code in place."""

    def setUp(self):
        super().setUp()
        skip_if_no_git_backend()
        self.updater = _create_updater()
        self.tmpdir = tempfile.mkdtemp()
        self.repo_path = Path(self.tmpdir) / 'test-plugin'
        manifest = MANIFEST_TOML.format(version='1.0.0').replace('test-uuid-1234', PLUGIN_UUID)
        self.old_commit = create_git_repo_with_backend(self.repo_path, {'MANIFEST.toml': manifest, '__init__.py': ''})
        (self.repo_path / 'new_file.py').write_text('# new version\n')
        self.new_commit = backend_add_and_commit(self.repo_path, 'Second commit')
        self.plugin = Plugin(self.repo_path.parent, 'test-plugin')
        self.updater.manager._plugins = [self.plugin]

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def _head(self):
        with git_backend().create_repository(self.repo_path) as repo:
            return str(repo.get_head_target())

    def test_enforce_passes_args_to_verifier(self):
        self.updater.manager._verify_signature = Mock()
        self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'uuid-1')
        self.updater.manager._verify_signature.assert_called_once_with(
            self.repo_path, self.new_commit, 'https://x/p.git', 'uuid-1', tag=None
        )

    def test_enforce_rolls_back_on_signature_error(self):
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'no_match'))
        with self.assertRaises(PluginSignatureError):
            self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')
        self.assertEqual(self._head(), self.old_commit)

    def test_enforce_keeps_new_commit_when_verified(self):
        self.updater.manager._verify_signature = Mock()
        self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')
        self.assertEqual(self._head(), self.new_commit)

    def test_enforce_removes_plugin_when_rollback_fails(self):
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'unsigned'))
        self.updater.manager._rollback_plugin_to_commit = Mock(side_effect=RuntimeError('boom'))
        with self.assertRaises(PluginSignatureError):
            self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')
        # Unverified code must not stay on disk or in the plugin list
        self.assertFalse(self.repo_path.exists())
        self.assertNotIn(self.plugin, self.updater.manager._plugins)

    def test_enforce_reports_whether_plugin_was_removed(self):
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'unsigned'))
        with self.assertRaises(PluginSignatureError) as ctx:
            self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')
        self.assertFalse(ctx.exception.plugin_removed)

        self.updater.manager._rollback_plugin_to_commit = Mock(side_effect=RuntimeError('boom'))
        with self.assertRaises(PluginSignatureError) as ctx:
            self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')
        self.assertTrue(ctx.exception.plugin_removed)

    def test_removed_plugin_is_not_reenabled(self):
        # The rollback fails and so does the removal (e.g. a locked file on
        # Windows): the refused code is still on disk and must not be loaded.
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'no_match'))
        self.updater.manager._rollback_plugin_to_commit = Mock(side_effect=RuntimeError('boom'))
        self.updater.manager._safe_remove_directory = Mock()
        self.updater.manager.disable_plugin = Mock()
        self.updater.manager.enable_plugin = Mock()
        self.plugin.state = PluginState.ENABLED

        def operation():
            self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')

        with self.assertRaises(PluginSignatureError):
            self.updater._with_plugin_state_management(self.plugin, operation)
        self.assertTrue(self.repo_path.exists())
        self.updater.manager.enable_plugin.assert_not_called()

    def test_kept_plugin_is_reenabled(self):
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'no_match'))
        self.updater.manager.disable_plugin = Mock()
        self.updater.manager.enable_plugin = Mock()
        self.plugin.state = PluginState.ENABLED

        def operation():
            self.updater._enforce_signature(self.plugin, self.old_commit, self.new_commit, 'https://x/p.git', 'u')

        with self.assertRaises(PluginSignatureError):
            self.updater._with_plugin_state_management(self.plugin, operation)
        # The previous version was restored, so it is loaded again
        self.updater.manager.enable_plugin.assert_called_once_with(self.plugin)

    def test_update_plugin_rolls_back_unverified_update(self):
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref='main', commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._registry.is_blacklisted = Mock(return_value=(False, None))
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'no_match'))
        self.plugin.read_manifest()

        with (
            patch.object(PluginUpdater, '_check_dirty_working_dir'),
            patch.object(PluginUpdater, '_check_commit_pinned', return_value='branch'),
            patch.object(PluginSourceGit, 'update', return_value=(self.old_commit, self.new_commit)),
        ):
            # Simulate the checkout of the new commit done by source.update()
            with git_backend().create_repository(self.repo_path) as repo:
                repo.reset_hard(self.new_commit)
            with self.assertRaises(PluginSignatureError):
                self.updater.update_plugin(self.plugin)

        self.assertEqual(self._head(), self.old_commit)
        self.assertEqual(self.updater.manager._metadata.get_plugin_metadata(PLUGIN_UUID).commit, self.old_commit)

    def test_update_on_latest_tag_verifies_the_tag(self):
        # Already on the latest tag: no newer tag is found, but the plugin
        # still follows a tag, so the tag's signature is the one to check.
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref='v1.0', commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._registry.is_blacklisted = Mock(return_value=(False, None))
        self.updater.manager._verify_signature = Mock()
        self.plugin.read_manifest()

        with (
            patch.object(PluginUpdater, '_check_dirty_working_dir'),
            patch.object(PluginUpdater, '_check_commit_pinned', return_value='tag'),
            patch.object(Plugin, 'has_versioning', return_value=False),
            patch.object(PluginSourceGit, 'update', return_value=(self.old_commit, self.new_commit)),
        ):
            with git_backend().create_repository(self.repo_path) as repo:
                repo.reset_hard(self.new_commit)
            self.updater.update_plugin(self.plugin)

        self.assertEqual(self.updater.manager._verify_signature.call_args.kwargs['tag'], 'v1.0')

    def test_update_on_branch_verifies_the_commit(self):
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref='main', commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._registry.is_blacklisted = Mock(return_value=(False, None))
        self.updater.manager._verify_signature = Mock()
        self.plugin.read_manifest()

        with (
            patch.object(PluginUpdater, '_check_dirty_working_dir'),
            patch.object(PluginUpdater, '_check_commit_pinned', return_value='branch'),
            patch.object(PluginSourceGit, 'update', return_value=(self.old_commit, self.new_commit)),
        ):
            with git_backend().create_repository(self.repo_path) as repo:
                repo.reset_hard(self.new_commit)
            self.updater.update_plugin(self.plugin)

        self.assertIsNone(self.updater.manager._verify_signature.call_args.kwargs['tag'])

    def _branch_target(self, name):
        with git_backend().create_repository(self.repo_path) as repo:
            return str(repo.revparse_to_commit(f'refs/heads/{name}').id)

    def _head_name(self):
        with git_backend().create_repository(self.repo_path) as repo:
            return None if repo.is_head_detached() else repo.get_head_name()

    def test_refused_switch_restores_previous_branch(self):
        # On branch 'stable' (old commit), switching to the default branch
        # (new, unsigned commit) is refused: HEAD must be back on 'stable',
        # and the default branch must not be moved by the rollback.
        backend = git_backend()
        with backend.create_repository(self.repo_path) as repo:
            default_branch = repo.get_head_name()
            backend.create_branch(repo, 'stable', self.old_commit)
            repo.set_head('refs/heads/stable')
            repo.reset_hard(self.old_commit)
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref='stable', commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'unsigned'))
        self.plugin.read_manifest()

        def fake_switch(plugin, ref, discard_changes):
            with git_backend().create_repository(self.repo_path) as repo:
                repo.set_head(default_branch)
                repo.reset_hard(self.new_commit)
            return Mock(), Mock(ref_type=None), self.old_commit, self.new_commit

        with patch('picard.plugin3.manager.update.GitOperations.switch_ref', side_effect=fake_switch):
            with self.assertRaises(PluginSignatureError):
                self.updater.switch_ref(self.plugin, 'main')

        self.assertEqual(self._head_name(), 'refs/heads/stable')
        self.assertEqual(self._head(), self.old_commit)
        self.assertEqual(self._branch_target(default_branch.removeprefix('refs/heads/')), self.new_commit)

    def test_refused_switch_restores_detached_head(self):
        with git_backend().create_repository(self.repo_path) as repo:
            default_branch = repo.get_head_name()
            repo.set_head(self.old_commit)
            repo.reset_hard(self.old_commit)
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref=self.old_commit, commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'unsigned'))
        self.plugin.read_manifest()

        def fake_switch(plugin, ref, discard_changes):
            with git_backend().create_repository(self.repo_path) as repo:
                repo.set_head(default_branch)
                repo.reset_hard(self.new_commit)
            return Mock(), Mock(ref_type=None), self.old_commit, self.new_commit

        with patch('picard.plugin3.manager.update.GitOperations.switch_ref', side_effect=fake_switch):
            with self.assertRaises(PluginSignatureError):
                self.updater.switch_ref(self.plugin, 'main')

        self.assertIsNone(self._head_name())
        self.assertEqual(self._head(), self.old_commit)
        self.assertEqual(self._branch_target(default_branch.removeprefix('refs/heads/')), self.new_commit)

    def test_switch_reads_uuid_before_checkout(self):
        # The UUID selects the registry policy as a fallback: it must come from
        # the installed version, not from the unverified one just checked out.
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref='main', commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'unsigned'))
        with git_backend().create_repository(self.repo_path) as repo:
            repo.reset_hard(self.old_commit)
        self.plugin.read_manifest()
        heads_when_read = []
        real_get = self.updater.manager._get_plugin_uuid_and_metadata

        def recording_get(plugin):
            heads_when_read.append(self._head())
            return real_get(plugin)

        def fake_switch(plugin, ref, discard_changes):
            with git_backend().create_repository(self.repo_path) as repo:
                repo.reset_hard(self.new_commit)
            return Mock(), Mock(ref_type=None), self.old_commit, self.new_commit

        with (
            patch.object(self.updater.manager, '_get_plugin_uuid_and_metadata', side_effect=recording_get),
            patch('picard.plugin3.manager.update.GitOperations.switch_ref', side_effect=fake_switch),
        ):
            with self.assertRaises(PluginSignatureError):
                self.updater.switch_ref(self.plugin, 'other')

        self.assertTrue(heads_when_read)
        self.assertEqual(heads_when_read[0], self.old_commit)
        self.assertEqual(self.updater.manager._verify_signature.call_args.args[3], PLUGIN_UUID)

    def test_switch_ref_rolls_back_unverified_switch(self):
        metadata = PluginMetadata(
            name='test-plugin', url='https://x/p.git', ref='main', commit=self.old_commit, uuid=PLUGIN_UUID
        )
        self.updater.manager._metadata.save_plugin_metadata(metadata)
        self.updater.manager._verify_signature = Mock(side_effect=PluginSignatureError('https://x/p.git', 'unsigned'))
        self.plugin.read_manifest()

        def fake_switch(plugin, ref, discard_changes):
            with git_backend().create_repository(self.repo_path) as repo:
                repo.reset_hard(self.new_commit)
            return Mock(), Mock(), self.old_commit, self.new_commit

        with patch('picard.plugin3.manager.update.GitOperations.switch_ref', side_effect=fake_switch):
            with self.assertRaises(PluginSignatureError):
                self.updater.switch_ref(self.plugin, 'other')

        self.assertEqual(self._head(), self.old_commit)
        self.assertEqual(self.updater.manager._metadata.get_plugin_metadata(PLUGIN_UUID).commit, self.old_commit)
