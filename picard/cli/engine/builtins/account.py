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

"""The login on MusicBrainz, which ``service login`` and ``service logout`` run for MusicBrainz.

MusicBrainz sends the browser back to Picard at the end of a login, on the
loopback address. The login listens there (as the browser integration of the
GUI does) and prints the address to open; once Picard is authorized in the
browser, running ``service login musicbrainz`` again finishes it. When the
browser runs on another machine (over ssh) the redirect cannot reach Picard: the
page fails to load, and its address, given to ``service login musicbrainz
<address>``, finishes the login just the same.

The tokens are kept in the configuration, as the GUI does, so a login of the
GUI is used as it is, and the other way round.
"""

from typing import Any
from urllib.parse import urlparse

from picard import (
    mblogin,
    oauth_redirect,
)
from picard.browser.ports import port_range
from picard.cli.engine.builtins.helpers import (
    TIMEOUT_SHORT,
    drain,
    join_notes,
)
from picard.cli.engine.commands import EngineSession
from picard.cli.engine.result import (
    EngineItemResult,
    EngineResult,
)
from picard.const import BROWSER_INTEGRATION_LOCALIP
from picard.external_services.metabrainz import metabrainz_oauth_manager
from picard.oauth import OAuthInvalidStateError


class _PendingLogin:
    """A login begun and not finished yet: the address to open, and what receives the redirect.

    The address is kept, so that running the login again gives the same one
    rather than beginning another login.
    """

    def __init__(self) -> None:
        self.receiver = oauth_redirect.LoginRedirectReceiver()
        self.url: str | None = None
        self.outcome: dict[str, Any] = {}

    def start(self) -> str:
        """Begin the login and return the address to open."""
        self.outcome.clear()
        redirect_uri = self.receiver.redirect_uri if self.receiver.start() else None
        if redirect_uri is None:
            # Nothing can listen: the address of the failed redirect has to be given by hand.
            redirect_uri = f'http://{BROWSER_INTEGRATION_LOCALIP}:{port_range()[0]}/auth'
        self.url = mblogin.start_login(self._finished, redirect_uri)
        return self.url

    def _finished(self, successful: bool, error_msg: str | None) -> None:
        self.outcome.update(successful=successful, error=error_msg)

    def end(self) -> None:
        self.receiver.stop()
        self.url = None


# The login being made. One per process, as the OAuth state it relies on.
_pending = _PendingLogin()


def _account_item(status: str, **data: Any) -> EngineItemResult:
    """An item for the account, which has no handle."""
    return EngineItemResult(handle='', status=status, data=data)


def _waiting(url: str, notes: list[str] | None, invocation: str) -> EngineResult:
    message = (
        f"open this address and authorize Picard, then run '{invocation}' again; if the browser "
        f"could not reach Picard (another machine), give the address it shows: {invocation} <address>"
    )
    return EngineResult(
        items=[_account_item('authorization_required', url=url)],
        message=join_notes([message, *(notes or [])]),
    )


def _redirect_in(text: str) -> oauth_redirect.LoginRedirect | None:
    """The redirect in ``text``: the address the browser was sent to, or its query."""
    text = text.strip()
    query = urlparse(text).query if '://' in text else text.lstrip('?')
    return oauth_redirect.parse_login_redirect(query)


def _finish(session: EngineSession, redirect: oauth_redirect.LoginRedirect, invocation: str) -> EngineResult:
    """Finish the pending login with ``redirect``, and say how it went."""
    try:
        oauth_redirect.finish_login_redirect(redirect)
    except OAuthInvalidStateError:
        return EngineResult(
            items=[
                _account_item('login_failed', error=f"this is not the address of the login begun with '{invocation}'")
            ]
        )
    notes: list[str] = []
    drain(session, TIMEOUT_SHORT, notes, doing="finishing the login")
    return _report(join_notes(notes))


def _report(message: str = '') -> EngineResult:
    """How the pending login went: a timeout while it is not done yet."""
    outcome = _pending.outcome
    if not outcome:
        return EngineResult(items=[_account_item('timeout')], message=message)
    _pending.end()
    if not outcome['successful']:
        error = outcome['error'] or "the login failed"
        return EngineResult(items=[_account_item('login_failed', error=error)], message=message)
    return EngineResult(
        items=[_account_item('logged_in', username=metabrainz_oauth_manager().username)], message=message
    )


def login_musicbrainz(session: EngineSession, address: 'str | None', invocation: str) -> EngineResult:
    """Begin the login on MusicBrainz, or finish it with ``address``, the one the browser was sent to.

    ``invocation`` is how the user ran it, which the messages tell to run again.
    """
    if address:
        redirect = _redirect_in(address)
        if redirect is None:
            return EngineResult.failure(
                f"{invocation}: not the address the browser was sent to (it has a code and a state)"
            )
        if _pending.url is None:
            return EngineResult.failure(f"{invocation}: no login begun in this session; run '{invocation}' first")
        return _finish(session, redirect, invocation)

    oauth_manager = metabrainz_oauth_manager()
    if oauth_manager.is_logged_in():
        _pending.end()
        return EngineResult(items=[_account_item('logged_in', username=oauth_manager.username)])
    if _pending.url is None:
        return _waiting(_pending.start(), None, invocation)
    # If the browser came back, the receiver completes the login on the main
    # thread: let it run (the shell does not while it waits for a command).
    notes: list[str] = []
    drain(session, TIMEOUT_SHORT, notes, doing="waiting for the login")
    if _pending.outcome:
        return _report(join_notes(notes))
    # The browser has not come back yet.
    return _waiting(_pending.url, notes, invocation)


def logout_musicbrainz(session: EngineSession) -> EngineResult:
    """Revoke the authorization on MusicBrainz, and forget the tokens."""
    if not metabrainz_oauth_manager().is_authorized():
        return EngineResult(items=[_account_item('not_logged_in')])

    outcome: dict[str, Any] = {}

    def finished(successful: bool, error_msg: str | None) -> None:
        outcome.update(successful=successful, error=error_msg)

    notes: list[str] = []
    mblogin.logout(finished)
    drain(session, TIMEOUT_SHORT, notes, doing="logging out")
    message = join_notes(notes)
    if not outcome:
        return EngineResult(items=[_account_item('timeout')], message=message)
    if not outcome['successful']:
        error = outcome['error'] or "the logout failed"
        return EngineResult(items=[_account_item('logout_failed', error=error)], message=message)
    return EngineResult(items=[_account_item('logged_out')], message=message)
