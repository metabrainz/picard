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

import gc
from unittest.mock import MagicMock

from test.picardtestcase import PicardTestCase

from picard.album import (
    Album,
    NatAlbum,
)
from picard.cli.engine.builtins.helpers import drain
from picard.cli.engine.candidates import Candidate
from picard.cli.engine.commands import EngineSession
from picard.cli.engine.session import (
    LocalEngineSession,
    classify_entity,
)
from picard.cluster import (
    Cluster,
    UnclusteredFiles,
)
from picard.file import File
from picard.track import Track
from picard.workspace import workspace


class _FakeFile:
    """Stand-in for a File (avoids real file I/O); classified via File check."""


class ClassifyEntityTest(PicardTestCase):
    def test_album_and_natalbum_are_a(self):
        self.assertEqual('a', classify_entity(Album('rel-1')))
        self.assertEqual('a', classify_entity(NatAlbum()))

    def test_cluster_is_c(self):
        self.assertEqual('c', classify_entity(Cluster('Some Album', 'Artist')))

    def test_unclustered_files_bucket_is_not_handleable(self):
        self.assertIsNone(classify_entity(UnclusteredFiles()))

    def test_unknown_is_none(self):
        self.assertIsNone(classify_entity(object()))


class LocalEngineSessionTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.app = MagicMock()
        self.session = LocalEngineSession(self.app)
        # PicardTestCase installs a fresh Workspace as the provider; populate it.
        self.wks = workspace()
        self.album1 = Album('rel-1')
        self.album2 = Album('rel-2')
        self.wks.albums = {'rel-1': self.album1, 'rel-2': self.album2}
        self.cluster1 = Cluster('Cluster One', 'Artist')
        self.wks.clusters.append(self.cluster1)

    def test_satisfies_engine_session_protocol(self):
        self.assertIsInstance(self.session, EngineSession)

    def test_enumerate_albums(self):
        self.assertEqual([self.album1, self.album2], list(self.session.enumerate_prefix('a')))

    def test_enumerate_clusters(self):
        self.assertEqual([self.cluster1], list(self.session.enumerate_prefix('c')))

    def test_enumerate_unknown_prefix_empty(self):
        self.assertEqual([], list(self.session.enumerate_prefix('z')))

    def test_handle_for_mints_and_is_stable(self):
        h = self.session.handle_for(self.album1)
        self.assertEqual('a1', h)
        self.assertEqual('a1', self.session.handle_for(self.album1))

    def test_resolve_wildcard_then_handle(self):
        # Minting via a wildcard resolve, then addressing by the minted handle.
        entities, unresolved = self.session.resolve('a*')
        self.assertEqual([self.album1, self.album2], entities)
        self.assertEqual([], unresolved)
        # Now the albums have handles; resolve one explicitly.
        h1 = self.session.handle_for(self.album1)
        entities2, _unused = self.session.resolve(h1)
        self.assertEqual([self.album1], entities2)

    def test_resolve_unknown_handle_is_unresolved(self):
        entities, unresolved = self.session.resolve('a99')
        self.assertEqual([], entities)
        self.assertEqual(['a99'], unresolved)

    def test_a_handle_stops_resolving_when_its_entity_leaves_the_working_set(self):
        # The entity may stay alive (a lookup holds on to its candidates, say): the handle
        # must not resolve it, as a wildcard does not list it.
        handles = {entity: self.session.handle_for(entity) for entity in (self.cluster1, self.album1)}
        self.wks.clusters.remove(self.cluster1)
        del self.wks.albums['rel-1']

        for handle in handles.values():
            with self.subTest(handle=handle):
                self.assertEqual(([], [handle]), self.session.resolve(handle))
        self.assertEqual(([], ['c1-3']), self.session.resolve('c1-3'))
        self.assertIsNone(self.session.path_of(handles[self.cluster1]))

    def test_a_handle_resolves_while_its_entity_is_in_the_working_set(self):
        handles = [self.session.handle_for(entity) for entity in (self.cluster1, self.album1)]
        entities, unresolved = self.session.resolve(','.join(handles))
        self.assertEqual([self.cluster1, self.album1], entities)
        self.assertEqual([], unresolved)

    def test_a_file_that_left_the_working_set_does_not_resolve(self):
        file = File('a.flac')
        self.wks.files[file.filename] = file
        handle = self.session.handle_for(file)
        self.assertEqual(([file], []), self.session.resolve(handle))

        del self.wks.files[file.filename]
        self.assertEqual(([], [handle]), self.session.resolve(handle))

    def test_a_track_resolves_with_its_album(self):
        track = Track('rec-1')
        track.album = self.album1
        self.album1.tracks.append(track)
        handle = self.session.handle_for(track)
        self.assertEqual(([track], []), self.session.resolve(handle))

        del self.wks.albums['rel-1']
        self.assertEqual(([], [handle]), self.session.resolve(handle))

    def test_what_a_lookup_holds_resolves_without_the_working_set(self):
        # Candidates are not members of the working set: they live as long as their target.
        (handle,) = self.session.set_candidates(self.cluster1, [Candidate(MagicMock())])
        self.wks.clusters.remove(self.cluster1)
        entities, unresolved = self.session.resolve(handle)
        self.assertEqual(1, len(entities))
        self.assertEqual([], unresolved)

    def test_run_until_idle_delegates_to_app(self):
        self.app.run_until_idle.return_value = True
        self.assertTrue(self.session.run_until_idle(timeout=1.0))
        self.app.run_until_idle.assert_called_once_with(timeout=1.0)

    def test_candidates_are_dropped_with_their_target(self):
        cluster = Cluster('Album', 'Artist')
        match = MagicMock()
        match.release = {'id': 'rel-1'}
        self.session.set_candidates(cluster, [Candidate(match)])
        self.assertEqual(1, len(list(self.session.enumerate_prefix('m'))))

        # Once the target is gone, its candidates must not linger (or leak).
        del cluster
        gc.collect()
        self.assertEqual([], list(self.session.enumerate_prefix('m')))

    def test_candidates_are_per_target_object(self):
        first = Cluster('Album', 'Artist')
        second = Cluster('Album', 'Artist')
        match = MagicMock()
        match.release = {'id': 'rel-1'}
        candidate = Candidate(match)
        self.session.set_candidates(first, [candidate])
        self.assertEqual([candidate], self.session.candidates_for(first))
        self.assertEqual([], self.session.candidates_for(second))


class ActivityTest(PicardTestCase):
    """What a command says it waits for, while it waits."""

    def setUp(self):
        super().setUp()
        self.seen = []
        self.app = MagicMock()
        self.session = LocalEngineSession(self.app)
        self.app.run_until_idle.side_effect = lambda timeout=None: self.seen.append(self.session.activity) or True

    def test_activity_is_set_while_waiting_and_restored_after(self):
        drain(self.session, 1, [], doing='loading release x')
        self.assertEqual(['loading release x'], self.seen)
        self.assertIsNone(self.session.activity)

    def test_activity_is_left_as_it_is_without_doing(self):
        drain(self.session, 1, [])
        self.assertEqual([None], self.seen)

    def test_activity_is_restored_when_waiting_fails(self):
        self.app.run_until_idle.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            drain(self.session, 1, [], doing='x')
        self.assertIsNone(self.session.activity)
