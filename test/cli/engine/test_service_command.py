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

"""``service ls``, ``service login`` and ``service logout``."""

import json
import os
from unittest.mock import (
    MagicMock,
    patch,
)

from test.cli.engine.helpers import EngineCommandTestCase

from picard import config
from picard.cli.engine.completion import complete
from picard.cli.engine.dispatch import dispatch
from picard.cli.engine.result import EngineResult
from picard.config import (
    Config,
    Option,
    SettingConfigSection,
    TextOption,
    get_config,
)
from picard.external_services.service import (
    ExternalService,
    OAuth2Auth,
)


_KEY = 'a1b2c3d4e5'


class ServiceCommandTest(EngineCommandTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(setting={'acoustid_apikey': '', 'listenbrainz_token': ''})
        self.manager = MagicMock()
        self.manager.is_logged_in.return_value = False
        patcher = patch('picard.cli.engine.builtins.service.metabrainz_oauth_manager', return_value=self.manager)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _status(self, result):
        return {item.handle: (item.status, item.data) for item in result.items}

    def test_ls_lists_the_services_with_what_is_given(self):
        result = self.run_command('service ls')
        self.assertTrue(result.ok)
        status = self._status(result)
        self.assertEqual('not_logged_in', status['musicbrainz'][0])
        self.assertEqual('no_key', status['acoustid'][0])
        self.assertEqual('no_key', status['listenbrainz'][0])

    def test_ls_says_where_to_get_a_missing_key(self):
        status = self._status(self.run_command('service ls'))
        self.assertEqual('https://acoustid.org/api-key', status['acoustid'][1]['url'])
        self.assertNotIn('url', status['listenbrainz'][1])

    def test_ls_with_a_key_and_a_login(self):
        get_config().setting['acoustid_apikey'] = _KEY
        self.manager.is_logged_in.return_value = True
        self.manager.username = 'someone'
        status = self._status(self.run_command('service ls'))
        self.assertEqual('key_set', status['acoustid'][0])
        self.assertNotIn('url', status['acoustid'][1])
        self.assertEqual(('logged_in', 'someone'), (status['musicbrainz'][0], status['musicbrainz'][1]['username']))

    def test_ls_never_shows_a_key(self):
        get_config().setting['acoustid_apikey'] = _KEY
        self.assertNotIn(_KEY, json.dumps(self.run_command('service ls').to_dict()))

    def test_login_with_a_key_stores_it_at_once(self):
        result = self.run_command(f'service login acoustid {_KEY}')
        self.assertTrue(result.ok)
        self.assertEqual('key_set', result.items[0].status)
        self.assertEqual(_KEY, get_config().setting['acoustid_apikey'])

    def test_login_with_a_key_never_shows_it(self):
        result = self.run_command(f'service login acoustid {_KEY}')
        self.assertNotIn(_KEY, json.dumps(result.to_dict()))

    def test_login_with_a_key_strips_it(self):
        self.run_command(f"service login acoustid '  {_KEY} '")
        self.assertEqual(_KEY, get_config().setting['acoustid_apikey'])

    def test_login_with_the_key_of_another_service(self):
        self.run_command('service login listenbrainz a-token')
        self.assertEqual('a-token', get_config().setting['listenbrainz_token'])
        self.assertEqual('', get_config().setting['acoustid_apikey'])

    def test_login_without_a_key_asks_for_it(self):
        result = self.run_command('service login acoustid')
        self.assertFalse(result.ok)
        self.assertIn('service login acoustid <key>', result.error)
        self.assertIn('https://acoustid.org/api-key', result.error)
        self.assertIn('AcoustID API key', result.ask_secret)
        self.assertEqual('', get_config().setting['acoustid_apikey'])

    def test_ask_secret_is_not_in_the_result_of_a_program(self):
        result = self.run_command('service login acoustid')
        self.assertNotIn('ask_secret', result.to_dict())

    def test_login_with_a_blank_key_asks_for_it(self):
        result = self.run_command("service login acoustid '  '")
        self.assertFalse(result.ok)
        self.assertTrue(result.ask_secret)

    def test_login_with_a_key_given_apart_from_the_line(self):
        result = dispatch(self.session, self.reg, 'service login acoustid', secrets={'secret': _KEY})
        self.assertTrue(result.ok)
        self.assertEqual(_KEY, get_config().setting['acoustid_apikey'])

    def test_secrets_of_other_args_are_ignored(self):
        result = dispatch(self.session, self.reg, 'service login acoustid', secrets={'other': _KEY})
        self.assertFalse(result.ok)
        self.assertEqual('', get_config().setting['acoustid_apikey'])

    def test_an_empty_key_never_replaces_the_one_that_is_set(self):
        get_config().setting['acoustid_apikey'] = _KEY
        lines = (
            "service login acoustid ''",
            'service login acoustid ""',
            "service login acoustid '   '",
            'service login acoustid',
        )
        for line in lines:
            with self.subTest(line=line):
                result = self.run_command(line)
                self.assertFalse(result.ok)
                self.assertEqual(_KEY, get_config().setting['acoustid_apikey'])
        for secret in ('', '   ', None):
            with self.subTest(secret=secret):
                result = dispatch(self.session, self.reg, 'service login acoustid', secrets={'secret': secret})
                self.assertFalse(result.ok)
                self.assertEqual(_KEY, get_config().setting['acoustid_apikey'])

    def test_login_with_a_key_with_spaces_is_refused(self):
        result = self.run_command('service login acoustid abc def')
        self.assertFalse(result.ok)
        self.assertEqual('service login: a key cannot contain spaces', result.error)
        self.assertFalse(result.ask_secret)
        self.assertEqual('', get_config().setting['acoustid_apikey'])

    def test_login_of_an_unknown_service(self):
        result = self.run_command(f'service login nothing {_KEY}')
        self.assertFalse(result.ok)
        self.assertIn("unknown service 'nothing'", result.error)
        self.assertIn('acoustid', result.error)

    def test_login_of_musicbrainz_is_the_login(self):
        with patch('picard.cli.engine.builtins.service.login_musicbrainz') as login:
            login.return_value = EngineResult()
            self.run_command('service login musicbrainz')
            self.run_command("service login musicbrainz 'http://127.0.0.1/auth?code=a&state=b'")
        first, second = login.call_args_list
        self.assertEqual((None, 'service login musicbrainz'), first.args[1:])
        self.assertEqual(('http://127.0.0.1/auth?code=a&state=b', 'service login musicbrainz'), second.args[1:])

    def test_login_of_a_service_that_needs_none(self):
        service = ExternalService(id='open', title='Open')
        with patch('picard.cli.engine.builtins.service.external_service', return_value=service):
            result = self.run_command('service login open')
        self.assertFalse(result.ok)
        self.assertIn('needs no login', result.error)

    def test_login_of_an_oauth_service_the_shell_cannot_log_in_to(self):
        service = ExternalService(id='other', title='Other', credentials=(OAuth2Auth(MagicMock(), 'scope'),))
        with patch('picard.cli.engine.builtins.service.external_service', return_value=service):
            result = self.run_command('service login other')
        self.assertFalse(result.ok)
        self.assertIn('cannot log in to other', result.error)

    def test_login_needs_a_service(self):
        result = self.run_command('service login')
        self.assertFalse(result.ok)
        self.assertIn('usage', result.error)

    def test_logout_forgets_the_key(self):
        get_config().setting['acoustid_apikey'] = _KEY
        result = self.run_command('service logout acoustid')
        self.assertTrue(result.ok)
        self.assertEqual('key_removed', result.items[0].status)
        self.assertEqual('', get_config().setting['acoustid_apikey'])

    def test_logout_without_a_key(self):
        result = self.run_command('service logout acoustid')
        self.assertTrue(result.ok)
        self.assertEqual('no_key', result.items[0].status)

    def test_logout_of_an_unknown_service(self):
        self.assertFalse(self.run_command('service logout nothing').ok)

    def test_logout_of_musicbrainz_is_the_logout(self):
        with patch('picard.cli.engine.builtins.service.logout_musicbrainz') as logout:
            logout.return_value = EngineResult()
            result = self.run_command('service logout musicbrainz')
        self.assertTrue(result.ok)
        logout.assert_called_once()

    def test_logout_of_a_service_that_needs_none(self):
        service = ExternalService(id='open', title='Open')
        with patch('picard.cli.engine.builtins.service.external_service', return_value=service):
            result = self.run_command('service logout open')
        self.assertFalse(result.ok)

    def test_logout_is_confirmed(self):
        self.assertTrue(self.reg.get('service logout').destructive)
        self.assertFalse(self.reg.get('service login').destructive)

    def test_the_secret_of_the_command(self):
        self.assertEqual('secret', self.reg.get('service login').secret)

    def test_the_services_are_completed(self):
        self.assertEqual(['acoustid'], complete('service login aco', 'aco', self.reg, self.session))
        self.assertEqual(['acoustid'], complete('service logout aco', 'aco', self.reg, self.session))
        self.assertIn('musicbrainz', complete('service login ', '', self.reg, self.session))


class ServiceCommandWithSessionOptionsTest(EngineCommandTestCase):
    """A key is written to the user's profile, whatever the session has set."""

    def setUp(self):
        super().setUp()
        old_registry = dict(Option.registry)
        Option.registry = {}
        self.addCleanup(setattr, Option, 'registry', old_registry)
        TextOption('setting', 'listenbrainz_token', '', in_profile=True)

        self.configpath = os.path.join(self.mktmpdir(), 'test.ini')
        self.config = Config.from_file(None, self.configpath)
        self.addCleanup(self._cleanup_config)
        config.config = self.config
        config.setting = self.config.setting
        config.persist = self.config.persist
        config.profiles = self.config.profiles
        self.config.profiles[SettingConfigSection.PROFILES_KEY] = [{'id': 'p', 'title': 'P', 'enabled': True}]
        self._set_saved_token('saved')

    def _cleanup_config(self):
        self.config.sync()
        del self.config

    def _set_saved_token(self, token):
        self.config.profiles[SettingConfigSection.SETTINGS_KEY] = {'p': {'listenbrainz_token': token}}

    def _saved_token(self):
        return self.config.profiles[SettingConfigSection.SETTINGS_KEY]['p']['listenbrainz_token']

    def test_login_writes_to_the_profile_when_an_option_is_set_for_the_session(self):
        self.assertTrue(self.run_command('option set listenbrainz_token temporary').ok)
        self.assertTrue(self.run_command('service login listenbrainz new-token').ok)
        self.assertEqual('new-token', self._saved_token())
        self.assertEqual('new-token', get_config().setting['listenbrainz_token'])

    def test_logout_writes_to_the_profile_when_an_option_is_set_for_the_session(self):
        self.assertTrue(self.run_command('option set listenbrainz_token temporary').ok)
        self.assertTrue(self.run_command('service logout listenbrainz').ok)
        self.assertEqual('', self._saved_token())
        self.assertEqual('', get_config().setting['listenbrainz_token'])

    def test_other_options_of_the_session_are_kept(self):
        TextOption('setting', 'other', '', in_profile=True)
        self.run_command('option set other mine')
        self.run_command('service login listenbrainz new-token')
        self.assertEqual('mine', get_config().setting['other'])

    def test_logout_forgets_the_key_a_session_option_cleared(self):
        self.assertTrue(self.run_command('option set listenbrainz_token ""').ok)
        result = self.run_command('service logout listenbrainz')
        self.assertTrue(result.ok)
        self.assertEqual('key_removed', result.items[0].status)
        self.assertEqual('', self._saved_token())

    def test_the_session_option_is_kept_when_the_write_fails(self):
        self.run_command('option set listenbrainz_token temporary')
        with self.assertRaises(RuntimeError), self.session.persistent_options('listenbrainz_token'):
            raise RuntimeError
        self.assertEqual('temporary', get_config().setting['listenbrainz_token'])
        self.assertEqual('saved', self._saved_token())
