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


"""Tests for session manager."""

import gzip
from pathlib import Path
import threading
from unittest.mock import (
    Mock,
    patch,
)

import yaml

from picard.session.constants import SessionConstants
from picard.session.session_exporter import SessionExportSnapshot
from picard.session.session_loader import SessionFileReader
from picard.session.session_manager import (
    SessionOperationCancelled,
    _write_session_data_to_path,
    export_session,
    load_session_from_path,
    load_session_from_path_async,
    save_session_to_path,
    save_session_to_path_async,
)

import pytest


@patch("picard.session.session_manager.SessionExporter")
def test_export_session_function(mock_exporter_class: Mock) -> None:
    """Test the export_session function."""
    mock_exporter = Mock()
    mock_exporter_class.return_value = mock_exporter
    mock_exporter.export_session.return_value = {'version': 1}

    tagger_mock = Mock()
    result = export_session(tagger_mock)

    mock_exporter_class.assert_called_once()
    mock_exporter.export_session.assert_called_once_with(tagger_mock)
    assert result == {'version': 1}


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test saving session to path."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test"

    save_session_to_path(tagger_mock, session_file)

    # Expect .mbps.gz to be appended
    expected_file = Path(str(session_file) + ".mbps.gz")
    assert expected_file.exists()
    mock_export_session.assert_called_once_with(tagger_mock)


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_with_extension(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test saving session to path with existing extension."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test.mbps.gz"

    save_session_to_path(tagger_mock, session_file)

    assert session_file.exists()
    mock_export_session.assert_called_once_with(tagger_mock)


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_with_different_extension(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test saving session to path with different extension."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test.json"

    save_session_to_path(tagger_mock, session_file)

    # Should add .mbps.gz extension
    expected_file = Path(str(session_file) + ".mbps.gz")
    assert expected_file.exists()
    mock_export_session.assert_called_once_with(tagger_mock)


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_string_path(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test saving session to string path."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test"

    save_session_to_path(tagger_mock, str(session_file))

    assert Path(str(session_file) + ".mbps.gz").exists()
    mock_export_session.assert_called_once_with(tagger_mock)


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_creates_yaml_content(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test that saved session file contains proper YAML content."""
    session_data = {
        'version': 1,
        'options': {'rename_files': True},
        'items': [{'file_path': "/test/file.mp3"}],
    }
    mock_export_session.return_value = session_data

    tagger_mock = Mock()
    session_file = tmp_path / "test"

    save_session_to_path(tagger_mock, session_file)

    saved_file = Path(str(session_file) + ".mbps.gz")
    assert saved_file.exists()

    # Read and verify content (gzip -> parse YAML)
    content = gzip.decompress(saved_file.read_bytes()).decode("utf-8")
    data = yaml.safe_load(content)
    assert data['version'] == 1
    assert data['options']['rename_files'] is True
    assert data['items'][0]['file_path'] == "/test/file.mp3"


@patch("picard.session.session_manager.SessionLoader")
def test_load_session_from_path(mock_loader_class: Mock) -> None:
    """Test loading session from path."""
    mock_loader = Mock()
    mock_loader_class.return_value = mock_loader

    tagger_mock = Mock()
    session_file = Path("/test/session.mbps.gz")

    load_session_from_path(tagger_mock, session_file)

    mock_loader_class.assert_called_once_with(tagger_mock)
    mock_loader.load_from_path.assert_called_once_with(session_file)
    mock_loader.finalize_loading.assert_called_once()


@patch("picard.session.session_manager.SessionLoader")
def test_load_session_from_path_string_path(mock_loader_class: Mock) -> None:
    """Test loading session from string path."""
    mock_loader = Mock()
    mock_loader_class.return_value = mock_loader

    tagger_mock = Mock()
    session_file = "/test/session.mbps.gz"

    load_session_from_path(tagger_mock, session_file)

    mock_loader_class.assert_called_once_with(tagger_mock)
    mock_loader.load_from_path.assert_called_once_with(session_file)
    mock_loader.finalize_loading.assert_called_once()


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_file_overwrite(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test that save_session_to_path overwrites existing files."""
    existing_file = tmp_path / "test.mbps.gz"
    existing_file.write_text("old content", encoding="utf-8")

    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    save_session_to_path(tagger_mock, existing_file)

    # File should be overwritten
    content = gzip.decompress(existing_file.read_bytes()).decode("utf-8")
    data = yaml.safe_load(content)
    assert data['version'] == 1


def test_save_session_to_path_creates_directory(tmp_path: Path) -> None:
    """Test that save_session_to_path creates parent directories."""
    with patch("picard.session.session_manager.export_session") as mock_export:
        mock_export.return_value = {'version': 1, 'items': []}

        tagger_mock = Mock()
        session_file = tmp_path / "subdir" / "test.mbps.gz"

        save_session_to_path(tagger_mock, session_file)

        assert session_file.exists()
        assert session_file.parent.exists()


def test_save_session_to_path_utf8_encoding(tmp_path: Path) -> None:
    """Test that save_session_to_path uses UTF-8 encoding."""
    with patch("picard.session.session_manager.export_session") as mock_export:
        # Session data with Unicode characters
        session_data = {
            'version': 1,
            'items': [{'file_path': "/test/歌曲.mp3"}],
        }
        mock_export.return_value = session_data

        tagger_mock = Mock()
        session_file = tmp_path / "test"

        save_session_to_path(tagger_mock, session_file)

        saved_file = Path(str(session_file) + ".mbps.gz")
        content = gzip.decompress(saved_file.read_bytes()).decode("utf-8")
        assert "歌曲" in content


def test_save_session_to_path_yaml_formatting(tmp_path: Path) -> None:
    """Test that save_session_to_path uses proper YAML formatting."""
    with patch("picard.session.session_manager.export_session") as mock_export:
        session_data = {
            'version': 1,
            'options': {'rename_files': True, 'move_files': False},
            'items': [],
        }
        mock_export.return_value = session_data

        tagger_mock = Mock()
        session_file = tmp_path / "test"

        save_session_to_path(tagger_mock, session_file)

        saved_file = Path(str(session_file) + ".mbps.gz")
        content = gzip.decompress(saved_file.read_bytes()).decode("utf-8")
        # Content is YAML format
        assert "version: 1" in content
        assert "options:" in content
        assert "rename_files: true" in content
        assert "move_files: false" in content


def test_export_session_returns_dict() -> None:
    """Test that export_session returns a dictionary."""
    with patch("picard.session.session_manager.SessionExporter") as mock_exporter_class:
        mock_exporter = Mock()
        mock_exporter_class.return_value = mock_exporter
        mock_exporter.export_session.return_value = {'version': 1, 'items': []}

        tagger_mock = Mock()
        result = export_session(tagger_mock)

        assert isinstance(result, dict)
        assert "version" in result
        assert "items" in result


def test_load_session_from_path_loader_initialization() -> None:
    """Test that SessionLoader is properly initialized."""
    with patch("picard.session.session_manager.SessionLoader") as mock_loader_class:
        mock_loader = Mock()
        mock_loader_class.return_value = mock_loader

        tagger_mock = Mock()
        session_file = Path("/test/session.mbps.gz")

        load_session_from_path(tagger_mock, session_file)

        # Verify SessionLoader was initialized with correct tagger
        mock_loader_class.assert_called_once_with(tagger_mock)


def test_load_session_from_path_loader_methods_called() -> None:
    """Test that all required SessionLoader methods are called."""
    with patch("picard.session.session_manager.SessionLoader") as mock_loader_class:
        mock_loader = Mock()
        mock_loader_class.return_value = mock_loader

        tagger_mock = Mock()
        session_file = Path("/test/session.mbps.gz")

        load_session_from_path(tagger_mock, session_file)

        # Verify all required methods were called
        mock_loader.load_from_path.assert_called_once_with(session_file)
        mock_loader.finalize_loading.assert_called_once()


def test_save_session_to_path_extension_handling(tmp_path: Path) -> None:
    """Test various extension handling scenarios."""
    with patch("picard.session.session_manager.export_session") as mock_export:
        mock_export.return_value = {'version': 1}

        tagger_mock = Mock()

        # Test cases: (input_path)
        test_cases = [
            "test",
            "test.mbps.gz",
            "test.json",
            "test.txt",
        ]

        for input_path in test_cases:
            session_file = tmp_path / input_path
            save_session_to_path(tagger_mock, session_file)

            expected_file = (
                session_file if str(session_file).endswith(".mbps.gz") else Path(str(session_file) + ".mbps.gz")
            )
            assert expected_file.exists(), f"Failed for input: {input_path}"

            # Clean up for next test
            expected_file.unlink()


def test_session_constants_used_correctly(tmp_path: Path) -> None:
    """Test that session constants are used correctly in manager functions."""
    # This test ensures that the session manager uses the correct constants
    assert SessionConstants.SESSION_FILE_EXTENSION == ".mbps.gz"
    assert SessionConstants.SESSION_FORMAT_VERSION == 1

    # Test that the extension is used in save function
    with patch("picard.session.session_manager.export_session") as mock_export:
        mock_export.return_value = {'version': SessionConstants.SESSION_FORMAT_VERSION}

        tagger_mock = Mock()
        session_file = tmp_path / "session"

        save_session_to_path(tagger_mock, session_file)

        # Verify the exported data has correct version
        mock_export.assert_called_once_with(tagger_mock)


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_atomic_write(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test that save_session_to_path uses atomic write to prevent corruption."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test_session"
    expected_file = session_file.with_suffix('.mbps.gz')

    # Create a file that should be overwritten
    expected_file.write_text("old content")

    save_session_to_path(tagger_mock, session_file)

    # Verify the file was written atomically (old content replaced)
    assert expected_file.exists()
    content = expected_file.read_bytes()
    # Should be gzip-compressed YAML, not the old text content
    assert content != b"old content"
    assert len(content) > 0  # Should have actual compressed content

    mock_export_session.assert_called_once_with(tagger_mock)


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_atomic_write_cleanup_on_error(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test that temporary files are cleaned up when atomic write fails."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test_session"
    expected_file = session_file.with_suffix('.mbps.gz')

    # Mock tempfile.NamedTemporaryFile to raise an exception during creation
    with patch("tempfile.NamedTemporaryFile", side_effect=OSError("Permission denied")):
        with pytest.raises(OSError, match="Permission denied"):
            save_session_to_path(tagger_mock, session_file)

    # Verify no temporary files were left behind
    temp_files = list(tmp_path.glob("*_*.mbps.gz"))
    assert len(temp_files) == 0, f"Temporary files found: {temp_files}"

    # Verify the final file doesn't exist (since write failed)
    assert not expected_file.exists()


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_atomic_write_rename_failure_cleanup(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test that temporary files are cleaned up when rename fails."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test_session"
    expected_file = session_file.with_suffix('.mbps.gz')

    # Mock Path.replace to raise an exception during rename
    with patch("pathlib.Path.replace", side_effect=OSError("Rename failed")):
        with pytest.raises(OSError, match="Rename failed"):
            save_session_to_path(tagger_mock, session_file)

    # Verify no temporary files were left behind
    temp_files = list(tmp_path.glob("*_*.mbps.gz"))
    assert len(temp_files) == 0, f"Temporary files found: {temp_files}"

    # Verify the final file doesn't exist (since rename failed)
    assert not expected_file.exists()


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_preserves_existing_on_dump_error(mock_export_session: Mock, tmp_path: Path) -> None:
    """Test that serialization failures leave existing session files intact with no temp leftovers."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    tagger_mock = Mock()
    session_file = tmp_path / "test_session.mbps.gz"
    session_file.write_bytes(b"existing-content")

    with patch("yaml.dump", side_effect=yaml.YAMLError("dump failed")):
        with pytest.raises(yaml.YAMLError, match="dump failed"):
            save_session_to_path(tagger_mock, session_file)

    assert session_file.read_bytes() == b"existing-content"
    assert list(tmp_path.iterdir()) == [session_file]


def test_save_session_to_path_async_runs_serialization_in_task(tmp_path: Path) -> None:
    """save_session_to_path_async collects snapshot up front and writes in run_task."""
    tagger_mock = Mock()
    target = tmp_path / "async_session"
    snapshot = SessionExportSnapshot(
        data={'version': 1, 'items': [], 'mb_cache': {}},
        mb_cache_sources={},
    )
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        # Verify caller-side snapshot was already collected before thread dispatch
        res = func()
        if next_func:
            next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter") as mock_exporter_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task) as mock_run_task,
    ):
        mock_exporter_cls.return_value.collect_export_snapshot.return_value = snapshot
        mock_exporter_cls.materialize_snapshot.return_value = {'version': 1, 'items': []}

        save_session_to_path_async(
            tagger_mock,
            target,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
        )

    mock_run_task.assert_called_once()
    expected = tmp_path / "async_session.mbps.gz"
    assert expected.exists()
    assert callbacks == [(expected, None)]


def test_save_session_to_path_async_propagates_worker_error(tmp_path: Path) -> None:
    """Worker exceptions during async save are passed to on_complete without replacing existing file."""
    tagger_mock = Mock()
    target = tmp_path / "async_fail.mbps.gz"
    target.write_bytes(b"original")
    snapshot = SessionExportSnapshot(data={'version': 1, 'items': [], 'mb_cache': {}}, mb_cache_sources={})
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        try:
            res = func()
        except BaseException as exc:
            if next_func:
                next_func(result=None, error=exc)
        else:
            if next_func:
                next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter") as mock_exporter_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
        patch("yaml.dump", side_effect=yaml.YAMLError("boom")),
    ):
        mock_exporter_cls.return_value.collect_export_snapshot.return_value = snapshot
        mock_exporter_cls.materialize_snapshot.return_value = {'version': 1, 'items': []}

        save_session_to_path_async(
            tagger_mock,
            target,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
        )

    assert len(callbacks) == 1
    assert callbacks[0][0] is None
    assert isinstance(callbacks[0][1], yaml.YAMLError)
    assert target.read_bytes() == b"original"


def test_load_session_from_path_async_preserves_workspace_on_error(tmp_path: Path) -> None:
    """A worker read/parse failure must not construct SessionLoader or clear the workspace."""
    tagger_mock = Mock()
    bad_file = tmp_path / "bad.mbps"
    bad_file.write_text("bad: [", encoding="utf-8")
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        try:
            res = func()
        except BaseException as exc:
            if next_func:
                next_func(result=None, error=exc)
        else:
            if next_func:
                next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionLoader") as mock_loader_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        load_session_from_path_async(
            tagger_mock,
            bad_file,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
        )

    mock_loader_cls.assert_not_called()
    tagger_mock.clear_session.assert_not_called()
    assert len(callbacks) == 1
    assert callbacks[0][0] is None
    assert isinstance(callbacks[0][1], yaml.YAMLError)


def test_load_session_from_path_async_success(tmp_path: Path) -> None:
    """Async load parses on worker and calls load_from_context + finalize_loading on main thread."""
    tagger_mock = Mock()
    session_file = tmp_path / "valid.mbps"
    session_file.write_text(yaml.safe_dump({'version': 1, 'items': []}), encoding="utf-8")
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        res = func()
        if next_func:
            next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionLoader") as mock_loader_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        mock_loader = mock_loader_cls.return_value
        load_session_from_path_async(
            tagger_mock,
            session_file,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
        )

    mock_loader_cls.assert_called_once_with(tagger_mock)
    mock_loader.load_from_context.assert_called_once()
    mock_loader.finalize_loading.assert_called_once()
    assert callbacks == [(session_file, None)]


def test_load_session_from_path_async_batched(tmp_path: Path) -> None:
    """When batched=True, async load delegates to load_from_context_batched."""
    tagger_mock = Mock()
    session_file = tmp_path / "valid_batched.mbps"
    session_file.write_text(yaml.safe_dump({'version': 1, 'items': []}), encoding="utf-8")
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        res = func()
        if next_func:
            next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionLoader") as mock_loader_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        mock_loader = mock_loader_cls.return_value

        def fake_batched(ctx, on_progress=None, on_complete=None, cancel_event=None):
            if on_complete:
                on_complete(error=None)

        mock_loader.load_from_context_batched.side_effect = fake_batched
        load_session_from_path_async(
            tagger_mock,
            session_file,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
            batched=True,
        )

    mock_loader.load_from_context_batched.assert_called_once()
    mock_loader.finalize_loading.assert_called_once()
    assert callbacks == [(session_file, None)]


def test_save_session_to_path_async_cancelled_preserves_target(tmp_path: Path) -> None:
    target = tmp_path / "existing.mbps.gz"
    target.write_bytes(b"original")
    cancel_event = threading.Event()
    cancel_event.set()
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        try:
            res = func()
        except Exception as exc:
            if next_func:
                next_func(result=None, error=exc)
        else:
            if next_func:
                next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter") as mock_exporter_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        mock_exporter_cls.return_value.collect_export_snapshot.return_value = Mock()
        save_session_to_path_async(
            Mock(),
            target,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
            cancel_event=cancel_event,
        )

    assert len(callbacks) == 1
    assert callbacks[0][0] is None
    assert isinstance(callbacks[0][1], SessionOperationCancelled)
    assert target.read_bytes() == b"original"


def test_write_session_data_to_path_cancelled_preserves_target(tmp_path: Path) -> None:
    target = tmp_path / "existing.mbps.gz"
    target.write_bytes(b"original")
    cancel_event = threading.Event()
    cancel_event.set()

    with pytest.raises(SessionOperationCancelled):
        _write_session_data_to_path(target, {'version': 1, 'items': []}, cancel_event=cancel_event)

    assert target.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [target]


def test_load_session_from_path_async_cancelled_preserves_workspace(tmp_path: Path) -> None:
    tagger_mock = Mock()
    session_file = tmp_path / "valid_cancel.mbps"
    session_file.write_text(yaml.safe_dump({'version': 1, 'items': []}), encoding="utf-8")
    cancel_event = threading.Event()
    cancel_event.set()
    callbacks = []

    def fake_run_task(func, next_func=None, **kwargs):
        try:
            res = func()
        except Exception as exc:
            if next_func:
                next_func(result=None, error=exc)
        else:
            if next_func:
                next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionLoader") as mock_loader_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        load_session_from_path_async(
            tagger_mock,
            session_file,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
            batched=True,
            cancel_event=cancel_event,
        )

    mock_loader_cls.assert_not_called()
    assert len(callbacks) == 1
    assert callbacks[0][0] is None
    assert isinstance(callbacks[0][1], SessionOperationCancelled)


def test_save_session_to_path_async_superseded_save_does_not_overwrite(tmp_path: Path) -> None:
    """An older in-flight async save must not overwrite a newer save completing first."""
    target = tmp_path / "shared.mbps.gz"
    queued = []
    callbacks = []

    def queue_run_task(func, next_func=None, **kwargs):
        queued.append((func, next_func))

    def finish_task(idx: int) -> None:
        func, next_func = queued[idx]
        try:
            res = func()
        except BaseException as exc:
            if next_func:
                next_func(result=None, error=exc)
        else:
            if next_func:
                next_func(result=res, error=None)

    snap_old = SessionExportSnapshot(data={'version': 1, 'items': [{'file_path': 'old'}]}, mb_cache_sources={})
    snap_new = SessionExportSnapshot(data={'version': 1, 'items': [{'file_path': 'new'}]}, mb_cache_sources={})

    with (
        patch("picard.session.session_manager.SessionExporter") as mock_exporter_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=queue_run_task),
    ):
        mock_exporter_cls.materialize_snapshot.side_effect = lambda snap: snap.data
        mock_exporter_cls.return_value.collect_export_snapshot.side_effect = [snap_old, snap_new]

        save_session_to_path_async(
            Mock(),
            target,
            on_complete=lambda result=None, error=None: callbacks.append(('old', result, error)),
        )
        save_session_to_path_async(
            Mock(),
            target,
            on_complete=lambda result=None, error=None: callbacks.append(('new', result, error)),
        )

        # Complete newer save first, then older save
        finish_task(1)
        finish_task(0)

    with gzip.GzipFile(target, 'rb') as fh:
        saved = yaml.safe_load(fh.read().decode('utf-8'))

    assert saved['items'] == [{'file_path': 'new'}]
    assert list(tmp_path.iterdir()) == [target]
    assert callbacks[0] == ('new', target, None)
    assert callbacks[1][0] == 'old'
    assert callbacks[1][1] is None
    assert isinstance(callbacks[1][2], SessionOperationCancelled)


def test_save_session_to_path_sync_supersedes_inflight_async_save(tmp_path: Path) -> None:
    """A synchronous save must also prevent an older in-flight async save from overwriting it."""
    target = tmp_path / "shared_sync.mbps.gz"
    queued = []
    callbacks = []

    def queue_run_task(func, next_func=None, **kwargs):
        queued.append((func, next_func))

    snap_old = SessionExportSnapshot(data={'version': 1, 'items': [{'file_path': 'old'}]}, mb_cache_sources={})

    with (
        patch("picard.session.session_manager.SessionExporter") as mock_exporter_cls,
        patch(
            "picard.session.session_manager.export_session",
            return_value={'version': 1, 'items': [{'file_path': 'sync'}]},
        ),
        patch("picard.session.session_manager.thread.run_task", side_effect=queue_run_task),
    ):
        mock_exporter_cls.materialize_snapshot.side_effect = lambda snap: snap.data
        mock_exporter_cls.return_value.collect_export_snapshot.return_value = snap_old

        save_session_to_path_async(
            Mock(),
            target,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
        )
        save_session_to_path(Mock(), target)

        func, next_func = queued[0]
        try:
            res = func()
        except BaseException as exc:
            if next_func:
                next_func(result=None, error=exc)
        else:
            if next_func:
                next_func(result=res, error=None)

    with gzip.GzipFile(target, 'rb') as fh:
        saved = yaml.safe_load(fh.read().decode('utf-8'))

    assert saved['items'] == [{'file_path': 'sync'}]
    assert len(callbacks) == 1
    assert callbacks[0][0] is None
    assert isinstance(callbacks[0][1], SessionOperationCancelled)


def test_write_session_data_to_path_unicode_and_lf_newlines(tmp_path: Path) -> None:
    """Save-side YAML/gzip preserves Unicode and uses LF newlines across platforms."""
    target = tmp_path / "unicode_lf.mbps.gz"
    payload = {'version': 1, 'items': [{'file_path': '/music/日本語/café.flac'}]}

    _write_session_data_to_path(target, payload)

    raw_bytes = gzip.decompress(target.read_bytes())
    assert b'\r\n' not in raw_bytes
    assert b'\n' in raw_bytes
    loaded = yaml.safe_load(raw_bytes.decode('utf-8'))
    assert loaded == payload


def test_write_and_read_surrogateescape_filename_roundtrip(tmp_path: Path) -> None:
    """Non-UTF-8 surrogateescape filenames fall back to SafeDumper/SafeLoader cleanly."""
    target = tmp_path / "surrogate.mbps.gz"
    # Use a literal surrogateescape code point instead of os.fsdecode(b'...\xff'),
    # which raises UnicodeDecodeError on Windows (PEP 529 strict UTF-8).
    bad_path = '/music/bad_\udcff.mp3'
    payload = {'version': 1, 'items': [{'file_path': bad_path}]}

    _write_session_data_to_path(target, payload)
    loaded = SessionFileReader().read(target)

    assert loaded == payload


def test_save_session_to_path_async_clears_snapshot_sources_on_main_thread(tmp_path: Path) -> None:
    """Worker thread must keep snapshot.mb_cache_sources intact; _done clears them on main thread."""
    target = tmp_path / "snapshot_ref.mbps.gz"
    sentinel = {'id': 'album-1'}
    snapshot = SessionExportSnapshot(
        data={'version': 1, 'items': [], 'mb_cache': {}},
        mb_cache_sources={'album-1': sentinel},
    )
    callbacks = []
    seen_after_worker = {}

    def fake_run_task(func, next_func=None, **kwargs):
        res = func()
        seen_after_worker['sources'] = dict(snapshot.mb_cache_sources)
        if next_func:
            next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter") as mock_exporter_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        mock_exporter_cls.return_value.collect_export_snapshot.return_value = snapshot
        mock_exporter_cls.materialize_snapshot.return_value = {'version': 1, 'items': [], 'mb_cache': {}}

        save_session_to_path_async(
            Mock(),
            target,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
        )

    assert seen_after_worker['sources'] == {'album-1': sentinel}
    assert snapshot.mb_cache_sources == {}
    assert callbacks == [(target, None)]


def test_load_session_from_path_async_batched_error_cleans_up_loader(tmp_path: Path) -> None:
    """Failed or cancelled batched load must clear loaded_albums, deleteLater(), and unset restoring_session."""
    tagger_mock = Mock()
    session_file = tmp_path / "fail_batched.mbps"
    session_file.write_text(yaml.safe_dump({'version': 1, 'items': []}), encoding="utf-8")
    callbacks = []
    fake_workspace = Mock()
    fake_workspace.restoring_session = True

    def fake_run_task(func, next_func=None, **kwargs):
        res = func()
        if next_func:
            next_func(result=res, error=None)

    with (
        patch("picard.session.session_manager.workspace", return_value=fake_workspace),
        patch("picard.session.session_manager.SessionLoader") as mock_loader_cls,
        patch("picard.session.session_manager.thread.run_task", side_effect=fake_run_task),
    ):
        mock_loader = mock_loader_cls.return_value
        mock_loader.load_from_context_batched.side_effect = (
            lambda ctx, on_progress=None, on_complete=None, cancel_event=None: on_complete(SessionOperationCancelled())
        )
        load_session_from_path_async(
            tagger_mock,
            session_file,
            on_complete=lambda result=None, error=None: callbacks.append((result, error)),
            batched=True,
        )

    assert fake_workspace.restoring_session is False
    mock_loader.loaded_albums.clear.assert_called_once()
    mock_loader.deleteLater.assert_called_once()
    mock_loader.finalize_loading.assert_not_called()
    assert len(callbacks) == 1
    assert isinstance(callbacks[0][1], SessionOperationCancelled)
