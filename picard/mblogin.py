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

"""Log in to MusicBrainz and out, without the GUI.

The login uses OAuth (see :class:`picard.oauth.OAuthManager`): the user opens
the URL of :func:`start_login` in a browser and authorizes Picard, and the
browser is redirected to Picard on the loopback address with a code, which is
exchanged for the tokens. Once the tokens are known, the name of the user is
fetched and the user's collections are loaded. (MusicBrainz no longer offers
the "out of band" flow, where it showed the code for the user to copy.)

The redirect of the browser is received as for any OAuth authorization, see
:mod:`picard.oauth_redirect`.

This module is the MusicBrainz login only: the scopes, the name of the user
and the collections are MusicBrainz's. Another service that logs in with OAuth
would have a module of its own, using :mod:`picard.oauth_redirect` the same way.

A frontend decides how the URL is opened; the GUI opens a browser, a console
prints the URL.

Every ``callback`` is called with ``(successful, error_msg)`` when it is done.
"""

from collections.abc import Callable
from functools import partial
from typing import Any

from picard.collection import load_user_collections
from picard.external_services.builtins import MUSICBRAINZ_AUTH
from picard.oauth import OAuthManager
from picard.services import services


LoginCallback = Callable[[bool, str | None], Any]


def _oauth_manager() -> OAuthManager:
    return services().webservice.oauth_manager


def start_login(callback: LoginCallback, redirect_uri: str) -> str:
    """Begin a login, and return the URL the user has to open to authorize Picard.

    ``redirect_uri`` is the address the redirect of the browser is received at.
    ``callback`` is called when the login completes, once the redirect is
    received (see :func:`picard.oauth_redirect.receive_login_redirect`).
    """
    return _oauth_manager().get_authorization_url(
        MUSICBRAINZ_AUTH.scopes, partial(_authorization_finished, callback), redirect_uri
    )


def logout(callback: LoginCallback) -> None:
    """Log out: revoke the authorization on MusicBrainz, and forget the user's collections.

    The whole authorization is revoked, so every Picard using it is logged out.
    """
    _oauth_manager().revoke_tokens(partial(_logout_finished, callback))


def _authorization_finished(callback: LoginCallback, successful: bool = False, error_msg: str | None = None) -> None:
    if successful:
        _oauth_manager().fetch_username(partial(_login_finished, callback))
    else:
        callback(False, error_msg)


def _login_finished(callback: LoginCallback, successful: bool, error_msg: str | None) -> None:
    if successful:
        load_user_collections()
    callback(successful, error_msg)


def _logout_finished(callback: LoginCallback, successful: bool, error_msg: str | None) -> None:
    if successful:
        load_user_collections()
    callback(successful, error_msg)
