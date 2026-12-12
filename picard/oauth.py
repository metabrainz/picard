# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2014 Lukáš Lalinský
# Copyright (C) 2015 Sophist-UK
# Copyright (C) 2015 Wieland Hoffmann
# Copyright (C) 2015, 2018, 2021-2022, 2024 Philipp Wolfer
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Frederik “Freso” S. Olesen
# Copyright (C) 2018-2026 Laurent Monin
# Copyright (C) 2025 Bob Swift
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


from base64 import urlsafe_b64encode
from collections.abc import Callable
from functools import partial
from hashlib import sha256
from json.decoder import JSONDecodeError
import secrets
import time
from typing import NamedTuple
import urllib.parse

from PyQt6.QtCore import (
    QObject,
    pyqtSignal,
)

from picard import log
from picard.config import get_config
from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.oauth_provider import OAuthProvider
from picard.i18n import (
    get_locale_bcp47,
    gettext as _,
)
from picard.util import load_json
from picard.util.qt import build_qurl


def redact_token(value: str | None) -> str:
    """Return a non-reversible marker for a secret token, safe to log.

    OAuth tokens and authorization codes are secrets that must never reach the
    logs (debug logs are routinely attached to bug reports). This returns a
    short, stable fingerprint — the first 8 hex characters of the SHA-256
    digest — formatted as ``<token:xxxxxxxx>``. That is enough to tell whether
    two log lines refer to the same token (e.g. to see a rotation) without
    exposing anything usable. Empty or missing values return ``<none>``.
    """
    if not value:
        return '<none>'
    digest = sha256(value.encode('utf-8')).hexdigest()[:8]
    return f'<token:{digest}>'


class OAuthInvalidStateError(Exception):
    pass


class PendingAuthorization(NamedTuple):
    """An authorization begun by :meth:`OAuthManager.get_authorization_url`, waiting for its code."""

    callback: Callable
    # The PKCE secret of the authorization: its code has to be exchanged with it.
    code_verifier: str
    # Where the browser was to be sent back: the exchange of the code has to give the same.
    redirect_uri: str
    # What was asked for; the tokens are stored with them.
    scopes: str


class OAuthManager(QObject):
    authorization_state_changed = pyqtSignal()

    def __init__(self, webservice, provider: OAuthProvider = METABRAINZ_PROVIDER):
        super().__init__(parent=webservice)
        self.webservice = webservice
        self.provider = provider
        # The keys of the section where the authorization of the provider is kept.
        self._keys = {
            name: f'{provider.storage.prefix}_{name}'
            for name in ('refresh_token', 'refresh_token_scopes', 'access_token', 'access_token_expires', 'username')
        }
        # Associates state tokens with callbacks
        self.__states = {}
        self._refreshing = False
        self._refresh_callbacks = []

    @property
    def setting(self):
        config = get_config()
        return config.setting

    @property
    def persist(self):
        """The configuration section where the authorization is kept."""
        return self.provider.storage.section()

    @property
    def refresh_token(self):
        return self.persist[self._keys['refresh_token']]

    @refresh_token.setter
    def refresh_token(self, value):
        self.persist[self._keys['refresh_token']] = value

    @refresh_token.deleter
    def refresh_token(self):
        self.persist.remove(self._keys['refresh_token'])

    @property
    def refresh_token_scopes(self):
        return self.persist[self._keys['refresh_token_scopes']]

    @refresh_token_scopes.setter
    def refresh_token_scopes(self, value):
        self.persist[self._keys['refresh_token_scopes']] = value

    @refresh_token_scopes.deleter
    def refresh_token_scopes(self):
        self.persist.remove(self._keys['refresh_token_scopes'])

    @property
    def access_token(self):
        return self.persist[self._keys['access_token']]

    @access_token.setter
    def access_token(self, value):
        self.persist[self._keys['access_token']] = value

    @access_token.deleter
    def access_token(self):
        self.persist.remove(self._keys['access_token'])

    @property
    def access_token_expires(self):
        return self.persist[self._keys['access_token_expires']]

    @access_token_expires.setter
    def access_token_expires(self, value):
        self.persist[self._keys['access_token_expires']] = value

    @access_token_expires.deleter
    def access_token_expires(self):
        self.persist.remove(self._keys['access_token_expires'])

    @property
    def username(self):
        return self.persist[self._keys['username']]

    @username.setter
    def username(self, value):
        self.persist[self._keys['username']] = value

    def is_authorized(self):
        return bool(self.refresh_token and self.refresh_token_scopes)

    def is_logged_in(self):
        return self.is_authorized() and bool(self.username)

    def revoke_tokens(self, callback):
        # Actually revoke the tokens on MB.
        # From https://musicbrainz.org/doc/Development/OAuth2#Revoking_a_token :
        # "If your application is installed or offline and token is a
        # refresh token, we'll revoke the entire authorization grant associated
        # with that token."
        log.debug("OAuth: Revoking authorization grant")
        self._revoke_token(self.refresh_token, callback)

    def _revoke_token(self, token, callback):
        params = self._with_client_params({'token': token})
        self.webservice.post_url(
            url=self.url(path=self.provider.revoke_path),
            data=self._query_data(params),
            handler=partial(self._on_revoke_token_finished, callback),
            mblogin=False,
            priority=True,
            important=True,
            request_mimetype='application/x-www-form-urlencoded',
            parse_response_type=False,
        )

    def _on_revoke_token_finished(self, callback, data, http, error):
        successful = False
        error_msg = None
        try:
            if error:
                log.error("OAuth: revoking token failed: %s", error)
                error_msg = self._extract_error_description(http, data)
            else:
                self.forget_refresh_token()
                self.forget_access_token()
                successful = True
        except Exception as e:
            log.error("OAuth: Unexpected error handling token revocation response: %r", e)
            error_msg = _("Unexpected token revocation error")
        finally:
            callback(successful=successful, error_msg=error_msg)

    def forget_refresh_token(self):
        del self.refresh_token
        del self.refresh_token_scopes
        self.authorization_state_changed.emit()

    def forget_access_token(self):
        del self.access_token
        del self.access_token_expires

    def get_access_token(self, callback):
        if not self.is_authorized():
            callback(access_token=None)
        elif self.access_token and time.time() < self.access_token_expires:
            callback(access_token=self.access_token)
        else:
            self.forget_access_token()
            self.refresh_access_token(callback)

    def _with_client_params(self, params):
        """``params``, with those that identify Picard to the provider.

        Raises ValueError if ``params`` has ``client_id`` or ``client_secret``,
        which would otherwise be replaced silently.
        """
        given = params.keys() & {'client_id', 'client_secret'}
        if given:
            raise ValueError(f"OAuth: {', '.join(sorted(given))} identify the client and cannot be given")
        client_params = {'client_id': self.provider.client_id}
        if self.provider.client_secret:
            client_params['client_secret'] = self.provider.client_secret
        return {**params, **client_params}

    def url(self, path=None, params=None):
        return build_qurl(
            self.provider.host,
            self.provider.port,
            path=path,
            queryargs=params,
            scheme=self.provider.scheme,
        )

    @staticmethod
    def _create_code_verifier():
        # see https://datatracker.ietf.org/doc/html/rfc7636#section-4.1
        return base64url_encode(secrets.token_bytes(32)).decode('ASCII')

    @staticmethod
    def _code_challenge(code_verifier):
        # see https://datatracker.ietf.org/doc/html/rfc7636#appendix-B
        return s256_encode(code_verifier.encode('ASCII')).decode('ASCII')  # code_challenge_method=S256

    def _create_auth_state(self, callback, code_verifier, redirect_uri, scopes):
        state = secrets.token_urlsafe(16)
        self.__states[state] = PendingAuthorization(callback, code_verifier, redirect_uri, scopes)
        return state

    def verify_state(self, state) -> PendingAuthorization:
        """Verifies a state variable used in an authorization URL.

        On success returns the authorization begun with this state: its
        callback, and what its code has to be exchanged with.
        If the state is invalid raises OAuthInvalidStateError. Can only be
        called once on a state, the state itself will be revoked afterwards.
        """
        try:
            return self.__states.pop(state)
        except KeyError as e:
            raise OAuthInvalidStateError from e

    def get_authorization_url(self, scopes, callback: Callable, redirect_uri: str):
        """The URL the user opens to authorize Picard for ``scopes``.

        ``redirect_uri`` is where the browser is to be sent back with the code
        and the state: the address the redirect is received at.
        """
        # Each authorization keeps its PKCE secret, its redirect URI and its
        # scopes with its state: a login begun later must not make an earlier
        # one fail.
        code_verifier = self._create_code_verifier()
        params = {
            'response_type': 'code',
            'client_id': self.provider.client_id,
            'redirect_uri': redirect_uri,
            'code_challenge_method': 'S256',
            'code_challenge': self._code_challenge(code_verifier),
            'scope': scopes,
            'access_type': 'offline',
        }
        # Ask the authorization server to render its pages in Picard's UI
        # language, using the OpenID Connect `ui_locales` parameter (a
        # space-separated list of BCP 47 tags). Honored by the MetaBrainz
        # server (MEB-190); ignored gracefully by servers that do not support
        # it, as required by the spec.
        ui_locales = get_locale_bcp47()
        if ui_locales:
            params['ui_locales'] = ui_locales
        params['state'] = self._create_auth_state(callback, code_verifier, redirect_uri, scopes)
        return bytes(self.url(path=self.provider.authorize_path, params=params).toEncoded()).decode()

    def set_refresh_token(self, refresh_token, scopes):
        log.debug("OAuth: got refresh_token %s with scopes %s", redact_token(refresh_token), scopes)
        self.refresh_token = refresh_token
        self.refresh_token_scopes = scopes

    def set_access_token(self, access_token, expires_in):
        log.debug("OAuth: got access_token %s that expires in %s seconds", redact_token(access_token), expires_in)
        self.access_token = access_token
        self.access_token_expires = int(time.time() + expires_in - 60)

    @staticmethod
    def _query_data(params):
        return urllib.parse.urlencode({key: value for key, value in params.items() if key})

    def refresh_access_token(self, callback):
        if self._refreshing:
            self._refresh_callbacks.append(callback)
            return

        self._refreshing = True
        self._refresh_callbacks = [callback]

        log.debug("OAuth: refreshing access_token with a refresh_token %s", redact_token(self.refresh_token))
        params = self._with_client_params(
            {
                'grant_type': 'refresh_token',
                'refresh_token': self.refresh_token,
            }
        )
        self.webservice.post_url(
            url=self.url(path=self.provider.token_path),
            data=self._query_data(params),
            handler=self.on_refresh_access_token_finished,
            mblogin=False,
            priority=True,
            important=True,
            request_mimetype='application/x-www-form-urlencoded',
        )

    def on_refresh_access_token_finished(self, data, http, error):
        access_token = None
        try:
            if error:
                log.error("OAuth: access_token refresh failed: %s", data)
                if self._http_code(http) == 400:
                    # Per RFC 6749 Section 5.2, the token endpoint returns
                    # HTTP 400 for all grant error conditions (invalid_grant,
                    # invalid_request, etc.). None of these are retryable
                    # with the same refresh token, so forget it to stop the
                    # retry loop and let the user re-authenticate.
                    log.warning("OAuth: refresh token is no longer valid, logging out")
                    self.forget_refresh_token()
            else:
                # The authorization server may rotate the refresh token on
                # every use (single-use refresh tokens). When it returns a new
                # refresh_token we must persist it, otherwise the next refresh
                # will send an already-revoked token and the user gets logged
                # out. A refresh does not change the granted scopes, so keep
                # the existing ones.
                new_refresh_token = data.get('refresh_token')
                if new_refresh_token and new_refresh_token != self.refresh_token:
                    self.set_refresh_token(new_refresh_token, self.refresh_token_scopes)
                access_token = data['access_token']
                self.set_access_token(access_token, data['expires_in'])
        except Exception as e:
            log.error("OAuth: Unexpected error handling access token response: %r", e)
        finally:
            self._refreshing = False
            callbacks = self._refresh_callbacks
            self._refresh_callbacks = []
            for callback in callbacks:
                callback(access_token=access_token)

    def exchange_authorization_code(self, authorization_code, authorization: PendingAuthorization):
        log.debug("OAuth: exchanging authorization_code %s for an access_token", redact_token(authorization_code))
        params = self._with_client_params(
            {
                'grant_type': 'authorization_code',
                'code': authorization_code,
                'redirect_uri': authorization.redirect_uri,
                'code_verifier': authorization.code_verifier,
            }
        )
        self.webservice.post_url(
            url=self.url(path=self.provider.token_path),
            data=self._query_data(params),
            handler=partial(self.on_exchange_authorization_code_finished, authorization),
            mblogin=False,
            priority=True,
            important=True,
            request_mimetype='application/x-www-form-urlencoded',
        )

    def on_exchange_authorization_code_finished(self, authorization: PendingAuthorization, data, http, error):
        successful = False
        error_msg = None
        try:
            if error:
                log.error("OAuth: authorization_code exchange failed: %s", data)
                error_msg = self._extract_error_description(http, data)
            else:
                self.set_refresh_token(data['refresh_token'], authorization.scopes)
                self.set_access_token(data['access_token'], data['expires_in'])
                successful = True
        except Exception as e:
            log.error("OAuth: Unexpected error handling authorization code response: %r", e)
            error_msg = _("Unexpected authentication error")
        finally:
            authorization.callback(successful=successful, error_msg=error_msg)

    def fetch_username(self, callback):
        log.debug("OAuth: fetching username")
        self.webservice.get_url(
            url=self.url(path=self.provider.userinfo_path),
            handler=partial(self.on_fetch_username_finished, callback),
            mblogin=True,
            priority=True,
            important=True,
        )

    def on_fetch_username_finished(self, callback, data, http, error):
        successful = False
        error_msg = None
        try:
            if error:
                log.error("OAuth: username fetching failed: %s", data)
                error_msg = self._extract_error_description(http, data)
            else:
                self.username = data.get('username', data['sub'])
                log.debug("OAuth: got username %s", self.username)
                successful = True
                self.authorization_state_changed.emit()
        except Exception as e:
            log.error("OAuth: Unexpected error handling username fetch response: %r", e)
            error_msg = _("Unexpected authentication error")
        finally:
            callback(successful=successful, error_msg=error_msg)

    def _http_code(self, http):
        return self.webservice.http_response_code(http)

    def _extract_error_description(self, http, data):
        try:
            response = load_json(data)
            return response['error_description']
        except (JSONDecodeError, KeyError, TypeError):
            return _("Unexpected request error (HTTP code %s)") % self._http_code(http)


def s256_encode(input: bytes) -> bytes:
    """Implements the S256 code challenge encoding as defined for PKCE in RFC 7636.

    The input data gets hashed by SHA256 and Base64url encoded.

    See also https://datatracker.ietf.org/doc/html/rfc7636#section-4.2

    Args:
        input (bytes): Input bytes to encode. Is expected to consist only of ASCII characters.

    Returns:
        bytes: encoded data
    """
    return base64url_encode(sha256(input).digest())


def base64url_encode(input: bytes) -> bytes:
    """Implements the Base64url Encoding as defined for PKCE in RFC 7636.

    Base64 encoding using the URL- and filename-safe character set
    defined in Section 5 of [RFC4648], with all trailing '='
    characters omitted (as permitted by Section 3.2 of [RFC4648]) and
    without the inclusion of any line breaks, whitespace, or other
    additional characters.

    See also https://datatracker.ietf.org/doc/html/rfc7636#appendix-A

    Args:
        s (bytes): Input bytes to encode.

    Returns:
        bytes: Base64url encoded data
    """
    return urlsafe_b64encode(input).rstrip(b'=')
