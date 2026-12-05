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

from dataclasses import FrozenInstanceError

from test.picardtestcase import PicardTestCase

from picard.const import (
    METABRAINZ_OAUTH_CLIENT_ID,
    METABRAINZ_OAUTH_CLIENT_SECRET,
    METABRAINZ_OAUTH_HOST,
)
from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.oauth_provider import OAuthProvider


class OAuthProviderTest(PicardTestCase):
    def test_defaults_are_the_standard_endpoints(self):
        provider = OAuthProvider(name='example', host='example.org', client_id='id')
        self.assertIsNone(provider.client_secret)
        self.assertEqual('/oauth2/authorize', provider.authorize_path)
        self.assertEqual('/oauth2/token', provider.token_path)
        self.assertEqual('/oauth2/revoke', provider.revoke_path)
        self.assertEqual('/oauth2/userinfo', provider.userinfo_path)

    def test_is_immutable(self):
        provider = OAuthProvider(name='example', host='example.org', client_id='id')
        with self.assertRaises(FrozenInstanceError):
            provider.host = 'other.example.org'  # type: ignore[misc]


class MetaBrainzProviderTest(PicardTestCase):
    def test_registration(self):
        self.assertEqual('metabrainz', METABRAINZ_PROVIDER.name)
        self.assertEqual(METABRAINZ_OAUTH_HOST, METABRAINZ_PROVIDER.host)
        self.assertEqual(METABRAINZ_OAUTH_CLIENT_ID, METABRAINZ_PROVIDER.client_id)
        self.assertEqual(METABRAINZ_OAUTH_CLIENT_SECRET, METABRAINZ_PROVIDER.client_secret)
