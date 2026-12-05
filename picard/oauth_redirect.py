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

"""Receive the redirect of the browser at the end of an OAuth authorization, without the GUI.

At the end of an authorization (see :meth:`picard.oauth.OAuthManager.get_authorization_url`)
the browser is redirected to Picard on the loopback address, with a code and the
state of the authorization. The state tells which authorization, and so which
OAuth manager, the code is for; the code is exchanged for the tokens, and the
callback given when the authorization was begun is called.

The redirect is received by the browser integration of the GUI when it runs,
otherwise by :class:`LoginRedirectReceiver`; both complete the authorization
with :func:`receive_login_redirect`. When the browser runs on another machine
and could not reach Picard, the address it was redirected to can be given by
hand to :func:`finish_login_redirect`.
"""

from http.server import (
    BaseHTTPRequestHandler,
    HTTPServer,
)
from socketserver import BaseServer
import threading
from typing import (
    Any,
    NamedTuple,
)
from urllib.parse import (
    parse_qs,
    urlparse,
)

from picard import log
from picard.browser import auth_responses
from picard.browser.ports import create_listening_server
from picard.const import BROWSER_INTEGRATION_LOCALIP
from picard.oauth import (
    OAuthInvalidStateError,
    OAuthManager,
    PendingAuthorization,
)
from picard.services import services
from picard.util.thread import to_main


class LoginRedirect(NamedTuple):
    """The query the browser was redirected with at the end of a login."""

    state: str
    code: str = ''
    error: str = ''
    error_description: str = ''


def parse_login_redirect(query: str) -> 'LoginRedirect | None':
    """The redirect in ``query``, the query of the ``/auth`` request the browser was sent to.

    Returns None when it has no ``state``, or neither a ``code`` nor an ``error``.
    """
    args = parse_qs(query)

    def value(key: str) -> str:
        return args.get(key, [''])[0]

    if not value('state') or not (value('code') or value('error')):
        return None
    return LoginRedirect(value('state'), value('code'), value('error'), value('error_description'))


def finish_login_redirect(redirect: LoginRedirect) -> None:
    """Complete a login with a redirect given by hand.

    For a browser that could not reach Picard (it runs on another machine); a
    redirect that reaches Picard is handled by :func:`receive_login_redirect`.
    The callback given when the login was begun (e.g. to
    :func:`picard.mblogin.start_login`) is called when it is done. It must
    be the same process: the URL and the code are bound to secrets kept in
    memory (PKCE, and the state).

    Raises :class:`~picard.oauth.OAuthInvalidStateError` if the redirect is not
    that of a login begun in this process (or was already used).
    """
    manager, authorization = _pending_authorization(redirect.state)
    _complete_login(redirect, manager, authorization)


def receive_login_redirect(query: str) -> tuple[int, str]:
    """Handle the redirect of the browser at the end of a login, as an HTTP server receives it.

    ``query`` is the query of the ``/auth`` request. Returns the status and the
    HTML page to answer with. It is meant to be called in the thread of the
    server: the state is checked at once, so that the browser is told when the
    redirect is not that of a login begun by this Picard, and the login is
    completed on the main thread. Used by the browser integration and by
    :class:`LoginRedirectReceiver`.
    """
    redirect = parse_login_redirect(query)
    if redirect is None:
        # The endpoint was likely called by something other than the redirect of the provider.
        log.warning("Login: invalid OAuth callback parameters")
        return 400, auth_responses.error_page()
    try:
        manager, authorization = _pending_authorization(redirect.state)
    except OAuthInvalidStateError:
        # An invalid state often means a different Picard instance is
        # responding (e.g. Picard was restarted during the login).
        log.warning("Login: invalid OAuth state parameter")
        return 400, auth_responses.error_page()
    to_main(_complete_login, redirect, manager, authorization)
    if redirect.code:
        return 200, auth_responses.success_page()
    log.info("Login: authorization denied: %s", redirect.error_description or redirect.error)
    return 200, auth_responses.cancelled_page(redirect.error, redirect.error_description)


def _pending_authorization(state: str) -> tuple[OAuthManager, PendingAuthorization]:
    """The authorization begun with ``state``, and the manager of the provider it was begun on.

    The state is used once: it is forgotten. Raises
    :class:`~picard.oauth.OAuthInvalidStateError` if no manager began it.
    """
    for manager in services().webservice.oauth_managers():
        try:
            return manager, manager.verify_state(state)
        except OAuthInvalidStateError:
            pass
    raise OAuthInvalidStateError


def _complete_login(redirect: LoginRedirect, manager: OAuthManager, authorization: PendingAuthorization) -> None:
    """Exchange the code of a redirect whose state was verified, or report the refusal."""
    if redirect.code:
        manager.exchange_authorization_code(redirect.code, authorization)
    else:
        authorization.callback(successful=False, error_msg=redirect.error_description or redirect.error)


class LoginRedirectReceiver:
    """Receive the redirect of the browser at the end of a login, on the loopback address.

    It answers the ``/auth`` redirect only (see :func:`receive_login_redirect`,
    which completes the login), unlike the browser integration of the GUI, and
    stops once it got the redirect of the login. It listens on a port of the
    range of the browser integration (see :mod:`picard.browser.ports`).
    """

    PATH = '/auth'

    def __init__(self) -> None:
        self._server: HTTPServer | None = None

    @property
    def is_running(self) -> bool:
        return self._server is not None

    @property
    def redirect_uri(self) -> 'str | None':
        """The address the browser is to be redirected to, or None if it is not running."""
        if self._server is None:
            return None
        return f'http://{BROWSER_INTEGRATION_LOCALIP}:{self._server.server_address[1]}{self.PATH}'

    def start(self) -> bool:
        """Listen on the first free port of the range; return whether one was found."""
        self.stop()
        self._server = create_listening_server(HTTPServer, BROWSER_INTEGRATION_LOCALIP, self._make_handler())
        if self._server is None:
            log.warning("Login: no free port to receive the redirect of the browser")
            return False
        log.debug("Login: waiting for the redirect of the browser on port %d", self._server.server_address[1])
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return True

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()

    def _stop_server(self, server: BaseServer) -> None:
        """Stop ``server`` if it is still the one listening (not one started since)."""
        if self._server is server:
            self.stop()

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path != receiver.PATH:
                    self._respond(404, auth_responses.error_page())
                    return
                status, page = receive_login_redirect(parsed.query)
                if status == 200:
                    # The redirect of the login: nothing more to receive. The
                    # server cannot be shut down from its own thread. Queued
                    # before the answer, so it is when the browser has the page.
                    to_main(receiver._stop_server, self.server)
                self._respond(status, page)

            def _respond(self, status: int, content: str) -> None:
                self.send_response(status)
                self.send_header('Content-Type', 'text/html')
                self.send_header('Cache-Control', 'max-age=0')
                self.end_headers()
                self.wfile.write(content.encode())

            def log_message(self, format: str, *args: Any) -> None:
                # The request line holds the authorization code: never log it.
                pass

        return Handler
