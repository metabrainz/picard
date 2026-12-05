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
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.oauth_provider import (
    OAuthProvider,
    persist_storage,
)
from picard.oauth import OAuthManager
from picard.webservice import WebService


OTHER_PROVIDER = OAuthProvider(
    name='example', host='auth.example.org', client_id='id', storage=persist_storage('example')
)


class WebServiceOAuthManagersTest(PicardTestCase):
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
