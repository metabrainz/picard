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

"""The MusicBrainz login sequence, without the GUI (picard.mblogin)."""

from unittest.mock import (
    MagicMock,
    patch,
)
from urllib.parse import (
    parse_qs,
    urlparse,
)

from test.picardtestcase import PicardTestCase

from picard import (
    mblogin,
    oauth_redirect,
)
from picard.const import METABRAINZ_OAUTH_SCOPES
from picard.oauth import (
    OAuthManager,
    s256_encode,
)


class MBLoginTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.oauth = MagicMock()
        self.oauth.get_authorization_url.return_value = 'https://musicbrainz.org/oauth2/authorize?x'
        self.tagger.webservice = MagicMock(**{'oauth_manager_for.return_value': self.oauth})
        patcher = patch('picard.mblogin.load_user_collections')
        self.load_user_collections = patcher.start()
        self.addCleanup(patcher.stop)
        self.callback = MagicMock()

    def _authorized(self, successful=True, error_msg=None):
        """Answer the request for the tokens, made once the redirect of the browser is received."""
        on_done = self.oauth.get_authorization_url.call_args.args[1]
        on_done(successful=successful, error_msg=error_msg)

    def _username_fetched(self, successful=True, error_msg=None):
        on_done = self.oauth.fetch_username.call_args.args[0]
        on_done(successful=successful, error_msg=error_msg)

    def test_start_login_gives_the_url_to_open(self):
        url = mblogin.start_login(self.callback, 'http://127.0.0.1:8000/auth')
        self.assertEqual('https://musicbrainz.org/oauth2/authorize?x', url)
        scopes, _callback, redirect_uri = self.oauth.get_authorization_url.call_args.args
        self.assertEqual(METABRAINZ_OAUTH_SCOPES, scopes)
        self.assertEqual('http://127.0.0.1:8000/auth', redirect_uri)
        self.callback.assert_not_called()

    def test_a_login_fetches_the_username_then_the_collections(self):
        mblogin.start_login(self.callback, 'http://127.0.0.1:8000/auth')
        self._authorized()
        self.oauth.fetch_username.assert_called_once()
        self.callback.assert_not_called()
        self._username_fetched()
        self.load_user_collections.assert_called_once_with()
        self.callback.assert_called_once_with(True, None)

    def test_a_refused_code_is_reported(self):
        mblogin.start_login(self.callback, 'http://127.0.0.1:8000/auth')
        self._authorized(successful=False, error_msg='invalid_grant')
        self.oauth.fetch_username.assert_not_called()
        self.load_user_collections.assert_not_called()
        self.callback.assert_called_once_with(False, 'invalid_grant')

    def test_a_failure_to_get_the_username_is_reported(self):
        mblogin.start_login(self.callback, 'http://127.0.0.1:8000/auth')
        self._authorized()
        self._username_fetched(successful=False, error_msg='no user')
        self.load_user_collections.assert_not_called()
        self.callback.assert_called_once_with(False, 'no user')

    def test_logout_revokes_then_forgets_the_collections(self):
        mblogin.logout(self.callback)
        on_done = self.oauth.revoke_tokens.call_args.args[0]
        on_done(successful=True, error_msg=None)
        self.load_user_collections.assert_called_once_with()
        self.callback.assert_called_once_with(True, None)

    def test_a_failed_logout_is_reported(self):
        mblogin.logout(self.callback)
        on_done = self.oauth.revoke_tokens.call_args.args[0]
        on_done(successful=False, error_msg='offline')
        self.load_user_collections.assert_not_called()
        self.callback.assert_called_once_with(False, 'offline')


class ConcurrentLoginsTest(PicardTestCase):
    """Logins begun one after the other, with a real OAuth manager: each has its own PKCE secret."""

    def setUp(self):
        super().setUp()
        self.webservice = MagicMock()
        # The web service is the Qt parent of the manager in the application: a mock cannot be.
        self.manager = OAuthManager(webservice=None)
        self.manager.webservice = self.webservice
        self.tagger.webservice = MagicMock(
            **{'oauth_manager_for.return_value': self.manager, 'oauth_managers.return_value': [self.manager]}
        )

    def _start(self, redirect_uri='http://127.0.0.1:8000/auth') -> dict[str, str]:
        url = mblogin.start_login(MagicMock(), redirect_uri)
        return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}

    def _sent_verifier(self) -> str:
        data = self.webservice.post_url.call_args.kwargs['data']
        return parse_qs(data)['code_verifier'][0]

    def assert_verifier_matches(self, query: dict[str, str]):
        verifier = self._sent_verifier()
        self.assertEqual(query['code_challenge'], s256_encode(verifier.encode('ascii')).decode('ascii'))

    def test_finishing_the_first_of_two_logins(self):
        # The user clicked Login twice, then authorized Picard in the first browser tab.
        first = self._start()
        self._start()
        oauth_redirect.finish_login_redirect(oauth_redirect.LoginRedirect(state=first['state'], code='code'))
        self.assert_verifier_matches(first)

    def test_finishing_the_second_of_two_logins(self):
        self._start()
        second = self._start()
        oauth_redirect.finish_login_redirect(oauth_redirect.LoginRedirect(state=second['state'], code='code'))
        self.assert_verifier_matches(second)

    def test_the_code_is_exchanged_with_the_redirect_uri_of_its_login(self):
        # The receiver listened on another port for the second login.
        first = self._start()
        self._start('http://127.0.0.1:8001/auth')
        oauth_redirect.finish_login_redirect(oauth_redirect.LoginRedirect(state=first['state'], code='code'))
        data = self.webservice.post_url.call_args.kwargs['data']
        self.assertEqual(first['redirect_uri'], parse_qs(data)['redirect_uri'][0])
        self.assertEqual('http://127.0.0.1:8000/auth', first['redirect_uri'])

    def test_each_login_has_its_own_challenge(self):
        self.assertNotEqual(self._start()['code_challenge'], self._start()['code_challenge'])
