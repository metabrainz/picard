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

"""The OAuth managers the web service keeps, one per provider."""

from unittest.mock import (
    MagicMock,
    call,
    patch,
)

from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import (
    QNetworkReply,
    QNetworkRequest,
)

from test.picardtestcase import PicardTestCase

from picard.extension_points.external_services import (
    ext_point_external_services,
    register_external_service,
)
from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.oauth_provider import (
    OAuthProvider,
    persist_storage,
)
from picard.external_services.service import (
    ExternalService,
    OAuth2Auth,
)
from picard.oauth import OAuthManager
from picard.util.mbserver import (
    PICARD_SUPPORTED_AUTH_SCHEMES,
    AuthScheme,
)
from picard.webservice import (
    _AUTH_SCHEME_PROVIDERS,
    WebService,
    WSRequest,
)


OTHER_PROVIDER = OAuthProvider(
    name='example', host='auth.example.org', client_id='id', storage=persist_storage('example')
)


class WebServiceTestCase(PicardTestCase):
    def setUp(self):
        super().setUp()
        patcher = patch('picard.webservice.appdirs.cache_folder', return_value=self.mktmpdir())
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch('picard.webservice.ratecontrol')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.set_config_values(
            {
                'use_proxy': False,
                'server_host': 'musicbrainz.org',
                'network_transfer_timeout_seconds': 30,
                'network_cache_size_bytes': 100 * 1000 * 1000,
            }
        )
        self.ws = WebService()


class WebServiceOAuthManagersTest(WebServiceTestCase):
    def test_the_musicbrainz_manager_is_that_of_metabrainz(self):
        manager = self.ws.oauth_manager
        self.assertIsInstance(manager, OAuthManager)
        self.assertIs(METABRAINZ_PROVIDER, manager.provider)
        self.assertIs(manager, self.ws.oauth_manager_for(METABRAINZ_PROVIDER))
        self.assertIs(self.ws, manager.webservice)

    def test_one_manager_per_provider(self):
        other = self.ws.oauth_manager_for(OTHER_PROVIDER)
        self.assertIs(OTHER_PROVIDER, other.provider)
        self.assertIs(other, self.ws.oauth_manager_for(OTHER_PROVIDER))
        self.assertIsNot(other, self.ws.oauth_manager)

    def test_managers_made_so_far(self):
        self.assertEqual([self.ws.oauth_manager], self.ws.oauth_managers())
        other = self.ws.oauth_manager_for(OTHER_PROVIDER)
        self.assertEqual([self.ws.oauth_manager, other], self.ws.oauth_managers())

    def test_state_changes_of_every_manager_are_signalled(self):
        changed = MagicMock()
        self.ws.authorization_state_changed.connect(changed)
        self.ws.oauth_manager.authorization_state_changed.emit()
        self.ws.oauth_manager_for(OTHER_PROVIDER).authorization_state_changed.emit()
        self.assertEqual(2, changed.call_count)

    def test_the_musicbrainz_manager_can_be_replaced(self):
        # As tests do, with a mock.
        mock = MagicMock()
        self.ws.oauth_manager = mock
        self.assertIs(mock, self.ws.oauth_manager)
        self.assertIs(mock, self.ws.oauth_manager_for(METABRAINZ_PROVIDER))


class OAuthRoutingTestCase(WebServiceTestCase):
    """A web service with a manager per provider, mocked, and the service of a second provider."""

    def setUp(self):
        super().setUp()
        service = ExternalService(id='example', title='Example', credentials=(OAuth2Auth(OTHER_PROVIDER, 'scope'),))
        register_external_service(service, __name__)
        self.addCleanup(ext_point_external_services.unregister, __name__, lambda known: known is service)
        self.metabrainz = MagicMock()
        self.ws.oauth_manager = self.metabrainz
        self.other = MagicMock()
        self.ws._oauth_managers[OTHER_PROVIDER.name] = self.other

    def start(self, url):
        request = WSRequest(method='GET', url=url, handler=lambda *args: None, mblogin=True)
        with patch.object(self.ws, '_send_request') as send:
            self.ws._start_request(request)
        return request, send

    def unauthorized(self, url):
        """A 401 to a request sent before the user logged in."""
        request = WSRequest(method='GET', url=url, handler=lambda *args: None, mblogin=True)
        reply = MagicMock()
        reply.error.return_value = QNetworkReply.NetworkError.AuthenticationRequiredError
        reply.attribute.side_effect = lambda attr: {
            QNetworkRequest.Attribute.HttpStatusCodeAttribute: 401,
            QNetworkRequest.Attribute.HttpReasonPhraseAttribute: 'Unauthorized',
        }.get(attr)
        reply.url.return_value = QUrl(url)
        reply.request.return_value.url.return_value = QUrl(url)
        self.ws._active_requests[reply] = request
        with patch.object(self.ws, 'add_request') as add_request:
            self.ws._handle_reply(reply, request)
        return request, add_request


class WebServiceOAuthRoutingTest(OAuthRoutingTestCase):
    """Which manager gives the token of an authenticated request."""

    def test_the_host_of_a_provider_is_authenticated_by_it(self):
        _request, send = self.start('https://auth.example.org/oauth2/userinfo')
        self.other.get_access_token.assert_called_once()
        self.metabrainz.get_access_token.assert_not_called()
        send.assert_not_called()

    def test_the_port_of_a_provider_is_part_of_its_address(self):
        # Another service on the same host, on another port, is not the provider.
        _request, send = self.start('https://auth.example.org:8443/oauth2/userinfo')
        self.other.get_access_token.assert_not_called()
        self.metabrainz.get_access_token.assert_not_called()
        send.assert_called_once()

    def test_musicbrainz_is_authenticated_by_metabrainz(self):
        self.start('https://musicbrainz.org/ws/2/collection')
        self.metabrainz.get_access_token.assert_called_once()
        self.other.get_access_token.assert_not_called()

    def test_every_scheme_picard_supports_has_a_provider(self):
        self.assertEqual(PICARD_SUPPORTED_AUTH_SCHEMES, set(_AUTH_SCHEME_PROVIDERS))
        self.assertIs(METABRAINZ_PROVIDER, _AUTH_SCHEME_PROVIDERS[AuthScheme.MEB_OAUTH2])

    def test_a_401_is_retried_if_the_user_logged_in_on_the_provider_of_the_request(self):
        self.metabrainz.is_authorized.return_value = False
        self.other.is_authorized.return_value = True
        request, add_request = self.unauthorized('https://auth.example.org/oauth2/userinfo')
        add_request.assert_called_once_with(request)

    def test_a_login_on_another_provider_does_not_count(self):
        self.metabrainz.is_authorized.return_value = False
        self.other.is_authorized.return_value = True
        request, add_request = self.unauthorized('https://musicbrainz.org/ws/2/collection')
        add_request.assert_not_called()
        self.assertIn(request, self.ws._awaiting_authorization['metabrainz'])


class WebServiceAuthorizationQueuesTest(OAuthRoutingTestCase):
    """The requests waiting for a login are kept, and answered, per provider."""

    def setUp(self):
        super().setUp()
        self.metabrainz.is_authorized.return_value = False
        self.other.is_authorized.return_value = False
        self.required = MagicMock()
        self.ws.authorization_required.connect(self.required)
        self.mb_request, _ = self.unauthorized('https://musicbrainz.org/ws/2/collection')
        self.other_request, _ = self.unauthorized('https://auth.example.org/oauth2/userinfo')

    def test_each_request_waits_for_the_login_of_its_provider(self):
        self.assertEqual([self.mb_request], self.ws._awaiting_authorization[METABRAINZ_PROVIDER.name])
        self.assertEqual([self.other_request], self.ws._awaiting_authorization[OTHER_PROVIDER.name])

    def test_each_login_is_asked_for_once_with_its_provider(self):
        self.unauthorized('https://musicbrainz.org/ws/2/artist')
        self.unauthorized('https://auth.example.org/oauth2/userinfo')
        self.assertEqual([call(METABRAINZ_PROVIDER), call(OTHER_PROVIDER)], self.required.call_args_list)

    def test_a_login_retries_only_its_requests(self):
        with patch.object(self.ws, 'add_request') as add_request:
            self.ws.retry_authorized_requests(OTHER_PROVIDER)
        add_request.assert_called_once_with(self.other_request)
        self.assertEqual([self.mb_request], self.ws._awaiting_authorization[METABRAINZ_PROVIDER.name])
        self.assertEqual([METABRAINZ_PROVIDER.name], list(self.ws._awaiting_authorization))

    def test_declining_a_login_discards_only_its_requests(self):
        with patch.object(self.ws, '_retry_without_auth') as retry:
            self.ws.discard_authorized_requests(OTHER_PROVIDER)
        retry.assert_called_once_with(self.other_request)
        self.assertEqual([self.mb_request], self.ws._awaiting_authorization[METABRAINZ_PROVIDER.name])
        self.assertEqual([METABRAINZ_PROVIDER.name], list(self.ws._awaiting_authorization))

    def test_the_login_is_asked_for_again_after_it_was_answered(self):
        with patch.object(self.ws, 'add_request'):
            self.ws.retry_authorized_requests(OTHER_PROVIDER)
        self.unauthorized('https://auth.example.org/oauth2/userinfo')
        self.assertEqual(
            [call(METABRAINZ_PROVIDER), call(OTHER_PROVIDER), call(OTHER_PROVIDER)], self.required.call_args_list
        )
