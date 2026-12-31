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
from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    set_hidden_attribute,
)

from picard import log
from picard.album import Album
from picard.cluster import (
    Cluster,
    ClusterList,
    UnclusteredFiles,
)
from picard.file import File
from picard.track import Track
from picard.workspace import (
    OpenedFiles,
    Workspace,
    set_workspace_provider,
    workspace,
)


def run_batches(items, process_func, label, **kwargs):
    """Stand-in for thread.process_in_batches that runs everything at once."""
    for item in list(items):
        process_func(item)
    on_complete = kwargs.get('on_complete')
    if on_complete:
        on_complete()


class WorkspaceAutotagTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        # autotag flashes via notifier().flash_busy(); patch the accessor in
        # picard.workspace and assert on the facade's method.
        patcher = patch('picard.workspace.notifier')
        self.mock_flash = patcher.start().return_value.flash_busy
        self.addCleanup(patcher.stop)

    def test_autotag_flashes_once_for_batch(self):
        obj1 = MagicMock(can_autotag=True)
        obj2 = MagicMock(can_autotag=True)
        Workspace().autotag([obj1, obj2])
        self.mock_flash.assert_called_once_with()
        obj1.lookup_metadata.assert_called_once_with()
        obj2.lookup_metadata.assert_called_once_with()

    def test_autotag_does_not_flash_when_nothing_taggable(self):
        obj = MagicMock(can_autotag=False)
        Workspace().autotag([obj])
        self.mock_flash.assert_not_called()
        obj.lookup_metadata.assert_not_called()


class WorkspaceTest(PicardTestCase):
    def test_initial_fields(self):
        w = Workspace()
        self.assertEqual(w.files, {})
        self.assertEqual(w.albums, {})
        self.assertEqual(w.release_groups, {})
        self.assertEqual(w.mbid_redirects, {})
        self.assertIsInstance(w.clusters, ClusterList)
        self.assertIsInstance(w.unclustered_files, UnclusteredFiles)
        self.assertIsNone(w.nats)

    def test_initial_bookkeeping(self):
        w = Workspace()
        self.assertEqual(w._pending_files_count, 0)
        self.assertEqual(w._saving_files_count, 0)
        self.assertEqual(w._saving_dirty_image_parents, set())
        self.assertFalse(w._restoring_session)

    def test_registries_are_per_instance(self):
        a = Workspace()
        b = Workspace()
        a.files['x'] = object()
        self.assertEqual(b.files, {})
        self.assertIsNot(a.clusters, b.clusters)
        self.assertIsNot(a.unclustered_files, b.unclustered_files)


class WorkspaceAccessorTest(PicardTestCase):
    def test_process_wide_accessor_is_stable(self):
        self.assertIs(workspace(), workspace())
        self.assertIsInstance(workspace(), Workspace)

    def test_set_workspace_provider_installs(self):
        provider = Workspace()
        self.addCleanup(set_workspace_provider, None)
        set_workspace_provider(provider)
        self.assertIs(workspace(), provider)

    def test_set_workspace_provider_none_installs_fresh_empty(self):
        provider = Workspace()
        provider.files['x'] = object()
        set_workspace_provider(provider)
        self.assertIs(workspace(), provider)
        # Passing None installs a fresh, empty workspace (not the old provider).
        set_workspace_provider(None)
        self.assertIsNot(workspace(), provider)
        self.assertEqual(workspace().files, {})


class WorkspaceClusterFilesTest(PicardTestCase):
    """Synchronous cluster_files + the shared per-group apply_file_cluster."""

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.item')
        self.set_config_values(setting={'va_name': 'Various Artists', 'nat_name': 'Standalone Recordings'})
        # File._move touches the acoustid/isrc managers via services(); the mock
        # tagger is the services provider in tests, so stub them.
        self.tagger.acoustid_manager = MagicMock()
        self.tagger.isrc_submit_manager = MagicMock()
        self.wks = Workspace()
        self.addCleanup(set_workspace_provider, None)
        set_workspace_provider(self.wks)

    def _add_unclustered(self, album, artist, name):
        from picard.file import File

        f = File(name)
        f.metadata['album'] = album
        f.metadata['albumartist'] = artist
        self.wks.files[f.filename] = f
        self.wks.unclustered_files.add_file(f)
        return f

    def test_cluster_files_groups_multi_file_albums(self):
        self._add_unclustered('Album A', 'Artist A', 'a1.flac')
        self._add_unclustered('Album A', 'Artist A', 'a2.flac')
        self._add_unclustered('Album B', 'Artist B', 'b1.flac')
        self._add_unclustered('Album B', 'Artist B', 'b2.flac')
        touched = self.wks.cluster_files(list(self.wks.unclustered_files.files))
        self.assertEqual(2, len(touched))
        self.assertEqual(2, len(list(self.wks.clusters)))

    def test_cluster_files_single_file_group_stays_unclustered(self):
        self._add_unclustered('Album A', 'Artist A', 'a1.flac')
        self._add_unclustered('Album A', 'Artist A', 'a2.flac')
        self._add_unclustered('Lonely', 'Nobody', 'solo.flac')
        touched = self.wks.cluster_files(list(self.wks.unclustered_files.files))
        # Only the 2-file album clusters; the lone file does not.
        self.assertEqual(1, len(touched))
        self.assertEqual(1, len(list(self.wks.clusters)))

    def test_cluster_files_empty_returns_empty(self):
        self.assertEqual([], self.wks.cluster_files([]))
        self.assertEqual(0, len(list(self.wks.clusters)))

    def test_apply_file_cluster_single_file_returns_unclustered(self):
        f = self._add_unclustered('Lonely', 'Nobody', 'solo.flac')
        file_cluster = MagicMock(files=[f], title='Lonely', artist='Nobody')
        container = self.wks.apply_file_cluster(file_cluster)
        self.assertIs(container, self.wks.unclustered_files)


class WorkspaceAsyncClusterTest(PicardTestCase):
    """Asynchronous cluster(): dispatch on a worker thread, apply in batches."""

    def setUp(self):
        super().setUp()
        self.wks = Workspace()
        self.addCleanup(set_workspace_provider, None)
        set_workspace_provider(self.wks)

    def test_cluster_flashes_and_dispatches_when_files_present(self):
        files = (MagicMock(), MagicMock())
        with (
            patch('picard.workspace.notifier') as mock_notifier,
            patch('picard.workspace.iter_files_from_objects', return_value=iter(files)),
            patch('picard.workspace.thread') as mock_thread,
        ):
            self.wks.cluster(object())
            mock_notifier.return_value.flash_busy.assert_called_once_with()
            mock_thread.run_task.assert_called_once()

    def test_cluster_does_not_flash_when_no_files(self):
        with (
            patch('picard.workspace.notifier') as mock_notifier,
            patch('picard.workspace.iter_files_from_objects', return_value=iter(())),
            patch('picard.workspace.thread') as mock_thread,
        ):
            self.wks.cluster(object())
            mock_notifier.return_value.flash_busy.assert_not_called()
            # Empty is still dispatched; the worker simply finds nothing.
            mock_thread.run_task.assert_called_once()

    def test_clustering_finished_applies_in_batches_and_calls_on_complete(self):
        on_complete = MagicMock()
        fc1 = MagicMock()
        fc2 = MagicMock()
        with (
            patch('picard.workspace.view_updates') as mock_vu,
            patch('picard.workspace.thread') as mock_thread,
            patch.object(self.wks, 'apply_file_cluster') as mock_apply,
        ):
            self.wks._clustering_finished(on_complete, result=(fc1, fc2))
            mock_vu.return_value.suspend_while_loading_enter.assert_called_once_with()
            # Application is handed to the batch helper wrapping apply_file_cluster.
            mock_thread.process_in_batches.assert_called_once()
            args, kwargs = mock_thread.process_in_batches.call_args
            self.assertEqual([fc1, fc2], args[0])
            args[1](fc1)
            mock_apply.assert_called_once_with(fc1)
            # The finished callback exits the suspension and runs on_complete.
            kwargs['on_complete']()
            mock_vu.return_value.suspend_while_loading_exit.assert_called_once_with()
            on_complete.assert_called_once_with()

    def test_clustering_finished_resumes_views_when_apply_raises(self):
        fc1 = MagicMock()
        with (
            patch('picard.workspace.view_updates') as mock_vu,
            patch('picard.workspace.thread.process_in_batches', side_effect=run_batches),
            patch.object(self.wks, 'apply_file_cluster', side_effect=RuntimeError("boom")),
        ):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                self.wks._clustering_finished(None, result=(fc1,))
            mock_vu.return_value.suspend_while_loading_enter.assert_called_once_with()
            mock_vu.return_value.suspend_while_loading_exit.assert_called_once_with()

    def test_clustering_finished_logs_and_returns_on_error(self):
        on_complete = MagicMock()
        with (
            patch('picard.workspace.view_updates') as mock_vu,
            patch('picard.workspace.thread') as mock_thread,
        ):
            self.wks._clustering_finished(on_complete, error=RuntimeError("boom"))
            mock_vu.return_value.suspend_while_loading_enter.assert_not_called()
            mock_thread.process_in_batches.assert_not_called()
            on_complete.assert_not_called()


class WorkspaceAnalyzeFlashTest(PicardTestCase):
    """analyze() (the AcoustID 'Scan' action) should flash the busy cursor once
    per user action to acknowledge the async work, and only when AcoustID is
    enabled and there is something to analyze.
    """

    def setUp(self):
        super().setUp()
        self.set_config_values(setting={'acoustid_apikey': 'a-user-key'})

    def test_analyze_flashes_once_for_batch(self):
        wks = MagicMock(spec=Workspace)
        wks.use_acoustid = True
        file1 = MagicMock(can_analyze=True)
        file2 = MagicMock(can_analyze=True)
        with (
            patch('picard.workspace.notifier') as mock_notifier,
            patch('picard.workspace.services'),
            patch('picard.workspace.iter_files_from_objects', return_value=iter((file1, file2))),
        ):
            Workspace.analyze(wks, object())
            mock_notifier.return_value.flash_busy.assert_called_once_with()

    def test_analyze_does_not_flash_when_acoustid_disabled(self):
        wks = MagicMock(spec=Workspace)
        wks.use_acoustid = False
        with (
            patch('picard.workspace.notifier') as mock_notifier,
            patch('picard.workspace.iter_files_from_objects', return_value=iter((MagicMock(),))),
        ):
            Workspace.analyze(wks, object())
            mock_notifier.return_value.flash_busy.assert_not_called()

    def test_analyze_does_not_flash_when_nothing_analyzable(self):
        wks = MagicMock(spec=Workspace)
        wks.use_acoustid = True
        file = MagicMock(can_analyze=False)
        with (
            patch('picard.workspace.notifier') as mock_notifier,
            patch('picard.workspace.services'),
            patch('picard.workspace.iter_files_from_objects', return_value=iter((file,))),
        ):
            Workspace.analyze(wks, object())
            mock_notifier.return_value.flash_busy.assert_not_called()


class WorkspaceAnalyzeApiKeyTest(PicardTestCase):
    """AcoustID needs a user API key for lookups: without one analyze() starts
    nothing, and says so once, not for each call (analyze_new_files calls it for
    each file added)."""

    def setUp(self):
        super().setUp()
        self.set_config_values(setting={'acoustid_apikey': ''})
        self.wks = MagicMock(spec=Workspace)
        self.wks.use_acoustid = True
        self.wks._apikey_missing_reported = False
        self.file = MagicMock(can_analyze=True)

    def _analyze(self, files=None):
        files = [self.file] if files is None else files
        with (
            patch('picard.workspace.notifier') as mock_notifier,
            patch('picard.workspace.services') as mock_services,
            patch('picard.workspace.iter_files_from_objects', return_value=iter(files)),
        ):
            Workspace.analyze(self.wks, object())
        return mock_notifier.return_value, mock_services.return_value.acoustid_client

    def test_nothing_is_started_without_a_key(self):
        notifier, client = self._analyze()
        self.file.set_pending.assert_not_called()
        client.analyze.assert_not_called()
        notifier.flash_busy.assert_not_called()

    def test_nothing_is_said_when_there_is_nothing_to_analyze(self):
        for files in ([], [MagicMock(can_analyze=False)]):
            with self.subTest(files=len(files)):
                notifier, _client = self._analyze(files)
                notifier.status_message.assert_not_called()
                self.assertFalse(self.wks._apikey_missing_reported)

    def test_it_is_said_once(self):
        messages = []
        for _unused in range(3):
            notifier, _client = self._analyze()
            messages.extend(notifier.status_message.call_args_list)
        self.assertEqual(1, len(messages))
        self.assertIn('user API key', messages[0].args[0])
        self.assertIs(log.error, messages[0].kwargs['echo'])

    def test_it_is_said_again_once_a_key_was_set_and_removed(self):
        notifier, _client = self._analyze()
        self.assertEqual(1, notifier.status_message.call_count)
        self.set_config_values(setting={'acoustid_apikey': 'a-user-key'})
        _notifier, client = self._analyze()
        client.analyze.assert_called_once()
        self.assertFalse(self.wks._apikey_missing_reported)
        self.set_config_values(setting={'acoustid_apikey': ''})
        notifier, _client = self._analyze()
        self.assertEqual(1, notifier.status_message.call_count)

    def test_nothing_is_said_when_acoustid_is_not_used(self):
        self.wks.use_acoustid = False
        notifier, client = self._analyze()
        notifier.status_message.assert_not_called()
        client.analyze.assert_not_called()

    def test_a_key_lets_the_files_through(self):
        self.set_config_values(setting={'acoustid_apikey': 'a-user-key'})
        notifier, client = self._analyze([self.file, MagicMock(can_analyze=True)])
        self.assertEqual(2, client.analyze.call_count)
        notifier.status_message.assert_not_called()


class WorkspaceLoadMbidTest(PicardTestCase):
    """load_mbid brings the window to front (via the facade) then loads."""

    def test_load_mbid_album_brings_front_then_loads_album(self):
        wks = Workspace()
        with (
            patch('picard.workspace.view_presentation') as mock_vp,
            patch.object(wks, 'load_album') as mock_load_album,
            patch.object(wks, 'load_nat') as mock_load_nat,
        ):
            wks.load_mbid('album', 'some-mbid')
            mock_vp.return_value.bring_to_front.assert_called_once_with()
            mock_load_album.assert_called_once_with('some-mbid')
            mock_load_nat.assert_not_called()

    def test_load_mbid_nat_loads_nat(self):
        wks = Workspace()
        with (
            patch('picard.workspace.view_presentation') as mock_vp,
            patch.object(wks, 'load_album') as mock_load_album,
            patch.object(wks, 'load_nat') as mock_load_nat,
        ):
            wks.load_mbid('nat', 'rec-mbid')
            mock_vp.return_value.bring_to_front.assert_called_once_with()
            mock_load_nat.assert_called_once_with('rec-mbid')
            mock_load_album.assert_not_called()

    def test_load_mbid_unknown_type_loads_nothing(self):
        wks = Workspace()
        with (
            patch('picard.workspace.view_presentation'),
            patch.object(wks, 'load_album') as mock_load_album,
            patch.object(wks, 'load_nat') as mock_load_nat,
        ):
            wks.load_mbid('bogus', 'x')
            mock_load_album.assert_not_called()
            mock_load_nat.assert_not_called()


class WorkspaceRemoveAlbumIfCompleteTest(PicardTestCase):
    """remove_album_if_complete: a file-post-save processor honoring the
    remove_complete_albums_after_save setting and going through the
    view-presentation facade.
    """

    def _file_with_album(self, album):
        obj = MagicMock()
        obj.parent_item.album = album
        return obj

    def test_removes_when_enabled_complete_and_saved(self):
        self.set_config_values(setting={'remove_complete_albums_after_save': True})
        wks = Workspace()
        album = MagicMock(id='rel-1', is_complete=MagicMock(return_value=True))
        album.get_num_unsaved_files.return_value = 0
        wks.albums['rel-1'] = album
        with patch('picard.workspace.view_presentation') as mock_vp:
            wks.remove_album_if_complete(self._file_with_album(album))
            mock_vp.return_value.remove.assert_called_once_with([album])

    def test_noop_when_setting_disabled(self):
        self.set_config_values(setting={'remove_complete_albums_after_save': False})
        wks = Workspace()
        album = MagicMock(id='rel-1')
        wks.albums['rel-1'] = album
        with patch('picard.workspace.view_presentation') as mock_vp:
            wks.remove_album_if_complete(self._file_with_album(album))
            mock_vp.return_value.remove.assert_not_called()

    def test_noop_when_no_album(self):
        self.set_config_values(setting={'remove_complete_albums_after_save': True})
        wks = Workspace()
        obj = MagicMock()
        obj.parent_item = None
        with patch('picard.workspace.view_presentation') as mock_vp:
            wks.remove_album_if_complete(obj)
            mock_vp.return_value.remove.assert_not_called()

    def test_noop_when_album_not_loaded(self):
        self.set_config_values(setting={'remove_complete_albums_after_save': True})
        wks = Workspace()
        album = MagicMock(id='rel-1')
        # album not in wks.albums
        with patch('picard.workspace.view_presentation') as mock_vp:
            wks.remove_album_if_complete(self._file_with_album(album))
            mock_vp.return_value.remove.assert_not_called()

    def test_noop_when_incomplete_or_unsaved(self):
        self.set_config_values(setting={'remove_complete_albums_after_save': True})
        wks = Workspace()
        album = MagicMock(id='rel-1', is_complete=MagicMock(return_value=True))
        album.get_num_unsaved_files.return_value = 2
        wks.albums['rel-1'] = album
        with patch('picard.workspace.view_presentation') as mock_vp:
            wks.remove_album_if_complete(self._file_with_album(album))
            mock_vp.return_value.remove.assert_not_called()


class WorkspaceOpenFilesTest(PicardTestCase):
    """open_files(): open and register new files, reporting what was skipped."""

    def setUp(self):
        super().setUp()
        self.set_config_values({'ignore_regex': '', 'ignore_hidden_files': True})
        self.registry = MagicMock()
        # Only ".mp3" is "supported"; a fake File remembers its filename.
        self.registry.open.side_effect = lambda name: MagicMock(filename=name) if name.endswith('.mp3') else None
        patcher = patch('picard.workspace.services')
        patcher.start().return_value.format_registry = self.registry
        self.addCleanup(patcher.stop)
        self.wks = Workspace()

    def _path(self, name):
        return os.path.abspath(os.path.join(os.sep, 'music', name))

    def test_opens_and_registers_new_files(self):
        a, b = self._path('b.mp3'), self._path('a.mp3')
        result = self.wks.open_files([a, b])
        self.assertIsInstance(result, OpenedFiles)
        self.assertEqual(set(self.wks.files), {a, b})
        self.assertEqual([f.filename for f in result.opened], sorted([a, b]))
        self.assertEqual((result.ignored, result.already_loaded, result.unsupported), ([], [], []))

    def test_opened_files_are_sorted_by_filename(self):
        names = [self._path(n) for n in ('c.mp3', 'a.mp3', 'b.mp3')]
        result = self.wks.open_files(names)
        self.assertEqual([f.filename for f in result.opened], sorted(names))

    def test_skips_file_already_in_the_working_set(self):
        path = self._path('a.mp3')
        existing = MagicMock(filename=path)
        self.wks.files[path] = existing
        result = self.wks.open_files([path])
        self.assertEqual(result.already_loaded, [existing])
        self.assertEqual(result.opened, [])
        self.registry.open.assert_not_called()

    def test_reports_unsupported_files(self):
        path = self._path('cover.jpg')
        result = self.wks.open_files([path])
        self.assertEqual(result.unsupported, [path])
        self.assertEqual(result.opened, [])
        self.assertNotIn(path, self.wks.files)

    def test_reports_hidden_files(self):
        path = os.path.join(self.mktmpdir(), '.hidden.mp3')
        open(path, 'w').close()
        set_hidden_attribute(path)
        result = self.wks.open_files([path])
        # The path is normalized by open_files (a temporary directory may be a junction).
        self.assertEqual(len(result.ignored), 1)
        self.assertTrue(os.path.samefile(result.ignored[0], path))
        self.registry.open.assert_not_called()

    def test_ignore_regex_is_honored(self):
        self.set_config_values({'ignore_regex': r'skip'})
        path = self._path('skip_me.mp3')
        result = self.wks.open_files([path])
        self.assertEqual(result.ignored, [path])
        self.assertEqual(self.wks.files, {})

    def test_same_path_twice_is_opened_once(self):
        path = self._path('a.mp3')
        result = self.wks.open_files([path, path])
        self.assertEqual(len(result.opened), 1)
        self.assertEqual(len(result.already_loaded), 1)
        self.assertEqual(self.registry.open.call_count, 1)


class WorkspaceMoveFilesTest(PicardTestCase):
    """move_files(): dispatch on the kind of place the files are moved to."""

    def setUp(self):
        super().setUp()
        patcher = patch('picard.workspace.view_updates')
        self.mock_view_updates = patcher.start()
        self.addCleanup(patcher.stop)
        self.wks = Workspace()
        self.files = [MagicMock(name=f'file{i}') for i in range(3)]

    def test_none_target_moves_nothing(self):
        self.wks.move_files(self.files, None)
        for file in self.files:
            file.move.assert_not_called()

    def test_unsupported_target_moves_nothing(self):
        self.wks.move_files(self.files, object())
        for file in self.files:
            file.move.assert_not_called()

    def test_moves_files_to_cluster(self):
        cluster = MagicMock(spec=Cluster)
        self.wks.move_files(self.files, cluster)
        for file in self.files:
            file.move.assert_called_once_with(cluster)

    def test_moves_files_to_file_parent(self):
        target = MagicMock(spec=File)
        target.parent_item = MagicMock(spec=Cluster)
        self.wks.move_files(self.files, target)
        for file in self.files:
            file.move.assert_called_once_with(target.parent_item)

    def test_track_target_spreads_files_over_following_tracks(self):
        track1, track2 = MagicMock(spec=Track), MagicMock(spec=Track)
        album = MagicMock(spec=Album)
        album.get_next_track.side_effect = {track1: track2, track2: None}.get
        album.unmatched_files = MagicMock(name='unmatched')
        track1.album = album
        self.wks.move_files(self.files, track1)
        self.files[0].move.assert_called_once_with(track1)
        self.files[1].move.assert_called_once_with(track2)
        self.files[2].move.assert_called_once_with(album.unmatched_files)

    def test_track_target_without_multi_tracks_keeps_the_track(self):
        track = MagicMock(spec=Track)
        track.album = MagicMock(spec=Album)
        self.wks.move_files(self.files, track, move_to_multi_tracks=False)
        for file in self.files:
            file.move.assert_called_once_with(track)
        track.album.get_next_track.assert_not_called()

    def test_album_target_matches_files_to_tracks(self):
        album = MagicMock(spec=Album)
        with patch.object(Workspace, 'move_files_to_album') as mock_move:
            self.wks.move_files(self.files, album)
        mock_move.assert_called_once_with(self.files, album=album)

    def test_cluster_list_target_clusters_files(self):
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.move_files(self.files, MagicMock(spec=ClusterList))
        mock_cluster.assert_called_once_with(self.files)

    def test_suspends_view_updates_while_moving(self):
        self.wks.move_files(self.files, MagicMock(spec=Cluster))
        self.mock_view_updates.return_value.suspend_while_loading.assert_called_once_with()
        self.mock_view_updates.return_value.suspend_selection.assert_called_once_with()


class WorkspaceTrashFilesTest(PicardTestCase):
    """trash_files(): only the files that reached the trash leave the working set."""

    def setUp(self):
        super().setUp()
        for name in ('view_updates', 'notifier', 'QtCore'):
            patcher = patch(f'picard.workspace.{name}')
            setattr(self, f'mock_{name}', patcher.start())
            self.addCleanup(patcher.stop)
        self.wks = Workspace()
        self.moved = File('moved.flac')
        self.refused = File('refused.flac')
        for file in (self.moved, self.refused):
            self.wks.files[file.filename] = file

    def test_a_file_that_could_not_be_trashed_stays_in_the_working_set(self):
        def move_to_trash(filename):
            # The trash takes the first file, and refuses the second one.
            return filename == 'moved.flac', f'/trash/{filename}'

        self.mock_QtCore.QFile.moveToTrash.side_effect = move_to_trash
        with patch.object(Workspace, 'remove_files') as mock_remove, patch('picard.workspace.os.path.exists') as exists:
            exists.side_effect = lambda path: path == 'refused.flac'
            self.wks.trash_files([self.moved, self.refused])
        mock_remove.assert_called_once_with([self.moved])
        self.assertEqual('/trash/moved.flac', self.moved.filename)
        self.assertEqual('refused.flac', self.refused.filename)
        self.assertIs(self.refused, self.wks.files['refused.flac'])


class WorkspaceSaveTest(PicardTestCase):
    @staticmethod
    def _file(name):
        file = MagicMock(name=name)
        file.tagger.stopping = False
        return file

    def test_saves_every_file_and_returns_them(self):
        file1, file2 = self._file('file1'), self._file('file2')
        objects = [object()]
        # Batched at once: with the real batches a slow machine would start the second
        # save only from the event loop (the batching is tested in test_workspace_save_dispatch)
        with (
            patch('picard.workspace.iter_files_from_objects', return_value=iter((file1, file2))) as mock_iter,
            patch('picard.workspace.thread.process_in_batches', side_effect=run_batches),
        ):
            saved = Workspace().save(objects)
        mock_iter.assert_called_once_with(objects, save=True)
        file1.save.assert_called_once_with()
        file2.save.assert_called_once_with()
        self.assertEqual(saved, [file1, file2])

    def test_saves_are_started_in_batches_yielding_to_the_event_loop(self):
        # Regression: starting 100K saves in one loop froze the UI and starved
        # the save thread until every file was queued.
        file1, file2 = self._file('file1'), self._file('file2')
        with (
            patch('picard.workspace.iter_files_from_objects', return_value=iter((file1, file2))),
            patch('picard.workspace.thread.process_in_batches') as mock_batches,
        ):
            saved = Workspace().save([object()])
        self.assertEqual(saved, [file1, file2])
        file1.save.assert_not_called()
        file2.save.assert_not_called()
        items, process_func, _label = mock_batches.call_args.args
        self.assertEqual(items, [file1, file2])
        process_func(file1)
        file1.save.assert_called_once_with()

    def test_save_batch_stays_open_until_every_save_is_started(self):
        wks = Workspace()
        counts = []
        files = [self._file('file1'), self._file('file2')]
        for file in files:
            file.save.side_effect = lambda: counts.append(wks._saving_files_count)
        with (
            patch('picard.workspace.iter_files_from_objects', return_value=iter(files)),
            patch('picard.workspace.thread.process_in_batches') as mock_batches,
        ):
            wks.save([object()])
            items, process_func, _label = mock_batches.call_args.args
            on_complete = mock_batches.call_args.kwargs['on_complete']
            for file in items:
                process_func(file)
        # No save task was queued (the files are mocks), so the open count is
        # the dispatch itself: an end-of-batch refresh cannot run in between.
        self.assertEqual(counts, [1, 1])
        with patch.object(wks, 'flush_saving_image_parents') as mock_flush:
            on_complete()
        self.assertEqual(wks._saving_files_count, 0)
        mock_flush.assert_called_once_with()
        files[-1].update_item.assert_called_once_with()

    def test_end_of_batch_refresh_is_left_to_the_last_save_still_running(self):
        wks = Workspace()
        file = self._file('file')
        with (
            patch('picard.workspace.iter_files_from_objects', return_value=iter((file,))),
            patch('picard.workspace.thread.process_in_batches') as mock_batches,
        ):
            wks.save([object()])
        # A save task is still running when the dispatch completes.
        wks.begin_save()
        with patch.object(wks, 'flush_saving_image_parents') as mock_flush:
            mock_batches.call_args.kwargs['on_complete']()
        self.assertEqual(wks._saving_files_count, 1)
        mock_flush.assert_not_called()
        file.update_item.assert_not_called()

    def test_an_error_while_resetting_a_failed_file_does_not_escape(self):
        wks = Workspace()
        file1, file2 = self._file('file1'), self._file('file2')
        file1.save.side_effect = RuntimeError('plugin error')
        file1.clear_pending.side_effect = RuntimeError('ui error')
        with (
            patch('picard.workspace.iter_files_from_objects', return_value=iter((file1, file2))),
            patch('picard.workspace.thread.process_in_batches', side_effect=run_batches),
        ):
            wks.save([object()])
        file2.save.assert_called_once_with()
        self.assertEqual(wks._saving_files_count, 0)

    def test_nothing_to_save(self):
        with patch('picard.workspace.iter_files_from_objects', return_value=iter(())):
            self.assertEqual(Workspace().save([]), [])


class WorkspaceScanPathsTest(PicardTestCase):
    def test_goes_into_directories_following_the_settings(self):
        self.set_config_values({'recursively_add_files': True, 'ignore_hidden_files': False})
        with patch('picard.workspace.scan_paths_recursive', return_value=iter(['a', 'b'])) as mock_scan:
            found = list(Workspace().scan_paths(['/music']))
        mock_scan.assert_called_once_with(['/music'], True, False)
        self.assertEqual(found, ['a', 'b'])

    def test_not_recursive_and_ignoring_hidden_files(self):
        self.set_config_values({'recursively_add_files': False, 'ignore_hidden_files': True})
        with patch('picard.workspace.scan_paths_recursive', return_value=iter(())) as mock_scan:
            list(Workspace().scan_paths(['/music']))
        mock_scan.assert_called_once_with(['/music'], False, True)


class WorkspaceFileLoadedTest(PicardTestCase):
    """file_load_finished(): what happens when a file finishes loading."""

    def setUp(self):
        super().setUp()
        self.set_config_values({'cluster_new_files': False})
        patcher = patch('picard.workspace.view_updates')
        self.mock_view_updates = patcher.start()
        self.addCleanup(patcher.stop)
        self.wks = Workspace()
        self.wks.add_pending_files(1)
        self.file = MagicMock(name='file')
        self.file.has_error.return_value = False
        patcher = patch.object(Workspace, 'place_loaded_file')
        self.mock_place = patcher.start()
        self.addCleanup(patcher.stop)

    def test_places_the_file_with_its_target(self):
        target, unmatched = object(), []
        self.wks.file_load_finished(self.file, target=target, unmatched_files=unmatched)
        self.mock_place.assert_called_once_with(self.file, target=target, unmatched_files=unmatched)

    def test_resumes_the_views_after_the_last_pending_file(self):
        self.wks.add_pending_files(1)
        self.wks.file_load_finished(self.file)
        self.mock_view_updates.return_value.suspend_while_loading_exit.assert_not_called()
        self.wks.file_load_finished(self.file)
        self.mock_view_updates.return_value.suspend_while_loading_exit.assert_called_once_with()
        self.assertEqual(self.wks.pending_files_count, 0)

    def test_removes_an_unsupported_file(self):
        self.wks.file_load_finished(self.file, remove_file=True)
        self.file.remove.assert_called_once_with()
        self.mock_place.assert_not_called()

    def test_a_file_with_an_error_goes_to_the_unclustered_files(self):
        self.file.has_error.return_value = True
        with patch.object(self.wks.unclustered_files, 'add_file') as mock_add:
            self.wks.file_load_finished(self.file)
        mock_add.assert_called_once_with(self.file)
        self.mock_place.assert_not_called()

    def test_no_file_only_settles_the_pending_count(self):
        self.wks.file_load_finished(None)
        self.assertEqual(self.wks.pending_files_count, 0)
        self.mock_place.assert_not_called()

    def test_clusters_unmatched_files_after_the_last_one_when_asked(self):
        self.set_config_values({'cluster_new_files': True})
        unmatched = [MagicMock(state=File.State.NORMAL)]
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.file_load_finished(self.file, unmatched_files=unmatched)
        mock_cluster.assert_called_once_with(unmatched)

    def test_does_not_cluster_while_files_are_still_pending(self):
        self.set_config_values({'cluster_new_files': True})
        self.wks.add_pending_files(1)
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.file_load_finished(self.file, unmatched_files=[object()])
        mock_cluster.assert_not_called()

    def test_does_not_cluster_unless_asked(self):
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.file_load_finished(self.file, unmatched_files=[object()])
        mock_cluster.assert_not_called()

    def test_does_not_cluster_when_nothing_is_unmatched(self):
        self.set_config_values({'cluster_new_files': True})
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.file_load_finished(self.file, unmatched_files=[])
        mock_cluster.assert_not_called()


class WorkspaceLoadFilesTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        patcher = patch('picard.workspace.view_updates')
        self.mock_view_updates = patcher.start()
        self.addCleanup(patcher.stop)
        self.wks = Workspace()

    def test_loads_each_file_and_counts_them_as_pending(self):
        files = [MagicMock(name=f'file{i}') for i in range(3)]
        with patch('picard.workspace.thread.process_in_batches', side_effect=run_batches):
            self.wks.load_files(files)
        self.assertEqual(self.wks.pending_files_count, 3)
        self.mock_view_updates.return_value.suspend_while_loading_enter.assert_called_once_with()
        for file in files:
            file.load.assert_called_once()

    def test_loaded_files_are_handled_with_the_target(self):
        file, target = MagicMock(), object()
        with (
            patch('picard.workspace.thread.process_in_batches', side_effect=run_batches),
            patch.object(Workspace, 'file_load_finished') as mock_loaded,
        ):
            self.wks.load_files([file], target=target)
            (callback,) = file.load.call_args.args
            callback(file)
        mock_loaded.assert_called_once()
        self.assertIs(mock_loaded.call_args.args[0], file)
        self.assertIs(mock_loaded.call_args.kwargs['target'], target)

    def test_nothing_to_load(self):
        with patch('picard.workspace.thread.process_in_batches') as mock_batches:
            self.wks.load_files([])
        mock_batches.assert_not_called()
        self.assertEqual(self.wks.pending_files_count, 0)
        self.mock_view_updates.return_value.suspend_while_loading_enter.assert_not_called()

    def test_overlapping_load_files_enters_once_and_resumes_views(self):
        first = MagicMock()
        second = MagicMock()
        with (
            patch('picard.workspace.thread.process_in_batches', side_effect=run_batches),
            patch.object(Workspace, 'place_loaded_file'),
        ):
            self.wks.load_files([first])
            self.wks.load_files([second])
            self.assertEqual(self.wks.pending_files_count, 2)
            self.mock_view_updates.return_value.suspend_while_loading_enter.assert_called_once_with()

            self.wks.file_load_finished(first)
            self.mock_view_updates.return_value.suspend_while_loading_exit.assert_not_called()
            self.wks.file_load_finished(second)

        self.assertEqual(self.wks.pending_files_count, 0)
        self.mock_view_updates.return_value.suspend_while_loading_exit.assert_called_once_with()


class WorkspaceAddFilesTest(PicardTestCase):
    def test_opens_then_loads_the_new_files(self):
        wks = Workspace()
        opened = OpenedFiles(opened=[MagicMock()])
        target = object()
        with (
            patch.object(Workspace, 'open_files', return_value=opened) as mock_open,
            patch.object(Workspace, 'load_files') as mock_load,
        ):
            result = wks.add_files(['a'], target=target)
        mock_open.assert_called_once_with(['a'])
        mock_load.assert_called_once_with(opened.opened, target=target)
        self.assertIs(result, opened)

    def test_loads_nothing_when_no_file_is_new(self):
        wks = Workspace()
        with (
            patch.object(Workspace, 'open_files', return_value=OpenedFiles()),
            patch.object(Workspace, 'load_files') as mock_load,
        ):
            wks.add_files(['a'])
        mock_load.assert_not_called()


class WorkspaceFileRemovedWhileLoadingTest(PicardTestCase):
    def test_a_removed_file_settles_the_pending_count_and_is_not_placed(self):
        wks = Workspace()
        wks.add_pending_files(1)
        removed = MagicMock(state=File.State.REMOVED)
        removed.has_error.return_value = False
        with (
            patch('picard.workspace.view_updates') as mock_view_updates,
            patch.object(Workspace, 'place_loaded_file') as mock_place,
        ):
            wks.file_load_finished(removed)
        self.assertEqual(wks.pending_files_count, 0)
        mock_view_updates.return_value.suspend_while_loading_exit.assert_called_once_with()
        mock_place.assert_not_called()
        removed.remove.assert_not_called()


class WorkspaceAutoClusterAfterLastFileTest(PicardTestCase):
    """cluster_new_files clusters the unmatched files once the last load is done.

    The loads finish in any order, so it must not matter what kind of file is
    the last one: a file that failed to load, one that turned out unsupported
    or one removed meanwhile must not stop the others from being clustered.
    """

    def setUp(self):
        super().setUp()
        self.set_config_values({'cluster_new_files': True})
        patcher = patch('picard.workspace.view_updates')
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(Workspace, 'place_loaded_file', side_effect=self._place)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wks = Workspace()
        self.wks.add_pending_files(3)
        self.unmatched = []
        self.good = [self._file(), self._file()]

    @staticmethod
    def _place(file, target=None, unmatched_files=None):
        # Nothing to place it on: it is left over, as for a file without MBIDs.
        unmatched_files.append(file)
        return False

    @staticmethod
    def _file(state=File.State.NORMAL, error=False):
        file = MagicMock(state=state)
        file.has_error.return_value = error
        return file

    def _finish(self, *finished, **kwargs):
        with patch.object(Workspace, 'cluster') as mock_cluster:
            for file in finished:
                self.wks.file_load_finished(file, unmatched_files=self.unmatched, **kwargs)
        return mock_cluster

    def test_clusters_when_the_last_file_failed_to_load(self):
        failed = self._file(state=File.State.ERROR, error=True)
        mock_cluster = self._finish(*self.good, failed)
        mock_cluster.assert_called_once_with(self.good)

    def test_clusters_when_the_last_file_was_removed_while_loading(self):
        removed = self._file(state=File.State.REMOVED)
        mock_cluster = self._finish(*self.good, removed)
        mock_cluster.assert_called_once_with(self.good)

    def test_clusters_when_the_last_file_was_found_unsupported(self):
        with patch.object(Workspace, 'cluster') as mock_cluster:
            for file in self.good:
                self.wks.file_load_finished(file, unmatched_files=self.unmatched)
            self.wks.file_load_finished(self._file(), unmatched_files=self.unmatched, remove_file=True)
        mock_cluster.assert_called_once_with(self.good)

    def test_clusters_once_whatever_the_order(self):
        failed = self._file(state=File.State.ERROR, error=True)
        for position in range(3):
            with self.subTest(failed_at=position):
                self.wks = Workspace()
                self.wks.add_pending_files(3)
                self.unmatched = []
                order = list(self.good)
                order.insert(position, failed)
                mock_cluster = self._finish(*order)
                mock_cluster.assert_called_once_with(self.good)

    def test_a_file_removed_after_it_was_placed_is_not_clustered(self):
        gone = self._file()
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.file_load_finished(gone, unmatched_files=self.unmatched)
            gone.state = File.State.REMOVED  # removed by the user while the others load
            self.wks.file_load_finished(self.good[0], unmatched_files=self.unmatched)
            self.wks.file_load_finished(self.good[1], unmatched_files=self.unmatched)
        mock_cluster.assert_called_once_with([self.good[0], self.good[1]])

    def test_nothing_to_cluster_when_every_unmatched_file_was_removed(self):
        gone = self._file()
        with patch.object(Workspace, 'cluster') as mock_cluster:
            self.wks.file_load_finished(gone, unmatched_files=self.unmatched)
            gone.state = File.State.REMOVED
            self.wks.file_load_finished(self._file(error=True), unmatched_files=self.unmatched)
            self.wks.file_load_finished(self._file(error=True), unmatched_files=self.unmatched)
        mock_cluster.assert_not_called()

    def test_does_not_cluster_when_the_setting_is_off(self):
        self.set_config_values({'cluster_new_files': False})
        failed = self._file(state=File.State.ERROR, error=True)
        mock_cluster = self._finish(*self.good, failed)
        mock_cluster.assert_not_called()


class WorkspaceRefreshTest(PicardTestCase):
    def test_reloads_the_objects_that_can_be_refreshed(self):
        album = MagicMock(can_refresh=True)
        cluster = MagicMock(can_refresh=False)
        Workspace().refresh([album, cluster])
        album.load.assert_called_once_with(priority=True, refresh=True)
        cluster.load.assert_not_called()

    def test_nothing_to_refresh(self):
        Workspace().refresh([])


class WorkspaceAddPathsTest(PicardTestCase):
    def test_adds_the_files_found_in_the_paths(self):
        wks = Workspace()
        target = object()
        opened = OpenedFiles()
        with (
            patch.object(Workspace, 'scan_paths', return_value=iter(['a', 'b'])) as mock_scan,
            patch.object(Workspace, 'add_files', return_value=opened) as mock_add,
        ):
            result = wks.add_paths(['/music'], target=target)
        mock_scan.assert_called_once_with(['/music'])
        (found,) = mock_add.call_args.args
        self.assertEqual(list(found), ['a', 'b'])
        self.assertIs(mock_add.call_args.kwargs['target'], target)
        self.assertIs(result, opened)


class WorkspaceFilesToClusterTest(PicardTestCase):
    """The files the cluster action applies to, for a selection."""

    def setUp(self):
        super().setUp()
        self.wks = Workspace()

    def _file(self, parent):
        file = MagicMock(parent_item=parent)
        file.iterfiles.return_value = iter([file])
        return file

    def test_selected_unclustered_files(self):
        loose1, loose2 = self._file(self.wks.unclustered_files), self._file(self.wks.unclustered_files)
        self.wks.unclustered_files.files.extend([loose1, loose2, self._file(self.wks.unclustered_files)])
        self.assertEqual(self.wks.files_to_cluster([loose1, loose2]), [loose1, loose2])

    def test_selected_clustered_files_are_left_out(self):
        loose = self._file(self.wks.unclustered_files)
        clustered = self._file(MagicMock(name='cluster'))
        self.assertEqual(self.wks.files_to_cluster([clustered, loose]), [loose])

    def test_all_unclustered_files_when_none_is_selected_unclustered(self):
        loose1, loose2 = self._file(self.wks.unclustered_files), self._file(self.wks.unclustered_files)
        self.wks.unclustered_files.files.extend([loose1, loose2])
        clustered = self._file(MagicMock(name='cluster'))
        self.assertEqual(self.wks.files_to_cluster([clustered]), [loose1, loose2])

    def test_all_unclustered_files_when_nothing_is_selected(self):
        loose = self._file(self.wks.unclustered_files)
        self.wks.unclustered_files.files.append(loose)
        self.assertEqual(self.wks.files_to_cluster([]), [loose])

    def test_nothing_to_cluster(self):
        self.assertEqual(self.wks.files_to_cluster([]), [])

    def test_result_is_a_copy_of_the_unclustered_files(self):
        loose = self._file(self.wks.unclustered_files)
        self.wks.unclustered_files.files.append(loose)
        result = self.wks.files_to_cluster([])
        self.wks.unclustered_files.files.clear()
        self.assertEqual(result, [loose])
