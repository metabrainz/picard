# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Philipp Wolfer, Laurent Monin
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2025-2026 Philipp Wolfer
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


"""Pygit2 backend implementation."""

from pathlib import Path
import tempfile
from typing import Any


try:
    import pygit2

    HAS_PYGIT2 = True
except ImportError:
    HAS_PYGIT2 = False
    pygit2 = None  # type: ignore[assignment]

from picard import log
from picard.env import parse_int_env
from picard.git.backend import (
    GitBackend,
    GitCommitError,
    GitObject,
    GitObjectType,
    GitRef,
    GitReferenceError,
    GitRefType,
    GitRemoteCallbacks,
    GitRepository,
    GitRepositoryError,
    GitResetMode,
    GitStatusFlag,
    _log_git_call,
)


# Network timeout defaults for git operations, in seconds.
#
# These guard against Picard hanging when a remote git server is unreachable or
# stalls (e.g. during plugin install/update ref fetches). libgit2 exposes two
# distinct, purely programmatic settings (no env var of its own); we surface
# them through Picard-owned environment variables.
#
# - connect timeout: time allowed to establish the TCP/TLS connection. libgit2
#   caps this at the operating system default, so a shorter value only ever
#   shortens the wait. This is bandwidth-independent.
# - server timeout: a PER socket read/write (stall) timeout, NOT a total
#   operation budget. A slow but progressing transfer is unaffected; it only
#   trips when the socket goes silent for longer than the value. This makes it
#   safe to keep generous without penalizing slow networks or large repos.
#
# A value of 0 means "use the libgit2/OS default" (no Picard-imposed timeout).
GIT_CONNECT_TIMEOUT_ENV = 'PICARD_GIT_CONNECT_TIMEOUT'
GIT_SERVER_TIMEOUT_ENV = 'PICARD_GIT_TIMEOUT'
DEFAULT_GIT_CONNECT_TIMEOUT = 30
DEFAULT_GIT_SERVER_TIMEOUT = 60
# Upper bound guards against absurd values; one hour is well beyond any sane use.
MAX_GIT_TIMEOUT = 3600


def _to_pygit2_reset_mode(mode: GitResetMode):
    """Map a GitResetMode to pygit2's ResetMode (resolved lazily, pygit2 is optional)"""
    return {
        GitResetMode.SOFT: pygit2.enums.ResetMode.SOFT,
        GitResetMode.MIXED: pygit2.enums.ResetMode.MIXED,
        GitResetMode.HARD: pygit2.enums.ResetMode.HARD,
    }[mode]


# Lines starting a signature in a tag object, as recognized by git
# (gpg-interface.c): OpenPGP, X.509 (gpgsm) and SSH.
_SIGNATURE_HEADERS = (
    b'-----BEGIN PGP SIGNATURE-----',
    b'-----BEGIN PGP MESSAGE-----',
    b'-----BEGIN SIGNED MESSAGE-----',
    b'-----BEGIN SSH SIGNATURE-----',
)


class Pygit2RemoteCallbacks(GitRemoteCallbacks):
    def __init__(self):
        if not HAS_PYGIT2:
            return
        self._callbacks = pygit2.RemoteCallbacks()
        self._callbacks.transfer_progress = self._transfer_progress
        self._callbacks.credentials = self._credentials
        self._attempted = False

    def _transfer_progress(self, stats):
        pass  # Silent progress

    def _credentials(self, url, username_from_url, allowed_types):
        if self._attempted:
            return None
        self._attempted = True

        if allowed_types & pygit2.enums.CredentialType.SSH_KEY:
            try:
                return pygit2.Keypair('git', None, None, '')
            except (pygit2.GitError, OSError):
                return None
        elif allowed_types & pygit2.enums.CredentialType.USERPASS_PLAINTEXT:
            try:
                return pygit2.Username('git')
            except (pygit2.GitError, OSError):
                return None
        return None


class Pygit2Repository(GitRepository):
    def __init__(self, repo):
        self._repo = repo

    def get_status(self) -> dict[str, GitStatusFlag]:
        status = self._repo.status()
        result = {}
        for filepath, flags in status.items():
            if flags == pygit2.enums.FileStatus.CURRENT:
                result[filepath] = GitStatusFlag.CURRENT
            elif flags == pygit2.enums.FileStatus.IGNORED:
                result[filepath] = GitStatusFlag.IGNORED
            else:
                # Any other status means the file is modified/added/deleted/untracked
                result[filepath] = GitStatusFlag.MODIFIED
        _log_git_call("get_status", retval=result)
        return result

    def get_head_target(self) -> str:
        ret = str(self._repo.head.target)
        _log_git_call("get_head_target", retval=ret)
        return ret

    def is_head_detached(self) -> bool:
        ret = self._repo.head_is_detached
        _log_git_call("is_head_detached", retval=ret)
        return ret

    def get_head_shorthand(self) -> str:
        ret = self._repo.head.shorthand
        _log_git_call("get_head_shorthand", retval=ret)
        return ret

    def revparse_single(self, ref: str) -> GitObject:
        try:
            obj = self._repo.revparse_single(ref)
            obj_type = GitObjectType.COMMIT if obj.type == pygit2.enums.ObjectType.COMMIT else GitObjectType.TAG
            ret = GitObject(str(obj.id), obj_type)
            _log_git_call("revparse_single", ref, retval=ret)
            return ret
        except (pygit2.GitError, KeyError) as e:
            raise GitReferenceError(f"Failed to resolve reference '{ref}': {e}") from e

    def get_head_name(self) -> str:
        _log_git_call("get_head_name")
        return self._repo.head.name

    def peel_to_commit(self, obj: GitObject) -> GitObject:
        pygit_obj = self._repo.get(obj.id)
        if pygit_obj.type == pygit2.enums.ObjectType.TAG:
            commit = pygit_obj.peel(pygit2.enums.ObjectType.COMMIT)
            ret = GitObject(str(commit.id), GitObjectType.COMMIT)
        else:
            ret = obj
        _log_git_call("peel_to_commit", obj, retval=ret)
        return ret

    def reset(self, commit_id: str, mode: GitResetMode):
        _log_git_call("reset", commit_id, mode.value)
        self._repo.reset(commit_id, _to_pygit2_reset_mode(mode))

    def checkout_tree(self, obj: GitObject):
        _log_git_call("checkout_tree", obj)
        pygit_obj = self._repo.get(obj.id)
        self._repo.checkout_tree(pygit_obj)

    def set_head(self, target: str):
        _log_git_call("set_head", target)
        # Try as reference name first, then as commit ID
        try:
            self._repo.set_head(target)
        except (pygit2.GitError, ValueError):
            # If it fails as reference, try as commit ID
            try:
                oid = pygit2.Oid(hex=target)
                self._repo.set_head(oid)
            except (pygit2.GitError, ValueError):
                # Re-raise original error
                self._repo.set_head(target)

    def list_references(self) -> list[GitRef]:
        # Get actual reference objects instead of just names
        ref_objects = []
        for ref_name in self._repo.references:
            ref_objects.append(self._repo.references[ref_name])

        ret = self._create_git_refs(ref_objects, is_remote=False, repo=self._repo)
        _log_git_call("list_references", retval=ret)
        return ret

    @staticmethod
    def _create_git_refs_from_raw_repo(repo, remote_refs, is_remote=True):
        """Helper to create GitRef objects from a raw pygit2.Repository."""
        temp_repo_wrapper = Pygit2Repository(repo)
        return temp_repo_wrapper._create_git_refs(remote_refs, is_remote=is_remote, repo=repo)

    def _create_git_refs(self, refs, is_remote=False, repo=None):
        """Create GitRef objects from pygit2 reference objects"""
        git_refs = []

        # For remote refs, collect all refs first to handle ^{} pairs
        if is_remote:
            ref_dict = {}
            for ref in refs:
                ref_dict[ref.name] = ref

            # Process refs, preferring ^{} versions for tags
            processed_refs = set()
            for ref in refs:
                ref_name = ref.name
                if ref_name in processed_refs:
                    continue

                if ref_name.startswith('refs/tags/') and ref_name.endswith('^{}'):
                    # This is a dereferenced tag - use it and mark the base tag as processed
                    base_name = ref_name[:-3]  # Remove '^{}'
                    processed_refs.add(base_name)
                    processed_refs.add(ref_name)

                    # Create GitRef with clean name but dereferenced target
                    target = str(ref.oid) if hasattr(ref, 'oid') else str(ref.target)
                    git_refs.append(GitRef(base_name, target, GitRefType.TAG, is_remote, True))

                elif ref_name.startswith('refs/tags/'):
                    # Check if there's a ^{} version
                    deref_name = ref_name + '^{}'
                    if deref_name in ref_dict:
                        # Skip this one, the ^{} version will be processed
                        continue
                    else:
                        # No ^{} version, process this tag normally
                        processed_refs.add(ref_name)
                        target = str(ref.oid) if hasattr(ref, 'oid') else str(ref.target)
                        git_refs.append(GitRef(ref_name, target, GitRefType.TAG, is_remote, False))

                else:
                    # Non-tag ref, process normally
                    processed_refs.add(ref_name)
                    self._process_single_ref(ref, git_refs, is_remote, repo)
        else:
            # Local refs - process normally with dereferencing
            for ref in refs:
                self._process_single_ref(ref, git_refs, is_remote, repo)

        return git_refs

    def _process_single_ref(self, ref, git_refs, is_remote, repo):
        """Process a single reference"""
        try:
            ref_name = ref.name

            # Extract target based on object type
            if hasattr(ref, 'target'):
                # Local Reference object
                target = str(ref.target)
            elif hasattr(ref, 'oid'):
                # Remote reference object (from list_heads)
                target = str(ref.oid)
            else:
                # Unknown object type, skip
                return

            # Determine ref type and flags
            if ref_name.startswith('refs/heads/'):
                ref_type = GitRefType.BRANCH
                is_annotated = False
                ref_is_remote = False
            elif ref_name.startswith('refs/remotes/'):
                if ref_name.endswith('/HEAD'):
                    ref_type = GitRefType.HEAD
                    is_annotated = False
                    ref_is_remote = True
                else:
                    ref_type = GitRefType.BRANCH
                    is_annotated = False
                    ref_is_remote = True
            elif ref_name.startswith('refs/tags/'):
                ref_type = GitRefType.TAG
                ref_is_remote = is_remote  # Tags use the method parameter
                # Check if it's an annotated tag and dereference to commit
                try:
                    if hasattr(ref, 'target'):
                        # Local reference
                        obj = repo.get(ref.target)
                    else:
                        # Remote reference
                        obj = repo.get(ref.oid)
                    is_annotated = obj.type == pygit2.enums.ObjectType.TAG

                    # For annotated tags, dereference to get the commit ID
                    if is_annotated:
                        commit = obj.peel(pygit2.enums.ObjectType.COMMIT)
                        target = str(commit.id)
                    # For lightweight tags, target is already the commit ID
                except Exception:
                    is_annotated = False
            else:
                ref_type = GitRefType.HEAD
                is_annotated = False
                ref_is_remote = is_remote

            git_refs.append(GitRef(ref_name, target, ref_type, ref_is_remote, is_annotated))
        except Exception:
            # Skip refs that can't be resolved
            pass

    def get_remotes(self) -> list[Any]:
        ret = self._repo.remotes
        _log_git_call("get_remotes", retval=[name for name in self._repo.remotes.names()])
        return ret

    def get_remote(self, name: str) -> Any:
        ret = self._repo.remotes[name]
        _log_git_call("get_remote", name, retval=ret)
        return ret

    def create_remote(self, name: str, url: str) -> Any:
        ret = self._repo.remotes.create(name, url)
        _log_git_call("create_remote", name, url, retval=ret)
        return ret

    def set_remote_url(self, name: str, url: str):
        self._repo.remotes.set_url(name, url)
        _log_git_call("set_remote_url", name, url)

    def local_branches(self) -> list[str]:
        ret = list(self._repo.branches.local)
        _log_git_call("local_branches", retval=ret)
        return ret

    def create_tracking_branch(self, name: str, commit_id: str, upstream: str) -> None:
        _log_git_call("create_tracking_branch", name, commit_id, upstream)
        commit = self._repo.get(commit_id)
        branch = self._repo.branches.local.create(name, commit, force=True)
        branch.upstream = self._repo.branches.remote[upstream]

    def get_commit_date(self, commit_id: str) -> int:
        commit = self._repo.get(commit_id)
        _log_git_call("get_commit_date", commit_id, retval=commit.commit_time)
        return commit.commit_time

    def get_commit_author(self, commit_id: str) -> tuple[str, str]:
        commit = self._repo.get(commit_id)
        ret = (commit.author.name, commit.author.email)
        _log_git_call("get_commit_author", commit_id, retval=ret)
        return ret

    def get_signature(self, rev: str) -> tuple[bytes, bytes] | None:
        result = self._get_signature(rev)
        _log_git_call("get_signature", rev, retval='<signed>' if result else None)
        return result

    def _get_signature(self, rev: str) -> tuple[bytes, bytes] | None:
        try:
            obj = self._repo.revparse_single(rev)
        except (pygit2.GitError, KeyError, ValueError):
            return None

        # Try the resolved object's own signature first: the signature of an
        # annotated tag, or of a commit. git does not verify it, it only
        # stores and extracts it.
        result = self._extract_gpg_signature(obj)
        if result is not None:
            return result

        # If the object is an (unsigned) annotated tag, or a lightweight tag
        # reference resolving to a tag/commit, fall back to the commit it points
        # at: a signed release is commonly a tag pointing at a signed commit.
        if getattr(obj, 'type', None) == pygit2.enums.ObjectType.COMMIT:
            return None
        try:
            commit = obj.peel(pygit2.enums.ObjectType.COMMIT)
        except (pygit2.GitError, ValueError):
            return None
        return self._extract_gpg_signature(commit)

    @classmethod
    def _extract_gpg_signature(cls, obj) -> tuple[bytes, bytes] | None:
        """Return (signature, signed_payload) for a commit/tag, or None."""
        if getattr(obj, 'type', None) == pygit2.enums.ObjectType.TAG:
            # pygit2 has no gpg_signature for tags, parse the raw tag object
            try:
                return cls._split_tag_signature(obj.read_raw())
            except (pygit2.GitError, ValueError):
                return None
        try:
            signature, payload = obj.gpg_signature
        except (AttributeError, pygit2.GitError, ValueError):
            return None
        if not signature or not payload:
            return None
        return bytes(signature), bytes(payload)

    @staticmethod
    def _split_tag_signature(raw: bytes) -> tuple[bytes, bytes] | None:
        """Split a raw annotated tag object into (signature, signed_payload).

        A signed tag has its signature appended to the message. Like git
        (parse_signed_buffer()), the signature starts at the last line that
        begins with a signature header, and everything before it is the
        signed payload. Returns None for an unsigned tag.
        """
        start = None
        offset = 0
        for line in raw.splitlines(keepends=True):
            if line.startswith(_SIGNATURE_HEADERS):
                start = offset
            offset += len(line)
        if start is None:
            return None
        payload, signature = raw[:start], raw[start:]
        if not payload or not signature:
            return None
        return signature, payload

    def fetch_remote(self, remote, refspec: str | None = None, callbacks=None):
        _log_git_call("fetch_remote", str(remote.name), refspec)
        if refspec:
            remote.fetch([refspec], callbacks=callbacks)
        else:
            remote.fetch(callbacks=callbacks)

    def fetch_remote_with_tags(self, remote, refspec: str | None = None, callbacks=None):
        """Fetch from remote including tags."""
        _log_git_call("fetch_remote_with_tags", str(remote.name), refspec)
        if refspec:
            # Combine provided refspec with tag refspec
            refspecs = [refspec, '+refs/tags/*:refs/tags/*']
        else:
            # Combine default fetch refspecs with tag refspec
            refspecs = list(remote.fetch_refspecs) + ['+refs/tags/*:refs/tags/*']
        remote.fetch(refspecs, callbacks=callbacks)

    def fetch_tag(self, remote, name: str, callbacks=None) -> bool:
        _log_git_call("fetch_tag", str(remote.name), name)
        ref_name = f'refs/tags/{name}'
        # Download the tag's objects. libgit2 doesn't move an existing local
        # tag on fetch, even with a forced refspec, so a tag moved or
        # re-created on the remote (e.g. signed afterwards) would keep its
        # old target: point the local tag at the remote one afterwards.
        remote.fetch([f'+{ref_name}:{ref_name}'], callbacks=callbacks)
        target = None
        for head in remote.list_heads(callbacks=callbacks):
            if head.name == ref_name:
                target = head.oid
                break
        if target is None or target not in self._repo:
            return False
        self._repo.references.create(ref_name, target, force=True)
        return True

    def free(self):
        _log_git_call("free")
        self._repo.free()


class Pygit2Backend(GitBackend):
    def __init__(self):
        if not HAS_PYGIT2:
            raise ImportError("pygit2 not available")
        self._apply_network_timeouts()

    @staticmethod
    def _apply_network_timeouts():
        """Configure libgit2 network timeouts from Picard environment variables.

        Reads ``PICARD_GIT_CONNECT_TIMEOUT`` and ``PICARD_GIT_TIMEOUT`` (both in
        seconds) and applies them to the libgit2 global settings, converting to
        milliseconds. A value of 0 leaves the corresponding libgit2/OS default in
        place. Each setting is guarded with ``hasattr`` and any failure to apply
        is logged and ignored rather than preventing the backend from
        initializing.
        """
        connect_timeout = parse_int_env(
            GIT_CONNECT_TIMEOUT_ENV, DEFAULT_GIT_CONNECT_TIMEOUT, minimum=0, maximum=MAX_GIT_TIMEOUT
        )
        server_timeout = parse_int_env(
            GIT_SERVER_TIMEOUT_ENV, DEFAULT_GIT_SERVER_TIMEOUT, minimum=0, maximum=MAX_GIT_TIMEOUT
        )

        # (setting attribute name, value in seconds)
        for attr, seconds in (
            ('server_connect_timeout', connect_timeout),
            ('server_timeout', server_timeout),
        ):
            if seconds <= 0:
                continue
            if not hasattr(pygit2.settings, attr):
                log.debug('libgit2 build lacks %s; skipping git timeout setup', attr)
                continue
            try:
                setattr(pygit2.settings, attr, seconds * 1000)
                log.debug('Set libgit2 %s to %d seconds', attr, seconds)
            except (pygit2.GitError, OSError, ValueError) as e:
                log.warning('Failed to set libgit2 %s: %s', attr, e)

    @staticmethod
    def _raw(repo: GitRepository):
        """Return the underlying pygit2 repository for a Pygit2Repository.

        All repositories created by this backend are Pygit2Repository instances;
        the assertion documents and enforces that invariant for the type checker.
        """
        assert isinstance(repo, Pygit2Repository)
        return repo._repo

    def create_repository(self, path: Path) -> GitRepository:
        _log_git_call("create_repository", str(path))
        try:
            repo = pygit2.Repository(str(path))
            return Pygit2Repository(repo)
        except pygit2.GitError as e:
            raise GitRepositoryError(f"Failed to open repository at '{path}': {e}") from e

    def init_repository(self, path: Path, bare: bool = False) -> GitRepository:
        _log_git_call("init_repository", str(path), bare)
        repo = pygit2.init_repository(str(path), bare=bare)
        return Pygit2Repository(repo)

    def create_commit(
        self, repo: GitRepository, message: str, author_name: str = "Test", author_email: str = "test@example.com"
    ) -> str:
        pygit_repo = self._raw(repo)
        index = pygit_repo.index
        index.add_all()
        index.write()
        tree = index.write_tree()
        author = pygit2.Signature(author_name, author_email)
        commit_id = pygit_repo.create_commit('refs/heads/main', author, author, message, tree, [])
        pygit_repo.set_head('refs/heads/main')
        ret = str(commit_id)
        _log_git_call("create_commit", message, author_name, author_email, retval=ret)
        return ret

    def create_tag(
        self,
        repo: GitRepository,
        tag_name: str,
        commit_id: str,
        message: str = "",
        author_name: str = "Test",
        author_email: str = "test@example.com",
    ):
        _log_git_call("create_tag", tag_name, commit_id, message)
        pygit_repo = self._raw(repo)
        author = pygit2.Signature(author_name, author_email)
        pygit_repo.create_tag(tag_name, commit_id, pygit2.enums.ObjectType.COMMIT, author, message)

    def create_branch(self, repo: GitRepository, branch_name: str, commit_id: str):
        _log_git_call("create_branch", branch_name, commit_id)
        pygit_repo = self._raw(repo)
        # Create branch reference pointing to the commit
        pygit_repo.create_reference(f'refs/heads/{branch_name}', commit_id)

    def add_and_commit_files(
        self, repo: GitRepository, message: str, author_name: str = "Test", author_email: str = "test@example.com"
    ) -> str:
        try:
            pygit_repo = self._raw(repo)
            index = pygit_repo.index
            index.add_all()
            index.write()
            tree = index.write_tree()
            author = pygit2.Signature(author_name, author_email)

            # Get current HEAD as parent, or empty list if no commits yet
            try:
                parent = [pygit_repo.head.target]
            except pygit2.GitError:
                parent = []

            commit_id = pygit_repo.create_commit('refs/heads/main', author, author, message, tree, parent)
            if not parent:  # First commit, set HEAD
                pygit_repo.set_head('refs/heads/main')
            ret = str(commit_id)
            _log_git_call("add_and_commit_files", message, author_name, author_email, retval=ret)
            return ret
        except pygit2.GitError as e:
            raise GitCommitError(f"Failed to create commit: {e}") from e

    def create_reference(self, repo: GitRepository, ref_name: str, commit_id: str):
        _log_git_call("create_reference", ref_name, commit_id)
        pygit_repo = self._raw(repo)
        pygit_repo.create_reference(ref_name, commit_id)

    def set_head_detached(self, repo: GitRepository, commit_id: str):
        _log_git_call("set_head_detached", commit_id)
        pygit_repo = self._raw(repo)

        # To create a true detached HEAD, we need to make HEAD point directly to a commit
        # rather than to a branch reference
        oid = pygit2.Oid(hex=commit_id)

        # Delete the HEAD symbolic reference and create a direct reference
        try:
            # Remove the symbolic HEAD reference
            head_ref = pygit_repo.references['HEAD']
            head_ref.delete()
        except (KeyError, pygit2.GitError):
            # HEAD reference may not exist or may not be deletable
            pass

        # Create a new HEAD that points directly to the commit
        pygit_repo.references.create('HEAD', oid, force=True)
        pygit_repo.checkout_head()

    def clone_repository(self, url: str, path: Path, **options) -> GitRepository:
        _log_git_call("clone_repository", url, str(path), **options)
        callbacks = options.pop('callbacks', None)
        if callbacks and isinstance(callbacks, Pygit2RemoteCallbacks):
            options['callbacks'] = callbacks._callbacks
        elif callbacks:
            # Handle backend callbacks
            options['callbacks'] = callbacks._callbacks
        repo = pygit2.clone_repository(url, str(path.absolute()), **options)
        return Pygit2Repository(repo)

    def fetch_remote_refs(self, url: str, **options) -> list[GitRef] | None:
        _log_git_call("fetch_remote_refs", url, **options)

        # Check if we can use an existing repository
        repo_path = options.get('repo_path')
        if repo_path and Path(repo_path).exists() and (Path(repo_path) / '.git').exists():
            try:
                repo = pygit2.Repository(str(repo_path))

                # Get all references and filter to show clean branch names
                all_refs = [repo.references[name] for name in repo.references]
                git_refs = Pygit2Repository._create_git_refs_from_raw_repo(repo, all_refs, is_remote=False)

                return self._filter_refs_for_display(git_refs)
            except Exception as e:
                log.debug('Failed to use existing repo at %s: %s', repo_path, e)
                # Fall through to temporary repository method

        # Fallback to temporary bare repository
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                repo = pygit2.init_repository(tmpdir, bare=True)
                remote = repo.remotes.create('origin', url)

                use_callbacks = options.get('use_callbacks', True)
                if use_callbacks:
                    callbacks = self.create_remote_callbacks()
                    remote_refs = remote.list_heads(callbacks=callbacks._callbacks)
                else:
                    remote_refs = remote.list_heads()

                return Pygit2Repository._create_git_refs_from_raw_repo(repo, remote_refs, is_remote=True)
        except Exception as e:
            log.warning('Failed to fetch remote refs from %s: %s', url, e)
            return None

    def _filter_refs_for_display(self, git_refs):
        """Filter refs to show clean branch names (local over remote)."""
        local_branches = {r.shortname for r in git_refs if r.ref_type == GitRefType.BRANCH and not r.is_remote}

        filtered = []
        for ref in git_refs:
            # Skip remote branches if local equivalent exists
            if (
                ref.ref_type == GitRefType.BRANCH
                and ref.is_remote
                and ref.shortname.startswith('origin/')
                and ref.shortname[7:] in local_branches
            ):
                continue
            # Skip remote HEAD references
            if ref.ref_type == GitRefType.HEAD and ref.is_remote:
                continue
            filtered.append(ref)

        return filtered

    def create_remote_callbacks(self) -> GitRemoteCallbacks:
        _log_git_call("create_remote_callbacks")
        return Pygit2RemoteCallbacks()

    def get_config_value(self, key: str, default: str = '') -> str:
        try:
            cfg = pygit2.Config.get_global_config()
            if key in cfg:
                ret = cfg[key]
                _log_git_call("get_config_value", key, retval=ret)
                return ret
        except Exception:
            pass
        _log_git_call("get_config_value", key, retval=default)
        return default
