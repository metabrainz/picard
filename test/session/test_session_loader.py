# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 The MusicBrainz Team
# Copyright (C) 2026 Philipp Wolfer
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


"""Tests for session loader."""

from pathlib import Path
import threading
import time
from unittest.mock import (
    Mock,
    patch,
)

import yaml

import PyQt6.QtCore

import picard.config as picard_config
from picard.metadata import Metadata
from picard.services import set_services_provider
from picard.session.session_loader import (
    SessionLoader,
    SessionOperationCancelled,
    prepare_load_context,
)
from picard.workspace import (
    Workspace,
    set_workspace_provider,
    workspace,
)
from picard.workspace_events import workspace_events

import pytest


class MockQtTagger(PyQt6.QtCore.QObject):
    def __init__(self) -> None:
        super().__init__()
        self.albums = {}
        self.clear_session = Mock()
        self.load_album = Mock()
        self.webservice = Mock()


@pytest.fixture
def session_loader() -> SessionLoader:
    """Provide a SessionLoader instance."""
    tagger_mock = MockQtTagger()
    return SessionLoader(tagger_mock)  # type: ignore


@pytest.fixture
def services_provider(session_loader: SessionLoader):
    """Install the loader's tagger mock as the services provider.

    The session loader reads ``services().webservice`` to count pending web
    requests; route it to the mock tagger's webservice so tests can set
    ``num_pending_web_requests`` on ``session_loader.tagger.webservice``.
    """
    set_services_provider(session_loader.tagger)
    try:
        yield session_loader.tagger
    finally:
        set_services_provider(None)


@pytest.fixture
def workspace_provider():
    """Install a fresh Workspace as the process-wide provider for the test.

    The session loader reads/writes the pending-files count and the
    restoring-session flag through ``workspace()``; drive that real object.
    """
    set_workspace_provider(Workspace())
    try:
        yield workspace()
    finally:
        set_workspace_provider(None)


def test_session_loader_schedule_metadata_application(session_loader: SessionLoader, mock_single_shot) -> None:
    """Test scheduling metadata application."""
    metadata_map = {Path("/test/file.mp3"): Metadata()}

    with patch("PyQt6.QtCore.QTimer.singleShot", mock_single_shot):
        session_loader._schedule_metadata_application(metadata_map)

    mock_single_shot.assert_called_once()


def test_session_loader_schedule_metadata_application_empty_map(
    session_loader: SessionLoader, mock_single_shot
) -> None:
    """Test scheduling metadata application with empty map."""
    with patch("PyQt6.QtCore.QTimer.singleShot", mock_single_shot):
        session_loader._schedule_metadata_application({})

    mock_single_shot.assert_called_once()


def test_session_loader_unset_restoring_flag_when_idle_pending_files(
    session_loader: SessionLoader, workspace_provider, services_provider, mock_single_shot, cfg_options
) -> None:
    """Test unsetting restoring flag when files are still pending."""
    # Set the config value for this test
    cfg = picard_config.get_config()
    cfg.setting['session_safe_restore'] = True

    workspace_provider.add_pending_files(1)
    session_loader.tagger.webservice.num_pending_web_requests = 0

    with patch("PyQt6.QtCore.QTimer.singleShot", mock_single_shot):
        session_loader._unset_restoring_flag_when_idle()

    # Should schedule another check
    mock_single_shot.assert_called_once()


def test_session_loader_unset_restoring_flag_when_idle_pending_requests(
    session_loader: SessionLoader, workspace_provider, services_provider, mock_single_shot, cfg_options
) -> None:
    """Test unsetting restoring flag when web requests are still pending."""
    # Set the config value for this test
    cfg = picard_config.get_config()
    cfg.setting['session_safe_restore'] = True

    # No pending files (fresh workspace), but a web request is still in flight.
    session_loader.tagger.webservice.num_pending_web_requests = 1

    with patch("PyQt6.QtCore.QTimer.singleShot", mock_single_shot):
        session_loader._unset_restoring_flag_when_idle()

    # Should schedule another check
    mock_single_shot.assert_called_once()


def test_session_loader_unset_restoring_flag_when_idle_all_done(
    session_loader: SessionLoader, workspace_provider, services_provider, cfg_options
) -> None:
    """Test unsetting restoring flag when all operations are complete."""
    # Set the config value for this test
    cfg = picard_config.get_config()
    cfg.setting['session_safe_restore'] = True

    # Fresh workspace: no pending files; mark a restore in progress.
    workspace_provider.restoring_session = True
    session_loader.tagger.webservice.num_pending_web_requests = 0

    with patch.object(session_loader, "deleteLater"):
        session_loader._unset_restoring_flag_when_idle()

    # Should unset the flag
    assert workspace_provider.restoring_session is False


def test_session_loader_finalize_loading(session_loader: SessionLoader, mock_single_shot) -> None:
    """Test finalizing the loading process."""
    with patch("PyQt6.QtCore.QTimer.singleShot", mock_single_shot):
        session_loader.finalize_loading()

    mock_single_shot.assert_called_once()


def test_session_loader_initialization() -> None:
    """Test SessionLoader initialization."""
    tagger_mock = MockQtTagger()
    loader = SessionLoader(tagger_mock)  # type: ignore

    assert loader.tagger == tagger_mock
    assert loader.loaded_albums == {}
    # Saved expansion state is managed by AlbumManager/UIStateManager now
    assert hasattr(loader, 'track_mover')


def _write_session(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "session.mbps"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def _make_cached_album_loader(tmp_path: Path, album_id: str) -> tuple[SessionLoader, Mock, Path]:
    """Build a loader whose tagger already holds a cached album plus the
    matching session file referencing it via ``mb_cache``.

    Returns the loader, the album mock (so callers can assert on
    ``album_mock.load``) and the session file path.
    """
    tagger = MockQtTagger()
    album_mock = Mock()
    album_mock.unmatched_files = Mock()
    album_mock.run_when_loaded = Mock(side_effect=lambda cb: cb())
    tagger.albums = {album_id: album_mock}

    loader = SessionLoader(tagger)  # type: ignore

    data = {
        'version': 1,
        'options': {},
        'mb_cache': {album_id: {"id": album_id}},
        'items': [],
        'expanded_albums': [album_id],
    }
    path = _write_session(tmp_path, data)
    return loader, album_mock, path


def test_restoring_cached_album_announces_new_album(tmp_path, cfg_options):
    picard_config.get_config().setting["session_safe_restore"] = False
    picard_config.get_config().setting["session_no_mb_requests_on_load"] = True
    tagger = MockQtTagger()
    loader = SessionLoader(tagger)
    path = _write_session(tmp_path, {'version': 1, 'mb_cache': {'album-123': {'id': 'album-123'}}, 'items': []})
    announced = []

    def on_album_added(album):
        announced.append(album)

    events = workspace_events()
    events.album_added.connect(on_album_added)
    try:
        with patch('picard.session.session_loader.Album') as album_cls:
            loader.load_from_path(path)
            assert announced == [album_cls.return_value]
            assert tagger.albums['album-123'] is announced[0]
    finally:
        events.album_added.disconnect(on_album_added)


def test_session_loader_requests_allowed(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_no_mb_requests_on_load'] = False
    cfg.setting['session_safe_restore'] = False

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore

    data = {
        'version': 1,
        'options': {},
        'items': [],
        'unmatched_albums': ["album-123"],
        'expanded_albums': [],
    }
    path = _write_session(tmp_path, data)

    album_mock = Mock()
    album_mock.unmatched_files = Mock()
    album_mock.run_when_loaded = Mock(side_effect=lambda cb: cb())
    tagger.load_album.return_value = album_mock

    loader.load_from_path(path)

    tagger.load_album.assert_called_once_with("album-123")


def test_session_loader_requests_suppressed(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore

    data = {
        'version': 1,
        'options': {},
        'items': [],
        'unmatched_albums': ["album-123"],
        'expanded_albums': [],
    }
    path = _write_session(tmp_path, data)

    loader.load_from_path(path)

    tagger.load_album.assert_not_called()


def test_session_loader_cached_album_refresh_allowed(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_no_mb_requests_on_load'] = False
    cfg.setting['session_safe_restore'] = False

    loader, album_mock, path = _make_cached_album_loader(tmp_path, "album-123")

    loader.load_from_path(path)

    # With network allowed and cache present, album.load() should be scheduled
    assert album_mock.load.called


def test_session_loader_cached_album_no_refresh_when_suppressed(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, album_mock, path = _make_cached_album_loader(tmp_path, "album-123")

    loader.load_from_path(path)

    assert not album_mock.load.called


@pytest.mark.parametrize(
    ("include_mb_data", "no_requests", "expected_suppressed"),
    [
        (False, False, False),
        (False, True, False),
        (True, False, False),
        (True, True, True),
    ],
)
def test_session_loader_request_suppression_matrix_unmatched(
    tmp_path: Path, mock_single_shot, cfg_options, include_mb_data: bool, no_requests: bool, expected_suppressed: bool
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = include_mb_data
    cfg.setting['session_no_mb_requests_on_load'] = no_requests
    cfg.setting['session_safe_restore'] = False

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore

    data = {
        'version': 1,
        'options': {},
        'items': [],
        'unmatched_albums': ["album-xyz"],
        'expanded_albums': [],
    }
    path = _write_session(tmp_path, data)

    album_mock = Mock()
    album_mock.unmatched_files = Mock()
    album_mock.run_when_loaded = Mock(side_effect=lambda cb: cb())
    tagger.load_album.return_value = album_mock

    loader.load_from_path(path)

    assert tagger.load_album.called == (not expected_suppressed)


@pytest.mark.parametrize(
    ("include_mb_data", "no_requests", "expected_suppressed"),
    [
        (False, False, False),
        (False, True, False),
        (True, False, False),
        (True, True, True),
    ],
)
def test_session_loader_request_suppression_matrix_cached(
    tmp_path: Path, mock_single_shot, cfg_options, include_mb_data: bool, no_requests: bool, expected_suppressed: bool
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = include_mb_data
    cfg.setting['session_no_mb_requests_on_load'] = no_requests
    cfg.setting['session_safe_restore'] = False

    loader, album_mock, path = _make_cached_album_loader(tmp_path, "album-xyz")

    loader.load_from_path(path)

    # With cache, suppression controls whether album.load() is called
    assert album_mock.load.called == (not expected_suppressed)


def test_session_loader_clears_mb_cache_after_load(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, _album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    loader.load_from_path(path)

    assert loader._mb_cache == {}


def test_session_loader_clears_mb_cache_on_error(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, _album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    with patch.object(loader._albums, "preload_from_cache", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            loader.load_from_path(path)

    assert loader._mb_cache == {}


def test_session_loader_deletes_later_when_idle(
    session_loader: SessionLoader, workspace_provider, services_provider, cfg_options
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_safe_restore'] = True
    workspace_provider.restoring_session = True
    session_loader.tagger.webservice.num_pending_web_requests = 0

    with patch.object(session_loader, "deleteLater") as mock_delete_later:
        session_loader._unset_restoring_flag_when_idle()

    assert workspace_provider.restoring_session is False
    mock_delete_later.assert_called_once()


def test_prepare_load_context_rejects_non_mapping(tmp_path: Path) -> None:
    bad = tmp_path / "list.mbps"
    bad.write_text("- not-a-mapping\n", encoding="utf-8")

    with pytest.raises(ValueError, match="expected a mapping"):
        prepare_load_context(bad)


def test_load_from_path_does_not_clear_workspace_on_parse_error(tmp_path: Path, cfg_options) -> None:
    bad = tmp_path / "corrupt.mbps"
    bad.write_text("invalid: [\n", encoding="utf-8")

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore

    with pytest.raises(yaml.YAMLError):
        loader.load_from_path(bad)

    tagger.clear_session.assert_not_called()


def test_load_from_context_restores_and_clears_mb_cache(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    ctx = prepare_load_context(path)
    loader.load_from_context(ctx)

    loader.tagger.clear_session.assert_called_once()
    assert loader.loaded_albums['album-123'] is album_mock
    assert loader._mb_cache == {}


def test_load_from_context_batched_chains_preload_and_suspends_updates(
    tmp_path: Path, mock_single_shot, cfg_options
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    ctx = prepare_load_context(path)
    events = []
    progress = []
    mock_vu = Mock()

    def fake_preload_batched(
        mb_cache, grouped_items, on_progress=None, on_complete=None, cancel_event=None, on_error=None
    ):
        events.append('preload')
        if on_progress:
            on_progress(1, 1)
        mb_cache.clear()
        loader.loaded_albums['album-123'] = album_mock
        if on_complete:
            on_complete()

    with (
        patch('picard.session.session_loader.view_updates', return_value=mock_vu),
        patch.object(loader._albums, 'preload_from_cache_batched', side_effect=fake_preload_batched),
        patch.object(loader._overrides, 'apply', side_effect=lambda *a, **kw: events.append('overrides')),
    ):
        loader.load_from_context_batched(
            ctx,
            on_progress=lambda stage, done, total: progress.append((stage, done, total)),
            on_complete=lambda err=None: events.append(('done', err)),
        )

    assert events == ['preload', 'overrides', ('done', None)]
    assert progress == [('preload_cache', 1, 1)]
    mock_vu.suspend_while_loading_enter.assert_called_once()
    mock_vu.suspend_while_loading_exit.assert_called_once()
    assert loader._mb_cache == {}


def test_load_from_context_batched_releases_suspend_on_error(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, _album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    ctx = prepare_load_context(path)
    mock_vu = Mock()
    errors = []

    with (
        patch('picard.session.session_loader.view_updates', return_value=mock_vu),
        patch.object(loader._albums, 'preload_from_cache_batched', side_effect=RuntimeError("boom")),
    ):
        loader.load_from_context_batched(ctx, on_complete=lambda err=None: errors.append(err))

    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    mock_vu.suspend_while_loading_enter.assert_called_once()
    mock_vu.suspend_while_loading_exit.assert_called_once()
    assert loader._mb_cache == {}


def test_load_from_context_batched_without_mb_cache(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_safe_restore'] = False

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    path = _write_session(tmp_path, {'version': 1, 'options': {}, 'items': []})
    ctx = prepare_load_context(path)
    mock_vu = Mock()
    completed = []

    with patch('picard.session.session_loader.view_updates', return_value=mock_vu):
        loader.load_from_context_batched(ctx, on_complete=lambda err=None: completed.append(err))

    assert completed == [None]
    mock_vu.suspend_while_loading_enter.assert_called_once()
    mock_vu.suspend_while_loading_exit.assert_called_once()


def test_prepare_load_context_cancelled(tmp_path: Path) -> None:
    path = _write_session(tmp_path, {'version': 1, 'options': {}, 'items': []})
    cancel_event = threading.Event()
    cancel_event.set()

    with pytest.raises(SessionOperationCancelled):
        prepare_load_context(path, cancel_event=cancel_event)


def test_load_from_context_batched_cancelled_before_start(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    path = _write_session(tmp_path, {'version': 1, 'options': {}, 'items': []})
    ctx = prepare_load_context(path)
    cancel_event = threading.Event()
    cancel_event.set()
    errors = []

    loader.load_from_context_batched(
        ctx,
        on_complete=lambda err=None: errors.append(err),
        cancel_event=cancel_event,
    )

    assert len(errors) == 1
    assert isinstance(errors[0], SessionOperationCancelled)
    tagger.clear_session.assert_not_called()


def test_load_from_context_batched_cancelled_mid_preload(
    tmp_path: Path, mock_single_shot, cfg_options, monkeypatch
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False
    cfg.setting['rename_files'] = False
    monkeypatch.setattr(
        cfg,
        'persist',
        {
            'last_session_path': '/old/session.mbps.gz',
            'session_autosave_path': '/old/session.mbps.gz',
        },
        raising=False,
    )

    loader, _album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    ctx = prepare_load_context(path)
    ctx.data['options'] = {'rename_files': True}
    cancel_event = threading.Event()
    mock_vu = Mock()
    errors = []

    def fake_preload_batched(
        mb_cache, grouped_items, on_progress=None, on_complete=None, cancel_event=None, on_error=None
    ):
        cancel_event.set()
        if on_complete:
            on_complete()

    with (
        patch('picard.session.session_loader.view_updates', return_value=mock_vu),
        patch.object(loader._albums, 'preload_from_cache_batched', side_effect=fake_preload_batched),
    ):
        loader.load_from_context_batched(
            ctx,
            on_complete=lambda err=None: errors.append(err),
            cancel_event=cancel_event,
        )

    assert len(errors) == 1
    assert isinstance(errors[0], SessionOperationCancelled)
    assert cfg.setting['rename_files'] is False
    assert cfg.persist['last_session_path'] == ''
    assert cfg.persist['session_autosave_path'] == ''
    assert loader.tagger.clear_session.call_count == 2
    mock_vu.suspend_while_loading_enter.assert_called_once()
    mock_vu.suspend_while_loading_exit.assert_called_once()
    assert loader._mb_cache == {}


def test_load_from_context_batched_cleans_up_on_later_batch_error(tmp_path: Path, cfg_options) -> None:
    """An exception raised in a deferred batch must still finish, exit suspend, and clear mb_cache."""
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    path = _write_session(
        tmp_path,
        {
            'version': 1,
            'options': {},
            'items': [],
            'mb_cache': {'a1': {'id': 'a1'}, 'a2': {'id': 'a2'}},
        },
    )
    ctx = prepare_load_context(path)
    mock_vu = Mock()
    errors = []
    deferred_callbacks = []
    calls = 0

    def flaky_preload(album_id, cache):
        nonlocal calls
        calls += 1
        cache.pop(album_id, None)
        if calls == 2:
            raise RuntimeError("deferred boom")

    def fake_process_in_batches(items, process_func, label, time_budget=None, on_complete=None):
        # Run first item synchronously, defer the rest like a second QTimer tick
        process_func(items[0])
        del items[:1]

        def run_second_batch():
            count = 0
            while count < len(items):
                count += 1
                process_func(items[count - 1])
            del items[:count]
            if on_complete:
                on_complete()

        deferred_callbacks.append(run_second_batch)

    with (
        patch('picard.session.session_loader.view_updates', return_value=mock_vu),
        patch.object(loader._albums, '_preload_single_album', side_effect=flaky_preload),
        patch('picard.session.session_loader.thread.process_in_batches', side_effect=fake_process_in_batches),
    ):
        loader.load_from_context_batched(ctx, on_complete=lambda err=None: errors.append(err))
        # Simulate the second event-loop batch outside load_from_context_batched's try/except
        deferred_callbacks[0]()

    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    assert str(errors[0]) == "deferred boom"
    mock_vu.suspend_while_loading_enter.assert_called_once()
    mock_vu.suspend_while_loading_exit.assert_called_once()
    assert loader._mb_cache == {}


def test_load_from_context_batched_real_multi_batch_error_cleans_up(qapp, tmp_path: Path, cfg_options) -> None:
    """Real multi-batch QTimer execution catches a later-batch error and runs cleanup."""
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    path = _write_session(
        tmp_path,
        {
            'version': 1,
            'options': {},
            'items': [],
            'mb_cache': {'a1': {'id': 'a1'}, 'a2': {'id': 'a2'}},
        },
    )
    ctx = prepare_load_context(path)
    mock_vu = Mock()
    errors = []
    calls = 0
    loop = PyQt6.QtCore.QEventLoop()

    def flaky_preload(album_id, cache):
        nonlocal calls
        calls += 1
        cache.pop(album_id, None)
        if calls == 1:
            # Force the real process_in_batches() 50ms budget to expire after batch 1
            time.sleep(0.06)
        else:
            raise RuntimeError("real batch 2 boom")

    def on_done(err=None):
        errors.append(err)
        loop.quit()

    with (
        patch('picard.session.session_loader.view_updates', return_value=mock_vu),
        patch.object(loader._albums, '_preload_single_album', side_effect=flaky_preload),
    ):
        loader.load_from_context_batched(ctx, on_complete=on_done)
        if not errors:
            PyQt6.QtCore.QTimer.singleShot(2000, loop.quit)
            loop.exec()

    assert calls == 2
    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    assert str(errors[0]) == "real batch 2 boom"
    mock_vu.suspend_while_loading_enter.assert_called_once()
    mock_vu.suspend_while_loading_exit.assert_called_once()
    assert loader._mb_cache == {}
