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


from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import (
    MagicMock,
    Mock,
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.plugin3.manager.errors import PluginSignatureError
from picard.plugin3.manager.install import PluginInstaller
from picard.plugin3.plugin import hash_string
from picard.plugin3.signature import VerifyResult

import pytest


try:
    from picard.git.factory import has_git_backend

    HAS_GIT_BACKEND = has_git_backend()
except ImportError:
    HAS_GIT_BACKEND = False


def _registry_plugin(signing_keys=None, require_signature=False):
    rp = Mock()
    rp.signing_keys = signing_keys or []
    rp.require_signature = require_signature
    return rp


class TestInstallerSignatureEnforcement(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.manager = Mock()
        self.registry = Mock()
        self.manager._registry = self.registry
        self.installer = PluginInstaller(self.manager)
        self.temp_path = Path('/tmp/does-not-matter')

    def _run(self, verify_result=None, extracted=(b'sig', b'payload'), allow_unverified=False):
        """Call _verify_signature with get_signature/verify patched."""
        fake_repo = MagicMock()
        fake_repo.get_signature.return_value = extracted
        fake_backend = MagicMock()
        fake_backend.create_repository.return_value.__enter__.return_value = fake_repo

        with (
            patch('picard.plugin3.manager.install.git_backend', return_value=fake_backend),
            patch('picard.plugin3.manager.install.verify_signature', return_value=verify_result) as mock_verify,
        ):
            self.installer._verify_signature(
                self.temp_path, 'deadbeef', 'https://example/p.git', 'uuid-1', allow_unverified=allow_unverified
            )
        return mock_verify

    def test_no_registry_entry_is_noop(self):
        self.registry.find_plugin.return_value = None
        # Should not raise and should not attempt verification.
        self._run(verify_result=VerifyResult.NO_MATCH)

    def test_no_signing_keys_is_noop(self):
        self.registry.find_plugin.return_value = _registry_plugin(signing_keys=[])
        self._run(verify_result=VerifyResult.NO_MATCH)

    def test_required_without_keys_is_refused(self):
        # A registry entry requiring a signature but listing no key is a
        # registry mistake: fail closed, with no override.
        self.registry.find_plugin.return_value = _registry_plugin(signing_keys=[], require_signature=True)
        for allow_unverified in (False, True):
            with self.subTest(allow_unverified=allow_unverified):
                with self.assertRaises(PluginSignatureError) as ctx:
                    self._run(verify_result=VerifyResult.VERIFIED, allow_unverified=allow_unverified)
                self.assertEqual(ctx.exception.reason, 'no_keys')

    def test_registry_not_loaded_is_logged(self):
        self.registry.find_plugin.return_value = None
        self.registry.is_registry_loaded.return_value = False
        with patch('picard.plugin3.manager.install.log') as mock_log:
            self._run(verify_result=VerifyResult.NO_MATCH)
        self.assertTrue(any('registry' in str(c.args[0]).lower() for c in mock_log.warning.call_args_list))

    def test_unregistered_plugin_is_not_logged(self):
        self.registry.find_plugin.return_value = None
        self.registry.is_registry_loaded.return_value = True
        with patch('picard.plugin3.manager.install.log') as mock_log:
            self._run(verify_result=VerifyResult.NO_MATCH)
        mock_log.warning.assert_not_called()

    def test_verified_passes(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        self._run(verify_result=VerifyResult.VERIFIED)  # no raise

    def test_not_required_warns_but_allows_on_no_match(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=False
        )
        self._run(verify_result=VerifyResult.NO_MATCH)  # no raise

    def test_not_required_warns_but_allows_on_unsigned(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=False
        )
        self._run(verify_result=VerifyResult.UNSIGNED, extracted=None)  # no raise

    def test_required_refuses_on_no_match(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        with self.assertRaises(PluginSignatureError) as ctx:
            self._run(verify_result=VerifyResult.NO_MATCH)
        self.assertEqual(ctx.exception.reason, 'no_match')

    def test_required_refuses_on_unsigned(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        with self.assertRaises(PluginSignatureError) as ctx:
            self._run(verify_result=VerifyResult.UNSIGNED, extracted=None)
        self.assertEqual(ctx.exception.reason, 'unsigned')

    def test_required_refuses_on_unverifiable_without_override(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        with self.assertRaises(PluginSignatureError) as ctx:
            self._run(verify_result=VerifyResult.UNVERIFIABLE)
        self.assertEqual(ctx.exception.reason, 'unverifiable')

    def test_required_allows_unverifiable_with_override(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        # allow_unverified only bypasses the 'unverifiable' case: no raise.
        self._run(verify_result=VerifyResult.UNVERIFIABLE, allow_unverified=True)

    def test_override_does_not_bypass_no_match(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        # Even with the override, a wrong/missing signature is never allowed.
        with self.assertRaises(PluginSignatureError):
            self._run(verify_result=VerifyResult.NO_MATCH, allow_unverified=True)

    def test_registry_entry_looked_up_by_url_first(self):
        # A repository declaring another plugin's UUID must not select that
        # plugin's (key-less) policy over the policy of the URL being fetched.
        url_entry = _registry_plugin(signing_keys=['ssh-ed25519 AAAA'], require_signature=True)
        uuid_entry = _registry_plugin(signing_keys=[], require_signature=False)
        self.registry.find_plugin.side_effect = lambda uuid=None, url=None: url_entry if url else uuid_entry
        with self.assertRaises(PluginSignatureError):
            self._run(verify_result=VerifyResult.NO_MATCH)

    def test_lookup_falls_back_to_uuid(self):
        entry = _registry_plugin(signing_keys=['ssh-ed25519 AAAA'], require_signature=True)
        self.registry.find_plugin.side_effect = lambda uuid=None, url=None: entry if uuid else None
        with self.assertRaises(PluginSignatureError):
            self._run(verify_result=VerifyResult.NO_MATCH)

    def test_registry_lookup_failure_warns_and_allows(self):
        self.registry.find_plugin.side_effect = RuntimeError('registry broken')
        with patch('picard.plugin3.manager.install.log') as mock_log:
            self._run(verify_result=VerifyResult.NO_MATCH)
        mock_log.warning.assert_called_once()
        self.assertIn('registry lookup failed', mock_log.warning.call_args[0][0])

    def test_required_refuses_unsupported_even_with_override(self):
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        with self.assertRaises(PluginSignatureError) as ctx:
            self._run(verify_result=VerifyResult.UNSUPPORTED, allow_unverified=True)
        self.assertEqual(ctx.exception.reason, 'unsupported')

    def _signature_lookups(self, tag, tagged_commit='deadbeef'):
        """Run a verification and return the revs whose signature was looked up."""
        self.registry.find_plugin.return_value = _registry_plugin(
            signing_keys=['ssh-ed25519 AAAA'], require_signature=True
        )
        fake_repo = MagicMock()
        fake_repo.get_signature.return_value = (b'sig', b'payload')
        if isinstance(tagged_commit, Exception):
            fake_repo.revparse_to_commit.side_effect = tagged_commit
        else:
            fake_repo.revparse_to_commit.return_value = Mock(id=tagged_commit)
        fake_backend = MagicMock()
        fake_backend.create_repository.return_value.__enter__.return_value = fake_repo
        with (
            patch('picard.plugin3.manager.install.git_backend', return_value=fake_backend),
            patch('picard.plugin3.manager.install.verify_signature', return_value=VerifyResult.VERIFIED),
        ):
            self.installer._verify_signature(self.temp_path, 'deadbeef', 'https://example/p.git', 'uuid-1', tag=tag)
        self.revparsed = [c.args[0] for c in fake_repo.revparse_to_commit.call_args_list]
        return [c.args[0] for c in fake_repo.get_signature.call_args_list]

    def test_tag_is_checked_in_preference_to_commit(self):
        # The backend falls back to the commit's signature for an unsigned tag.
        self.assertEqual(self._signature_lookups(tag='v1'), ['refs/tags/v1'])
        # A branch with the same name must not be resolved instead of the tag
        self.assertEqual(self.revparsed, ['refs/tags/v1'])

    def test_commit_is_checked_without_tag(self):
        self.assertEqual(self._signature_lookups(tag=None), ['deadbeef'])

    def test_commit_is_checked_when_tag_points_elsewhere(self):
        # The tag's signature only vouches for the commit it points at
        self.assertEqual(self._signature_lookups(tag='v1', tagged_commit='cafebabe'), ['deadbeef'])

    def test_commit_is_checked_when_tag_is_missing(self):
        self.assertEqual(self._signature_lookups(tag='v1', tagged_commit=KeyError('v1')), ['deadbeef'])


class TestInstallCommonSignatureWiring(PicardTestCase):
    """_install_common must verify before anything is moved into place."""

    def setUp(self):
        super().setUp()
        self.manager = MagicMock()
        self.manager._preserve_original_ref_if_needed.side_effect = lambda url, ref, reinstall: ref
        self.manager._primary_plugin_dir = Path('/tmp/plugins')
        self.installer = PluginInstaller(self.manager)
        self.temp_path = Path('/tmp/.tmp-plugin')
        self.source = MagicMock(resolved_ref='v1', resolved_ref_type='tag')
        manifest = MagicMock(uuid='uuid-1')
        manifest.name = 'Plugin'

        patches = [
            patch.object(self.installer, '_sync_plugin_source', return_value=(self.temp_path, self.source, 'abc')),
            patch.object(self.installer, '_check_blacklist'),
            patch.object(self.installer, '_check_uuid_conflict'),
            patch.object(self.installer, '_check_already_installed'),
            patch.object(self.installer, '_finalize_installation'),
            patch.object(self.installer, '_create_and_register_plugin'),
            patch('picard.plugin3.manager.install.get_plugin_directory_name', return_value='plugin'),
            patch('picard.plugin3.manager.install.PluginValidation.read_and_validate_manifest', return_value=manifest),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _install(self, **kwargs):
        return self.installer._install_common('https://example/p.git', None, False, False, False, False, **kwargs)

    def test_verification_runs_before_finalize(self):
        order = []
        with (
            patch.object(self.installer, '_verify_signature', side_effect=lambda *a, **k: order.append('verify')),
            patch.object(self.installer, '_finalize_installation', side_effect=lambda *a, **k: order.append('final')),
        ):
            self._install(allow_unverified=True)
        self.assertEqual(order, ['verify', 'final'])

    def test_verification_receives_tag_and_override(self):
        with patch.object(self.installer, '_verify_signature') as verify:
            self._install(allow_unverified=True)
        verify.assert_called_once_with(
            self.temp_path, 'abc', 'https://example/p.git', 'uuid-1', allow_unverified=True, tag='v1'
        )

    def test_local_git_checkout_is_not_verified(self):
        # Local paths have no registry-provided keys (see SIGNATURES.md): the
        # manifest UUID must not pull in a registry policy, or a maintainer
        # couldn't install their own unsigned working copy.
        checkout = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, checkout, ignore_errors=True)
        (checkout / '.git').mkdir()
        with patch.object(self.installer, '_verify_signature') as verify:
            self.installer._install_common(str(checkout), None, False, False, False, False, is_local=True)
        verify.assert_not_called()
        self.installer._finalize_installation.assert_called_once()

    def test_refusal_cleans_up_and_skips_finalize(self):
        with patch.object(
            self.installer, '_verify_signature', side_effect=PluginSignatureError('https://example/p.git', 'unsigned')
        ):
            with self.assertRaises(PluginSignatureError):
                self._install()
        self.installer._finalize_installation.assert_not_called()
        self.manager._safe_remove_directory.assert_called_once()


@pytest.mark.skipif(not HAS_GIT_BACKEND, reason="git backend not available")
@pytest.mark.skipif(shutil.which('ssh-keygen') is None, reason="ssh-keygen not available")
@pytest.mark.skipif(shutil.which('git') is None, reason="git not available")
class TestSignedTagMustPointAtCommit(PicardTestCase):
    """A signed tag only vouches for the commit it points at."""

    def setUp(self):
        super().setUp()
        self._tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self._tmp, ignore_errors=True)
        self.repo_path = self._tmp / 'repo'
        key = self._tmp / 'key'
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-f', str(key), '-N', ''], check=True, capture_output=True)
        self.pub = (self._tmp / 'key.pub').read_text().strip()
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.repo_path)], check=True, capture_output=True)
        for args in (
            ('config', 'user.name', 'Tester'),
            ('config', 'user.email', 'tester@example.com'),
            ('config', 'gpg.format', 'ssh'),
            ('config', 'user.signingkey', f'{key}.pub'),
        ):
            self._git(*args)
        self.tagged_commit = self._commit('tagged')
        self._git('tag', '-s', 'v1', '-m', 'release')
        # A branch with the same name as the tag, on an unsigned commit
        self._git('checkout', '-q', '-b', 'v1')
        self.branch_commit = self._commit('unsigned, on the branch')

        manager = Mock()
        manager._registry.find_plugin.return_value = _registry_plugin(signing_keys=[self.pub], require_signature=True)
        self.installer = PluginInstaller(manager)

    def _git(self, *args):
        return subprocess.run(
            ['git', '-C', str(self.repo_path), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def _commit(self, message):
        (self.repo_path / 'file').write_text(message)
        self._git('add', 'file')
        self._git('-c', 'commit.gpgsign=false', 'commit', '-q', '-m', message)
        return self._git('rev-parse', 'HEAD')

    def test_tagged_commit_verifies(self):
        self.installer._verify_signature(self.repo_path, self.tagged_commit, 'https://example/p.git', 'u', tag='v1')

    def test_other_commit_is_refused(self):
        with self.assertRaises(PluginSignatureError) as ctx:
            self.installer._verify_signature(self.repo_path, self.branch_commit, 'https://example/p.git', 'u', tag='v1')
        self.assertEqual(ctx.exception.reason, 'unsigned')


class TestSyncStartsClean(PicardTestCase):
    """The verified temp directory holds exactly the synced commit, nothing left over."""

    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.manager = Mock()
        self.manager._primary_plugin_dir = self.tmp
        self.manager._safe_remove_directory = lambda path, description='': shutil.rmtree(path, ignore_errors=True)
        self.installer = PluginInstaller(self.manager)
        self.seen = []

    def _source(self, fail_leaving=None):
        """A PluginSourceGit stand-in recording what the target directory holds."""

        def sync(target, single_branch=False):
            self.seen.append(sorted(p.name for p in target.rglob('*')) if target.exists() else [])
            if fail_leaving:
                (target / fail_leaving).mkdir(parents=True, exist_ok=True)
                (target / fail_leaving / '__init__.py').write_text('UNSIGNED = True\n')
                raise RuntimeError('checkout failed partway')
            target.mkdir(parents=True, exist_ok=True)
            return 'abc'

        return Mock(sync=Mock(side_effect=sync))

    def test_fallback_starts_from_an_empty_directory(self):
        # The preserved ref fails partway: what it wrote must not end up
        # next to the default ref that is then synced and verified.
        sources = [self._source(fail_leaving='helper'), self._source()]
        with patch('picard.plugin3.manager.install.PluginSourceGit', side_effect=sources):
            self.installer._sync_plugin_source('https://example/p.git', 'v1')
        self.assertEqual(self.seen, [[], []])

    def test_leftover_temp_repository_is_not_reused(self):
        temp_path = self.tmp / f'.tmp-plugin-{hash_string("https://example/p.git")}'
        (temp_path / '.git').mkdir(parents=True)
        (temp_path / 'leftover.py').write_text('UNSIGNED = True\n')
        with patch('picard.plugin3.manager.install.PluginSourceGit', return_value=self._source()):
            self.installer._sync_plugin_source('https://example/p.git', None)
        self.assertEqual(self.seen, [[]])

    def test_leftover_local_temp_directory_is_not_reused(self):
        with patch('picard.plugin3.manager.install.tempfile.gettempdir', return_value=str(self.tmp)):
            temp_path = self.tmp / f'picard-plugin-{hash_string("/src/plugin")}'
            temp_path.mkdir()
            (temp_path / 'leftover.py').write_text('UNSIGNED = True\n')
            with patch('picard.plugin3.manager.install.PluginSourceGit', return_value=self._source()):
                self.installer._sync_plugin_source('/src/plugin', None, is_local=True)
        self.assertEqual(self.seen, [[]])
