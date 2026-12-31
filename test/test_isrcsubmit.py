# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Bryan Roessler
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


from unittest.mock import (
    MagicMock,
    Mock,
    patch,
)
import weakref

from PyQt6.QtNetwork import QNetworkReply

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.album import Album
from picard.debug_opts import DebugOpt
from picard.file import File
from picard.isrcsubmit import ISRCSubmitManager
from picard.metadata import Metadata
from picard.track import Track
from picard.util.isrc import NormalizedISRC

from picard.ui.enums import MainAction


RELEASE_A = '60a834bf-31fb-4d35-8c7e-10bb216770c0'
RELEASE_B = '91f23d34-b7ea-49c9-bb77-25b1fd5452a9'
RELEASE_C = 'c081f0df-9b6e-4b1c-800d-74ba12cfb8bc'


def mock_succeed_submission(recordings_isrcs, handler, *, edit_note=None):
    handler({}, None, None)


def mock_fail_submission(recordings_isrcs, handler, *, edit_note=None):
    handler({}, MagicMock(), True)


def make_mock_track(track_number='1', title='', isrcs=None, recording_id='rec-1'):
    """Create a mock track with metadata."""
    data = Metadata(tracknumber=track_number, title=title, musicbrainz_recordingid=recording_id)
    if isrcs:
        data['isrc'] = isrcs
    track = MagicMock(spec=Track, metadata=data, orig_metadata=Metadata(data))
    track.files = []
    return track


def make_mock_album(name, artist, tracks, release_id=RELEASE_A):
    """Create a mock album with tracks."""
    album = MagicMock(id=release_id)
    data = {'album': name, 'albumartist': artist}
    album.metadata.get = lambda key, default='': data.get(key, default)
    album.tracks = tracks
    for track in tracks:
        track.album = album
    return album


class ISRCSubmitTestCase(PicardTestCase):
    """Base test case for ISRCSubmitManager tests."""

    def setUp(self):
        super().setUp()
        self.mock_api = MagicMock()
        self.mock_api.submit_isrcs = Mock(wraps=mock_succeed_submission)
        self.manager = ISRCSubmitManager(self.mock_api)
        self.tagger.window = MagicMock()
        self.notifier = MagicMock()
        patcher = patch('picard.isrcsubmit.notifier', return_value=self.notifier)
        patcher.start()
        self.addCleanup(patcher.stop)


class ISRCSubmitManagerTest(ISRCSubmitTestCase):
    def test_add_new_isrcs(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], [])
        self.assertFalse(self.manager.is_submitted(file))
        self.assertEqual(1, self.manager.unsubmitted_count)

    def test_add_isrc_already_in_mb(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], ['USRC17607839'])
        self.assertTrue(self.manager.is_submitted(file))
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_add_mixed_new_and_existing(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839', 'GBAYE0000351'], ['USRC17607839'])
        self.assertFalse(self.manager.is_submitted(file))
        self.assertEqual(1, self.manager.unsubmitted_count)

    def test_add_invalid_isrc_skipped(self):
        file = object()
        self.manager.add(file, 'rec-1', ['INVALID', ''], [])
        self.assertTrue(self.manager.is_submitted(file))
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_add_normalizes_isrcs(self):
        file = object()
        self.manager.add(file, 'rec-1', ['us-rc1-76-07839'], [])
        entry = self.manager._entries[file]
        self.assertEqual({'USRC17607839'}, entry.new_isrcs)

    def test_add_case_insensitive_comparison(self):
        file = object()
        self.manager.add(file, 'rec-1', ['usrc17607839'], ['USRC17607839'])
        self.assertTrue(self.manager.is_submitted(file))

    def test_add_readd_with_all_in_mb_removes_entry(self):
        """Re-adding a file where all ISRCs are now in MB removes the entry."""
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], [])
        self.assertEqual(1, self.manager.unsubmitted_count)
        self.manager.add(file, 'rec-1', ['USRC17607839'], ['USRC17607839'])
        self.assertTrue(self.manager.is_submitted(file))
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_remove(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], [])
        self.assertEqual(1, self.manager.unsubmitted_count)
        self.manager.remove(file)
        self.assertEqual(0, self.manager.unsubmitted_count)
        self.assertTrue(self.manager.is_submitted(file))

    def test_remove_nonexistent(self):
        self.manager.remove(object())  # Should not raise
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_remove_album_clears_entries(self):
        album = MagicMock()
        file1 = MagicMock(album=album)
        file2 = MagicMock(album=album)
        self.manager.add(file1, 'rec-1', ['USRC17607839'], [])
        self.manager.add(file2, 'rec-2', ['GBAYE0000351'], [])
        self.assertEqual(2, self.manager.unsubmitted_count)
        self.manager.remove_album(album)
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_remove_album_only_affects_matching(self):
        album1 = MagicMock()
        album2 = MagicMock()
        file1 = MagicMock(album=album1)
        file2 = MagicMock(album=album2)
        self.manager.add(file1, 'rec-1', ['USRC17607839'], [])
        self.manager.add(file2, 'rec-2', ['GBAYE0000351'], [])
        self.manager.remove_album(album1)
        self.assertEqual(1, self.manager.unsubmitted_count)
        self.assertFalse(self.manager.is_submitted(file2))

    def test_remove_album_nonexistent(self):
        self.manager.remove_album(MagicMock())  # Should not raise
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_update_recording(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839', 'GBAYE0000351'], [])
        self.manager.update(file, 'rec-2', ['GBAYE0000351'])
        entry = self.manager._entries[file]
        self.assertEqual('rec-2', entry.recording_id)
        self.assertEqual({'USRC17607839'}, entry.new_isrcs)

    def test_update_all_known(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], [])
        self.manager.update(file, 'rec-2', ['USRC17607839'])
        self.assertTrue(self.manager.is_submitted(file))
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_update_nonexistent(self):
        self.manager.update(object(), 'rec-1', [])  # Should not raise

    def test_submit_without_an_album_separates_recordings(self):
        file1 = object()
        file2 = object()
        self.manager.add(file1, 'rec-1', ['USRC17607839'], [])
        self.manager.add(file2, 'rec-2', ['GBAYE0000351'], [])
        self.manager.submit()
        calls = self.mock_api.submit_isrcs.call_args_list
        self.assertEqual([{'rec-1': ['USRC17607839']}, {'rec-2': ['GBAYE0000351']}], [c.args[0] for c in calls])
        for request in calls:
            self.assertIsNone(request.kwargs['edit_note'])
        self.assertTrue(self.manager.is_submitted(file1))
        self.assertTrue(self.manager.is_submitted(file2))
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_submit_failure(self):
        self.mock_api.submit_isrcs = Mock(wraps=mock_fail_submission)
        self.manager = ISRCSubmitManager(self.mock_api)
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], [])
        self.manager.submit()
        self.assertFalse(self.manager.is_submitted(file))
        self.assertEqual(1, self.manager.unsubmitted_count)

    def test_submit_empty(self):
        self.manager.submit()
        self.mock_api.submit_isrcs.assert_not_called()

    def test_check_unsubmitted_enables_action(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, True)

    def test_check_unsubmitted_disables_action(self):
        file = object()
        self.manager.add(file, 'rec-1', ['USRC17607839'], [])
        self.manager.remove(file)
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, False)

    def test_multiple_files_same_recording(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.manager.add(object(), 'rec-1', ['GBAYE0000351'], [])
        self.manager.submit()
        self.mock_api.submit_isrcs.assert_called_once()
        pending = self.mock_api.submit_isrcs.call_args.args[0]
        self.assertIn('USRC17607839', pending['rec-1'])
        self.assertIn('GBAYE0000351', pending['rec-1'])

    def test_pending_isrcs_with_filter(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839', 'GBAYE0000351'], [])
        self.manager.submit(isrcs_to_submit={'USRC17607839'})
        result = self.mock_api.submit_isrcs.call_args.args[0]
        self.assertEqual(['USRC17607839'], result['rec-1'])

    def test_pending_isrcs_filter_excludes_all(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.manager.submit(isrcs_to_submit={'GBAYE0000351'})
        self.mock_api.submit_isrcs.assert_not_called()


class ReleaseSubmissionTest(ISRCSubmitTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(setting={'server_host': 'musicbrainz.org'})
        self.first = make_mock_track('1', 'First')
        self.second = make_mock_track('1', 'Second', recording_id='rec-2')
        self.album_a = make_mock_album('Album', 'Artist', [self.first], RELEASE_A)
        self.album_b = make_mock_album('Album', 'Artist', [self.second], RELEASE_B)
        self.file = MagicMock(spec=File, parent_item=self.first)

    def test_submit_per_release_with_context(self):
        """PICARD-3644: two editions with the same display name have separate edits."""
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.submit()

        calls = self.mock_api.submit_isrcs.call_args_list
        self.assertEqual(2, len(calls))
        self.assertEqual({'rec-1': ['GBAYE0000351']}, calls[0].args[0])
        self.assertEqual({'rec-2': ['USRC17607839']}, calls[1].args[0])
        self.assertIn(f'https://musicbrainz.org/release/{RELEASE_A}', calls[0].kwargs['edit_note'])
        self.assertIn(f'https://musicbrainz.org/release/{RELEASE_B}', calls[1].kwargs['edit_note'])
        self.assertIn('file tags', calls[0].kwargs['edit_note'])
        self.assertIn('disc', calls[1].kwargs['edit_note'])
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_file_and_disc_on_same_release(self):
        other = make_mock_track('2', 'Another track', recording_id='rec-2')
        other.album = self.album_a
        self.album_a.tracks.append(other)
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.first, 'rec-1', ['GB-AYE-00-00351'], [])
        self.manager.add(other, 'rec-2', ['USRC17607839'], [])
        self.manager.submit()
        self.mock_api.submit_isrcs.assert_called_once()
        call = self.mock_api.submit_isrcs.call_args
        self.assertEqual({'rec-1': ['GBAYE0000351'], 'rec-2': ['USRC17607839']}, call.args[0])
        self.assertIn('file tags', call.kwargs['edit_note'])
        self.assertIn('disc', call.kwargs['edit_note'])
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_log_submission_counts_without_logging_payload_by_default(self):
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351', 'USRC17607839'], [])
        self.manager.add(self.first, 'rec-1', ['GBAYE0000351'], [])
        with patch('picard.isrcsubmit.log') as log:
            self.manager.submit()
        log.debug.assert_any_call('ISRC submission: submitting %d ISRCs for %d recordings', 2, 1)
        log.debug.assert_any_call('ISRC submission finished successfully')
        self.assertNotIn('GBAYE0000351', str(log.debug.call_args_list))
        self.assertEqual(DebugOpt.ISRC, log.debug_if.call_args.args[0])
        self.assertEqual({'rec-1': ['GBAYE0000351', 'USRC17607839']}, log.debug_if.call_args.args[-1])

    def test_standalone_recording_has_no_release_link(self):
        self.album_b.id = 'NATS'
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(MagicMock(spec=File, parent_item=self.second), 'rec-2', ['USRC17607839'], [])
        self.manager.submit()
        calls = self.mock_api.submit_isrcs.call_args_list
        self.assertEqual(2, len(calls))
        self.assertNotIn('/release/', calls[1].kwargs['edit_note'])
        self.assertNotIn('NATS', calls[1].kwargs['edit_note'])

    @subtest_cases('release_id', ['NATS', '', 'invalid'])
    def test_tracks_without_a_valid_release_are_batched_by_recording(self, release_id):
        self.mock_api.submit_isrcs = post = Mock()
        self.manager = ISRCSubmitManager(self.mock_api)
        self.album_a.id = release_id
        self.second.album = self.album_a
        self.album_a.tracks = [self.first, self.second]
        # Recording MBIDs are valid UUIDs too, but never belong in a release link.
        self.first.orig_metadata['musicbrainz_recordingid'] = RELEASE_C
        self.manager.add(self.file, RELEASE_C, ['GBAYE0000351'], [])
        self.manager.add(MagicMock(spec=File, parent_item=self.second), 'rec-2', ['USRC17607839'], [])
        self.manager.add(MagicMock(spec=File, parent_item=self.first), RELEASE_C, ['FRZ039100014'], [])

        self.manager.submit(selected_rows=self.manager.pending_details()[release_id].tracks)
        post.assert_called_once()
        self.assertEqual({RELEASE_C: ['FRZ039100014', 'GBAYE0000351']}, post.call_args.args[0])
        post.call_args.args[1]({}, None, None)
        self.assertEqual(2, post.call_count)
        self.assertEqual({'rec-2': ['USRC17607839']}, post.call_args.args[0])
        for request in post.call_args_list:
            self.assertEqual('Picard read these ISRCs from file tags.', request.kwargs['edit_note'])
        post.call_args.args[1]({}, None, True)
        self.assertEqual(1, self.manager.unsubmitted_count)
        self.manager.submit()
        self.assertEqual(3, post.call_count)
        self.assertEqual({'rec-2': ['USRC17607839']}, post.call_args.args[0])
        post.call_args.args[1]({}, None, None)
        self.assertEqual(0, self.manager.unsubmitted_count)

    def _add_three_releases(self, manager):
        third = make_mock_track('1', 'Third', recording_id='rec-3')
        make_mock_album('Third album', 'Artist', [third], RELEASE_C)
        manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        manager.add(third, 'rec-3', ['FRZ039100014'], [])
        return third

    def test_partial_failure_retries_only_failed_release(self):
        self.mock_api.submit_isrcs = Mock()
        third = self._add_three_releases(self.manager)
        self.manager.submit()
        self.manager.submit()
        self.mock_api.submit_isrcs.assert_called_once()
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, False)
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(2, self.mock_api.submit_isrcs.call_count)
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, True)
        self.assertEqual(3, self.mock_api.submit_isrcs.call_count)
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertTrue(self.manager.is_submitted(self.file))
        self.assertFalse(self.manager.is_submitted(self.second))
        self.assertTrue(self.manager.is_submitted(third))
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, True)
        self.manager.submit()
        self.assertEqual({'rec-2': ['USRC17607839']}, self.mock_api.submit_isrcs.call_args.args[0])
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(4, self.mock_api.submit_isrcs.call_count)
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_rematch_and_removal_while_sending(self):
        self.mock_api.submit_isrcs = Mock()
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.submit()
        self.first.orig_metadata['musicbrainz_recordingid'] = 'rec-3'
        self.manager.update(self.file, 'rec-3', [])
        self.manager.remove_album(self.album_b)
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertFalse(self.manager.is_submitted(self.file))
        self.assertTrue(self.manager.is_submitted(self.second))

    def test_same_pair_on_two_editions_with_one_failed_request(self):
        self.mock_api.submit_isrcs = Mock()
        self.second.metadata['musicbrainz_recordingid'] = 'rec-1'
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-1', ['GBAYE0000351'], [])
        self.manager.submit()
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(2, self.mock_api.submit_isrcs.call_count)
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, True)
        self.assertTrue(self.manager.is_submitted(self.file))
        self.assertFalse(self.manager.is_submitted(self.second))
        self.notifier.status_message.assert_called_with('Some ISRC submissions failed', echo=None, timeout=3000)

    def test_completed_shared_entry_is_released_while_next_request_waits(self):
        replies = []
        self.mock_api.submit_isrcs = lambda payload, handler, **kwargs: replies.append(handler)
        self.second.metadata['musicbrainz_recordingid'] = 'rec-1'
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-1', ['GBAYE0000351'], [])
        completed = weakref.ref(self.manager._entries[self.file])
        self.manager.submit()
        replies.pop()({}, None, None)
        self.assertEqual(1, len(replies))
        self.assertIsNone(completed())
        replies.pop()({}, None, None)

    def test_mixed_sources_block_the_whole_track_but_not_its_neighbors(self):
        neighbor = make_mock_track('2', recording_id='rec-3')
        neighbor.album = self.album_a
        self.album_a.tracks.append(neighbor)
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.first, 'rec-1', ['USRC17607839'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.add(neighbor, 'rec-3', ['FRZ039100014'], [])

        blocked, allowed = self.manager.pending_details()[RELEASE_A].tracks
        self.assertFalse(blocked.submittable)
        self.assertTrue(allowed.submittable)
        self.manager.submit()
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertEqual({'rec-3': ['FRZ039100014']}, self.mock_api.submit_isrcs.call_args.args[0])
        self.assertEqual(3, self.manager.unsubmitted_count)

    @subtest_cases('conflict', [True, False])
    def test_queued_track_rechecks_all_sources_without_adding_unapproved_codes(self, conflict):
        api = Mock()
        manager = ISRCSubmitManager(api)
        manager.add(self.second, 'rec-2', ['FRZ039100014'], [])
        manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        rows = [row for release in manager.pending_details().values() for row in release.tracks]
        manager.submit(selected_rows=rows)

        # A disc source for the queued track appears after the user reviewed the file.
        manager.add(self.first, 'rec-1', ['USRC17607839'], [])
        if conflict:
            manager.add(object(), 'rec-3', ['USRC17607839'], [])
        self.assertEqual(not conflict, manager.pending_details()[RELEASE_A].tracks[0].submittable)
        api.submit_isrcs.call_args.args[1]({}, None, None)
        if conflict:
            api.submit_isrcs.assert_called_once()
            self.assertFalse(manager.is_submitted(self.file))
        else:
            self.assertEqual({'rec-1': ['GBAYE0000351']}, api.submit_isrcs.call_args.args[0])
            api.submit_isrcs.call_args.args[1]({}, None, None)
            self.assertTrue(manager.is_submitted(self.file))
        self.assertFalse(manager.is_submitted(self.first))

    def test_partial_removal_from_queued_entry_reports_skipped_codes(self):
        self.mock_api.submit_isrcs = post = Mock()
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839', 'FRZ039100014'], [])
        self.manager.submit()
        self.manager._entries[self.second].new_isrcs.remove(NormalizedISRC('FRZ039100014'))
        post.call_args.args[1]({}, None, None)
        self.assertEqual({'rec-2': ['USRC17607839']}, post.call_args.args[0])
        post.call_args.args[1]({}, None, None)
        self.notifier.status_message.assert_called_with(
            'Some ISRCs were skipped because the pending data changed', echo=None, timeout=3000
        )

    def test_conflict_appears_on_queued_release(self):
        self.mock_api.submit_isrcs = Mock()
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.submit()
        self.album_b.tracks.append(make_mock_track('2', 'Other', ['USRC17607839']))
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertFalse(self.manager.is_submitted(self.second))

    def test_new_global_duplicate_blocks_queued_release(self):
        self.mock_api.submit_isrcs = Mock()
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.submit()
        self.manager.add(object(), 'rec-3', ['USRC17607839'], [])
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertEqual(2, self.manager.unsubmitted_count)

    def test_missing_disc_recording_id_skips_only_that_release(self):
        self.mock_api.submit_isrcs = Mock()
        self._add_three_releases(self.manager)
        self.manager.submit()
        del self.second.metadata['musicbrainz_recordingid']
        post = self.mock_api.submit_isrcs
        post.call_args.args[1]({}, None, None)
        self.assertEqual({'rec-3': ['FRZ039100014']}, post.call_args.args[0])
        post.call_args.args[1]({}, None, None)
        self.assertEqual(2, post.call_count)
        self.assertNotIn(RELEASE_B, self.manager.pending_details())
        self.assertEqual(0, self.manager.unsubmitted_count)
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, False)

        # A new match requires a fresh approval.
        self.second.metadata['musicbrainz_recordingid'] = 'rec-4'
        self.manager.add(self.second, 'rec-4', ['USRC17607839'], [])
        self.manager.submit(selected_rows=self.manager.pending_details()[RELEASE_B].tracks)
        self.assertEqual({'rec-4': ['USRC17607839']}, post.call_args.args[0])
        post.call_args.args[1]({}, None, None)
        self.assertEqual(0, self.manager.unsubmitted_count)

    @subtest_cases('resolution', ['remove', 'remove_album', 'already_known', 'missing_recording'])
    def test_resolved_conflict_allows_queued_release(self, resolution):
        api = Mock()
        manager = ISRCSubmitManager(api)
        self._add_three_releases(manager)
        manager.submit()

        # The conflict appears while A is active, and is resolved while B is active.
        extra = make_mock_track(recording_id='rec-4')
        album = make_mock_album('Temporary', 'Artist', [extra], '26c5c578-dff7-4039-a5ec-f80714478f41')
        manager.add(extra, 'rec-4', ['FRZ039100014'], [])
        api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual({'rec-2': ['USRC17607839']}, api.submit_isrcs.call_args.args[0])
        if resolution == 'remove':
            manager.remove(extra)
        elif resolution == 'remove_album':
            manager.remove_album(album)
        elif resolution == 'already_known':
            manager.update(extra, 'rec-4', ['FRZ039100014'])
        else:
            del extra.metadata['musicbrainz_recordingid']
        api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(3, api.submit_isrcs.call_count)
        self.assertEqual({'rec-3': ['FRZ039100014']}, api.submit_isrcs.call_args.args[0])
        api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(0, manager.unsubmitted_count)

    def test_restored_recording_id_blocks_conflicting_queued_release(self):
        self.mock_api.submit_isrcs = Mock()
        extra = make_mock_track(recording_id='rec-3')
        make_mock_album('Third album', 'Artist', [extra], RELEASE_C)
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.add(extra, 'rec-3', ['USRC17607839'], [])
        del extra.metadata['musicbrainz_recordingid']
        rows = [row for release in self.manager.pending_details().values() for row in release.tracks]
        self.assertEqual(2, len(rows))
        self.assertTrue(all(row.submittable for row in rows))
        self.manager.submit(selected_rows=rows)
        extra.metadata['musicbrainz_recordingid'] = 'rec-3'
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertEqual(2, self.manager.unsubmitted_count)

    def test_stop_ignores_late_reply_after_restart(self):
        self.mock_api.submit_isrcs = Mock()
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.submit()
        late_reply = self.mock_api.submit_isrcs.call_args.args[1]
        self.manager.cancel_submission()
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, True)
        self.manager.submit()
        late_reply({}, None, None)
        self.assertFalse(self.manager.is_submitted(self.file))
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertTrue(self.manager.is_submitted(self.file))

    def test_declining_login_stops_the_queue(self):
        self.mock_api.submit_isrcs = Mock()
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['USRC17607839'], [])
        self.manager.submit()
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, QNetworkReply.NetworkError.AuthenticationRequiredError)
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertEqual(2, self.manager.unsubmitted_count)
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, True)

    def test_empty_selection_and_partial_code_filter(self):
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351', 'USRC17607839'], [])
        self.manager.add(self.second, 'rec-2', ['FRZ039100014'], [])
        self.manager.submit(isrcs_to_submit=set())
        self.mock_api.submit_isrcs.assert_not_called()
        self.manager.submit(isrcs_to_submit={'GBAYE0000351'})
        self.mock_api.submit_isrcs.assert_called_once()
        self.assertEqual({'rec-1': ['GBAYE0000351']}, self.mock_api.submit_isrcs.call_args.args[0])
        self.assertEqual({'USRC17607839'}, self.manager._entries[self.file].new_isrcs)
        self.assertFalse(self.manager.is_submitted(self.second))

    def test_same_code_on_different_recordings_stays_blocked(self):
        self.manager.add(self.file, 'rec-1', ['GBAYE0000351'], [])
        self.manager.add(self.second, 'rec-2', ['GBAYE0000351'], [])
        self.manager.submit()
        self.mock_api.submit_isrcs.assert_not_called()
        self.assertEqual(2, self.manager.unsubmitted_count)


class DiscRefreshTest(ISRCSubmitTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.tagger.isrc_submit_manager = self.manager
        self.album = Album(RELEASE_A, disc_isrcs={1: 'USRC17607839'})

    def load_tracks(self, recording_id='rec-1', known=False):
        track = Track(recording_id, self.album)
        track.metadata['musicbrainz_recordingid'] = recording_id
        if known:
            track.metadata['isrc'] = 'USRC17607839'
        self.album._new_metadata = Metadata(album='Album')
        self.album._new_tracks = [track]
        self.album._finalize_loading_album()

    def test_disc_recording_edits_refresh_submit_action(self):
        self.load_tracks()
        track = self.album.tracks[0]
        for recording_id, enabled in (('', False), ('other', False), ('rec-1', True)):
            with self.subTest(recording_id=recording_id):
                self.notifier.enable_action.reset_mock()
                track.metadata['musicbrainz_recordingid'] = recording_id
                track.update()
                self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, enabled)
                self.assertEqual(not enabled, self.manager.is_submitted(track))
                self.assertEqual(enabled, bool(self.manager.pending_details()))
                self.assertEqual(int(enabled), self.manager.unsubmitted_count)
        self.mock_api.submit_isrcs.assert_not_called()

    @subtest_cases('error, pending', [(None, False), (QNetworkReply.NetworkError.TimeoutError, True)])
    def test_restoring_disc_recording_after_reply(self, error, pending):
        self.mock_api.submit_isrcs = post = Mock()
        self.load_tracks()
        track = self.album.tracks[0]
        self.manager.submit()
        track.metadata['musicbrainz_recordingid'] = 'rec-2'
        track.update()
        post.call_args.args[1]({}, None, error)

        track.metadata['musicbrainz_recordingid'] = 'rec-1'
        track.update()
        self.assertEqual(int(pending), self.manager.unsubmitted_count)
        self.assertEqual(not pending, self.manager.is_submitted(track))
        self.assertEqual(pending, bool(self.manager.pending_details()))
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, pending)
        self.manager.submit()
        self.assertEqual(2 if pending else 1, post.call_count)

    def test_restoring_disc_recording_keeps_unselected_codes(self):
        self.mock_api.submit_isrcs = post = Mock()
        self.load_tracks()
        track = self.album.tracks[0]
        self.manager.add(track, 'rec-1', ['USRC17607839', 'GBAYE0000351'], [])
        self.manager.submit(isrcs_to_submit={'USRC17607839'})
        del track.metadata['musicbrainz_recordingid']
        track.update()
        post.call_args.args[1]({}, None, None)

        track.metadata['musicbrainz_recordingid'] = 'rec-1'
        track.update()
        self.manager.submit()
        self.assertEqual(2, post.call_count)
        self.assertEqual({'rec-1': ['GBAYE0000351']}, post.call_args.args[0])

    def test_restored_disc_recording_requires_fresh_review(self):
        self.mock_api.submit_isrcs = Mock()
        first = make_mock_track(recording_id='rec-2')
        make_mock_album('First', 'Artist', [first], RELEASE_B)
        self.manager.add(first, 'rec-2', ['GBAYE0000351'], [])
        self.load_tracks()
        track = self.album.tracks[0]
        self.manager.submit()
        post = self.mock_api.submit_isrcs
        self.assertEqual({'rec-2': ['GBAYE0000351']}, post.call_args.args[0])
        del track.metadata['musicbrainz_recordingid']
        track.update()
        post.call_args.args[1]({}, None, None)
        post.assert_called_once()
        self.assertEqual(0, self.manager.unsubmitted_count)
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, False)

        track.metadata['musicbrainz_recordingid'] = 'rec-1'
        track.update()
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, True)
        post.assert_called_once()
        self.manager.submit(selected_rows=self.manager.pending_details()[RELEASE_A].tracks)
        self.assertEqual({'rec-1': ['USRC17607839']}, post.call_args.args[0])
        track.update()
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, False)
        post.call_args.args[1]({}, None, None)
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_unregistered_disc_track_updates_do_not_change_submit_action(self):
        self.load_tracks(known=True)
        self.notifier.enable_action.reset_mock()
        track = self.album.tracks[0]
        track.metadata['musicbrainz_recordingid'] = 'other'
        track.update()
        self.notifier.enable_action.assert_not_called()
        self.assertEqual(0, self.manager.unsubmitted_count)

    def test_refresh_replaces_disc_entries(self):
        self.load_tracks()
        self.load_tracks()
        self.assertEqual(1, self.manager.unsubmitted_count)
        self.manager.submit(selected_rows=self.manager.pending_details()[RELEASE_A].tracks)
        self.assertEqual({'rec-1': ['USRC17607839']}, self.mock_api.submit_isrcs.call_args.args[0])
        self.assertEqual(0, self.manager.unsubmitted_count)
        self.notifier.enable_action.assert_called_with(MainAction.SUBMIT_ISRC, False)

    def test_refresh_with_updated_recording_does_not_create_conflict(self):
        self.load_tracks()
        self.load_tracks('rec-2')
        self.assertFalse(self.manager.find_duplicate_isrcs())
        self.manager.submit(selected_rows=self.manager.pending_details()[RELEASE_A].tracks)
        self.assertEqual({'rec-2': ['USRC17607839']}, self.mock_api.submit_isrcs.call_args.args[0])

    def test_refresh_with_known_isrc_leaves_nothing_pending(self):
        self.load_tracks()
        self.load_tracks(known=True)
        self.assertEqual(0, self.manager.unsubmitted_count)
        self.assertFalse(self.manager.pending_details())

    def test_refresh_during_submission_preserves_new_match(self):
        self.mock_api.submit_isrcs = Mock()
        self.load_tracks()
        self.manager.submit()
        self.load_tracks('rec-2')
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(1, self.manager.unsubmitted_count)
        self.manager.submit(selected_rows=self.manager.pending_details()[RELEASE_A].tracks)
        self.assertEqual({'rec-2': ['USRC17607839']}, self.mock_api.submit_isrcs.call_args.args[0])
        self.mock_api.submit_isrcs.call_args.args[1]({}, None, None)
        self.assertEqual(0, self.manager.unsubmitted_count)


class FindDuplicateIsrcsTest(ISRCSubmitTestCase):
    def test_no_duplicates(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.manager.add(object(), 'rec-2', ['GBAYE0000351'], [])
        self.assertEqual(set(), self.manager.find_duplicate_isrcs())

    def test_same_isrc_different_recordings(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.manager.add(object(), 'rec-2', ['USRC17607839'], [])
        self.assertEqual({'USRC17607839'}, self.manager.find_duplicate_isrcs())

    def test_same_isrc_same_recording(self):
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.manager.add(object(), 'rec-1', ['USRC17607839'], [])
        self.assertEqual(set(), self.manager.find_duplicate_isrcs())

    def test_ignores_submitted(self):
        file1 = object()
        self.manager.add(file1, 'rec-1', ['USRC17607839'], [])
        self.manager.add(object(), 'rec-2', ['USRC17607839'], [])
        self.manager._entries[file1].new_isrcs = set()
        self.assertEqual(set(), self.manager.find_duplicate_isrcs())


class CheckTrackSubmittableTest(PicardTestCase):
    _check = staticmethod(ISRCSubmitManager.check_track_submittable)

    def test_new_isrcs_no_duplicates(self):
        submittable, reason = self._check(None, {'USRC17607839'}, [], set())
        self.assertTrue(submittable)
        self.assertEqual('', reason)

    def test_new_isrcs_with_duplicates(self):
        submittable, reason = self._check(None, {'USRC17607839'}, [], {'USRC17607839'})
        self.assertFalse(submittable)
        self.assertIn('different recordings', reason)

    def test_existing_isrcs_no_new(self):
        submittable, reason = self._check(None, set(), ['USRC17607839'], set())
        self.assertFalse(submittable)
        self.assertIn('already submitted', reason)

    def test_no_isrcs_at_all(self):
        track = MagicMock(files=[])
        submittable, reason = self._check(track, set(), [], set())
        self.assertFalse(submittable)
        self.assertEqual('', reason)

    def test_file_has_multiple_isrcs(self):
        file_mock = MagicMock()
        file_mock.orig_metadata.getall.return_value = ['ISRC1', 'ISRC2']
        track = MagicMock(files=[file_mock])
        submittable, reason = self._check(track, set(), [], set())
        self.assertFalse(submittable)
        self.assertIn('multiple ISRCs', reason)

    def test_isrc_already_on_another_track(self):
        album_isrcs = {'USRC17607839': 'Other Track'}
        submittable, reason = self._check(None, {'USRC17607839'}, [], set(), album_isrcs)
        self.assertFalse(submittable)
        self.assertIn('another track', reason)

    def test_isrc_on_same_track_is_ok(self):
        album_isrcs = {'USRC17607839': 'This Track'}
        submittable, reason = self._check(None, {'GBAYE0000351'}, ['USRC17607839'], set(), album_isrcs)
        self.assertTrue(submittable)
        self.assertEqual('', reason)


class PendingDetailsTest(ISRCSubmitTestCase):
    def _add_file_to_album(self, album, track, recording_id, isrcs):
        """Add a mock file linked to a track/album with pending ISRCs."""
        file = MagicMock(parent_item=track, album=album)
        self.manager.add(file, recording_id, isrcs, [])
        return file

    def test_groups_tracks_by_album_and_artist(self):
        track1 = make_mock_track('1', 'Song One')
        track2 = make_mock_track('2', 'Song Two', ['USRC17607839'])
        album = make_mock_album('Test Album', 'Test Artist', [track1, track2])
        self._add_file_to_album(album, track1, 'rec-1', ['GBAYE0000351'])

        details = self.manager.pending_details()
        self.assertEqual('Test Album', details[RELEASE_A].album)
        self.assertEqual('Test Artist', details[RELEASE_A].albumartist)
        tracks = details[RELEASE_A].tracks
        self.assertEqual(2, len(tracks))
        self.assertEqual('1', tracks[0].track_number)
        self.assertTrue(tracks[0].submittable)
        self.assertEqual(['GBAYE0000351'], tracks[0].new_isrcs)
        self.assertEqual('2', tracks[1].track_number)
        self.assertFalse(tracks[1].submittable)

    def test_sorted_by_track_number(self):
        track3 = make_mock_track('3', 'Third')
        track1 = make_mock_track('1', 'First')
        track2 = make_mock_track('2', 'Second')
        album = make_mock_album('Album', 'Artist', [track3, track1, track2])
        self._add_file_to_album(album, track3, 'rec-3', ['USRC17607839'])

        details = self.manager.pending_details()
        tracks = details[RELEASE_A].tracks
        self.assertEqual(['1', '2', '3'], [t.track_number for t in tracks])

    def test_duplicate_isrc_not_submittable(self):
        track1 = make_mock_track('1', 'Song One')
        track2 = make_mock_track('2', 'Song Two')
        album = make_mock_album('Album', 'Artist', [track1, track2])
        self._add_file_to_album(album, track1, 'rec-1', ['USRC17607839'])
        self._add_file_to_album(album, track2, 'rec-2', ['USRC17607839'])

        details = self.manager.pending_details()
        tracks = details[RELEASE_A].tracks
        for t in tracks:
            if t.new_isrcs:
                self.assertFalse(t.submittable)
                self.assertIn('different recordings', t.disabled_reason)

    def test_empty_selection_and_rematched_row_are_skipped(self):
        track = make_mock_track('1', 'Song One')
        album = make_mock_album('Album', 'Artist', [track])
        file = self._add_file_to_album(album, track, 'rec-1', ['GBAYE0000351'])
        rows = self.manager.pending_details()[RELEASE_A].tracks
        self.manager.submit(selected_rows=[])
        self.mock_api.submit_isrcs.assert_not_called()
        self.manager.update(file, 'rec-2', [])
        self.manager.submit(selected_rows=rows)
        self.mock_api.submit_isrcs.assert_not_called()
        self.assertFalse(self.manager.is_submitted(file))


class ISRCUpdateTest(PicardTestCase):
    """Tests for File.isrc_update() interaction with ISRCSubmitManager."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.mock_api = MagicMock()
        self.manager = ISRCSubmitManager(self.mock_api)
        self.tagger.isrc_submit_manager = self.manager
        self.tagger.window = MagicMock()
        self.notifier = MagicMock()
        patcher = patch('picard.isrcsubmit.notifier', return_value=self.notifier)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tracks = []

    def _make_file_with_track(self, file_isrcs, mb_isrcs, recording_id='rec-1'):
        """Create a File with a mock parent track."""
        file = File('test.mp3')
        file.orig_metadata['isrc'] = file_isrcs
        track = MagicMock()
        track.can_link_fingerprint = True
        track.orig_metadata = Metadata(musicbrainz_recordingid=recording_id, isrc=mb_isrcs)
        file.parent_item = track
        self._tracks.append(track)
        return file

    def test_single_new_isrc_submitted(self):
        """File with a single new ISRC gets registered for submission."""
        file = self._make_file_with_track(['CARE19900179'], [])
        file.isrc_update()
        self.assertFalse(self.manager.is_submitted(file))
        self.assertEqual(1, self.manager.unsubmitted_count)

    def test_multiple_isrcs_with_new_one_submitted(self):
        """File with multiple ISRCs where one is new should still register.

        Regression test: previously, files with more than one ISRC in
        orig_metadata were silently skipped, preventing submission of new
        ISRCs from files that already had ISRCs from a previous tagging.
        """
        mb_isrcs = ['USRE10900199', 'USRE11100413']
        file_isrcs = ['USRE10900199', 'USRE11100413', 'CARE19900180']
        file = self._make_file_with_track(file_isrcs, mb_isrcs, 'rec-2')
        file.isrc_update()
        self.assertFalse(self.manager.is_submitted(file))
        self.assertEqual(1, self.manager.unsubmitted_count)
        entry = self.manager._entries[file]
        self.assertEqual({'CARE19900180'}, entry.new_isrcs)

    def test_multiple_isrcs_all_in_mb_not_submitted(self):
        """File with multiple ISRCs that are all already in MB is not submitted."""
        mb_isrcs = ['USRE10900199', 'USRE11100413']
        file_isrcs = ['USRE10900199', 'USRE11100413']
        file = self._make_file_with_track(file_isrcs, mb_isrcs)
        file.isrc_update()
        self.assertTrue(self.manager.is_submitted(file))
        self.assertEqual(0, self.manager.unsubmitted_count)
