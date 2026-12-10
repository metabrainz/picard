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

"""The redirect of the browser at the end of an OAuth authorization (picard.oauth_redirect)."""

from unittest.mock import (
    MagicMock,
    patch,
)
from urllib.error import HTTPError
from urllib.request import (
    ProxyHandler,
    build_opener,
)

from test.picardtestcase import PicardTestCase

from picard import oauth_redirect
from picard.browser.ports import port_range
from picard.const import METABRAINZ_OAUTH_SCOPES
from picard.oauth import (
    OAuthInvalidStateError,
    PendingAuthorization,
)


class ParseLoginRedirectTest(PicardTestCase):
    def test_a_code(self):
        for query in ('code=abc&state=xyz', 'state=xyz&code=abc'):
            with self.subTest(query=query):
                self.assertEqual(oauth_redirect.LoginRedirect('xyz', 'abc'), oauth_redirect.parse_login_redirect(query))

    def test_a_refusal(self):
        redirect = oauth_redirect.parse_login_redirect('error=access_denied&error_description=No&state=xyz')
        self.assertEqual(oauth_redirect.LoginRedirect('xyz', '', 'access_denied', 'No'), redirect)

    def test_not_a_redirect(self):
        for query in ('', 'abc', 'code=abc', 'state=xyz', 'foo=bar&state=xyz'):
            with self.subTest(query=query):
                self.assertIsNone(oauth_redirect.parse_login_redirect(query))


class FinishLoginRedirectTest(PicardTestCase):
    """A redirect given by hand, when the browser could not reach Picard."""

    def setUp(self):
        super().setUp()
        self.oauth = MagicMock()
        self.tagger.webservice = MagicMock(
            **{'oauth_manager_for.return_value': self.oauth, 'oauth_managers.return_value': [self.oauth]}
        )
        self.authorization_finished = MagicMock()
        self.authorization = PendingAuthorization(
            self.authorization_finished, 'verifier', 'http://127.0.0.1:8000/auth', METABRAINZ_OAUTH_SCOPES
        )
        self.oauth.verify_state.return_value = self.authorization

    def test_a_code_is_exchanged(self):
        oauth_redirect.finish_login_redirect(oauth_redirect.LoginRedirect('xyz', 'abc'))
        self.oauth.verify_state.assert_called_once_with('xyz')
        self.oauth.exchange_authorization_code.assert_called_once_with('abc', self.authorization)

    def test_a_refusal_is_reported(self):
        oauth_redirect.finish_login_redirect(
            oauth_redirect.LoginRedirect('xyz', '', 'access_denied', 'The user said no')
        )
        self.oauth.exchange_authorization_code.assert_not_called()
        self.authorization_finished.assert_called_once_with(successful=False, error_msg='The user said no')

    def test_the_code_is_exchanged_by_the_manager_that_began_the_login(self):
        # A login begun on another provider.
        self.oauth.verify_state.side_effect = OAuthInvalidStateError
        other = MagicMock()
        other.verify_state.return_value = self.authorization
        self.tagger.webservice.oauth_managers.return_value = [self.oauth, other]
        oauth_redirect.finish_login_redirect(oauth_redirect.LoginRedirect('xyz', 'abc'))
        other.exchange_authorization_code.assert_called_once_with('abc', self.authorization)
        self.oauth.exchange_authorization_code.assert_not_called()

    def test_an_unknown_state_is_refused(self):
        self.oauth.verify_state.side_effect = OAuthInvalidStateError
        with self.assertRaises(OAuthInvalidStateError):
            oauth_redirect.finish_login_redirect(oauth_redirect.LoginRedirect('nope', 'abc'))
        self.oauth.exchange_authorization_code.assert_not_called()


class ReceiveLoginRedirectTest(PicardTestCase):
    """What the browser integration and the receiver do with the redirect of a login."""

    def setUp(self):
        super().setUp()
        self.oauth = MagicMock()
        self.tagger.webservice = MagicMock(
            **{'oauth_manager_for.return_value': self.oauth, 'oauth_managers.return_value': [self.oauth]}
        )
        self.authorization_finished = MagicMock()
        self.authorization = PendingAuthorization(
            self.authorization_finished, 'verifier', 'http://127.0.0.1:8000/auth', METABRAINZ_OAUTH_SCOPES
        )
        self.oauth.verify_state.return_value = self.authorization
        # What is to run on the main thread, run when the test says so.
        self.on_main = []
        patcher = patch('picard.oauth_redirect.to_main', side_effect=lambda *call, **kwargs: self.on_main.append(call))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_on_main(self):
        for func, *args in self.on_main:
            func(*args)

    def test_a_code_is_exchanged_on_the_main_thread(self):
        status, page = oauth_redirect.receive_login_redirect('code=abc&state=xyz')
        self.assertEqual(200, status)
        self.assertIn('Authentication successful', page)
        # The state is checked at once, the code exchanged on the main thread.
        self.oauth.verify_state.assert_called_once_with('xyz')
        self.oauth.exchange_authorization_code.assert_not_called()
        self.run_on_main()
        self.oauth.exchange_authorization_code.assert_called_once_with('abc', self.authorization)

    def test_a_refusal_is_reported(self):
        status, page = oauth_redirect.receive_login_redirect('error=access_denied&error_description=No&state=xyz')
        self.assertEqual(200, status)
        self.assertIn('Authentication cancelled', page)
        self.run_on_main()
        self.authorization_finished.assert_called_once_with(successful=False, error_msg='No')
        self.oauth.exchange_authorization_code.assert_not_called()

    def test_an_unknown_state_is_an_error_page(self):
        # Not reported as successful: the login would not happen.
        self.oauth.verify_state.side_effect = OAuthInvalidStateError
        for query in ('code=abc&state=nope', 'error=access_denied&state=nope'):
            with self.subTest(query=query):
                status, page = oauth_redirect.receive_login_redirect(query)
                self.assertEqual(400, status)
                self.assertIn('Authentication error', page)
        self.assertEqual([], self.on_main)

    def test_not_a_redirect_is_an_error_page(self):
        for query in ('', 'foo=bar', 'state=xyz', 'code=abc'):
            with self.subTest(query=query):
                self.assertEqual(400, oauth_redirect.receive_login_redirect(query)[0])
        self.oauth.verify_state.assert_not_called()
        self.assertEqual([], self.on_main)


class LoginRedirectReceiverTest(PicardTestCase):
    """A real receiver on the loopback address."""

    def setUp(self):
        super().setUp()
        self.oauth = MagicMock()
        self.tagger.webservice = MagicMock(
            **{'oauth_manager_for.return_value': self.oauth, 'oauth_managers.return_value': [self.oauth]}
        )
        # A state is valid once, as with the real OAuth manager.
        self.states = {'xyz': MagicMock(name='authorization_finished')}

        def verify_state(state):
            try:
                return self.states.pop(state)
            except KeyError as e:
                raise OAuthInvalidStateError from e

        self.oauth.verify_state.side_effect = verify_state
        self.on_main = []
        patcher = patch('picard.oauth_redirect.to_main', side_effect=lambda *call, **kwargs: self.on_main.append(call))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.receiver = oauth_redirect.LoginRedirectReceiver()
        self.addCleanup(self.receiver.stop)
        if not self.receiver.start():
            self.skipTest("no free port")
        self.uri = self.receiver.redirect_uri

    def get(self, path):
        url = self.uri.replace('/auth', path)
        try:
            # No proxy: the receiver is on the loopback address.
            with build_opener(ProxyHandler({})).open(url, timeout=5) as reply:
                return reply.status
        except HTTPError as e:
            return e.code

    def run_on_main(self):
        calls, self.on_main = self.on_main, []
        for func, *args in calls:
            func(*args)

    def test_redirect_uri(self):
        self.assertTrue(self.uri.startswith('http://127.0.0.1:'), self.uri)
        self.assertTrue(self.uri.endswith('/auth'), self.uri)
        port = int(self.uri.rsplit(':', 1)[1].split('/')[0])
        first, last = port_range()
        self.assertTrue(first <= port <= last)

    def test_completes_the_login_then_stops(self):
        self.assertEqual(200, self.get('/auth?code=abc&state=xyz'))
        self.assertTrue(self.receiver.is_running)
        self.run_on_main()
        self.oauth.exchange_authorization_code.assert_called_once()
        self.assertEqual('abc', self.oauth.exchange_authorization_code.call_args.args[0])
        self.assertFalse(self.receiver.is_running)

    def test_a_redirect_is_used_once(self):
        self.assertEqual(200, self.get('/auth?code=abc&state=xyz'))
        # Its state is used: a second redirect with it is refused.
        self.assertEqual(400, self.get('/auth?code=other&state=xyz'))

    def test_a_redirect_of_another_login_is_refused(self):
        self.assertEqual(400, self.get('/auth?code=abc&state=other'))
        self.assertEqual([], self.on_main)
        self.assertTrue(self.receiver.is_running)

    def test_receives_a_refusal(self):
        self.assertEqual(200, self.get('/auth?error=access_denied&state=xyz'))
        self.run_on_main()
        self.oauth.exchange_authorization_code.assert_not_called()
        self.assertFalse(self.receiver.is_running)

    def test_ignores_other_requests(self):
        self.assertEqual(404, self.get('/openalbum?id=x'))
        self.assertEqual(400, self.get('/auth?foo=bar'))
        self.assertEqual([], self.on_main)

    def test_a_new_login_is_not_stopped_by_the_previous_one(self):
        self.assertEqual(200, self.get('/auth?code=abc&state=xyz'))
        # A new login begins before the main thread handled the redirect.
        self.receiver.start()
        self.run_on_main()
        self.assertTrue(self.receiver.is_running)

    def test_no_free_port(self):
        self.receiver.stop()
        with patch('picard.oauth_redirect.create_listening_server', return_value=None):
            self.assertFalse(self.receiver.start())
        self.assertIsNone(self.receiver.redirect_uri)

    def test_stop(self):
        self.receiver.stop()
        self.assertFalse(self.receiver.is_running)
        self.assertIsNone(self.receiver.redirect_uri)
