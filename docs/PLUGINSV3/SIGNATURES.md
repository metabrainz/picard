# Plugin Signature Verification

This document specifies optional cryptographic signature verification for
Plugin v3. It fleshes out the "Code Signing" layer referenced in
[SECURITY.md](SECURITY.md).

---

## Overview

Signature verification lets the registry vouch that a plugin's code was
published by a specific signer, and verifies that claim before the plugin's
code is executed.

- Signatures are **optional**. When a plugin has no signatures and no registry
  keys, no verification runs and installation is unaffected.
- The **registry is the trust anchor**. Trusted signing keys are published per
  plugin in the registry (served over HTTPS, already cached by Picard), not
  taken from the user's local keyring.
- Verification proves **provenance, not safety**. A signed plugin still runs
  with full privileges. It raises the bar against supply-chain tampering (e.g.
  a compromised repository hosting account), the realistic threat for a
  git-based plugin system. It is **not** a sandbox; see [SECURITY.md](SECURITY.md).
- No new runtime dependencies are bundled: signatures are extracted with the
  already-required `pygit2`, and verification is delegated to tools present on
  the host. Only SSH signatures (`ssh-keygen`) are supported; see
  [Supported signature types](#supported-signature-types).

---

## Threat Model

**In scope:** An attacker who can push commits to a plugin's git repository
(stolen hosting credentials, maintainer-account takeover, MITM on an
unauthenticated transport) and thereby ship malicious code to users who already
trust that plugin. If the registry lists a signing key the attacker cannot sign
with, the tampered commit fails verification and (when required) installation is
refused.

**Out of scope:**

- A malicious but *correctly signed* plugin — handled by trust levels, code
  review, and the blacklist.
- Sandboxing / runtime containment of plugin code — see [SECURITY.md](SECURITY.md).
- Compromise of the registry itself — it is the root of trust, served over HTTPS.
- Downgrades: an attacker who can push may move a branch or tag back to an
  older commit that was validly signed, for example one with a known bug. The
  signature proves who made a commit, not that it is the latest one, so this is
  not detected.

---

## Architecture

Verification is a two-step pipeline: **extract**, then **verify**.

### Extraction

`pygit2` exposes `Commit.gpg_signature`, returning a
`(signature, signed_payload)` tuple for a signed commit, or `(None, None)` when
unsigned. `pygit2.Tag` has no such attribute, so for an annotated tag the
backend splits the raw tag object the way git does: the signature starts at the
last line beginning with a signature header (such as
`-----BEGIN SSH SIGNATURE-----`), and everything before it is the signed
payload. `get_signature()` is the single, backend-agnostic extraction point
regardless of signature type. A new primitive is added to the git backend
abstraction (`picard/git/backend.py`, implemented in
`picard/git/backends/pygit2.py`):

```python
def get_signature(self, rev: str) -> tuple[bytes, bytes] | None:
    """Return (armored_signature, signed_payload) for the commit or annotated
    tag at `rev`, or None if it carries no signature."""
```

### Verification

Verification checks the tag the plugin was resolved from, if any, otherwise the
resolved commit. An unsigned annotated tag falls back to the signature of the
commit it points at, so signing either one is enough. The tag is looked up as
`refs/tags/<name>` only, so a branch with the same name can't stand in for it,
and its signature only counts if the tag points at the commit being installed.
Otherwise the commit's own signature is checked.

The signature is recognised by its armor header. An SSH signature
(`-----BEGIN SSH SIGNATURE-----`) is verified with `ssh-keygen -Y verify`,
which is found at runtime, following the existing `HAS_PYGIT2` soft-import
pattern. Only absolute `PATH` entries are searched, never the working directory,
so a program named `ssh-keygen` in the directory Picard was started from can't
act as the verifier. On Windows, `%SystemRoot%\System32\OpenSSH` is searched
first, so a program planted earlier on `PATH` can't stand in for it. An
`ssh-keygen` older than OpenSSH 8.0 has no `-Y verify`: Picard then reports the
signature as unverifiable, not as untrusted, so an old system copy can only make
verification fail in the overridable way, never accept a signature. Any other
type has no verifier (see
[Supported signature types](#supported-signature-types)).

```python
# picard/plugin3/signature.py (sketch)
def verify(signature: bytes, payload: bytes, allowed_keys: list[str]) -> VerifyResult:
    if not signature.lstrip().startswith(SSH_SIGNATURE_HEADER):
        return VerifyResult.UNSUPPORTED  # no verifier for this signature type
    return _verify_ssh(signature, payload, allowed_keys)  # UNVERIFIABLE if ssh-keygen is missing
```

Registry verification checks the signature against the **registry-provided
key(s)** only. It must never fall back to keys from the user's local keyring —
that would let an attacker's own key satisfy the check.

---

## Supported signature types

Only **SSH signatures** are verified. Plugin authors who want their plugin
checked must sign their commits or tags with an SSH key
(`git config gpg.format ssh`) and list the public key in the registry.

| Type    | Status        | Why                                                                      |
|---------|---------------|--------------------------------------------------------------------------|
| SSH     | supported     | `ssh-keygen` ships with Linux, macOS and current Windows (OpenSSH client) |
| OpenPGP | not supported | needs `gpg`, see below                                                   |
| X.509   | not supported | needs `gpgsm` or `openssl`; no use case so far                           |

OpenPGP is left out on purpose:

- Verification would have to run the `gpg` command, as libgit2/pygit2 only
  extract signatures. `gpg` is common on Linux but usually absent on Windows
  and macOS (Gpg4win, GPG Suite), so most users of the packaged builds could not
  verify anything. A plugin requiring such a signature would be refused
  (`unverifiable`) unless the user installs with `--allow-unverified`, and
  updates have no override.
- The registry stores an `openpgp:<fingerprint>`, which is only a hash of the
  key. `gpg` needs the public key itself, and Picard must not take it from the
  user's keyring or from an unauthenticated keyserver. Supporting it would
  require the registry to store the armored public key.
- Bundling a pure-Python or native OpenPGP library would add the dependency
  this design avoids.

Consequence: a signature of an unsupported type is reported as `unsupported`.
Under `require_signature` the install, update or ref switch is refused with no
override, and without `require_signature` a warning is logged. Registry entries
may still list `openpgp:` keys (the validator accepts them, so they can be
adopted later), but they are ignored by the verifier today. A plugin whose only
listed keys are OpenPGP can therefore never satisfy `require_signature`.

Adding OpenPGP later means a new verifier in `picard/plugin3/signature.py` and
a registry change to carry the key material. The install policy does not change.

---

## Signing a plugin (for authors)

A plugin author who wants to be verified signs with an SSH key and sends the
public key to the registry maintainers (`registry plugin set-keys`).

```bash
# In the plugin repository (git 2.34 or later)
git config gpg.format ssh
git config user.signingkey ~/.ssh/id_ed25519.pub
git config commit.gpgsign true
git config tag.gpgsign true

# Release as a signed tag
git tag -s v1.2.0 -m "Release 1.2.0"
git push origin v1.2.0
```

The settings are per repository, so a maintainer who uses OpenPGP elsewhere
can keep doing so in other repositories.

Things to know:

- **A signature has one type.** A commit or tag carries a single signature,
  made with either an SSH or an OpenPGP key. Picard only reads the first
  signature of an object and only verifies SSH ones, so a commit signed with
  OpenPGP is reported as `unsupported`, even if its author also owns an SSH key.
- **Every maintainer needs a listed SSH key.** In a repository with several
  maintainers, each one that signs must use SSH, and each key must be in the
  registry's `signing_keys`.
- **Commits made on GitHub's web interface are signed by GitHub**, with its
  own OpenPGP key. This applies to merge, squash and rebase buttons and to web
  edits. Picard cannot verify them, so a plugin installed from a branch head
  that is such a commit fails under `require_signature`. Merge locally and sign
  the result, or publish releases as signed tags.
- **Prefer signed tags for releases.** Picard checks the tag a plugin was
  resolved from first, and an unsigned tag falls back to its commit. A tag
  signed by a maintainer with an SSH key is enough, whatever signed the commits
  underneath it.
- **A plugin tracking a branch** is verified at the branch head each time it is
  installed or updated, so every commit that can become the head must be signed.

---

## Registry Schema

Two optional fields are added to each plugin entry in the registry
(`plugins.toml`), set via the registry CLI:

```toml
[[plugins]]
id = "example-plugin"
uuid = "..."
git_url = "https://example.org/user/example-plugin.git"
trust_level = "trusted"
signing_keys = [
  "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA... maintainer@example",
  # An "openpgp:<fingerprint>" entry is accepted by the validator but cannot
  # be used for verification yet, see "Supported signature types".
]
require_signature = true
```

- `signing_keys` — list of trusted keys. Presence enables verification. Entries
  are type-tagged (SSH keys are self-describing; OpenPGP entries use an
  `openpgp:` prefix with a fingerprint). Plugin authors should use SSH keys.
- `require_signature` — optional boolean, default `false`. Escalates a
  verification failure from a warning to a hard refusal.

The two fields are orthogonal: `signing_keys` decides *whether verification
runs*; `require_signature` decides *whether failure is fatal*.

Format validation for these fields is authored in Picard's
`picard/plugin3/validator.py` and synced one-way into the registry tooling
(`registry_lib/picard/`); it must not be edited directly in the registry repo.

---

## Verification Policy (registry plugins)

For a plugin installed or updated from the registry, the target commit/tag is
verified **before** it is loaded. The registry entry is looked up by the URL
being fetched first, then by the manifest UUID: the manifest comes from the
repository being verified, so its UUID cannot select another plugin's policy.
URLs are compared by the repository they point at, ignoring the scheme, the
user, the host's case, a default port and a trailing `/` or `.git`, so writing
the URL differently (`git@github.com:org/repo.git` for
`https://github.com/org/repo`) finds the same entry. The path keeps its case:
`Org/Repo` doesn't find an `org/repo` entry, even though GitHub ignores the
case, so registry entries and install URLs should use the repository's own
spelling. The trust level, however, is only given to the exact URL listed in
the registry, and a plugin installed from another URL is moved to that URL on
update.

| `signing_keys` | `require_signature` | Repository signature state            | Outcome                   |
|----------------|---------------------|---------------------------------------|---------------------------|
| absent         | false (default)     | not checked                           | **Install** (silent)      |
| absent         | **true**            | not checked (nothing to verify with)  | **Refuse** (no override)  |
| present        | false (default)     | valid signature by a listed key       | **Install** (verified)    |
| present        | false               | no signature                          | **Warn**, allow           |
| present        | false               | signed, but key does not match        | **Warn**, allow           |
| present        | false               | signed, but verifier tool unavailable | **Warn**, allow           |
| present        | false               | signature type not supported          | **Warn**, allow           |
| present        | **true**            | valid signature by a listed key       | **Install** (verified)    |
| present        | **true**            | no signature                          | **Refuse** (no override)  |
| present        | **true**            | signed, but key does not match        | **Refuse** (no override)  |
| present        | **true**            | signed, but verifier tool unavailable | **Refuse**, overridable   |
| present        | **true**            | signature type not supported          | **Refuse** (no override)  |

### "Cannot verify" vs "verified bad"

- **Verified bad** — the signature is missing, is not signed by a listed key,
  does not match the signed content, or has a type Picard cannot verify. Under
  `require_signature` this is a **hard refusal with no override**. In
  particular a repository cannot choose the overridable outcome by attaching a
  signature of an unsupported type.
- **Cannot verify** — the signature is of a supported type, but the verifier
  tool (for SSH, `ssh-keygen`) is missing or failed to run. Under
  `require_signature` this is refused **by default**, with an explicit,
  logged, user-initiated override (`--allow-unverified` on install, a
  confirmation in the install dialog).

Signing keys from the registry are re-validated before use. Malformed keys are
ignored, and only the key type and key data are passed to the verifier, never
the comment.

### Updates and ref switches preserve the installed version

Updates (`update`) and ref switches (`switch-ref`) are applied in place in the
plugin's repository. The new commit (or tag) is verified against the same
policy once it is fetched and before it is checked out: the signature is read
from the fetched git objects, so the plugin directory is not touched yet. The
plugin is disabled during the operation and is only re-enabled afterwards.

When the new commit fails verification under `require_signature`, the
operation stops there: the plugin directory, its branches and the stored
metadata are unchanged, and the error is reported. The unverified code is
never written to the plugin directory.

A tag the plugin follows, or switches to, is fetched again even if a tag with
that name exists locally, so a tag moved or re-created on the remote (for
example signed afterwards) is the one verified and checked out.

A checkout can still fail partway on a verified commit, for example on a file
name the file system rejects. Picard then checks out the previous commit again
and removes the files the failed checkout added. If that fails too, the plugin
stays disabled, as its directory may hold a mix of both versions.

There is no override for updates and ref switches, including for the
"verifier tool unavailable" case: remove the plugin and install it again with
`--allow-unverified` if that is really wanted.

### Registry unavailable

If the registry cannot be loaded, there are no `signing_keys` to read, so
verification does not run and installation proceeds — consistent with the
existing `get_trust_level()` and `is_blacklisted()`, which also fail open. A
failed lookup, or a registry that isn't loaded at all, is logged as a warning.
An attacker who can block the registry fetch therefore downgrades to
no-verification; this is mitigated (not eliminated) by the registry cache
retaining the last-known-good keys and by HTTPS transport.

---

## Unregistered / URL / Local Plugins

Plugins installed from an unregistered URL or a local path have no
registry-provided key to anchor against, so signature verification does not
apply to them and their behaviour is unchanged. This includes local non-git
directories, local git repositories installed with `--no-git`, which are used
in place, and local git repositories installed as a copy, even when their
manifest UUID is that of a registered plugin: a maintainer can install their
own unsigned working copy. A registered plugin installed from its URL is
verified, as when installed from the registry.

Signature verification is deliberately a **registry-only** feature. Meaningful
verification needs an authority that enumerates the set of keys trusted to sign
a plugin — that authority is the registry. Without it there is no way to tell a
legitimate new signer from an attacker's key:

- A plugin repository may legitimately be signed by **several** keys (multiple
  maintainers, a CI/bot release key, key rotation). The registry models this
  directly: `signing_keys` is a list, and a commit signed by *any* listed key
  verifies.
- A trust-on-first-use scheme (pin the first key seen, warn on change) cannot
  make that distinction. On a multi-maintainer repo it would cry wolf every
  time a different-but-legitimate maintainer signs a release; and once a user
  accepts a "new key", an attacker's key would be trusted just the same. The
  warning would carry no reliable signal.

So an author who wants verified, multi-key trust should get the plugin listed
in the registry, where the trusted key set is explicit and curated.

---

## Rollout

Because signatures are optional and per plugin, enforcement is adopted
incrementally. A plugin can only be subject to `require_signature` once it
publishes a stable signing key, so strict enforcement is enabled per plugin
rather than globally:

1. **Publish keys** — a maintainer adds `signing_keys` for a plugin.
   Verification then runs in warn mode without blocking installs.
2. **Use SSH signatures** — they are verifiable with `ssh-keygen -Y verify`,
   available without extra tooling on typical hosts, so the "cannot verify"
   case rarely arises. OpenPGP and X.509 signatures are not verifiable yet.
3. **Enable `require_signature`** for a plugin once its signing key is stable
   and it is signed consistently.

This lets individual plugins move from unsigned → signed (warn) → required at
their own pace without affecting other plugins or changing the behavior for
plugins that remain unsigned.

---

## Implementation Checklist

Ordered so the schema is agreed before either side enforces it:

1. **Shared validator** — add `signing_keys` / `require_signature` format
   validation to `picard/plugin3/validator.py`; sync to the registry repo.
2. **Registry CLI** — accept and serialize the new fields; tests.
3. **Backend primitive** — `get_signature()` on the git backend ABC +
   `pygit2` implementation; tests with a signed fixture.
4. **Verifier** — `picard/plugin3/signature.py` with SSH signature
   verification via `ssh-keygen`.
5. **Enforcement** — verify the resolved commit during installation (in the
   plugin installer, on the freshly synced copy before it is moved into place
   or loaded), gated by the per-plugin policy table; surface results and the
   scoped override in the CLI and the install dialog. Policy is driven entirely
   by the registry fields (`signing_keys`, `require_signature`); no global
   setting is introduced.

---

## See Also

- **[SECURITY.md](SECURITY.md)** — overall security model and trust levels
- **[REGISTRY.md](REGISTRY.md)** — registry schema, trust levels, blacklist
- **[MANIFEST.md](MANIFEST.md)** — plugin development
- **[DECISIONS.md](DECISIONS.md)** — design rationale
