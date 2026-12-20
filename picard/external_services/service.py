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

"""What describes an external service, and the credentials it needs."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import (
    Any,
    TypeAlias,
)

from picard.config import get_config
from picard.external_services.oauth_provider import OAuthProvider


def _setting() -> Any:
    return get_config().setting


@dataclass(frozen=True)
class ApiKeyAuth:
    """A key the user gets from the service and gives to Picard."""

    # The name of the option the key is kept in.
    option: str
    # The page where the user gets a key: a key of PICARD_URLS, or None.
    get_key_url: str | None = None
    # Gives the section of the option: config.setting for Picard itself, the
    # options of a plugin for a plugin. It is asked for at each access, as the
    # configuration it belongs to can be replaced.
    section: Callable[[], Any] = _setting


@dataclass(frozen=True)
class OAuth2Auth:
    """A login on an OAuth 2.0 provider, which authorizes Picard for some scopes."""

    provider: OAuthProvider
    # Space-separated, as OAuth 2.0 has them.
    scopes: str


# A way of giving a service access.
Credential: TypeAlias = ApiKeyAuth | OAuth2Auth


@dataclass(frozen=True)
class ExternalService:
    """A service Picard talks to, as the user sees it.

    It describes the service only: the credentials themselves are kept in the
    configuration, and the requests are made by the web service.
    """

    # Short identifier, e.g. 'musicbrainz'.
    id: str
    # Marked with N_(), translated where it is shown.
    title: str
    # The ways of giving Picard access, the preferred first; empty if the
    # service needs nothing. A service may accept several, e.g. a login, or a
    # key for requests that need no user.
    credentials: tuple[Credential, ...] = ()
