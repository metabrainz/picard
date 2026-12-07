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

"""Pin what :class:`picard.oauth.OAuthManager` sends and stores.

These tests describe the requests made to the MetaBrainz OAuth provider and the
configuration keys the tokens are kept in. They exist so that the manager can be
made configurable without changing either: the values below are the wire format
and the on-disk format, which must stay as they are.
"""

from unittest.mock import (
    MagicMock,
    patch,
)
from urllib.parse import (
    parse_qs,
    urlparse,
)

from test.picardtestcase import PicardTestCase

from picard.config import get_config
from picard.const import (
    METABRAINZ_OAUTH_CLIENT_ID,
    METABRAINZ_OAUTH_CLIENT_SECRET,
    METABRAINZ_OAUTH_SCOPES,
)
from picard.external_services.oauth_provider import (
    OAuthProvider,
    OAuthStorage,
    persist_storage,
)
from picard.oauth import (
    OAuthInvalidStateError,
    OAuthManager,
    PendingAuthorization,
    s256_encode,
)


REDIRECT_URI = 'http://127.0.0.1:8000/auth'


def _query(url: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}


def _form(data: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(data).items()}


class OAuthManagerTestCase(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(
            persist={
                'oauth_access_token': '',
                'oauth_access_token_expires': 0,
                'oauth_refresh_token': '',
                'oauth_refresh_token_scopes': '',
                'oauth_username': '',
            }
        )
        self.webservice = MagicMock()
        # The web service is the Qt parent of the manager in the application: a mock cannot be.
        self.manager = OAuthManager(webservice=None)
        self.manager.webservice = self.webservice

    def sent(self) -> dict:
        """The keyword arguments of the one request sent to the web service."""
        self.assertEqual(1, self.webservice.post_url.call_count + self.webservice.get_url.call_count)
        method = self.webservice.post_url if self.webservice.post_url.called else self.webservice.get_url
        return method.call_args.kwargs


class AuthorizationUrlRequestTest(OAuthManagerTestCase):
    def authorize(self, callback=None, redirect_uri=REDIRECT_URI) -> str:
        with patch('picard.oauth.get_locale_bcp47', return_value=''):
            return self.manager.get_authorization_url(METABRAINZ_OAUTH_SCOPES, callback or MagicMock(), redirect_uri)

    def test_endpoint(self):
        parsed = urlparse(self.authorize())
        self.assertEqual(
            ('https', 'metabrainz.org', '/oauth2/authorize'), (parsed.scheme, parsed.hostname, parsed.path)
        )

    def test_parameters(self):
        query = _query(self.authorize())
        self.assertEqual(
            {
                'response_type': 'code',
                'client_id': METABRAINZ_OAUTH_CLIENT_ID,
                'redirect_uri': REDIRECT_URI,
                'code_challenge_method': 'S256',
                'scope': METABRAINZ_OAUTH_SCOPES,
                'access_type': 'offline',
            },
            {key: value for key, value in query.items() if key not in {'state', 'code_challenge'}},
        )
        self.assertTrue(query['state'])
        self.assertTrue(query['code_challenge'])

    def test_challenge_is_that_of_the_verifier_sent_with_the_code(self):
        query = _query(self.authorize())
        authorization = self.manager.verify_state(query['state'])
        self.manager.exchange_authorization_code('code', authorization)
        verifier = _form(self.sent()['data'])['code_verifier']
        self.assertEqual(authorization.code_verifier, verifier)
        self.assertEqual(s256_encode(verifier.encode('ascii')).decode('ascii'), query['code_challenge'])

    def test_state_gives_back_the_callback_once(self):
        callback = MagicMock()
        state = _query(self.authorize(callback))['state']
        self.assertIs(callback, self.manager.verify_state(state).callback)
        with self.assertRaises(OAuthInvalidStateError):
            self.manager.verify_state(state)

    def test_the_tokens_are_stored_with_the_scopes_asked_for(self):
        state = _query(self.authorize())['state']
        self.manager.exchange_authorization_code('code', self.manager.verify_state(state))
        self.sent()['handler']({'refresh_token': 'refresh', 'access_token': 'access', 'expires_in': 3600}, None, None)
        self.assertEqual(METABRAINZ_OAUTH_SCOPES, self.manager.refresh_token_scopes)

    def test_unknown_state_is_refused(self):
        with self.assertRaises(OAuthInvalidStateError):
            self.manager.verify_state('unknown')

    def test_each_url_has_its_own_state(self):
        self.assertNotEqual(_query(self.authorize())['state'], _query(self.authorize())['state'])


class ProviderAddressTest(OAuthManagerTestCase):
    """The scheme and the port of the provider are those of the URLs the manager builds."""

    def setUp(self):
        super().setUp()
        provider = OAuthProvider(
            name='local',
            host='127.0.0.1',
            client_id='id',
            storage=persist_storage('local'),
            scheme='http',
            port=8000,
        )
        self.manager = OAuthManager(webservice=None, provider=provider)
        self.manager.webservice = self.webservice

    def test_authorization_url(self):
        with patch('picard.oauth.get_locale_bcp47', return_value=''):
            url = self.manager.get_authorization_url('scope', MagicMock(), REDIRECT_URI)
        self.assertTrue(url.startswith('http://127.0.0.1:8000/oauth2/authorize?'))

    def test_token_request(self):
        self.manager.set_refresh_token('refresh', 'scope')
        self.manager.refresh_access_token(MagicMock())
        self.assertEqual('http://127.0.0.1:8000/oauth2/token', self.sent()['url'].toString())


class TokenRequestsTest(OAuthManagerTestCase):
    def assert_token_request(self, expected: dict[str, str]):
        sent = self.sent()
        self.assertEqual('https://metabrainz.org/oauth2/token', sent['url'].toString())
        self.assertEqual(expected, _form(sent['data']))
        self.assertFalse(sent['mblogin'])
        self.assertTrue(sent['priority'])
        self.assertTrue(sent['important'])
        self.assertEqual('application/x-www-form-urlencoded', sent['request_mimetype'])

    def test_exchange_authorization_code(self):
        self.manager.exchange_authorization_code(
            'the-code', PendingAuthorization(MagicMock(), 'the-verifier', REDIRECT_URI, METABRAINZ_OAUTH_SCOPES)
        )
        self.assertEqual(
            {
                'grant_type': 'authorization_code',
                'code': 'the-code',
                'code_verifier': 'the-verifier',
                'client_id': METABRAINZ_OAUTH_CLIENT_ID,
                'client_secret': METABRAINZ_OAUTH_CLIENT_SECRET,
                'redirect_uri': REDIRECT_URI,
            },
            _form(self.sent()["data"]),
        )
        self.assertEqual('https://metabrainz.org/oauth2/token', self.sent()['url'].toString())

    def test_exchange_stores_the_tokens(self):
        callback = MagicMock()
        self.manager.exchange_authorization_code(
            'the-code', PendingAuthorization(callback, 'the-verifier', REDIRECT_URI, 'profile tag')
        )
        handler = self.sent()['handler']
        handler({'refresh_token': 'refresh', 'access_token': 'access', 'expires_in': 3600}, None, None)
        callback.assert_called_once_with(successful=True, error_msg=None)
        self.assertEqual('refresh', self.manager.refresh_token)
        self.assertEqual('profile tag', self.manager.refresh_token_scopes)
        self.assertEqual('access', self.manager.access_token)
        self.assertTrue(self.manager.is_authorized())

    def test_refresh(self):
        self.manager.set_refresh_token('the-refresh-token', 'profile tag')
        self.manager.refresh_access_token(MagicMock())
        self.assert_token_request(
            {
                'grant_type': 'refresh_token',
                'refresh_token': 'the-refresh-token',
                'client_id': METABRAINZ_OAUTH_CLIENT_ID,
                'client_secret': METABRAINZ_OAUTH_CLIENT_SECRET,
            }
        )

    def test_a_refresh_in_progress_is_shared(self):
        self.manager.set_refresh_token('the-refresh-token', 'profile tag')
        first, second = MagicMock(), MagicMock()
        self.manager.refresh_access_token(first)
        self.manager.refresh_access_token(second)
        self.assertEqual(1, self.webservice.post_url.call_count)
        self.webservice.post_url.call_args.kwargs['handler']({'access_token': 'a', 'expires_in': 60}, None, None)
        first.assert_called_once_with(access_token='a')
        second.assert_called_once_with(access_token='a')

    def test_a_refused_refresh_token_is_forgotten(self):
        self.manager.set_refresh_token('the-refresh-token', 'profile tag')
        self.webservice.http_response_code.return_value = 400
        callback = MagicMock()
        self.manager.refresh_access_token(callback)
        self.sent()['handler']('{}', MagicMock(), 'error')
        callback.assert_called_once_with(access_token=None)
        self.assertFalse(self.manager.is_authorized())


class AccessTokenTest(OAuthManagerTestCase):
    def test_not_authorized_gives_no_token(self):
        callback = MagicMock()
        self.manager.get_access_token(callback)
        callback.assert_called_once_with(access_token=None)

    def test_valid_token_is_used_as_it_is(self):
        self.manager.set_refresh_token('refresh', 'profile')
        self.manager.set_access_token('access', 3600)
        callback = MagicMock()
        self.manager.get_access_token(callback)
        callback.assert_called_once_with(access_token='access')
        self.webservice.post_url.assert_not_called()

    def test_expired_token_is_refreshed(self):
        self.manager.set_refresh_token('refresh', 'profile')
        self.manager.set_access_token('access', -3600)
        self.manager.get_access_token(MagicMock())
        self.assertEqual('refresh_token', _form(self.sent()['data'])['grant_type'])
        self.assertEqual('', self.manager.access_token)

    def test_expiry_keeps_a_minute_of_margin(self):
        with patch('picard.oauth.time.time', return_value=1000):
            self.manager.set_access_token('access', 3600)
        self.assertEqual(1000 + 3600 - 60, self.manager.access_token_expires)


class RevokeRequestTest(OAuthManagerTestCase):
    def test_revoke_sends_the_refresh_token(self):
        self.manager.set_refresh_token('the-refresh-token', 'profile')
        self.manager.revoke_tokens(MagicMock())
        sent = self.sent()
        self.assertEqual('https://metabrainz.org/oauth2/revoke', sent['url'].toString())
        self.assertEqual(
            {
                'token': 'the-refresh-token',
                'client_id': METABRAINZ_OAUTH_CLIENT_ID,
                'client_secret': METABRAINZ_OAUTH_CLIENT_SECRET,
            },
            _form(sent['data']),
        )
        self.assertFalse(sent['mblogin'])
        self.assertFalse(sent['parse_response_type'])

    def test_a_revoked_authorization_is_forgotten(self):
        self.manager.set_refresh_token('refresh', 'profile')
        self.manager.set_access_token('access', 3600)
        callback = MagicMock()
        self.manager.revoke_tokens(callback)
        self.sent()['handler'](b'', None, None)
        callback.assert_called_once_with(successful=True, error_msg=None)
        self.assertFalse(self.manager.is_authorized())
        self.assertEqual('', self.manager.access_token)

    def test_a_failed_revocation_keeps_the_authorization(self):
        self.manager.set_refresh_token('refresh', 'profile')
        self.webservice.http_response_code.return_value = 500
        callback = MagicMock()
        self.manager.revoke_tokens(callback)
        self.sent()['handler'](b'', MagicMock(), 'error')
        self.assertFalse(callback.call_args.kwargs['successful'])
        self.assertTrue(self.manager.is_authorized())


class UserinfoRequestTest(OAuthManagerTestCase):
    def test_request(self):
        self.manager.fetch_username(MagicMock())
        sent = self.webservice.get_url.call_args.kwargs
        self.assertEqual('https://metabrainz.org/oauth2/userinfo', sent['url'].toString())
        self.assertTrue(sent['mblogin'])

    def test_username(self):
        callback = MagicMock()
        self.manager.fetch_username(callback)
        self.webservice.get_url.call_args.kwargs['handler']({'username': 'alice', 'sub': 'x'}, None, None)
        callback.assert_called_once_with(successful=True, error_msg=None)
        self.assertEqual('alice', self.manager.username)

    def test_subject_is_the_fallback_name(self):
        self.manager.fetch_username(MagicMock())
        self.webservice.get_url.call_args.kwargs['handler']({'sub': 'subject'}, None, None)
        self.assertEqual('subject', self.manager.username)

    def test_state_change_is_signalled(self):
        changed = MagicMock()
        self.manager.authorization_state_changed.connect(changed)
        self.manager.fetch_username(MagicMock())
        self.webservice.get_url.call_args.kwargs['handler']({'username': 'alice', 'sub': 'x'}, None, None)
        changed.assert_called_once_with()


class StoredStateTest(OAuthManagerTestCase):
    """The keys of ``config.persist`` the state is kept in: the format of existing configurations."""

    @staticmethod
    def _persist():
        return get_config().persist

    def test_keys(self):
        self.manager.set_refresh_token('refresh', 'profile tag')
        self.manager.set_access_token('access', 3600)
        self.manager.username = 'alice'
        persist = self._persist()
        self.assertEqual('refresh', persist['oauth_refresh_token'])
        self.assertEqual('profile tag', persist['oauth_refresh_token_scopes'])
        self.assertEqual('access', persist['oauth_access_token'])
        self.assertTrue(persist['oauth_access_token_expires'])
        self.assertEqual('alice', persist['oauth_username'])

    def test_authorized_needs_the_token_and_its_scopes(self):
        persist = self._persist()
        persist['oauth_refresh_token'] = 'refresh'
        self.assertFalse(self.manager.is_authorized())
        persist['oauth_refresh_token_scopes'] = 'profile'
        self.assertTrue(self.manager.is_authorized())

    def test_logged_in_needs_the_name_too(self):
        self.manager.set_refresh_token('refresh', 'profile')
        self.assertFalse(self.manager.is_logged_in())
        self.manager.username = 'alice'
        self.assertTrue(self.manager.is_logged_in())

    def test_forgetting_the_refresh_token_signals_it(self):
        self.manager.set_refresh_token('refresh', 'profile')
        changed = MagicMock()
        self.manager.authorization_state_changed.connect(changed)
        self.manager.forget_refresh_token()
        changed.assert_called_once_with()
        self.assertFalse(self.manager.is_authorized())


class OtherProviderTest(OAuthManagerTestCase):
    """The manager sends what its provider says, not what MetaBrainz says."""

    def setUp(self):
        super().setUp()
        self.manager = OAuthManager(
            webservice=None,
            provider=OAuthProvider(
                name='example',
                host='auth.example.org',
                client_id='example-id',
                storage=persist_storage('example'),
                authorize_path='/o/authorize',
                token_path='/o/token',
                revoke_path='/o/revoke',
                userinfo_path='/o/me',
            ),
        )
        self.manager.webservice = self.webservice

    def test_authorization_url(self):
        with patch('picard.oauth.get_locale_bcp47', return_value=''):
            url = self.manager.get_authorization_url('scope', MagicMock(), REDIRECT_URI)
        parsed = urlparse(url)
        self.assertEqual(('auth.example.org', None, '/o/authorize'), (parsed.hostname, parsed.port, parsed.path))
        self.assertEqual('example-id', _query(url)['client_id'])

    def test_a_public_client_sends_no_secret(self):
        self.manager.set_refresh_token('refresh', 'scope')
        self.manager.refresh_access_token(MagicMock())
        sent = self.sent()
        self.assertEqual('https://auth.example.org/o/token', sent['url'].toString())
        self.assertEqual(
            {'grant_type': 'refresh_token', 'refresh_token': 'refresh', 'client_id': 'example-id'},
            _form(sent['data']),
        )

    def test_the_parameters_of_the_client_cannot_be_given(self):
        # A public client has no secret: it cannot be given either.
        for name in ('client_id', 'client_secret'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.manager._with_client_params({'token': 'x', name: 'other'})

    def test_revoke_and_userinfo_endpoints(self):
        self.manager.set_refresh_token('refresh', 'scope')
        self.manager.revoke_tokens(MagicMock())
        self.assertEqual('https://auth.example.org/o/revoke', self.sent()['url'].toString())
        self.webservice.reset_mock()
        self.manager.fetch_username(MagicMock())
        self.assertEqual('https://auth.example.org/o/me', self.webservice.get_url.call_args.kwargs['url'].toString())


class StorageTest(OAuthManagerTestCase):
    def test_a_provider_keeps_its_authorization_under_its_own_keys(self):
        manager = OAuthManager(
            webservice=None,
            provider=OAuthProvider(
                name='example', host='auth.example.org', client_id='id', storage=persist_storage('example')
            ),
        )
        persist = get_config().persist
        manager.set_refresh_token('example-refresh', 'scope')
        manager.username = 'bob'
        self.assertEqual('example-refresh', persist['example_refresh_token'])
        self.assertEqual('bob', persist['example_username'])
        # The MetaBrainz authorization is left alone.
        self.assertEqual('', persist['oauth_refresh_token'])
        self.assertFalse(self.manager.is_authorized())

    def test_a_provider_keeps_its_authorization_in_its_own_section(self):
        # As a plugin would, in its own persist section.
        section = {}
        manager = OAuthManager(
            webservice=None,
            provider=OAuthProvider(
                name='example',
                host='auth.example.org',
                client_id='id',
                storage=OAuthStorage(section=lambda: section, prefix='example'),
            ),
        )
        manager.set_refresh_token('example-refresh', 'scope')
        manager.username = 'bob'
        self.assertEqual(
            {
                'example_refresh_token': 'example-refresh',
                'example_refresh_token_scopes': 'scope',
                'example_username': 'bob',
            },
            section,
        )
        self.assertTrue(manager.is_logged_in())
        # config.persist is left alone.
        self.assertEqual('', get_config().persist['oauth_refresh_token'])
