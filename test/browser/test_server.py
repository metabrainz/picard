# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2018 Wieland Hoffmann
# Copyright (C) 2018, 2020-2022, 2025-2026 Laurent Monin
# Copyright (C) 2019, 2022, 2024-2025 Philipp Wolfer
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


from io import BytesIO
from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.browser.addrelease import SeedingOptions
from picard.browser.server import (
    RequestHandler,
    clean_header,
)
from picard.const import METABRAINZ_OAUTH_SCOPES
from picard.debug_opts import DebugOpt
from picard.oauth import (
    OAuthInvalidStateError,
    PendingAuthorization,
)
from picard.util.datahash import DataHash


class BrowserIntegrationTest(PicardTestCase):
    def test_clean_header(self):
        bad_header = "foo\nSome-Header: bar"
        self.assertEqual("fooSome-Header bar", clean_header(bad_header))


class RequestHandlerAuthTest(PicardTestCase):
    """Tests for PICARD-3398: Pending request stuck if authentication gets cancelled."""

    def setUp(self):
        super().setUp()
        self.set_config_values({'server_host': 'musicbrainz.org'})
        self.callback = MagicMock()
        self.oauth_manager = MagicMock()
        self.authorization = PendingAuthorization(
            self.callback, 'verifier', 'http://127.0.0.1:8000/auth', METABRAINZ_OAUTH_SCOPES
        )
        self.oauth_manager.verify_state.return_value = self.authorization
        self.tagger.webservice.oauth_manager_for.return_value = self.oauth_manager
        self.tagger.webservice.oauth_managers.return_value = [self.oauth_manager]
        self.patch_tagger_instance('picard.browser.server')
        # The login is completed on the main thread: here, at once.
        patcher = patch(
            'picard.oauth_redirect.to_main', side_effect=lambda func, *args, **kwargs: func(*args, **kwargs)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _make_handler(self, path):
        """Create a RequestHandler instance without starting a real HTTP server."""
        handler = RequestHandler.__new__(RequestHandler)
        handler.server_version = 'Test'
        handler.sys_version = ''
        handler.path = path
        handler.headers = {'origin': None}
        handler.wfile = BytesIO()
        handler.requestline = f'GET {path} HTTP/1.1'
        handler.command = 'GET'
        handler.request_version = 'HTTP/1.1'
        handler.responses = {}
        handler.client_address = ('127.0.0.1', 0)
        return handler

    def test_auth_cancelled_calls_callback(self):
        """When auth is cancelled (error=access_denied), the callback should be
        called with successful=False so pending requests are released."""
        handler = self._make_handler('/auth?error=access_denied&state=valid_state')

        handler._handle_get()

        self.oauth_manager.verify_state.assert_called_once_with('valid_state')
        self.callback.assert_called_once_with(successful=False, error_msg='access_denied')
        self.oauth_manager.exchange_authorization_code.assert_not_called()
        response = handler.wfile.getvalue()
        self.assertIn(b'Authentication cancelled', response)
        self.assertIn(b'<!doctype html>', response)

    def test_auth_cancelled_with_error_description(self):
        """When auth error includes error_description, it should be in the callback."""
        handler = self._make_handler(
            '/auth?error=access_denied&error_description=The+user+denied+the+request&state=valid_state'
        )

        handler._handle_get()

        self.callback.assert_called_once_with(successful=False, error_msg='The user denied the request')

    def test_auth_success_still_works(self):
        """Ensure normal auth success flow is not broken."""
        handler = self._make_handler('/auth?code=auth_code_123&state=valid_state')

        handler._handle_get()

        self.oauth_manager.verify_state.assert_called_once_with('valid_state')
        self.callback.assert_not_called()
        # The code is exchanged with the authorization its state was given
        # for, which holds the scopes asked for: a mismatch would store the
        # tokens with the wrong scopes.
        self.oauth_manager.exchange_authorization_code.assert_called_once_with('auth_code_123', self.authorization)
        self.assertIn('musicbrainz:collection', METABRAINZ_OAUTH_SCOPES)
        response = handler.wfile.getvalue()
        self.assertIn(b'Authentication successful', response)
        self.assertIn(b'<!doctype html>', response)

    @subtest_cases(
        "path",
        [
            '/auth?code=auth_code_123&state=bad',
            '/auth?error=access_denied&state=bad',
        ],
    )
    def test_auth_invalid_state(self, path):
        """An invalid state should return 400 regardless of code or error."""
        self.oauth_manager.verify_state.side_effect = OAuthInvalidStateError()
        self.oauth_manager.verify_state.reset_mock()
        handler = self._make_handler(path)

        handler._handle_get()

        self.oauth_manager.verify_state.assert_called_once_with('bad')
        self.callback.assert_not_called()
        self.oauth_manager.exchange_authorization_code.assert_not_called()
        response = handler.wfile.getvalue()
        self.assertIn(b'400', response)
        self.assertIn(b'<!doctype html>', response)
        self.assertIn(b'Authentication error', response)

    def test_auth_no_code_no_error(self):
        """When auth has neither code nor error, return 400 with a styled page."""
        handler = self._make_handler('/auth?state=valid_state')

        handler._handle_get()

        response = handler.wfile.getvalue()
        self.assertIn(b'400', response)
        self.assertIn(b'<!doctype html>', response)
        self.assertIn(b'Authentication error', response)

    def test_favicon_serves_svg_logo(self):
        """The browser's implicit /favicon.ico request is served the Picard logo."""
        handler = self._make_handler('/favicon.ico')

        handler._handle_get()

        response = handler.wfile.getvalue()
        self.assertIn(b'200', response)
        self.assertIn(b'image/svg+xml', response)
        self.assertIn(b'<svg', response)


class RequestHandlerAccessLogTest(PicardTestCase):
    """The per-request access log must not leak OAuth callback parameters.

    The stdlib BaseHTTPRequestHandler access log emits the full request line,
    including the query string. For the /auth callback that query contains the
    raw OAuth authorization code and state. That access line is now gated behind
    the opt-in DebugOpt.BROWSER, so it is silent on a normal --debug run and the
    code never reaches the log by default.
    """

    def setUp(self):
        super().setUp()
        DebugOpt.set_registry(set())

    def _make_handler(self):
        handler = RequestHandler.__new__(RequestHandler)
        handler.client_address = ('127.0.0.1', 0)
        return handler

    def test_access_log_silent_by_default(self):
        handler = self._make_handler()
        # assertNoLogs raises if any record is emitted on 'main'.
        with self.assertNoLogs('main', level='DEBUG'):
            handler.log_message('%s', 'GET /auth?code=SECRETCODE&state=abc HTTP/1.1')

    def test_access_log_enabled_by_debug_opt(self):
        DebugOpt.BROWSER.enabled = True
        handler = self._make_handler()
        with self.assertLogs('main', level='DEBUG') as cm:
            handler.log_message('%s', 'GET /auth?code=SECRETCODE&state=abc HTTP/1.1')
        output = '\n'.join(cm.output)
        # When the dev explicitly opts in, the full request line is logged.
        self.assertIn('SECRETCODE', output)

    def test_error_log_always_emitted(self):
        # Genuine request errors must still surface regardless of the opt; they
        # do not carry the OAuth code.
        handler = self._make_handler()
        with self.assertLogs('main', level='DEBUG') as cm:
            handler.log_error('%s', 'Bad request')
        self.assertIn('Bad request', '\n'.join(cm.output))


class RequestHandlerCoverArtTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance("picard.browser.server")

    def _make_handler(self, path):
        handler = RequestHandler.__new__(RequestHandler)
        handler.server_version = "Test"
        handler.sys_version = ""
        handler.path = path
        handler.headers = {"origin": None}
        handler.wfile = BytesIO()
        handler.requestline = f"GET {path} HTTP/1.1"
        handler.command = "GET"
        handler.request_version = "HTTP/1.1"
        handler.responses = {}
        handler.client_address = ("127.0.0.1", 0)
        handler.sent_status = None
        handler.sent_headers = {}
        handler.send_response = lambda code, message=None: setattr(handler, "sent_status", code)
        handler.send_header = lambda k, v: handler.sent_headers.__setitem__(k.lower(), v)
        handler.end_headers = lambda: None
        return handler

    def test_serve_coverart_found(self):
        png_bytes = bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789cf8cfc000000301010018dd8db00000000049454e44ae426082"
        )
        dh = DataHash(png_bytes)
        handler = self._make_handler(f"/coverart/{dh.hash}")
        handler._handle_get()
        self.assertEqual(handler.sent_status, 200)
        self.assertEqual(handler.sent_headers.get("content-type"), "image/png")
        self.assertEqual(handler.wfile.getvalue(), png_bytes)
        self.assertEqual(handler.sent_headers.get("x-content-type-options"), "nosniff")

    def test_serve_coverart_missing_hash_returns_404(self):
        handler = self._make_handler("/coverart/does-not-exist")
        handler._handle_get()
        self.assertEqual(handler.sent_status, 404)

    def test_serve_coverart_empty_hash_returns_400(self):
        handler = self._make_handler("/coverart/")
        handler._handle_get()
        self.assertEqual(handler.sent_status, 400)

    def test_serve_coverart_unidentified_data_uses_octet_stream(self):
        dh = DataHash(b"not an image at all")
        handler = self._make_handler(f"/coverart/{dh.hash}")
        handler._handle_get()
        self.assertEqual(handler.sent_status, 200)
        self.assertEqual(handler.sent_headers.get("content-type"), "application/octet-stream")

    def test_serve_coverart_unreadable_file_returns_404(self):
        dh = DataHash(b"cover art whose file will vanish")
        handler = self._make_handler(f"/coverart/{dh.hash}")
        with patch.object(DataHash, "data", side_effect=OSError("gone")):
            handler._handle_get()
        self.assertEqual(handler.sent_status, 404)


class RequestHandlerAddReleaseTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance("picard.browser.server")

    def _make_handler(self, path):
        handler = RequestHandler.__new__(RequestHandler)
        handler.server_version = "Test"
        handler.sys_version = ""
        handler.path = path
        handler.headers = {"origin": None}
        handler.wfile = BytesIO()
        handler.requestline = f"GET {path} HTTP/1.1"
        handler.command = "GET"
        handler.request_version = "HTTP/1.1"
        handler.responses = {}
        handler.client_address = ("127.0.0.1", 0)
        handler.sent_status = None
        handler.sent_headers = {}
        handler.send_response = lambda code, message=None: setattr(handler, "sent_status", code)
        handler.send_header = lambda k, v: handler.sent_headers.__setitem__(k.lower(), v)
        handler.end_headers = lambda: None
        return handler

    @patch('picard.browser.server.addrelease.is_available', return_value=True)
    @patch('picard.browser.server.addrelease.serve_form', return_value='<html>ok</html>')
    def test_add_passes_none_options_when_omitted(self, mock_serve_form, _mock_available):
        handler = self._make_handler('/add?token=tok123')
        handler._handle_get()
        self.assertEqual(handler.sent_status, 200)
        mock_serve_form.assert_called_once_with('tok123', options=None)

    @patch('picard.browser.server.addrelease.is_available', return_value=True)
    @patch('picard.browser.server.addrelease.serve_form', return_value='<html>ok</html>')
    def test_add_preserves_empty_join_phrase_in_custom_mode(self, mock_serve_form, _mock_available):
        handler = self._make_handler(
            '/add?token=tok123&split_artists=0&join_mode=custom&join_phrase=&artist_tag=artists&date_tag=date'
        )
        handler._handle_get()
        self.assertEqual(handler.sent_status, 200)
        mock_serve_form.assert_called_once_with(
            'tok123',
            options=SeedingOptions(
                split_artists=False,
                join_phrase='',
                artist_tag='artists',
                date_tag='date',
            ),
        )

    @patch('picard.browser.server.addrelease.is_available', return_value=True)
    def test_add_missing_or_empty_token_returns_400(self, _mock_available):
        for path in ('/add', '/add?token='):
            handler = self._make_handler(path)
            handler._handle_get()
            self.assertEqual(handler.sent_status, 400)
