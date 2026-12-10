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

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.const import BROWSER_INTEGRATION_LOCALHOST
from picard.util.datahash import DataHash

from picard.ui.player.mpris import (
    MPRIS2Service,
    _use_http_art_url,
)


class MPRISArtUrlTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.ui.player.mpris')
        self.service = MPRIS2Service.__new__(MPRIS2Service)
        self.service._metadata = {}
        self.service._emit_properties_changed = MagicMock()
        self.dh = DataHash(b'fake-cover-bytes')

    def _make_file(self, front_image):
        f = MagicMock()
        f.filename = '/music/track.flac'
        f.discnumber = 1
        f.tracknumber = 1
        f.metadata = MagicMock()
        f.metadata.length = 120
        f.metadata.__getitem__.return_value = ''
        f.metadata.getall.return_value = []
        f.metadata.images.get_front_image.return_value = front_image
        return f

    def _update(self, use_http, server_running, times=1):
        if server_running:
            self.tagger.browser_integration = SimpleNamespace(is_running=True, port=8050, host_address='0.0.0.0')
        else:
            self.tagger.browser_integration = SimpleNamespace(is_running=False, port=None, host_address=None)
        f = self._make_file(SimpleNamespace(datahash=self.dh))
        with (
            patch('picard.ui.player.mpris._get_mpris_id_for_file', return_value='/org/musicbrainz/Picard/Track/1'),
            patch('picard.ui.player.mpris._use_http_art_url', return_value=use_http),
            patch('picard.ui.player.mpris.log') as mock_log,
        ):
            for _i in range(times):
                self.service.update_metadata(f)
        return self.service._metadata['mpris:artUrl'], mock_log

    def test_art_url_uses_browser_server_when_http_wanted(self):
        art_url, mock_log = self._update(use_http=True, server_running=True)
        self.assertEqual(art_url, f'http://{BROWSER_INTEGRATION_LOCALHOST}:8050/coverart/{self.dh.hash}')
        mock_log.warning.assert_not_called()

    def test_art_url_uses_local_file_when_http_not_wanted(self):
        for server_running in (True, False):
            with self.subTest(server_running=server_running):
                art_url, mock_log = self._update(use_http=False, server_running=server_running)
                self.assertTrue(art_url.startswith('file://'))
                mock_log.warning.assert_not_called()

    def test_http_wanted_without_server_falls_back_to_local_file_and_warns_once(self):
        art_url, mock_log = self._update(use_http=True, server_running=False, times=2)
        self.assertTrue(art_url.startswith('file://'))
        mock_log.warning.assert_called_once()

    def test_metadata_refreshed_when_listen_port_changes(self):
        self.service._player = SimpleNamespace(current_file=None)
        self.service.update_metadata = MagicMock()
        self.service._on_listen_port_changed(8050)
        self.service.update_metadata.assert_called_once_with(None)


class UseHttpArtUrlTest(PicardTestCase):
    @subtest_cases(
        'env,snap,flatpak,expected',
        {
            'default outside sandbox': ({}, False, False, False),
            'default in snap': ({}, True, False, True),
            'default in flatpak': ({}, False, True, True),
            'forced on': ({'PICARD_MPRIS_USE_HTTP': '1'}, False, False, True),
            'forced off in snap': ({'PICARD_MPRIS_USE_HTTP': 'false'}, True, False, False),
            'invalid value uses default': ({'PICARD_MPRIS_USE_HTTP': 'maybe'}, True, False, True),
        },
    )
    def test_use_http_art_url(self, env, snap, flatpak, expected):
        with (
            patch.dict(os.environ, env),
            patch('picard.ui.player.mpris.IS_SNAP', snap),
            patch('picard.ui.player.mpris.IS_FLATPAK', flatpak),
        ):
            if 'PICARD_MPRIS_USE_HTTP' not in env:
                os.environ.pop('PICARD_MPRIS_USE_HTTP', None)
            self.assertEqual(_use_http_art_url(), expected)
