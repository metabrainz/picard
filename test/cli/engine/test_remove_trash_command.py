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

"""`remove`, `trash` and `lookup` engine commands.

These exercise Workspace.remove / trash_files / autotag through the engine.
"""

from unittest.mock import (
    MagicMock,
    patch,
)

from test.cli.engine.helpers import EngineCommandTestCase

from picard.cli.engine.candidates import Candidate
from picard.cli.engine.dispatch import dispatch
from picard.cluster import Cluster
from picard.file import File


class _EngineTestBase(EngineCommandTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(setting={'va_name': 'Various Artists', 'nat_name': 'Standalone Recordings'})

    def _add_unclustered(self, name):
        f = File(name)
        self.wks.files[f.filename] = f
        self.wks.unclustered_files.add_file(f)
        return f


class RemoveCommandTest(_EngineTestBase):
    def test_remove_requires_selector(self):
        result = dispatch(self.session, self.reg, 'remove')
        self.assertFalse(result.ok)

    def test_remove_drops_files_from_working_set(self):
        f = self._add_unclustered('a.flac')
        handle = self.session.handle_for(f)
        result = dispatch(self.session, self.reg, 'remove ' + handle)
        self.assertTrue(result.ok)
        self.assertEqual(1, len(result.items))
        self.assertEqual('removed', result.items[0].status)
        self.assertNotIn(f.filename, self.wks.files)

    def test_remove_does_not_report_candidates_as_removed(self):
        match = MagicMock()
        match.release = {'id': 'rel-1'}
        match.similarity = 0.9
        cluster = Cluster('Album', 'Artist')
        (handle,) = self.session.set_candidates(cluster, [Candidate(match)])
        f = self._add_unclustered('b.flac')
        file_handle = self.session.handle_for(f)

        result = dispatch(self.session, self.reg, f'remove {handle},{file_handle}')
        self.assertTrue(result.ok)
        statuses = {it.handle: it.status for it in result.items}
        self.assertEqual({handle: 'skipped', file_handle: 'removed'}, statuses)
        self.assertNotIn(f.filename, self.wks.files)

    def test_remove_of_something_that_matches_nothing_is_a_failure(self):
        result = dispatch(self.session, self.reg, 'remove f999')
        self.assertFalse(result.ok)
        self.assertIn('nothing to remove', result.error)
        self.assertIn('f999', result.error)
        self.assertEqual(['f999'], result.unresolved)
        self.assertEqual([], result.items)

    def test_remove_of_only_candidates_is_a_failure_that_lists_them_as_skipped(self):
        match = MagicMock()
        match.release = {'id': 'rel-1'}
        match.similarity = 0.9
        cluster = Cluster('Album', 'Artist')
        (handle,) = self.session.set_candidates(cluster, [Candidate(match)])

        result = dispatch(self.session, self.reg, f'remove {handle}')
        self.assertFalse(result.ok)
        self.assertIn('nothing to remove', result.error)
        self.assertIn(handle, result.error)
        self.assertEqual({handle: 'skipped'}, {it.handle: it.status for it in result.items})


class TrashCommandTest(_EngineTestBase):
    def test_trash_requires_selector(self):
        result = dispatch(self.session, self.reg, 'trash')
        self.assertFalse(result.ok)

    def _trash_only(self, *trashed):
        """A trash_files that takes ``trashed`` and leaves the other files in the working set."""

        def trash_files(files):
            for file in files:
                if file in trashed:
                    del self.wks.files[file.filename]

        return trash_files

    def test_trash_delegates_to_workspace_trash_files(self):
        f = self._add_unclustered('a.flac')
        handle = self.session.handle_for(f)
        with patch.object(self.wks, 'trash_files', side_effect=self._trash_only(f)) as mock_trash:
            result = dispatch(self.session, self.reg, 'trash ' + handle)
            self.assertTrue(result.ok)
            self.assertEqual('trashed', result.items[0].status)
            # Exactly the selected file is passed to trash_files.
            (called_files,), _unused = mock_trash.call_args
            self.assertEqual([f], list(called_files))

    def test_trash_of_something_that_matches_nothing_is_a_failure(self):
        with patch.object(self.wks, 'trash_files') as mock_trash:
            result = dispatch(self.session, self.reg, 'trash f999')
        self.assertFalse(result.ok)
        self.assertIn('nothing to trash', result.error)
        self.assertIn('f999', result.error)
        self.assertEqual(['f999'], result.unresolved)
        mock_trash.assert_not_called()

    def test_trash_of_a_container_without_files_is_a_failure(self):
        cluster = Cluster('Empty', 'Artist')
        self.wks.clusters.append(cluster)
        handle = self.session.handle_for(cluster)
        with patch.object(self.wks, 'trash_files') as mock_trash:
            result = dispatch(self.session, self.reg, f'trash {handle}')
        self.assertFalse(result.ok)
        self.assertIn(f'{handle} has no files', result.error)
        mock_trash.assert_not_called()

    def test_trash_reports_the_files_that_could_not_be_trashed(self):
        trashed = self._add_unclustered('a.flac')
        refused = self._add_unclustered('b.flac')
        handles = [self.session.handle_for(f) for f in (trashed, refused)]
        with patch.object(self.wks, 'trash_files', side_effect=self._trash_only(trashed)):
            result = dispatch(self.session, self.reg, 'trash ' + ','.join(handles))
        statuses = {item.handle: item.status for item in result.items}
        self.assertEqual({handles[0]: 'trashed', handles[1]: 'error'}, statuses)
        self.assertFalse(result.ok)


class SaveCommandTest(_EngineTestBase):
    def test_save_of_something_that_matches_nothing_is_a_failure(self):
        with patch.object(self.wks, 'save', return_value=[]):
            result = dispatch(self.session, self.reg, 'save f999')
        self.assertFalse(result.ok)
        self.assertIn('nothing to save', result.error)
        self.assertIn('f999', result.error)
        self.assertEqual(['f999'], result.unresolved)

    def test_save_of_an_empty_working_set_is_a_failure(self):
        with patch.object(self.wks, 'save', return_value=[]):
            result = dispatch(self.session, self.reg, 'save')
        self.assertFalse(result.ok)
        self.assertIn('nothing to save', result.error)
        self.assertIn('empty', result.error)

    def test_save_of_a_container_without_files_is_a_failure(self):
        cluster = Cluster('Empty', 'Artist')
        self.wks.clusters.append(cluster)
        handle = self.session.handle_for(cluster)
        with patch.object(self.wks, 'save', return_value=[]):
            result = dispatch(self.session, self.reg, f'save {handle}')
        self.assertFalse(result.ok)
        self.assertIn(f'{handle} has no files', result.error)

    def test_save_of_files_that_are_already_being_saved_is_a_failure(self):
        f = self._add_unclustered('a.flac')
        handle = self.session.handle_for(f)
        with patch.object(self.wks, 'save', return_value=[]):
            result = dispatch(self.session, self.reg, f'save {handle}')
        self.assertFalse(result.ok)
        self.assertIn('nothing to save', result.error)
        self.assertIn('already being saved', result.error)

    def test_save_reports_the_files_it_saved(self):
        f = self._add_unclustered('a.flac')
        handle = self.session.handle_for(f)
        with patch.object(self.wks, 'save', return_value=[f]):
            result = dispatch(self.session, self.reg, f'save {handle}')
        self.assertTrue(result.ok, result.error)
        self.assertEqual([handle], [it.handle for it in result.items])
