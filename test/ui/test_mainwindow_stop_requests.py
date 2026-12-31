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

"""Stop button in the status bar, with lookups still waiting in the request queue."""

from unittest.mock import (
    Mock,
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.acoustid import (
    AcoustIDClient,
    AcoustIDTask,
)
from picard.album import Album
from picard.cluster import Cluster
from picard.file import File
from picard.webservice import WebService
from picard.webservice.api_helpers import (
    AcoustIdAPIHelper,
    MBAPIHelper,
)
from picard.workspace import Workspace

from picard.ui.mainwindow import MainWindow


class WebServiceTestCase(PicardTestCase):
    """Tagger with a real WebService whose requests stay queued."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.set_config_values(
            {
                'network_cache_size_bytes': 0,
                'network_transfer_timeout_seconds': 30,
                'query_limit': 25,
                'server_host': 'musicbrainz.test',
                'server_port': 443,
                'use_proxy': False,
                'acoustid_apikey': 'apikey',
                'acoustid_max_duration_diff': 10,
                'fpcalc_threads': 1,
            }
        )
        patcher = patch('picard.webservice.appdirs.cache_folder', return_value=self.mktmpdir())
        patcher.start()
        self.addCleanup(patcher.stop)

        # The event loop does not run here, so requests never leave the queue.
        self.webservice = WebService()
        self.addCleanup(self.webservice.stop)
        self.tagger.webservice = self.webservice
        self.tagger.mb_api = MBAPIHelper(self.webservice)
        self.tagger.acoustid_client = AcoustIDClient(AcoustIdAPIHelper(self.webservice))
        self.tagger.save_thread_pool = Mock()
        self.tagger.clusters = []
        self.tagger.albums = {}
        self.tagger.files = {}

    def stop(self):
        window = Mock(spec=MainWindow)
        window.tagger = self.tagger
        MainWindow.stop_network_requests(window)
        self.assertEqual(0, self.webservice.pending_requests_count())


class StopQueuedLookupsTest(WebServiceTestCase):
    def assert_lookup_works_after_stop(self, item):
        item.lookup_metadata()
        self.assertEqual(1, self.webservice.pending_requests_count())
        self.stop()
        item.lookup_metadata()
        self.assertEqual(1, self.webservice.pending_requests_count())

    def test_cluster(self):
        cluster = Cluster('Album', 'Artist')
        self.tagger.clusters.append(cluster)
        self.assert_lookup_works_after_stop(cluster)

    def test_unmatched_files_of_album(self):
        album = Album('some-album-id')
        album.loaded = True
        self.tagger.albums[album.id] = album
        self.assert_lookup_works_after_stop(album.unmatched_files)

    def test_file(self):
        file = File('/music/track.mp3')
        self.tagger.files[file.filename] = file
        self.addCleanup(file.clear_pending)
        self.assert_lookup_works_after_stop(file)

    def test_file_is_not_left_pending(self):
        file = File('/music/track.mp3')
        file.state = File.State.NORMAL
        self.tagger.files[file.filename] = file
        file.lookup_metadata()
        self.assertEqual(File.State.PENDING, file.state)
        self.stop()
        self.assertEqual(File.State.NORMAL, file.state)

    def test_file_pending_without_lookup_stays_pending(self):
        # For example a file being scanned, Stop does not interrupt fpcalc.
        file = File('/music/track.mp3')
        file.state = File.State.NORMAL
        self.tagger.files[file.filename] = file
        file.set_pending()
        self.addCleanup(file.clear_pending)
        self.stop()
        self.assertEqual(File.State.PENDING, file.state)

    @patch('picard.file.thread.run_task')
    def test_file_being_saved_stays_pending(self, mock_run_task):
        self.tagger.stopping = True  # finishes the save without writing
        file = File('/music/track.mp3')
        file.state = File.State.NORMAL
        self.tagger.files[file.filename] = file
        self.addCleanup(file.clear_pending)
        file.lookup_metadata()
        file.save()
        self.stop()
        self.assertEqual(File.State.PENDING, file.state)

        # Once the save is over, stopping a lookup resets the state again.
        saving_finished = mock_run_task.call_args.args[1]
        saving_finished(result=None)
        file.lookup_metadata()
        self.stop()
        self.assertEqual(File.State.NORMAL, file.state)

    @patch('picard.file.thread.run_task', side_effect=RuntimeError)
    def test_file_is_not_left_pending_if_save_did_not_start(self, mock_run_task):
        file = File('/music/track.mp3')
        self.tagger.files[file.filename] = file
        self.addCleanup(file.clear_pending)
        with self.assertRaises(RuntimeError):
            file.save()
        file.lookup_metadata()
        self.stop()
        self.assertEqual(File.State.NORMAL, file.state)


class StopQueuedAcoustIDLookupsTest(WebServiceTestCase):
    def setUp(self):
        super().setUp()
        self.client = self.tagger.acoustid_client
        self.file = File('/music/track.mp3')
        self.file.state = File.State.NORMAL
        self.tagger.files[self.file.filename] = self.file
        self.addCleanup(self.file.clear_pending)
        self.next_func = Mock()
        self.task = AcoustIDTask(self.file, self.next_func)

    def queue_lookup(self):
        self.file.set_pending()
        self.client._lookup_fingerprint(self.task, result=('fingerprint', 'abc', 120))
        self.assertEqual(1, self.webservice.pending_requests_count())

    def test_file_is_not_left_pending(self):
        self.queue_lookup()
        self.stop()
        self.assertEqual(File.State.NORMAL, self.file.state)

    def test_file_being_saved_stays_pending(self):
        self.queue_lookup()
        self.file._saving = True
        self.stop()
        self.assertEqual(File.State.PENDING, self.file.state)

    def test_finished_lookup_is_forgotten(self):
        self.queue_lookup()
        self.client._on_lookup_finished(self.task, {}, Mock(), 1)
        self.next_func.assert_called_once()
        self.file.set_pending()
        self.stop()
        # not an AcoustID lookup in progress anymore, the state is left to its owner
        self.assertEqual(File.State.PENDING, self.file.state)

    def test_stopped_analysis_is_forgotten(self):
        self.queue_lookup()
        self.client.stop_analyze(self.file)
        self.file.set_pending()
        self.stop()
        self.assertEqual(File.State.PENDING, self.file.state)

    def test_stop_without_lookup_does_nothing(self):
        self.file.set_pending()
        self.stop()
        self.assertEqual(File.State.PENDING, self.file.state)


class ClearLookupTaskOfFilesTest(WebServiceTestCase):
    """Other callers of File.clear_lookup_task() must cope with a file pending because of a lookup."""

    def setUp(self):
        super().setUp()
        self.tagger.acoustid_client = Mock()
        self.tagger.acoustid_manager = Mock()
        self.tagger.isrc_submit_manager = Mock()
        self.file = File('/music/track.mp3')
        self.file.state = File.State.NORMAL
        self.addCleanup(self.file.clear_pending)
        self.file.lookup_metadata()
        self.assertEqual(File.State.PENDING, self.file.state)
        self.assertEqual(1, self.webservice.pending_requests_count())

    def test_remove_files_with_pending_lookup(self):
        workspace = Workspace()
        workspace.files[self.file.filename] = self.file
        workspace.remove_files([self.file])
        self.assertEqual(File.State.REMOVED, self.file.state)
        self.assertEqual(0, self.webservice.pending_requests_count())
        self.assertNotIn(self.file.filename, workspace.files)

    def test_move_without_parent_resets_pending_state(self):
        target = Cluster('Album', 'Artist')
        self.assertTrue(self.file.move(target))
        self.assertEqual(File.State.NORMAL, self.file.state)
        self.assertEqual(0, self.webservice.pending_requests_count())
        self.assertIn(self.file, target.files)

    def test_move_with_parent_resets_pending_state(self):
        source = Cluster('Source', 'Artist', special=True)
        self.file.move(source)
        self.file.lookup_metadata()
        self.assertEqual(File.State.PENDING, self.file.state)
        target = Cluster('Album', 'Artist')
        self.assertTrue(self.file.move(target))
        self.assertEqual(File.State.NORMAL, self.file.state)
        self.assertEqual(0, self.webservice.pending_requests_count())
        self.assertNotIn(self.file, source.files)
        self.assertIn(self.file, target.files)
