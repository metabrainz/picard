# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Mrityunjay Singh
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


from collections import namedtuple
from unittest.mock import (
    Mock,
    patch,
)

from PyQt6.QtNetwork import QNetworkReply

from test.picardtestcase import PicardTestCase

from picard import log
from picard.acoustid import AcoustIDClient
from picard.metadata import Metadata


Task = namedtuple('Task', ('file', 'next_func'))


def _document(recordings):
    result = {'id': 'acoustid-1', 'score': 0.9}
    if recordings:
        result['recordings'] = [{'id': mbid, 'sources': 1} for mbid in recordings]
    return {'status': 'ok', 'results': [result]}


class LookupRecordingLoadTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values({'fpcalc_threads': 1})
        self.client = AcoustIDClient(Mock())
        file = Mock()
        file.filename = 'file.mp3'
        file.metadata = Metadata()
        self.task = Task(file, Mock())
        self.http = Mock()

    def _lookup(self, document, load_error=None):
        with patch('picard.acoustid.recordings.MBAPIHelper') as mbapi_class:
            get_track_by_id = mbapi_class.return_value.get_track_by_id
            get_track_by_id.side_effect = lambda mbid, handler, **kwargs: handler({}, self.http, load_error)
            self.client._on_lookup_finished(self.task, document, self.http, None)
        return get_track_by_id

    def test_failed_recording_load_does_not_set_acoustid_id(self):
        error = QNetworkReply.NetworkError.ServiceUnavailableError

        get_track_by_id = self._lookup(_document(['mbid-1']), error)

        get_track_by_id.assert_called_once()
        self.assertNotIn('acoustid_id', self.task.file.metadata)
        self.task.file.update.assert_not_called()
        self.task.next_func.assert_called_once_with({'recordings': []}, self.http, error)

    def test_failed_recording_load_preserves_existing_acoustid_id(self):
        self.task.file.metadata['acoustid_id'] = 'existing-acoustid'
        error = QNetworkReply.NetworkError.ServiceUnavailableError

        with self.assertLogs(log.main_logger, level='DEBUG') as logs:
            get_track_by_id = self._lookup(_document(['mbid-1']), error)

        get_track_by_id.assert_called_once()
        self.assertEqual(self.task.file.metadata['acoustid_id'], 'existing-acoustid')
        self.task.file.update.assert_not_called()
        self.task.next_func.assert_called_once_with({'recordings': []}, self.http, error)
        self.assertTrue(
            any('Not setting acoustid_id' in message and 'file.mp3' in message for message in logs.output),
            logs.output,
        )

    def test_recording_not_found_sets_acoustid_id(self):
        error = QNetworkReply.NetworkError.ContentNotFoundError

        get_track_by_id = self._lookup(_document(['mbid-1']), error)

        get_track_by_id.assert_called_once()
        self.assertEqual(self.task.file.metadata['acoustid_id'], 'acoustid-1')
        self.task.file.update.assert_called_once_with()
        self.task.next_func.assert_called_once_with({'recordings': []}, self.http, None)

    def test_result_without_recordings_sets_acoustid_id(self):
        get_track_by_id = self._lookup(_document([]))

        get_track_by_id.assert_not_called()
        self.assertEqual(self.task.file.metadata['acoustid_id'], 'acoustid-1')
        self.task.file.update.assert_called_once_with()
        self.task.next_func.assert_called_once_with({'recordings': []}, self.http, None)
