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

import json
from unittest.mock import (
    MagicMock,
    patch,
)

from test.cli.engine.helpers import EngineCommandTestCase
from test.test_matching import settings as _matching_settings

from picard.cli.engine.dispatch import dispatch
from picard.cluster import Cluster
from picard.file import File
from picard.workspace import workspace


def _release(mbid, title, artist='The Artist', score=100):
    return {
        'id': mbid,
        'title': title,
        'score': score,
        'artist-credit': [{'artist': {'name': artist, 'sort-name': artist}, 'name': artist}],
    }


class ClusterLookupCommandTest(EngineCommandTestCase):
    def setUp(self):
        super().setUp()
        # Reuse the matching test's realistic config, plus lookup thresholds.
        self.set_config_values(
            setting={
                **_matching_settings,
                'match_min_similarity': 0.1,
                'match_min_margin': 0.0,
                'query_limit': 25,
                'always_standardize_multivalue_artist': False,
            }
        )
        self.tagger.mb_api = MagicMock()

        self.cluster = Cluster('Greatest Hits', 'The Artist')
        self.file = File('song.flac')
        self.cluster.add_files([self.file])
        workspace().clusters.append(self.cluster)

        # Canned candidate releases: an exact title match and a weaker one.
        self.releases = [
            _release('mbid-weak', 'Something Else'),
            _release('mbid-best', 'Greatest Hits'),
        ]

        # find_releases invokes its callback synchronously with our document.
        def fake_find_releases(callback, **kwargs):
            callback({'releases': self.releases}, None, None)
            return MagicMock()  # a task handle

        self.tagger.mb_api.find_releases.side_effect = fake_find_releases

        # Stub the auto-apply so we don't actually load an album over the network.
        # Patch load_album / move_files_to_album on the real Workspace instance.
        # Return a real Album (classified as 'a') so handle_for() works.
        from picard.album import Album

        self._loaded = []

        def fake_load_album(mbid, **kwargs):
            album = Album(mbid)
            self._loaded.append(mbid)
            return album

        wks = workspace()
        p_load = patch.object(wks, 'load_album', side_effect=fake_load_album)
        p_move = patch.object(wks, 'move_files_to_album', MagicMock())
        p_load.start()
        p_move.start()
        self.addCleanup(p_load.stop)
        self.addCleanup(p_move.stop)

    def test_lookup_applies_best_and_exposes_candidates(self):
        result = dispatch(self.session, self.reg, 'cluster lookup')
        self.assertTrue(result.ok)
        self.assertEqual(1, len(result.items))
        item = result.items[0]
        self.assertEqual('matched', item.status)
        # Two candidates captured, exposed as m handles.
        cands = item.data['candidates']
        self.assertEqual(2, len(cands))
        self.assertTrue(all(c['handle'].startswith('m') for c in cands))
        # The exact-title release is the applied one.
        applied = [c for c in cands if c.get('applied')]
        self.assertEqual(1, len(applied))
        self.assertEqual('mbid-best', applied[0]['mbid'])
        # The best release was loaded as the matched album.
        self.assertIn('mbid-best', self._loaded)
        self.assertIsNotNone(item.data['matched_album'])

    def test_lookup_no_releases_reports_no_matches(self):
        self.releases = []

        def fake_find_releases(callback, **kwargs):
            callback({'releases': []}, None, None)
            return MagicMock()

        self.tagger.mb_api.find_releases.side_effect = fake_find_releases
        result = dispatch(self.session, self.reg, 'cluster lookup')
        self.assertEqual('no_matches', result.items[0].status)
        self.assertEqual([], result.items[0].data['candidates'])

    def test_lookup_request_error_is_reported_not_no_matches(self):
        http = MagicMock()
        http.errorString.return_value = 'Service Unavailable'

        def failing_find_releases(callback, **kwargs):
            callback(None, http, 203)  # a truthy network error code
            return MagicMock()

        self.tagger.mb_api.find_releases.side_effect = failing_find_releases
        result = dispatch(self.session, self.reg, 'cluster lookup')
        self.assertTrue(result.ok)
        item = result.items[0]
        self.assertEqual('lookup_failed', item.status)
        self.assertEqual('Service Unavailable', item.data['error'])
        self.assertEqual([], item.data['candidates'])
        self.assertEqual([], self._loaded)

    def test_lookup_request_error_text_is_read_while_the_reply_is_alive(self):
        # Qt deletes the reply once the callback returned: asking it for its error
        # afterwards fails with a RuntimeError, and the command must not.
        deleted = []
        http = MagicMock()

        def error_string():
            if deleted:
                raise RuntimeError("wrapped C/C++ object of type QNetworkReply has been deleted")
            return 'Service Unavailable'

        http.errorString.side_effect = error_string

        def failing_find_releases(callback, **kwargs):
            callback(None, http, 203)
            deleted.append(True)
            return MagicMock()

        self.tagger.mb_api.find_releases.side_effect = failing_find_releases
        result = dispatch(self.session, self.reg, 'cluster lookup')
        self.assertTrue(result.ok, result.error)
        item = result.items[0]
        self.assertEqual('lookup_failed', item.status)
        self.assertEqual('Service Unavailable', item.data['error'])

    def test_lookup_request_error_without_a_usable_reply_gives_the_error_code(self):
        http = MagicMock()
        http.errorString.side_effect = RuntimeError("wrapped C/C++ object of type QNetworkReply has been deleted")

        def failing_find_releases(callback, **kwargs):
            callback(None, http, 203)
            return MagicMock()

        self.tagger.mb_api.find_releases.side_effect = failing_find_releases
        result = dispatch(self.session, self.reg, 'cluster lookup')
        self.assertTrue(result.ok, result.error)
        item = result.items[0]
        self.assertEqual('lookup_failed', item.status)
        self.assertEqual('203', item.data['error'])

    def test_lookup_of_a_cluster_already_being_looked_up_is_not_no_matches(self):
        # A lookup left in flight (by a command that gave up waiting) makes the
        # next one return without sending a request: nothing replies.
        self.cluster._lookup_task = object()
        result = dispatch(self.session, self.reg, 'cluster lookup')
        self.tagger.mb_api.find_releases.assert_not_called()
        self.assertEqual('lookup_failed', result.items[0].status)
        self.assertIn('already', result.items[0].data['error'])

    def test_lookup_result_serializable(self):
        result = dispatch(self.session, self.reg, 'cluster lookup')
        json.dumps(result.to_dict())

    def test_candidate_handles_resolve_for_match(self):
        result = dispatch(self.session, self.reg, 'cluster lookup')
        handle = result.items[0].data['candidates'][0]['handle']
        entities, unresolved = self.session.resolve(handle)
        self.assertEqual(1, len(entities))
        self.assertEqual([], unresolved)

    def test_lookup_release_load_failure_not_reported_as_match(self):
        # Simulate a failed release load (e.g. a 503 from the server): the
        # album comes back with errors populated. The lookup must NOT report a
        # confident match or move files, but still expose the candidates so a
        # retry via `match` is possible.
        from picard.album import Album

        def fake_load_album_error(mbid, **kwargs):
            album = Album(mbid)
            album.error_append("server replied with status code 503")
            self._loaded.append(mbid)
            return album

        workspace().load_album.side_effect = fake_load_album_error
        move_mock = workspace().move_files_to_album

        result = dispatch(self.session, self.reg, 'cluster lookup')
        item = result.items[0]
        self.assertEqual('load_failed', item.status)
        self.assertIsNone(item.data['matched_album'])
        self.assertIn('503', item.data.get('error', ''))
        # Candidates are still exposed for a retry.
        self.assertEqual(2, len(item.data['candidates']))
        # No matched-album handle minted; files were not moved.
        self.assertTrue(all(not h.startswith('a') for h in result.mints))
        move_mock.assert_not_called()


class MatchCommandTest(ClusterLookupCommandTest):
    """Reuses the lookup test harness (mocked find_releases + load_album)."""

    def _lookup(self):
        result = dispatch(self.session, self.reg, 'cluster lookup')
        cluster_handle = result.items[0].handle
        cands = result.items[0].data['candidates']
        return cluster_handle, cands

    def test_match_applies_chosen_candidate(self):
        cluster_handle, cands = self._lookup()
        # Pick the candidate that was NOT auto-applied (the weaker one).
        other = next(c for c in cands if not c.get('applied'))
        result = dispatch(self.session, self.reg, f'match {cluster_handle} {other["handle"]}')
        self.assertTrue(result.ok)
        item = result.items[0]
        self.assertEqual('matched', item.status)
        self.assertEqual(other['handle'], item.data['candidate'])
        # The chosen candidate's release was loaded.
        self.assertIn('mbid-weak', self._loaded)

    def test_match_moves_the_files_of_the_cluster(self):
        cluster_handle, cands = self._lookup()
        other = next(c for c in cands if not c.get('applied'))
        move_mock = workspace().move_files_to_album
        move_mock.reset_mock()
        dispatch(self.session, self.reg, f'match {cluster_handle} {other["handle"]}')
        move_mock.assert_called_once()
        self.assertEqual([self.file], move_mock.call_args.args[0])

    def test_match_of_a_cluster_without_files_is_a_failure(self):
        # When the lookup applied its best release (the default when the best one is above
        # match_min_similarity), the files left the cluster: there is nothing to move, and
        # that must not be reported as a match.
        cluster_handle, cands = self._lookup()
        other = next(c for c in cands if not c.get('applied'))
        self.cluster.clear()
        move_mock = workspace().move_files_to_album
        move_mock.reset_mock()
        self._loaded.clear()

        result = dispatch(self.session, self.reg, f'match {cluster_handle} {other["handle"]}')

        self.assertFalse(result.ok)
        self.assertIn(f'{cluster_handle} has no files', result.error)
        self.assertIn('match_min_similarity', result.error)
        move_mock.assert_not_called()
        self.assertEqual([], self._loaded)  # no release loaded for nothing
        # The candidate that was applied stays the applied one.
        applied = [c for c in self.session.candidates_for(self.cluster) if c.applied]
        self.assertEqual(1, len(applied))
        self.assertNotEqual(other['handle'], self.session.handle_for(applied[0]))

    def test_match_of_a_cluster_that_left_the_working_set_says_how_to_choose(self):
        # What happens for real: the lookup moved every file to the release it applied,
        # and the empty cluster left the working set.
        cluster_handle, cands = self._lookup()
        other = next(c for c in cands if not c.get('applied'))
        workspace().clusters.remove(self.cluster)
        workspace().move_files_to_album.reset_mock()

        result = dispatch(self.session, self.reg, f'match {cluster_handle} {other["handle"]}')

        self.assertFalse(result.ok)
        self.assertIn(f'{cluster_handle} is not in the working set', result.error)
        self.assertIn('match_min_similarity', result.error)
        self.assertEqual([cluster_handle], result.unresolved)
        workspace().move_files_to_album.assert_not_called()

    def test_match_flips_applied_flag(self):
        cluster_handle, cands = self._lookup()
        other = next(c for c in cands if not c.get('applied'))
        dispatch(self.session, self.reg, f'match {cluster_handle} {other["handle"]}')
        # Re-describe the candidate set: the chosen one is now applied, sole.
        entities, _unused = self.session.resolve('m*')
        applied = [c for c in entities if c.applied]
        self.assertEqual(1, len(applied))
        self.assertEqual(other['handle'], self.session.handle_for(applied[0]))

    def test_match_rejects_candidate_of_another_cluster(self):
        _cluster_handle, cands = self._lookup()
        other_cluster = Cluster('Other Album', 'Other Artist')
        workspace().clusters.append(other_cluster)
        other_handle = self.session.handle_for(other_cluster)
        workspace().move_files_to_album.reset_mock()

        result = dispatch(self.session, self.reg, f'match {other_handle} {cands[0]["handle"]}')
        self.assertFalse(result.ok)
        self.assertIn('not a candidate', result.error)
        workspace().move_files_to_album.assert_not_called()

    def test_match_bad_usage_is_failure(self):
        self.assertFalse(dispatch(self.session, self.reg, 'match c1').ok)

    def test_match_unknown_candidate_unresolved(self):
        cluster_handle, _cands = self._lookup()
        result = dispatch(self.session, self.reg, f'match {cluster_handle} m99')
        self.assertFalse(result.ok)
        self.assertIn('m99', result.unresolved)

    def test_match_release_load_failure_is_failure(self):
        cluster_handle, cands = self._lookup()
        other = next(c for c in cands if not c.get('applied'))

        # The chosen candidate's release load fails (server error).
        from picard.album import Album

        def fake_load_album_error(mbid, **kwargs):
            album = Album(mbid)
            album.error_append("server replied with status code 503")
            return album

        workspace().load_album.side_effect = fake_load_album_error
        move_mock = workspace().move_files_to_album
        move_mock.reset_mock()

        result = dispatch(self.session, self.reg, f'match {cluster_handle} {other["handle"]}')
        self.assertFalse(result.ok)
        self.assertIn('503', result.error)
        # Files must not be moved onto a failed album.
        move_mock.assert_not_called()
