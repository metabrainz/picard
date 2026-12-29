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


"""Verify plugin commit/tag signatures against registry-provided keys.

Signatures are extracted from git by the backend (see
:meth:`picard.git.backend.GitRepository.get_signature`); this module performs
the actual cryptographic verification.

Only SSH signatures are supported. Verification is delegated to the host's
``ssh-keygen``; no crypto library is bundled. A missing or failing
``ssh-keygen`` yields :attr:`VerifyResult.UNVERIFIABLE`, any other signature
type :attr:`VerifyResult.UNSUPPORTED`, and the install policy decides what to do
with those (see ``docs/PLUGINSV3/SIGNATURES.md``).

The trust anchor is always the caller-supplied ``allowed_keys`` (the keys the
registry vouches for). Verification must never consult the user's ambient
keyring.
"""

from enum import Enum
import os
from pathlib import Path
import re
import tempfile

from picard import log
from picard.const.sys import IS_WIN
from picard.plugin3.validator import (
    OPENPGP_KEY_PREFIX,
    validate_signing_key,
)
from picard.util import run_executable


# How getopt reports an option it doesn't know ('unknown option -- Y' on
# glibc, 'illegal option -- Y' on BSD): the ssh-keygen predates '-Y verify'.
_OPTION_NOT_SUPPORTED_RE = re.compile(r'(unknown|illegal|invalid) option -- Y\b')

# git uses this namespace for SSH signatures (git config gpg.ssh.namespace).
_SSH_NAMESPACE = 'git'

# We trust the key itself, not an email identity: the allowed_signers file maps
# a wildcard principal to each trusted key, and we pass a matching -I so any
# listed key verifies regardless of the signer identity recorded in the key.
_SSH_ALLOWED_PRINCIPAL = '*'
_SSH_VERIFY_PRINCIPAL = 'picard-plugin'

_VERIFY_TIMEOUT_SECONDS = 15

_SSH_SIGNATURE_HEADER = b'-----BEGIN SSH SIGNATURE-----'


class VerifyResult(Enum):
    """Outcome of a signature verification attempt."""

    VERIFIED = 'verified'  # Signed by one of the trusted keys.
    NO_MATCH = 'no_match'  # Signed, but not by a trusted key, or bad signature.
    UNSIGNED = 'unsigned'  # No signature present.
    UNVERIFIABLE = 'unverifiable'  # Verifier tool missing or failed to run; may be overridden.
    UNSUPPORTED = 'unsupported'  # Signature type has no verifier in Picard; never overridable.


def _ssh_allowed_keys(allowed_keys: list[str]) -> list[str]:
    """Return the usable SSH keys as single ``<type> <base64-body>`` lines.

    OpenPGP entries and malformed keys are dropped. The trailing comment is
    dropped too: it plays no part in verification, and keeping only two
    whitespace-free tokens guarantees a key can never add lines or options to
    the allowed_signers file.
    """
    keys = []
    for key in allowed_keys:
        if not isinstance(key, str) or key.strip().lower().startswith(OPENPGP_KEY_PREFIX):
            continue
        if validate_signing_key(key) is not None:
            log.warning("Ignoring malformed signing key from the registry")
            continue
        key_type, body = key.split()[:2]
        keys.append(f'{key_type} {body}')
    return keys


def _find_ssh_keygen() -> str | None:
    """Return the path of the system's ``ssh-keygen``, or None.

    Unlike :func:`picard.util.find_executable`, only absolute ``PATH`` entries
    are searched, never the working directory or relative entries: a verifier
    picked up from wherever Picard was started could accept any signature. On
    Windows the OpenSSH directory of the system comes first.
    """
    name = 'ssh-keygen.exe' if IS_WIN else 'ssh-keygen'
    candidates = []
    if IS_WIN:
        system_root = os.environ.get('SystemRoot')
        if system_root:
            candidates.append(os.path.join(system_root, 'System32', 'OpenSSH'))
    candidates += os.environ.get('PATH', '').split(os.pathsep)
    for directory in candidates:
        if not directory or not os.path.isabs(directory):
            continue
        path = os.path.join(directory, name)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _verify_ssh(signature: bytes, payload: bytes, allowed_keys: list[str]) -> VerifyResult:
    """Verify an SSH signature using ``ssh-keygen -Y verify``."""
    ssh_keygen = _find_ssh_keygen()
    if not ssh_keygen:
        return VerifyResult.UNVERIFIABLE

    ssh_keys = _ssh_allowed_keys(allowed_keys)
    if not ssh_keys:
        return VerifyResult.NO_MATCH

    with tempfile.TemporaryDirectory(prefix='picard-sigverify-') as tmpdir:
        signers_path = Path(tmpdir) / 'allowed_signers'
        sig_path = Path(tmpdir) / 'signature.sig'
        signers_path.write_text(''.join(f'{_SSH_ALLOWED_PRINCIPAL} {key}\n' for key in ssh_keys), encoding='utf-8')
        sig_path.write_bytes(signature)

        try:
            rc, _out, err = run_executable(
                ssh_keygen,
                '-Y',
                'verify',
                '-f',
                str(signers_path),
                '-I',
                _SSH_VERIFY_PRINCIPAL,
                '-n',
                _SSH_NAMESPACE,
                '-s',
                str(sig_path),
                timeout=_VERIFY_TIMEOUT_SECONDS,
                stdin_data=payload,
            )
        except Exception as e:
            log.warning("SSH signature verification could not run: %s", e)
            return VerifyResult.UNVERIFIABLE

    if rc == 0:
        return VerifyResult.VERIFIED
    if _OPTION_NOT_SUPPORTED_RE.search(err):
        # An ssh-keygen older than OpenSSH 8.0 has no '-Y verify': it checked
        # nothing, so the signature is unverifiable, not untrusted.
        log.warning("%s can't verify signatures (OpenSSH 8.0 or later is needed): %s", ssh_keygen, err.strip())
        return VerifyResult.UNVERIFIABLE
    # ssh-keygen returns non-zero both for "not a trusted key" and for a
    # bad/corrupt signature; both mean the signature is not trusted.
    log.debug("SSH signature not verified (rc=%s): %s", rc, err.strip())
    return VerifyResult.NO_MATCH


def verify(signature: bytes | None, payload: bytes | None, allowed_keys: list[str]) -> VerifyResult:
    """Verify a signature against the registry-provided trusted keys.

    Args:
        signature: Armored signature block, or None if the object is unsigned.
        payload: Exact bytes that were signed.
        allowed_keys: Trusted signing keys from the registry.

    Returns:
        VerifyResult describing the outcome.
    """
    if not signature or not payload:
        return VerifyResult.UNSIGNED

    # Anything but an SSH signature has no verifier. This must not be the
    # overridable UNVERIFIABLE outcome: a repository could otherwise pick it by
    # choosing its signature type.
    if not signature.lstrip().startswith(_SSH_SIGNATURE_HEADER):
        return VerifyResult.UNSUPPORTED

    try:
        return _verify_ssh(signature, payload, allowed_keys)
    except Exception as e:
        log.warning("Signature verification raised an error: %s", e)
        return VerifyResult.UNVERIFIABLE
