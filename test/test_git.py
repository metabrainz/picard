# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Philipp Wolfer, Laurent Monin
# Copyright (C) 2025-2026 Laurent Monin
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


import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import (
    Mock,
    patch,
)

from test.plugins3.helpers import skip_if_no_git_backend

from picard.git.backend import (
    GitBackend,
    GitObject,
    GitObjectType,
    GitRef,
    GitRefType,
    GitRepository,
    GitResetMode,
    GitStatusFlag,
)
from picard.git.backends import pygit2 as pygit2_backend
from picard.git.factory import git_backend


class MockGitRepository(GitRepository):
    """Mock implementation for testing"""

    def __init__(self):
        self.status_result = {}
        self.head_target = "abc123"
        self.head_detached = False
        self.head_shorthand = "main"
        self.head_name = "refs/heads/main"
        self.references = {}

    def get_status(self):
        return self.status_result

    def get_head_target(self):
        return self.head_target

    def is_head_detached(self):
        return self.head_detached

    def get_head_shorthand(self):
        return self.head_shorthand

    def get_head_name(self):
        return self.head_name

    def revparse_single(self, ref):
        return GitObject("abc123", GitObjectType.COMMIT)

    def peel_to_commit(self, obj):
        return obj

    def reset(self, commit_id, mode):
        pass

    def checkout_tree(self, obj):
        pass

    def set_head(self, target):
        pass

    def list_references(self):
        return [
            GitRef("refs/heads/main", "abc123", GitRefType.BRANCH, is_remote=False),
            GitRef("refs/tags/v1.0", "def456", GitRefType.TAG, is_remote=False),
        ]

    def get_remotes(self):
        return {}

    def get_remote(self, name):
        return Mock()

    def create_remote(self, name, url):
        return Mock()

    def set_remote_url(self, name, url):
        pass

    def local_branches(self):
        return ['main']

    def create_tracking_branch(self, name, commit_id, upstream):
        pass

    def get_commit_date(self, commit_id):
        return 1234567890  # Mock timestamp

    def get_commit_author(self, commit_id):
        return ('Test Author', 'test@example.com')  # Mock author

    def get_signature(self, rev):
        return None  # Mock: unsigned

    def fetch_remote(self, remote, refspec=None, callbacks=None):
        pass

    def fetch_remote_with_tags(self, remote, refspec=None, callbacks=None):
        pass

    def fetch_tag(self, remote, name, callbacks=None):
        return False

    def free(self):
        pass


class MockGitBackend(GitBackend):
    """Mock backend for testing"""

    def __init__(self):
        self.repo = MockGitRepository()

    def create_repository(self, path):
        return self.repo

    def init_repository(self, path, bare=False):
        return self.repo

    def clone_repository(self, url, path, **options):
        return self.repo

    def fetch_remote_refs(self, url, **options):
        # Return different refs to test repo_path usage
        repo_path = options.get('repo_path')
        if repo_path:
            return [
                GitRef("refs/heads/main", "abc123", GitRefType.BRANCH, is_remote=True),
                GitRef("refs/tags/v1.0", "def456", GitRefType.TAG, is_remote=True, is_annotated=True),
            ]
        return [
            GitRef("refs/heads/main", "abc123", GitRefType.BRANCH, is_remote=True),
            GitRef("refs/tags/v1.0", "def456", GitRefType.TAG, is_remote=True, is_annotated=False),
        ]

    def create_remote_callbacks(self):
        return Mock()

    def get_remote(self, name):
        return Mock()

    def get_config_value(self, key, default=''):
        return default

    def create_commit(self, repo, message, author_name="Test", author_email="test@example.com"):
        return "abc123"

    def create_tag(self, repo, tag_name, commit_id, message="", author_name="Test", author_email="test@example.com"):
        pass

    def create_branch(self, repo, branch_name, commit_id):
        pass

    def add_and_commit_files(self, repo, message, author_name="Test", author_email="test@example.com"):
        return "abc123"

    def create_reference(self, repo, ref_name, commit_id):
        pass

    def set_head_detached(self, repo, commit_id):
        pass


class TestGitBackend(unittest.TestCase):
    def test_git_status_flags(self):
        """Test git status flag enumeration"""
        self.assertEqual(GitStatusFlag.CURRENT.value, 0)
        self.assertEqual(GitStatusFlag.IGNORED.value, 1)
        self.assertEqual(GitStatusFlag.MODIFIED.value, 2)

    def test_git_object_types(self):
        """Test git object type enumeration"""
        self.assertEqual(GitObjectType.COMMIT.value, "commit")
        self.assertEqual(GitObjectType.TAG.value, "tag")

    def test_git_ref_creation(self):
        """Test GitRef object creation"""
        ref = GitRef("main", "abc123")
        self.assertEqual(ref.name, "main")
        self.assertEqual(ref.target, "abc123")

    def test_fetch_remote_refs_real_repo(self):
        """Test fetch_remote_refs with a local repository to ensure refs have proper targets"""
        import tempfile

        skip_if_no_git_backend()

        backend = git_backend()

        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a local git repository with tags
            repo_path = Path(tmpdir) / "test-repo"
            from test.plugins3.helpers import backend_create_tag, create_git_repo_with_backend

            # Create repo with initial commit
            commit_id = create_git_repo_with_backend(
                repo_path, {'README.md': '# Test Repository', 'file.txt': 'test content'}
            )

            # Create some version tags
            backend_create_tag(repo_path, 'v1.0.0', commit_id, 'Version 1.0.0')
            backend_create_tag(repo_path, 'v1.0.1', commit_id, 'Version 1.0.1')

            # Test fetch_remote_refs on the local repository
            # Use pathlib to create proper file URL for cross-platform compatibility
            repo_url = repo_path.as_uri()
            refs = backend.fetch_remote_refs(repo_url)

            # Should get some refs
            self.assertIsNotNone(refs)
            self.assertGreater(len(refs), 0)

            # Find tag refs to test
            tag_refs = [ref for ref in refs if ref.name.startswith('refs/tags/v')] if refs else []
            self.assertGreater(len(tag_refs), 0, "Repository should have version tags")

            # Check that tag refs have proper targets (commit IDs)
            for ref in tag_refs:
                self.assertIsNotNone(ref.target, f"Tag {ref.name} should have a target commit ID")
                self.assertNotEqual(ref.target, "", f"Tag {ref.name} target should not be empty")
                # Commit IDs should be 40-character hex strings
                self.assertEqual(len(ref.target), 40, f"Tag {ref.name} target should be 40-char commit ID")
                self.assertTrue(
                    all(c in '0123456789abcdef' for c in ref.target.lower()),
                    f"Tag {ref.name} target should be valid hex",
                )

    def test_git_object_creation(self):
        """Test GitObject creation"""
        obj = GitObject("abc123", GitObjectType.COMMIT)
        self.assertEqual(obj.id, "abc123")
        self.assertEqual(obj.type, GitObjectType.COMMIT)

    def test_revparse_to_commit(self):
        """Test revparse_to_commit method"""
        backend = MockGitBackend()
        repo = backend.create_repository(Path("/test"))

        # Test that revparse_to_commit returns a commit object
        commit = repo.revparse_to_commit("HEAD")
        self.assertIsInstance(commit, GitObject)
        self.assertEqual(commit.type, GitObjectType.COMMIT)

    def test_mock_backend_operations(self):
        """Test mock backend basic operations"""
        backend = MockGitBackend()

        # Test repository creation
        repo = backend.create_repository(Path("/test"))
        self.assertIsInstance(repo, MockGitRepository)

        # Test status
        status = repo.get_status()
        self.assertEqual(status, {})

        # Test head operations
        self.assertEqual(repo.get_head_target(), "abc123")
        self.assertFalse(repo.is_head_detached())
        self.assertEqual(repo.get_head_shorthand(), "main")

    def test_git_backend_exceptions(self):
        """Test that git backend raises proper exceptions"""
        skip_if_no_git_backend()

        from picard.plugin3 import GitReferenceError, GitRepositoryError

        backend = git_backend()

        # Test repository error
        with self.assertRaises(GitRepositoryError):
            backend.create_repository(Path('/nonexistent/path'))

        # Test reference error with a valid repo
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_dir = Path(tmpdir) / "test-repo"
            repo = backend.init_repository(repo_dir)

            with self.assertRaises(GitReferenceError):
                repo.revparse_single('nonexistent-ref')

            repo.free()

    @patch('picard.git.factory.get_git_backend')
    def test_git_factory_singleton(self, mock_get_backend):
        """Test git factory returns singleton"""
        mock_backend = MockGitBackend()
        mock_get_backend.return_value = mock_backend

        # Reset singleton
        import picard.git.factory

        picard.git.factory._git_backend = None

        backend1 = git_backend()
        backend2 = git_backend()

        self.assertIs(backend1, backend2)
        mock_get_backend.assert_called_once()

    def test_fetch_remote_refs_with_repo_path(self):
        """Test fetch_remote_refs uses existing repository when repo_path provided"""
        backend = MockGitBackend()

        # Test with repo_path
        refs = backend.fetch_remote_refs("https://example.com/repo.git", repo_path="/path/to/repo")
        self.assertEqual(len(refs), 2)

        # Test without repo_path (fallback)
        refs = backend.fetch_remote_refs("https://example.com/repo.git")
        self.assertEqual(len(refs), 2)

    def test_fetch_remote_refs_invalid_repo_path(self):
        """Test fetch_remote_refs falls back when repo_path is invalid"""
        backend = MockGitBackend()

        # Test with non-existent repo_path
        refs = backend.fetch_remote_refs("https://example.com/repo.git", repo_path="/nonexistent/path")
        self.assertEqual(len(refs), 2)  # Should fallback to temporary repo

    def test_git_ref_shortname(self):
        """Test GitRef shortname extraction"""
        # Branch
        ref = GitRef("refs/heads/main", "abc123", GitRefType.BRANCH)
        self.assertEqual(ref.shortname, "main")

        # Tag
        ref = GitRef("refs/tags/v1.0", "def456", GitRefType.TAG)
        self.assertEqual(ref.shortname, "v1.0")

        # Remote branch
        ref = GitRef("refs/remotes/origin/main", "xyz789", GitRefType.BRANCH, is_remote=True)
        self.assertEqual(ref.shortname, "origin/main")

        # HEAD
        ref = GitRef("HEAD", "abc123", GitRefType.HEAD)
        self.assertEqual(ref.shortname, "HEAD")

    def test_git_ref_repr(self):
        """Test GitRef string representation"""
        # Simple ref
        ref = GitRef("refs/heads/main", "abc123", GitRefType.BRANCH)
        self.assertIn("name='refs/heads/main'", repr(ref))
        self.assertIn("target='abc123'", repr(ref))
        self.assertIn("type=branch", repr(ref))

        # Annotated remote tag
        ref = GitRef("refs/tags/v1.0", "def456", GitRefType.TAG, is_remote=True, is_annotated=True)
        self.assertIn("name='refs/tags/v1.0'", repr(ref))
        self.assertIn("remote=True", repr(ref))
        self.assertIn("annotated=True", repr(ref))

    def test_get_commit_author(self):
        """Test get_commit_author returns author name and email."""
        import tempfile

        skip_if_no_git_backend()

        backend = git_backend()
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir) / "test-repo"
            repo_path.mkdir()
            repo = backend.init_repository(repo_path)
            (repo_path / "file.txt").write_text("test")
            commit_id = backend.add_and_commit_files(
                repo, "Test commit", author_name="Alice", author_email="alice@example.com"
            )
            name, email = repo.get_commit_author(commit_id)
            self.assertEqual(name, "Alice")
            self.assertEqual(email, "alice@example.com")
            repo.free()


class TestGitNetworkTimeouts(unittest.TestCase):
    """Tests for libgit2 network timeout configuration from environment variables."""

    def setUp(self):
        skip_if_no_git_backend()

    def _run_with_env(self, connect=None, server=None):
        """Run _apply_network_timeouts with a fake pygit2.settings and env vars.

        Returns the dict of values that would be assigned to pygit2.settings
        (attribute name -> value in milliseconds).
        """
        applied = {}

        class FakeSettings:
            # Present attributes so hasattr() is True, like libgit2 1.7+.
            server_connect_timeout = 0
            server_timeout = 0

            def __setattr__(self, name, value):
                applied[name] = value

        env = {}
        if connect is not None:
            env[pygit2_backend.GIT_CONNECT_TIMEOUT_ENV] = connect
        if server is not None:
            env[pygit2_backend.GIT_SERVER_TIMEOUT_ENV] = server

        # Start from a clean slate: remove our env vars, then set any provided.
        with patch.dict(os.environ, env, clear=False):
            if connect is None:
                os.environ.pop(pygit2_backend.GIT_CONNECT_TIMEOUT_ENV, None)
            if server is None:
                os.environ.pop(pygit2_backend.GIT_SERVER_TIMEOUT_ENV, None)
            with patch.object(pygit2_backend.pygit2, 'settings', FakeSettings()):
                pygit2_backend.Pygit2Backend._apply_network_timeouts()
        return applied

    def test_defaults_applied_when_env_unset(self):
        applied = self._run_with_env()
        # Defaults are in seconds; libgit2 wants milliseconds.
        self.assertEqual(applied.get('server_connect_timeout'), pygit2_backend.DEFAULT_GIT_CONNECT_TIMEOUT * 1000)
        self.assertEqual(applied.get('server_timeout'), pygit2_backend.DEFAULT_GIT_SERVER_TIMEOUT * 1000)

    def test_env_overrides_in_seconds_converted_to_ms(self):
        applied = self._run_with_env(connect='5', server='45')
        self.assertEqual(applied.get('server_connect_timeout'), 5000)
        self.assertEqual(applied.get('server_timeout'), 45000)

    def test_zero_leaves_libgit2_default(self):
        # 0 means "do not impose a Picard timeout" -> attribute is not set.
        applied = self._run_with_env(connect='0', server='0')
        self.assertNotIn('server_connect_timeout', applied)
        self.assertNotIn('server_timeout', applied)

    def test_unparseable_falls_back_to_defaults(self):
        applied = self._run_with_env(connect='abc', server='')
        self.assertEqual(applied.get('server_connect_timeout'), pygit2_backend.DEFAULT_GIT_CONNECT_TIMEOUT * 1000)
        self.assertEqual(applied.get('server_timeout'), pygit2_backend.DEFAULT_GIT_SERVER_TIMEOUT * 1000)

    def test_values_clamped_to_maximum(self):
        applied = self._run_with_env(connect='999999', server='999999')
        self.assertEqual(applied.get('server_connect_timeout'), pygit2_backend.MAX_GIT_TIMEOUT * 1000)
        self.assertEqual(applied.get('server_timeout'), pygit2_backend.MAX_GIT_TIMEOUT * 1000)

    def test_missing_libgit2_support_is_ignored(self):
        class OldSettings:
            # No server_* attributes -> emulate libgit2 < 1.7.
            pass

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(pygit2_backend.GIT_CONNECT_TIMEOUT_ENV, None)
            os.environ.pop(pygit2_backend.GIT_SERVER_TIMEOUT_ENV, None)
            with patch.object(pygit2_backend.pygit2, 'settings', OldSettings()):
                # Must not raise even though the settings are unsupported.
                pygit2_backend.Pygit2Backend._apply_network_timeouts()


class TestPygit2ResetModes(unittest.TestCase):
    """Each GitResetMode must map to the matching libgit2 reset behavior."""

    def setUp(self):
        skip_if_no_git_backend()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name)
        self.backend = pygit2_backend.Pygit2Backend()
        self.repo = self.backend.init_repository(self.path)
        self.addCleanup(self.repo.free)
        self.file = self.path / 'file.txt'
        self.file.write_text('one')
        self.first = self.backend.add_and_commit_files(self.repo, 'first')
        self.file.write_text('two')
        self.second = self.backend.add_and_commit_files(self.repo, 'second')

    def _raw_status(self):
        return pygit2_backend.pygit2.Repository(str(self.path)).status()

    def test_reset_hard_helper(self):
        self.repo.reset_hard(self.first)
        self.assertEqual(self.repo.get_head_target(), self.first)
        self.assertEqual(self.file.read_text(), 'one')
        self.assertEqual(self._raw_status(), {})

    def test_hard_resets_head_index_and_worktree(self):
        self.repo.reset(self.first, GitResetMode.HARD)
        self.assertEqual(self.repo.get_head_target(), self.first)
        self.assertEqual(self.file.read_text(), 'one')
        self.assertEqual(self._raw_status(), {})

    def test_mixed_resets_head_and_index_keeps_worktree(self):
        self.repo.reset(self.first, GitResetMode.MIXED)
        self.assertEqual(self.repo.get_head_target(), self.first)
        self.assertEqual(self.file.read_text(), 'two')
        self.assertEqual(self._raw_status(), {'file.txt': pygit2_backend.pygit2.enums.FileStatus.WT_MODIFIED})

    def test_soft_resets_head_only(self):
        self.repo.reset(self.first, GitResetMode.SOFT)
        self.assertEqual(self.repo.get_head_target(), self.first)
        self.assertEqual(self.file.read_text(), 'two')
        self.assertEqual(self._raw_status(), {'file.txt': pygit2_backend.pygit2.enums.FileStatus.INDEX_MODIFIED})


if __name__ == '__main__':
    unittest.main()
