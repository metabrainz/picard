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

    with patch.object(session_loader, "deleteLater") as mock_delete_later:
        session_loader._unset_restoring_flag_when_idle()

    # Should unset the flag and schedule loader deletion
    assert workspace_provider.restoring_session is False
    mock_delete_later.assert_called_once()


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


def test_load_from_path_clears_mb_cache_on_success(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, _album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    loader.load_from_path(path)

    assert loader._mb_cache == {}


def test_load_from_path_clears_mb_cache_on_error(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    loader, _album_mock, path = _make_cached_album_loader(tmp_path, "album-123")
    with patch.object(loader._albums, "preload_from_cache", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            loader.load_from_path(path)

    assert loader._mb_cache == {}


def test_load_from_path_handles_null_mb_cache(tmp_path: Path, mock_single_shot, cfg_options) -> None:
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
            'unmatched_albums': [],
            'expanded_albums': [],
            'mb_cache': None,
        },
    )

    loader.load_from_path(path)

    assert loader._mb_cache == {}


def test_load_from_path_parse_error_leaves_workspace_untouched(tmp_path: Path, cfg_options) -> None:
    """A corrupt session file must fail before clearing the current session."""
    bad = tmp_path / "broken.mbps"
    bad.write_text("version: [unclosed\n", encoding="utf-8")

    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore

    with patch.object(loader._config_mgr, "prepare_session") as mock_prepare:
        with pytest.raises(yaml.YAMLError):
            loader.load_from_path(bad)

    mock_prepare.assert_not_called()


def test_prepare_load_context_rejects_non_mapping(tmp_path: Path) -> None:
    """Non-mapping YAML payloads raise ValueError."""
    bad = tmp_path / "list.mbps"
    bad.write_text("- item1\n- item2\n", encoding="utf-8")

    with pytest.raises(ValueError, match="expected a mapping"):
        prepare_load_context(bad)


def test_load_from_context_handles_null_mb_cache(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    """load_from_context handles mb_cache: null without raising in finally."""
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    path = _write_session(tmp_path, {'version': 1, 'options': {}, 'items': [], 'mb_cache': None})
    ctx = prepare_load_context(path)
    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore

    loader.load_from_context(ctx)

    assert loader._mb_cache == {}


def test_load_from_context_batched_with_cache_suspends_and_clears(
    tmp_path: Path, mock_single_shot, cfg_options
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    path = _write_session(
        tmp_path,
        {
            'version': 1,
            'options': {},
            'items': [],
            'mb_cache': {'album-1': {'id': 'album-1'}},
        },
    )
    ctx = prepare_load_context(path)
    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    results = []
    progress = []
    mock_vu = Mock()

    def run_batches(items, func, _label, on_complete=None):
        while items:
            func(items.pop(0))
        if on_complete is not None:
            on_complete()

    with (
        patch("picard.session.session_loader.view_updates", return_value=mock_vu),
        patch("picard.session.session_loader.thread.process_in_batches", side_effect=run_batches),
        patch.object(loader._albums, "_build_from_cache", return_value=Mock()),
    ):
        loader.load_from_context_batched(
            ctx,
            on_complete=lambda err: results.append(err),
            on_progress=lambda stage, d, t: progress.append((stage, d, t)),
        )

    assert results == [None]
    assert progress == [('preload_cache', 1, 1)]
    assert loader._mb_cache == {}
    mock_vu.suspend_while_loading_enter.assert_called_once_with()
    mock_vu.suspend_while_loading_exit.assert_called_once_with()


def test_load_from_context_batched_empty_cache_runs_sync(tmp_path: Path, mock_single_shot, cfg_options) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_safe_restore'] = False

    path = _write_session(tmp_path, {'version': 1, 'options': {}, 'items': []})
    ctx = prepare_load_context(path)
    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    results = []
    progress = []
    mock_vu = Mock()

    with patch("picard.session.session_loader.view_updates", return_value=mock_vu):
        loader.load_from_context_batched(
            ctx,
            on_complete=lambda err: results.append(err),
            on_progress=lambda stage, d, t: progress.append((stage, d, t)),
        )

    assert results == [None]
    assert progress == []
    mock_vu.suspend_while_loading_enter.assert_called_once_with()
    mock_vu.suspend_while_loading_exit.assert_called_once_with()


def test_load_from_context_batched_error_exits_once_and_clears_cache(
    tmp_path: Path, mock_single_shot, cfg_options
) -> None:
    cfg = picard_config.get_config()
    cfg.setting['session_include_mb_data'] = True
    cfg.setting['session_no_mb_requests_on_load'] = True
    cfg.setting['session_safe_restore'] = False

    path = _write_session(
        tmp_path,
        {'version': 1, 'options': {}, 'items': [], 'mb_cache': {'album-1': {'id': 'album-1'}}},
    )
    ctx = prepare_load_context(path)
    tagger = MockQtTagger()
    loader = SessionLoader(tagger)  # type: ignore
    results = []
    mock_vu = Mock()

    def run_batches(items, func, _label, on_complete=None):
        while items:
            func(items.pop(0))
        if on_complete is not None:
            on_complete()

    with (
        patch("picard.session.session_loader.view_updates", return_value=mock_vu),
        patch("picard.session.session_loader.thread.process_in_batches", side_effect=run_batches),
        patch.object(loader._albums, "_build_from_cache", side_effect=RuntimeError("preload boom")),
    ):
        loader.load_from_context_batched(ctx, on_complete=lambda err: results.append(err))

    assert len(results) == 1
    assert isinstance(results[0], RuntimeError)
    assert str(results[0]) == "preload boom"
    assert loader._mb_cache == {}
    mock_vu.suspend_while_loading_enter.assert_called_once_with()
    mock_vu.suspend_while_loading_exit.assert_called_once_with()


def test_prepare_load_context_respects_cancel_event(tmp_path: Path) -> None:
    path = _write_session(tmp_path, {'version': 1, 'items': []})
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(SessionOperationCancelled):
        prepare_load_context(path, cancel_event=cancel)
