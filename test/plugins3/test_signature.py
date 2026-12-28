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
import subprocess
import sys
import tempfile
from unittest.mock import patch

from test.picardtestcase import PicardTestCase

from picard.plugin3.signature import (
    VerifyResult,
    _ssh_allowed_keys,
    verify,
)
from picard.util import find_executable

import pytest


HAS_SSH_KEYGEN = find_executable('ssh-keygen') is not None


def _ssh_keygen(*args, input_bytes=None):
    subprocess.run(
        ['ssh-keygen', *args],
        check=True,
        capture_output=True,
        input=input_bytes,
    )


class TestVerifyDispatch(PicardTestCase):
    def test_unsigned_when_no_signature(self):
        self.assertEqual(verify(None, b'payload', ['ssh-ed25519 AAAA']), VerifyResult.UNSIGNED)

    def test_unsigned_when_no_payload(self):
        self.assertEqual(verify(b'-----BEGIN SSH SIGNATURE-----\n', None, []), VerifyResult.UNSIGNED)

    def test_unknown_type_unsupported(self):
        self.assertEqual(verify(b'garbage signature', b'payload', []), VerifyResult.UNSUPPORTED)

    def test_openpgp_unsupported_for_now(self):
        # No OpenPGP backend yet. This must not be the overridable 'unverifiable'
        # outcome, or a repository could pick it by attaching a PGP signature.
        self.assertEqual(verify(b'-----BEGIN PGP SIGNATURE-----\nx\n', b'payload', []), VerifyResult.UNSUPPORTED)

    def test_ssh_tool_missing_is_unverifiable(self):
        with patch('picard.plugin3.signature.find_executable', return_value=None):
            result = verify(b'-----BEGIN SSH SIGNATURE-----\nx\n', b'payload', ['ssh-ed25519 ' + 'A' * 40])
        self.assertEqual(result, VerifyResult.UNVERIFIABLE)

    def test_ssh_tool_failing_to_run_is_unverifiable(self):
        with (
            patch('picard.plugin3.signature.find_executable', return_value='/usr/bin/ssh-keygen'),
            patch('picard.plugin3.signature.run_executable', side_effect=subprocess.TimeoutExpired('ssh-keygen', 15)),
        ):
            result = verify(b'-----BEGIN SSH SIGNATURE-----\nx\n', b'payload', ['ssh-ed25519 ' + 'A' * 40])
        self.assertEqual(result, VerifyResult.UNVERIFIABLE)


class TestSshAllowedKeys(PicardTestCase):
    KEY = 'ssh-ed25519 ' + 'A' * 43

    def test_comment_is_dropped(self):
        self.assertEqual(_ssh_allowed_keys([self.KEY + ' me@example']), [self.KEY])

    def test_newline_injection_rejected(self):
        evil = self.KEY + ' c\n* cert-authority ssh-ed25519 ' + 'B' * 43
        self.assertEqual(_ssh_allowed_keys([evil]), [])

    def test_openpgp_and_malformed_dropped(self):
        self.assertEqual(_ssh_allowed_keys(['openpgp:' + 'a' * 40, 'junk', 42]), [])

    def test_valid_keys_kept_next_to_invalid(self):
        self.assertEqual(_ssh_allowed_keys(['junk', self.KEY]), [self.KEY])


@pytest.mark.skipif(not HAS_SSH_KEYGEN, reason="ssh-keygen not available")
class TestSshVerification(PicardTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.mkdtemp()
        self.addCleanup(self._cleanup)
        self.d = Path(self._tmp)
        self.payload = b'commit object bytes to be signed'
        # Generate a signing key and sign the payload (namespace 'git').
        self.key = self.d / 'key'
        _ssh_keygen('-q', '-t', 'ed25519', '-f', str(self.key), '-N', '', '-C', 'author@example')
        self.pub = (self.d / 'key.pub').read_text().strip()
        data_file = self.d / 'data'
        data_file.write_bytes(self.payload)
        _ssh_keygen('-Y', 'sign', '-f', str(self.key), '-n', 'git', str(data_file))
        self.signature = (self.d / 'data.sig').read_bytes()

    def _cleanup(self):
        import shutil

        shutil.rmtree(self._tmp, ignore_errors=True)

    def _other_pubkey(self):
        other = self.d / 'other'
        _ssh_keygen('-q', '-t', 'ed25519', '-f', str(other), '-N', '', '-C', 'other@example')
        return (self.d / 'other.pub').read_text().strip()

    def test_verified_with_trusted_key(self):
        result = verify(self.signature, self.payload, [self.pub])
        self.assertEqual(result, VerifyResult.VERIFIED)

    def test_verified_among_multiple_keys(self):
        result = verify(self.signature, self.payload, [self._other_pubkey(), self.pub])
        self.assertEqual(result, VerifyResult.VERIFIED)

    def test_no_match_when_key_not_trusted(self):
        result = verify(self.signature, self.payload, [self._other_pubkey()])
        self.assertEqual(result, VerifyResult.NO_MATCH)

    def test_no_match_when_payload_tampered(self):
        result = verify(self.signature, self.payload + b'tampered', [self.pub])
        self.assertEqual(result, VerifyResult.NO_MATCH)

    def test_no_match_without_standard_streams(self):
        # Windowed builds have no sys.stdout. A signature from an untrusted key
        # must still be refused, not reported as overridable 'unverifiable'.
        with patch.object(sys, 'stdout', None), patch.object(sys, 'stderr', None):
            result = verify(self.signature, self.payload, [self._other_pubkey()])
        self.assertEqual(result, VerifyResult.NO_MATCH)

    def test_verified_without_standard_streams(self):
        with patch.object(sys, 'stdout', None), patch.object(sys, 'stderr', None):
            result = verify(self.signature, self.payload, [self.pub])
        self.assertEqual(result, VerifyResult.VERIFIED)

    def test_no_match_when_no_ssh_keys_provided(self):
        # Only an OpenPGP entry provided for an SSH signature.
        result = verify(self.signature, self.payload, ['openpgp:' + 'a' * 40])
        self.assertEqual(result, VerifyResult.NO_MATCH)
