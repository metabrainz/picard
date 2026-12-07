from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test.picardtestcase import PicardTestCase

from picard.const import BROWSER_INTEGRATION_LOCALHOST
from picard.util.datahash import DataHash

from picard.ui.player.mpris import MPRIS2Service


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

    def test_art_url_uses_browser_server_when_running(self):
        self.tagger.browser_integration = SimpleNamespace(is_running=True, port=8050, host_address='0.0.0.0')
        f = self._make_file(SimpleNamespace(datahash=self.dh))
        with (
            patch('picard.ui.player.mpris._get_mpris_id_for_file', return_value='/org/musicbrainz/Picard/Track/1'),
            patch(
                'picard.ui.player.mpris.QUrl.fromLocalFile',
                side_effect=lambda p: MagicMock(toString=lambda p=p: f'file://{p}'),
            ),
        ):
            self.service.update_metadata(f)
        expected_url = f'http://{BROWSER_INTEGRATION_LOCALHOST}:8050/coverart/{self.dh.hash}'
        self.assertEqual(self.service._metadata['mpris:artUrl'], expected_url)

    def test_art_url_falls_back_to_local_file_when_server_stopped(self):
        self.tagger.browser_integration = SimpleNamespace(is_running=False, port=None, host_address=None)
        f = self._make_file(SimpleNamespace(datahash=self.dh))
        with patch('picard.ui.player.mpris._get_mpris_id_for_file', return_value='/org/musicbrainz/Picard/Track/1'):
            self.service.update_metadata(f)
        self.assertTrue(self.service._metadata['mpris:artUrl'].startswith('file://'))

    def test_metadata_refreshed_when_listen_port_changes(self):
        self.service._player = SimpleNamespace(current_file=None)
        self.service.update_metadata = MagicMock()
        self.service._on_listen_port_changed(8050)
        self.service.update_metadata.assert_called_once_with(None)
