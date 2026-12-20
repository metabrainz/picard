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

from test.picardtestcase import PicardTestCase

from picard.config import (
    Option,
    get_config,
)
from picard.const import (
    METABRAINZ_OAUTH_SCOPES,
    PICARD_URLS,
)
from picard.extension_points import (
    set_plugin_uuid,
    unset_plugin_uuid,
)
from picard.extension_points.external_services import (
    ext_point_external_services,
    external_service,
    external_services,
    register_external_service,
)
from picard.external_services.builtins import (
    ACOUSTID,
    BUILTIN_SERVICES,
    LISTENBRAINZ,
    MUSICBRAINZ,
)
from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.service import (
    ApiKeyAuth,
    ExternalService,
    OAuth2Auth,
)


class BuiltinServicesTest(PicardTestCase):
    def test_registered_in_order(self):
        self.assertEqual(['musicbrainz', 'acoustid', 'listenbrainz'], [s.id for s in external_services()])

    def test_identifiers_are_distinct(self):
        # They are registered without the check of register_external_service().
        ids = [service.id for service in BUILTIN_SERVICES]
        self.assertEqual(len(ids), len(set(ids)))

    def test_lookup(self):
        self.assertIs(MUSICBRAINZ, external_service('musicbrainz'))
        with self.assertRaises(KeyError):
            external_service('unknown')

    def test_musicbrainz_logs_in_on_metabrainz(self):
        self.assertEqual((OAuth2Auth(METABRAINZ_PROVIDER, METABRAINZ_OAUTH_SCOPES),), MUSICBRAINZ.credentials)

    def test_api_keys_are_existing_options(self):
        for service in (ACOUSTID, LISTENBRAINZ):
            with self.subTest(service=service.id):
                (credential,) = service.credentials
                assert isinstance(credential, ApiKeyAuth)
                self.assertIs(get_config().setting, credential.section())
                self.assertIsNotNone(Option.get('setting', credential.option))

    def test_get_key_urls_are_known(self):
        (credential,) = ACOUSTID.credentials
        assert isinstance(credential, ApiKeyAuth)
        self.assertIn(credential.get_key_url, PICARD_URLS)


class RegisterTest(PicardTestCase):
    def register(self, service, module=__name__):
        register_external_service(service, module)
        self.addCleanup(ext_point_external_services.unregister, module, lambda known: known is service)

    def test_register(self):
        service = ExternalService(id='example', title='Example')
        self.assertEqual((), service.credentials)
        self.register(service)
        self.assertIs(service, external_service('example'))
        self.assertEqual('example', list(external_services())[-1].id)

    def test_an_identifier_is_registered_once(self):
        with self.assertRaises(ValueError):
            self.register(ExternalService(id='musicbrainz', title='Other'))
        self.assertIs(MUSICBRAINZ, external_service('musicbrainz'))

    def test_the_services_of_a_plugin_are_known_while_it_is_enabled(self):
        plugin_uuid = 'a1b2c3d4-e5f6-4a5b-8c9d-0e1f2a3b4c5d'
        set_plugin_uuid(plugin_uuid, 'example')
        self.addCleanup(unset_plugin_uuid, plugin_uuid)
        service = ExternalService(id='example', title='Example')
        self.set_config_values(setting={'plugins3_enabled_plugins': [plugin_uuid]})
        self.register(service, 'picard.plugins.example')
        self.assertIs(service, external_service('example'))
        self.set_config_values(setting={'plugins3_enabled_plugins': []})
        self.assertNotIn(service, list(external_services()))
        with self.assertRaises(KeyError):
            external_service('example')
