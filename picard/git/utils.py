# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024-2025 Philipp Wolfer
# Copyright (C) 2024-2026 Laurent Monin
# Copyright (C) 2026 Sanskar Mittal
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


"""Git URL and path utility functions."""

from functools import lru_cache
import os
from pathlib import Path
from urllib.parse import urlsplit

from picard.const.sys import IS_WIN


@lru_cache(maxsize=256)
def normalize_git_url(url: str) -> str:
    """Normalize git URL for comparison (expand local paths to absolute).

    Args:
        url: Git URL or local path

    Returns:
        str: Normalized URL
    """
    if not url:
        return url
    # Local paths (including file://) are made absolute. Remote URLs, with a
    # scheme or in scp-like syntax (git@host:path), are returned as they are.
    if is_local_path(url):
        # Strip file:// prefix if present
        if url.startswith('file://'):
            url = url[7:]
        # Expand ~ and make absolute
        expanded = os.path.expanduser(url)
        return os.path.abspath(expanded)
    return url


# Ports that are the default of their scheme, so leaving them out of a URL
# means the same repository.
_DEFAULT_PORTS = {'http': 80, 'https': 443, 'ssh': 22, 'git': 9418}


def git_url_identity(url: str) -> str:
    """Return a key identifying the repository a git URL points at.

    Used to compare URLs, for example with the registry: every way of writing
    the same remote repository gives the same key, so a registry policy can't
    be sidestepped with an alias. The scheme and user are ignored, the host is
    lowercased and a default port dropped, and a trailing ``/`` or ``.git`` is
    removed from the path. The path keeps its case, so ``Org/Repo`` and
    ``org/repo`` differ even on hosts that ignore it, like GitHub. Local paths
    give their absolute path, as with :func:`normalize_git_url`, and a URL that
    can't be parsed is returned as it is.

    The result is not a URL and must not be used to fetch from.
    """
    if not url:
        return url
    if is_local_path(url):
        return normalize_git_url(url)
    if '://' in url:
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            # Not a valid URL (e.g. 'https://[bad/x' or a non-numeric port),
            # git can't fetch it either: compare it as it is
            return url
        host = (parts.hostname or '').lower()
        if port is not None and port != _DEFAULT_PORTS.get(parts.scheme.lower()):
            host = f'{host}:{port}'
        path = parts.path
    else:
        # scp-like syntax: [user@]host:path
        host, path = url.split(':', 1)
        host = host.rsplit('@', 1)[-1].lower()
    path = path.strip('/')
    if path.endswith('.git'):
        path = path[:-4].rstrip('/')
    return f'{host}/{path}'


def is_local_path(url: str) -> bool:
    """Check if URL is a local path (not a remote git URL).

    Args:
        url: Git URL or local path

    Returns:
        bool: True if local path, False if remote URL

    Git supports several URL formats:
    - scheme://... (http, https, git, ssh, ftp, ftps, file, etc.)
    - [user@]host:path (scp-like syntax)
    - /absolute/path or ~/path or relative/path (local paths)
    """
    if not url:
        return False

    # If it has ://, it's a URL with a scheme (unless file://)
    if '://' in url:
        return url.startswith('file://')

    # Check for scp-like syntax: [user@]host:path
    # This format has a colon and no path separators before the colon.
    # Examples:
    #   git@github.com:user/repo.git
    #   github.com:user/repo.git
    #   host:path/to/repo
    # Exclusions for local paths:
    #   C:/repo, D:\repo, C:repo (Windows drive paths)
    #   ./dir:with-colon (explicit relative path)

    # Explicit local relative / home paths containing colons
    if url.startswith(('./', '../', '~/')):
        return True

    if ':' in url:
        prefix, suffix = url.split(':', 1)

        # Windows drive letter paths:
        # - C:/repo or D:\repo are always local paths
        # - C:repo is local only on Windows (drive-relative path)
        if len(prefix) == 1 and 'A' <= prefix.upper() <= 'Z':
            if IS_WIN or suffix.startswith(('/', '\\')):
                return True

        if prefix and '/' not in prefix and '\\' not in prefix and suffix:
            return False

    # Everything else is a local path
    return True


def get_local_path(url: str) -> Path | None:
    """Get normalized local path if URL is local, None otherwise.

    Args:
        url: Git URL or local path

    Returns:
        Path: Normalized local path if URL is local, None if remote
    """
    if not is_local_path(url):
        return None
    # Strip file:// prefix if present
    if url.startswith('file://'):
        url = url[7:]
    # Expand ~ and make absolute
    expanded = os.path.expanduser(url)
    return Path(os.path.abspath(expanded))


def get_local_repository_path(url: str) -> Path | None:
    """Get local repository path if URL is local git directory, None otherwise.

    Args:
        url: Git URL or local path

    Returns:
        Path: Normalized local git directory path if exists, None otherwise
    """
    local_path = get_local_path(url)
    if local_path and local_path.is_dir() and (local_path / '.git').exists():
        return local_path
    return None


def check_local_repo_dirty(url: str) -> bool:
    """Check if URL points to local git repo with uncommitted changes.

    Args:
        url: Git URL or local path

    Returns:
        bool: True if local repo has uncommitted changes, False otherwise
    """
    local_path = get_local_repository_path(url)
    if not local_path:
        return False

    try:
        from picard.git.factory import git_backend

        backend = git_backend()
        with backend.create_repository(local_path) as repo:
            status = repo.get_status()
            return bool(status)
    except Exception:
        return False
