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

"""The commands on the external services: ``service ls``, ``service login`` and ``service logout``.

An external service (MusicBrainz, AcoustID, ListenBrainz, those of the plugins)
lists the ways of giving Picard access to it, the preferred first. ``service
login`` gives it access in the way the service has, and ``service logout`` takes
it back:

- an OAuth login, which is that of MusicBrainz (see
  :mod:`~picard.cli.engine.builtins.account`);
- an API key, which the user gets from the service: it is stored in the
  configuration at once, as the login of MusicBrainz stores its tokens, so the
  GUI uses it as it is and the other way round.

A key is never shown, only whether there is one.
"""

from typing import Any

from picard.cli.engine.builtins.account import (
    login_musicbrainz,
    logout_musicbrainz,
)
from picard.cli.engine.builtins.helpers import (
    arg_first,
    arg_joined,
)
from picard.cli.engine.builtins.registry import command
from picard.cli.engine.commands import (
    EngineSession,
    UsageError,
)
from picard.cli.engine.result import (
    EngineItemResult,
    EngineResult,
)
from picard.config import get_config
from picard.const import PICARD_URLS
from picard.extension_points.external_services import (
    external_service,
    external_services,
)
from picard.external_services.metabrainz import (
    METABRAINZ_PROVIDER,
    metabrainz_oauth_manager,
)
from picard.external_services.service import (
    ApiKeyAuth,
    ExternalService,
    OAuth2Auth,
)
from picard.i18n import gettext as _


def _find(command_name: str, name: 'str | None') -> 'tuple[ExternalService | None, str]':
    """The service called ``name``, or None and why there is none."""
    if not name:
        raise UsageError
    try:
        return external_service(name), ''
    except KeyError:
        known = ', '.join(service.id for service in external_services())
        return None, f"{command_name}: unknown service '{name}' (known: {known})"


def _credential(service: ExternalService) -> 'ApiKeyAuth | OAuth2Auth | None':
    """The way ``service`` is given access, the preferred one if it has several, or None if it needs none."""
    return service.credentials[0] if service.credentials else None


def _key_url(credential: ApiKeyAuth) -> 'str | None':
    """The page where the user gets the key."""
    return PICARD_URLS.get(credential.get_key_url) if credential.get_key_url else None


def _has_key(credential: ApiKeyAuth) -> bool:
    return bool(credential.section()[credential.option])


def _session_names(credential: ApiKeyAuth) -> tuple[str, ...]:
    """The session options that hold the key of ``credential``: none for the options of a plugin."""
    return (credential.option,) if credential.section() is get_config().setting else ()


def _credential_item(service: ExternalService, credential: 'ApiKeyAuth | OAuth2Auth | None') -> EngineItemResult:
    """What ``service ls`` says about a way of giving ``service`` access: whether it is given."""
    data: dict[str, Any] = {'title': _(service.title)}
    if credential is None:
        status = 'no_credentials'
    elif isinstance(credential, ApiKeyAuth):
        status = 'key_set' if _has_key(credential) else 'no_key'
        url = _key_url(credential)
        if url and status == 'no_key':
            data['url'] = url
    elif credential.provider == METABRAINZ_PROVIDER:
        manager = metabrainz_oauth_manager()
        status = 'logged_in' if manager.is_logged_in() else 'not_logged_in'
        if status == 'logged_in':
            data['username'] = manager.username
    else:
        # Only the login of MusicBrainz can be told here.
        status = 'unknown'
    return EngineItemResult(handle=service.id, status=status, data=data)


@command(
    'service ls',
    usage='service ls',
    help="List the external services and whether Picard has access to them.",
)
def _cmd_service_ls(session: EngineSession, args: dict[str, Any]) -> EngineResult:
    """List the external services, with how to give Picard access to each one.

    An item is an API key (key_set, or no_key with the page where to get one;
    give it with 'service login') or a login (logged_in with the user name, or
    not_logged_in; see 'service login'). A key is never shown.

    The services of the plugins are listed while the plugins are enabled.
    """
    items = []
    for service in external_services():
        for credential in service.credentials or (None,):
            items.append(_credential_item(service, credential))
    return EngineResult(items=items)


def _give_key(session: EngineSession, service: ExternalService, credential: ApiKeyAuth, words: Any) -> EngineResult:
    """Store the API key of ``service``, or ask for it if there is none."""
    title = _(service.title)
    key = ' '.join(words if isinstance(words, list) else [words or '']).strip()
    if not key:
        url = _key_url(credential)
        return EngineResult.failure(
            f"service login: give the key of {title}: service login {service.id} <key>"
            + (f", get one at {url}" if url else ''),
            ask_secret=f"{title} API key{f' (get one at {url})' if url else ''}: ",
        )
    if any(char.isspace() for char in key):
        return EngineResult.failure("service login: a key cannot contain spaces")

    with session.persistent_options(*_session_names(credential)):
        credential.section()[credential.option] = key
    return EngineResult(items=[EngineItemResult(handle=service.id, status='key_set', data={'title': title})])


@command(
    'service login',
    usage='service login <service> [secret]',
    help="Give Picard access to a service: log in, or give its API key.",
    args=('service', 'secret'),
    arg_kinds=('service', ''),
    # The API key, or the address with the authorization code of a login.
    secret='secret',
)
def _cmd_service_login(session: EngineSession, args: dict[str, Any]) -> EngineResult:
    """Give Picard access to a service, in the way the service has ('service ls' lists them).

    For MusicBrainz it is an OAuth login, to use the collections. 'service login
    musicbrainz' prints an address: open it in a browser and authorize Picard there.
    MusicBrainz then sends the browser back to Picard; run it again to finish.

    If the browser runs on another machine (Picard is used over ssh, say), it
    cannot reach Picard and shows an error page instead. Copy the address of that
    page, which starts with http://127.0.0.1, and give it: 'service login
    musicbrainz <address>'. Use quotes if your shell needs them. It has to be the
    same session.

    The tokens are stored in the configuration, as the GUI does: logging in here
    logs in every Picard that uses the same configuration, and a login made by the
    GUI is used as it is. 'service logout musicbrainz' revokes them for all of them.

    For a service with an API key, the key is stored in the configuration at once:
    the GUI uses it as it is, and a key given in the GUI is used here. Without a
    key on the line the console asks for it, and does not show what is typed,
    which keeps it off the screen and out of the history of the console: this is the
    way to give a key. A key typed on the line is not kept in the history either,
    but it stays in what the terminal shows; a program that drives the shell has
    to give it there. 'service ls' says where to get a key.

    The result of a login is logged_in (with the name of the user),
    authorization_required (with the address to open), login_failed or timeout;
    that of a key is key_set.

    Examples:
      service login musicbrainz
      service login musicbrainz 'http://127.0.0.1:8000/auth?code=...&state=...'
      service login acoustid
      service login acoustid <key>
    """
    service, error = _find('service login', arg_first(args.get('service')))
    if service is None:
        return EngineResult.failure(error)
    credential = _credential(service)
    if isinstance(credential, ApiKeyAuth):
        return _give_key(session, service, credential, args.get('secret'))
    if isinstance(credential, OAuth2Auth) and credential.provider == METABRAINZ_PROVIDER:
        return login_musicbrainz(session, arg_joined(args.get('secret')), f'service login {service.id}')
    if credential is None:
        return EngineResult.failure(f"service login: {service.id} needs no login (see 'service ls')")
    # Only the login of MusicBrainz can be made from the shell.
    return EngineResult.failure(f"service login: the shell cannot log in to {service.id} (see 'service ls')")


@command(
    'service logout',
    usage='service logout <service>',
    help="Take Picard's access to a service back: log out, or forget its API key.",
    args=('service',),
    arg_kinds=('service',),
    destructive=True,
)
def _cmd_service_logout(session: EngineSession, args: dict[str, Any]) -> EngineResult:
    """Take Picard's access to a service back, as 'service login' gave it.

    For MusicBrainz the authorization is revoked on MusicBrainz, so every Picard
    that uses it is logged out, the GUI included: that is why the console asks to
    confirm.

    For a service with an API key, the key is forgotten in the configuration: the
    GUI no longer has it either. Give it again with 'service login', or get a new
    one from the service. The console asks to confirm that as well.

    The result of a logout is logged_out, not_logged_in, logout_failed or timeout;
    that of a key is key_removed or no_key.
    """
    service, error = _find('service logout', arg_first(args.get('service')))
    if service is None:
        return EngineResult.failure(error)
    credential = _credential(service)
    if isinstance(credential, ApiKeyAuth):
        data = {'title': _(service.title)}
        # Looked up in the saved configuration: a key the session cleared is still there.
        with session.persistent_options(*_session_names(credential)):
            if not _has_key(credential):
                return EngineResult(items=[EngineItemResult(handle=service.id, status='no_key', data=data)])
            credential.section()[credential.option] = ''
        return EngineResult(items=[EngineItemResult(handle=service.id, status='key_removed', data=data)])
    if isinstance(credential, OAuth2Auth) and credential.provider == METABRAINZ_PROVIDER:
        return logout_musicbrainz(session)
    if credential is None:
        return EngineResult.failure(f"service logout: {service.id} needs no login (see 'service ls')")
    return EngineResult.failure(f"service logout: the shell cannot log out of {service.id} (see 'service ls')")
