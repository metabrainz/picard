# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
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

"""Signatures are verified before an update or ref switch touches the plugin directory.

These tests use real repositories: an "origin" repository the plugin is cloned
from, with commits and tags really signed with an SSH key.
"""

from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import (
    Mock,
    patch,
)

from test.picardtestcase import PicardTestCase
from test.plugins3.helpers import MockPluginTagger

from picard.git.backend import GitCheckoutError
from picard.git.backends.pygit2 import Pygit2Repository
from picard.plugin3.manager import PluginManager
from picard.plugin3.manager.errors import PluginSignatureError
from picard.plugin3.manager.update import PluginUpdater
from picard.plugin3.plugin import (
    Plugin,
    PluginState,
)
from picard.plugin3.plugin_metadata import PluginMetadata

import pytest


try:
    from picard.git.factory import has_git_backend

    HAS_GIT_BACKEND = has_git_backend()
except ImportError:
    HAS_GIT_BACKEND = False


PLUGIN_UUID = '8a2f4b6c-1d3e-4f5a-9b7c-0e1d2c3b4a59'

MANIFEST = f"""\
uuid = "{PLUGIN_UUID}"
name = "Test Plugin"
authors = ["Test"]
description = "Test"
api = ["3.0"]
license = "GPL-2.0-or-later"
license_url = "https://www.gnu.org/licenses/gpl-2.0.html"
version = "1.0.0"
"""

# Longer than any file system allows for a file name: libgit2 writes the files
# sorted before it, then fails on it.
TOO_LONG_NAME = 'a' * 300 + '.py'


@pytest.mark.skipif(not HAS_GIT_BACKEND, reason="git backend not available")
@pytest.mark.skipif(shutil.which('ssh-keygen') is None, reason="ssh-keygen not available")
@pytest.mark.skipif(shutil.which('git') is None, reason="git not available")
class SignatureCheckoutTestCase(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        key = self.tmp / 'key'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-f', str(key), '-N', ''], check=True, capture_output=True)
        self.pub = (self.tmp / 'key.pub').read_text().strip()

        self.origin = self.tmp / 'origin'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.origin)], check=True, capture_output=True)
        for args in (
            ('config', 'user.name', 'Tester'),
            ('config', 'user.email', 'tester@example.com'),
            ('config', 'gpg.format', 'ssh'),
            ('config', 'user.signingkey', f'{key}.pub'),
        ):
            self.git(self.origin, *args)
        self.v1 = self.commit({'MANIFEST.toml': MANIFEST, '__init__.py': 'VERSION = 1\n'}, signed=True)

        self.plugins_dir = self.tmp / 'plugins'
        self.plugins_dir.mkdir()
        self.plugin_path = self.plugins_dir / 'test-plugin'
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.plugin_path)], check=True, capture_output=True)

        self.manager = PluginManager(MockPluginTagger())
        self.registry_plugin = Mock(signing_keys=[self.pub], require_signature=True, versioning_scheme=None)
        self.manager._registry = Mock()
        self.manager._registry.find_plugin.return_value = self.registry_plugin
        self.manager._registry.is_blacklisted.return_value = (False, None)
        self.manager._registry.resolve_redirect.return_value = None
        self.manager.disable_plugin = Mock()
        self.manager.enable_plugin = Mock()
        self.updater = PluginUpdater(self.manager)

        self.plugin = Plugin(self.plugins_dir, 'test-plugin')
        self.plugin.read_manifest()
        self.plugin.state = PluginState.ENABLED
        self.manager._plugins = [self.plugin]
        self.save_metadata(ref='main', commit=self.v1)

        # The origin repository is a local path standing in for a remote one:
        # local sources aren't verified, see TestLocalSourceNotVerified.
        local_path_patch = patch('picard.plugin3.manager.update.is_local_path', return_value=False)
        local_path_patch.start()
        self.addCleanup(local_path_patch.stop)

    @staticmethod
    def git(path, *args, input=None):
        return subprocess.run(
            ['git', '-C', str(path), *args], check=True, capture_output=True, text=True, input=input
        ).stdout.strip()

    def commit(self, files, signed, message='commit'):
        """Commit files in origin, signed or not, and return the commit id."""
        for name, content in files.items():
            (self.origin / name).write_text(content)
        self.git(self.origin, 'add', '.')
        self.git(self.origin, '-c', f'commit.gpgsign={str(signed).lower()}', 'commit', '-q', '-m', message)
        return self.git(self.origin, 'rev-parse', 'HEAD')

    def commit_with_too_long_name(self, init_content, signed, extra_files=None):
        """Commit a tree that can't be checked out on the main branch of origin.

        The tree changes __init__.py and adds a file whose name is too long for
        the file system, so a checkout fails after writing __init__.py.
        """
        entries = {'MANIFEST.toml': MANIFEST, '__init__.py': init_content, TOO_LONG_NAME: 'x\n'}
        entries.update(extra_files or {})
        lines = []
        for name, content in entries.items():
            blob = self.git(self.origin, 'hash-object', '-w', '--stdin', input=content)
            lines.append(f'100644 blob {blob}\t{name}\n')
        tree = self.git(self.origin, 'mktree', input=''.join(lines))
        parent = self.git(self.origin, 'rev-parse', 'HEAD')
        sign = ['-S'] if signed else []
        commit = self.git(self.origin, 'commit-tree', *sign, tree, '-p', parent, '-m', 'too long')
        self.git(self.origin, 'update-ref', 'refs/heads/main', commit)
        return commit

    def save_metadata(self, ref, commit):
        self.manager._metadata.save_plugin_metadata(
            PluginMetadata(name='test-plugin', url=str(self.origin), ref=ref, commit=commit, uuid=PLUGIN_UUID)
        )

    def head(self):
        return self.git(self.plugin_path, 'rev-parse', 'HEAD')

    def head_name(self):
        try:
            return self.git(self.plugin_path, 'symbolic-ref', 'HEAD')
        except subprocess.CalledProcessError:
            return None  # detached

    def local_branches(self):
        return set(self.git(self.plugin_path, 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split())

    def init_content(self):
        return (self.plugin_path / '__init__.py').read_text()

    def assert_untouched(self):
        """The plugin is still the first, signed version, with nothing left over."""
        self.assertEqual(self.head(), self.v1)
        self.assertEqual(self.init_content(), 'VERSION = 1\n')
        self.assertEqual(self.git(self.plugin_path, 'status', '--porcelain', '--untracked-files=all'), '')


class TestUpdateVerifiedBeforeCheckout(SignatureCheckoutTestCase):
    def test_unsigned_update_is_refused_untouched(self):
        self.commit({'__init__.py': 'VERSION = 2\n', '_helper.py': 'x = 1\n'}, signed=False)
        with self.assertRaises(PluginSignatureError):
            self.updater.update_plugin(self.plugin)
        self.assert_untouched()
        # The installed version is unchanged, so it is loaded again
        self.manager.enable_plugin.assert_called_once_with(self.plugin)

    def test_unsigned_update_is_refused_before_a_failing_checkout(self):
        # The checkout of this commit would fail after writing __init__.py: it
        # must be refused before anything is written.
        self.commit_with_too_long_name('UNSIGNED = True\n', signed=False)
        with self.assertRaises(PluginSignatureError):
            self.updater.update_plugin(self.plugin)
        self.assert_untouched()

    def test_signed_update_is_applied(self):
        v2 = self.commit({'__init__.py': 'VERSION = 2\n'}, signed=True)
        self.updater.update_plugin(self.plugin)
        self.assertEqual(self.head(), v2)
        self.assertEqual(self.init_content(), 'VERSION = 2\n')

    def test_failed_checkout_of_signed_update_is_undone(self):
        self.commit_with_too_long_name('VERSION = 2\n', signed=True, extra_files={'_helper.py': 'x = 1\n'})
        with self.assertRaises(GitCheckoutError) as ctx:
            self.updater.update_plugin(self.plugin)
        self.assertTrue(ctx.exception.restored)
        # __init__.py and _helper.py had been written: they are back or gone
        self.assert_untouched()
        self.manager.enable_plugin.assert_called_once_with(self.plugin)

    def test_plugin_stays_disabled_when_failed_checkout_cant_be_undone(self):
        self.commit_with_too_long_name('VERSION = 2\n', signed=True)
        real_reset = Pygit2Repository.reset
        calls = []

        def reset(repo, commit_id, mode):
            calls.append(commit_id)
            if len(calls) > 1:
                raise RuntimeError('disk on fire')
            return real_reset(repo, commit_id, mode)

        with patch.object(Pygit2Repository, 'reset', reset):
            with self.assertRaises(GitCheckoutError) as ctx:
                self.updater.update_plugin(self.plugin)
        self.assertFalse(ctx.exception.restored)
        self.manager.enable_plugin.assert_not_called()

    def test_update_staying_on_a_signed_tag_is_accepted(self):
        # A tag signed over an unsigned commit: the tag's signature vouches for it
        unsigned = self.commit({'__init__.py': 'VERSION = 2\n'}, signed=False)
        self.git(self.origin, 'tag', '-s', 'v2', '-m', 'release', unsigned)
        self.git(self.plugin_path, 'fetch', '-q', 'origin', 'tag', 'v2')
        self.git(self.plugin_path, 'checkout', '-q', 'v2')
        self.save_metadata(ref='v2', commit=unsigned)
        self.plugin.read_manifest()

        self.updater.update_plugin(self.plugin)
        self.assertEqual(self.head(), unsigned)

    def test_update_succeeds_once_the_followed_tag_is_signed(self):
        # The tag followed is re-created with a signature on the remote: the
        # update must check the new tag, not the stale local copy.
        unsigned = self.commit({'__init__.py': 'VERSION = 2\n'}, signed=False)
        self.git(self.origin, 'tag', '-a', 'v2', '-m', 'release', unsigned)
        self.git(self.plugin_path, 'fetch', '-q', 'origin', 'tag', 'v2')
        self.git(self.plugin_path, 'checkout', '-q', 'v2')
        self.save_metadata(ref='v2', commit=unsigned)
        self.plugin.read_manifest()
        with self.assertRaises(PluginSignatureError):
            self.updater.update_plugin(self.plugin)

        self.git(self.origin, 'tag', '-f', '-s', 'v2', '-m', 'signed release', unsigned)
        self.updater.update_plugin(self.plugin)
        self.assertEqual(self.head(), unsigned)


class TestSwitchRefVerifiedBeforeCheckout(SignatureCheckoutTestCase):
    def test_refused_switch_to_new_branch_leaves_no_local_branch(self):
        self.git(self.origin, 'checkout', '-q', '-b', 'dev')
        self.commit({'__init__.py': 'DEV = True\n'}, signed=False)
        self.git(self.origin, 'checkout', '-q', 'main')

        with self.assertRaises(PluginSignatureError):
            self.updater.switch_ref(self.plugin, 'dev')
        self.assert_untouched()
        self.assertEqual(self.head_name(), 'refs/heads/main')
        self.assertEqual(self.local_branches(), {'main'})

    def test_switch_succeeds_once_the_branch_is_signed(self):
        self.git(self.origin, 'checkout', '-q', '-b', 'dev')
        self.commit({'__init__.py': 'DEV = 1\n'}, signed=False)
        with self.assertRaises(PluginSignatureError):
            self.updater.switch_ref(self.plugin, 'dev')

        signed = self.commit({'__init__.py': 'DEV = 2\n'}, signed=True)
        self.updater.switch_ref(self.plugin, 'dev')
        self.assertEqual(self.head(), signed)
        self.assertEqual(self.head_name(), 'refs/heads/dev')

    def test_switch_succeeds_once_the_tag_is_signed(self):
        # A tag first pushed unsigned, then re-created with a signature: the
        # local copy of the tag must be replaced, or the old one is checked.
        unsigned = self.commit({'__init__.py': 'VERSION = 2\n'}, signed=False)
        self.git(self.origin, 'tag', '-a', 'v2', '-m', 'release', unsigned)
        with self.assertRaises(PluginSignatureError):
            self.updater.switch_ref(self.plugin, 'v2')
        self.assert_untouched()

        self.git(self.origin, 'tag', '-f', '-s', 'v2', '-m', 'signed release', unsigned)
        self.updater.switch_ref(self.plugin, 'v2')
        self.assertEqual(self.head(), unsigned)

    def test_failed_checkout_of_signed_switch_is_undone(self):
        self.git(self.origin, 'checkout', '-q', '-b', 'dev')
        self.git(self.origin, 'checkout', '-q', 'main')
        commit = self.commit_with_too_long_name('DEV = True\n', signed=True, extra_files={'_helper.py': 'x = 1\n'})
        self.git(self.origin, 'update-ref', 'refs/heads/dev', commit)
        self.git(self.origin, 'update-ref', 'refs/heads/main', self.v1)

        with self.assertRaises(GitCheckoutError) as ctx:
            self.updater.switch_ref(self.plugin, 'dev')
        self.assertTrue(ctx.exception.restored)
        self.assert_untouched()
        self.assertEqual(self.head_name(), 'refs/heads/main')


class TestLocalSourceNotVerified(SignatureCheckoutTestCase):
    def test_update_from_local_path_is_not_verified(self):
        # A plugin installed from a local git checkout updates from it: like
        # its install, the update is not verified (see SIGNATURES.md).
        unsigned = self.commit({'__init__.py': 'VERSION = 2\n'}, signed=False)
        with patch('picard.plugin3.manager.update.is_local_path', return_value=True):
            self.updater.update_plugin(self.plugin)
        self.assertEqual(self.head(), unsigned)
