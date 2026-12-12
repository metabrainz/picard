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

"""What identifies an OAuth 2.0 authorization server, and Picard to it."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from picard.config import get_config
from picard.util.qt import UrlScheme


@dataclass(frozen=True)
class OAuthStorage:
    """Where the authorization on a provider is kept.

    The keys are '<prefix>_refresh_token', '<prefix>_username', ... of a
    configuration section: ``config.persist`` for Picard itself, the persist
    section of a plugin for a plugin. They have to be declared as options of
    that section, with the types of the 'oauth_*' ones of picard/options.py.
    """

    # Gives the section. It is asked for at each access, as the configuration
    # it belongs to can be replaced.
    section: Callable[[], Any]
    prefix: str


def _persist() -> Any:
    return get_config().persist


def persist_storage(prefix: str) -> OAuthStorage:
    """The storage of an authorization in ``config.persist``, under keys that start with ``prefix``."""
    return OAuthStorage(section=_persist, prefix=prefix)


@dataclass(frozen=True)
class OAuthProvider:
    """An OAuth 2.0 authorization server (authorization code flow with PKCE) and Picard's registration on it.

    The server is reached over HTTPS, on the default port, unless ``scheme``
    and ``port`` say otherwise (e.g. a local server, to test a service).

    This is configuration only: it holds no state and does no I/O. A service
    that needs the user to log in refers to a provider. There is one
    authorization per provider, kept in its storage.
    """

    # Short identifier, e.g. 'metabrainz'.
    name: str
    host: str
    client_id: str
    storage: OAuthStorage
    # None for a public client, which relies on PKCE alone.
    client_secret: str | None = None
    authorize_path: str = '/oauth2/authorize'
    token_path: str = '/oauth2/token'
    revoke_path: str = '/oauth2/revoke'
    userinfo_path: str = '/oauth2/userinfo'
    scheme: UrlScheme = 'https'
    port: int = 443

    def __post_init__(self):
        if self.scheme not in {'http', 'https'}:
            raise ValueError(f"OAuth provider {self.name!r}: unsupported scheme {self.scheme!r}")
