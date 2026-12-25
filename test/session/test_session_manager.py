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
from picard.session.session_loader import (
    SessionFileReader,
    SessionOperationCancelled,
)
from picard.session.session_manager import (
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


@patch("picard.session.session_manager.SessionLoader")
def test_load_session_from_path_deletes_loader_on_error(mock_loader_class: Mock) -> None:
    """Test that loader is deleted and restoring_session is cleared when load_from_path raises."""
    mock_loader = Mock()
    mock_loader.load_from_path.side_effect = RuntimeError("load failed")
    mock_loader_class.return_value = mock_loader
    mock_workspace = Mock(restoring_session=True)

    with (
        patch("picard.session.session_manager.workspace", return_value=mock_workspace),
        pytest.raises(RuntimeError, match="load failed"),
    ):
        load_session_from_path(Mock(), Path("/test/session.mbps.gz"))

    assert mock_workspace.restoring_session is False
    mock_loader.finalize_loading.assert_not_called()
    mock_loader.deleteLater.assert_called_once()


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
    """Serialization failures leave existing session files intact with no temp leftovers."""
    mock_export_session.return_value = {'version': 1, 'items': []}

    session_file = tmp_path / "test_session.mbps.gz"
    session_file.write_bytes(b"existing-content")

    with patch("yaml.dump", side_effect=yaml.YAMLError("dump failed")):
        with pytest.raises(yaml.YAMLError, match="dump failed"):
            save_session_to_path(Mock(), session_file)

    assert session_file.read_bytes() == b"existing-content"
    assert list(tmp_path.iterdir()) == [session_file]


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_unicode_and_lf_newlines(mock_export_session: Mock, tmp_path: Path) -> None:
    """Saved YAML/gzip preserves Unicode and uses LF-only newlines across platforms."""
    payload = {'version': 1, 'items': [{'file_path': '/music/日本語/café.flac'}]}
    mock_export_session.return_value = payload
    target = tmp_path / "unicode_lf.mbps.gz"

    save_session_to_path(Mock(), target)

    raw_bytes = gzip.decompress(target.read_bytes())
    assert b'\r\n' not in raw_bytes
    assert b'\n' in raw_bytes
    assert SessionFileReader().read(target) == payload


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_omits_gzip_header_filename(mock_export_session: Mock, tmp_path: Path) -> None:
    """Saved gzip header must not include the temp filename (FNAME flag unset)."""
    mock_export_session.return_value = {'version': 1, 'items': []}
    target = tmp_path / "no_fname.mbps.gz"

    save_session_to_path(Mock(), target)

    data = target.read_bytes()
    assert data[:2] == b'\x1f\x8b'
    assert data[3] & 0x08 == 0


@patch("picard.session.session_manager.export_session")
def test_save_and_load_surrogateescape_filename_roundtrip(mock_export_session: Mock, tmp_path: Path) -> None:
    """Non-UTF-8 surrogateescape filenames fall back to SafeDumper/SafeLoader cleanly."""
    # Literal surrogateescape code point avoids os.fsdecode(b'...\xff'), which raises on Windows (PEP 529).
    payload = {'version': 1, 'items': [{'file_path': '/music/bad_\udcff.mp3'}]}
    mock_export_session.return_value = payload
    target = tmp_path / "surrogate.mbps.gz"

    save_session_to_path(Mock(), target)

    assert list(tmp_path.iterdir()) == [target]
    assert SessionFileReader().read(target) == payload


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_uses_safe_dumper_when_cdumper_unavailable(
    mock_export_session: Mock, tmp_path: Path, monkeypatch
) -> None:
    """Fall back to yaml.SafeDumper when CSafeDumper is unavailable."""
    payload = {'version': 1, 'items': [{'file_path': '/music/safe.flac'}]}
    mock_export_session.return_value = payload
    target = tmp_path / "safe_dumper.mbps.gz"

    monkeypatch.delattr(yaml, 'CSafeDumper', raising=False)
    with patch("yaml.dump", wraps=yaml.dump) as mock_dump:
        save_session_to_path(Mock(), target)

    mock_dump.assert_called_once()
    assert mock_dump.call_args.kwargs['Dumper'] is yaml.SafeDumper
    assert SessionFileReader().read(target) == payload


@patch("picard.session.session_manager.export_session")
def test_save_session_to_path_uses_cdumper_when_available(mock_export_session: Mock, tmp_path: Path) -> None:
    """Prefer yaml.CSafeDumper when the C extension is available."""
    if not hasattr(yaml, 'CSafeDumper'):
        pytest.skip("PyYAML C extensions not installed")
    payload = {'version': 1, 'items': [{'file_path': '/music/fast.flac'}]}
    mock_export_session.return_value = payload
    target = tmp_path / "fast_dumper.mbps.gz"

    with patch("yaml.dump", wraps=yaml.dump) as mock_dump:
        save_session_to_path(Mock(), target)

    mock_dump.assert_called_once()
    assert mock_dump.call_args.kwargs['Dumper'] is yaml.CSafeDumper


def test_save_session_to_path_async_writes_and_clears_sources(tmp_path: Path) -> None:
    """Async save writes file via worker and clears snapshot sources on main thread."""
    target = tmp_path / "async.mbps.gz"
    sources = {'album-1': {'id': 'album-1'}}
    snapshot = SessionExportSnapshot(data={'version': 1, 'items': []}, mb_cache_sources=sources)
    results = []
    traceback_flags = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        traceback_flags.append(traceback)
        try:
            res = func()
        except BaseException as exc:
            done(result=None, error=exc)
        else:
            done(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter.collect_export_snapshot", return_value=snapshot),
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
    ):
        save_session_to_path_async(Mock(), target, on_complete=lambda **kw: results.append(kw))

    assert traceback_flags == [False]
    assert results == [{'result': target, 'error': None}]
    assert sources == {}
    assert SessionFileReader().read(target)['version'] == 1


def test_save_session_to_path_async_error_clears_sources(tmp_path: Path) -> None:
    """Failed async save leaves target untouched, clears snapshot sources, and disables tracebacks."""
    target = tmp_path / "failed.mbps.gz"
    sources = {'album-1': {'id': 'album-1'}}
    snapshot = SessionExportSnapshot(data={'version': 1, 'items': []}, mb_cache_sources=sources)
    results = []
    traceback_flags = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        traceback_flags.append(traceback)
        try:
            res = func()
        except BaseException as exc:
            done(result=None, error=exc)
        else:
            done(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter.collect_export_snapshot", return_value=snapshot),
        patch("picard.session.session_manager.SessionExporter.materialize_snapshot", side_effect=OSError("disk full")),
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
    ):
        save_session_to_path_async(Mock(), target, on_complete=lambda **kw: results.append(kw))

    assert traceback_flags == [False]
    assert len(results) == 1
    assert isinstance(results[0]['error'], OSError)
    assert not target.exists()
    assert sources == {}


def test_slower_async_autosave_does_not_overwrite_newer_exit_backup(tmp_path: Path) -> None:
    """An older in-flight async save must not overwrite a newer sync exit backup."""
    target = tmp_path / "autosave.mbps.gz"
    older_snapshot = SessionExportSnapshot(
        data={'version': 1, 'items': [{'file_path': '/old.mp3'}]},
        mb_cache_sources={},
    )
    newer_payload = {'version': 1, 'items': [{'file_path': '/exit-backup.mp3'}]}

    worker_started = threading.Event()
    allow_worker_finish = threading.Event()
    worker_thread: threading.Thread | None = None
    results = []
    traceback_flags = []

    def run_in_thread(func, done, priority=0, traceback=True):
        nonlocal worker_thread
        assert priority == 2
        traceback_flags.append(traceback)

        def _entry():
            try:
                res = func()
            except BaseException as exc:
                done(result=None, error=exc)
            else:
                done(result=res, error=None)

        worker_thread = threading.Thread(target=_entry)
        worker_thread.start()

    def slow_materialize(snap: SessionExportSnapshot) -> dict:
        worker_started.set()
        allow_worker_finish.wait(timeout=5)
        snap.data['mb_cache'] = {}
        return snap.data

    with (
        patch("picard.session.session_manager.SessionExporter.collect_export_snapshot", return_value=older_snapshot),
        patch("picard.session.session_manager.SessionExporter.materialize_snapshot", side_effect=slow_materialize),
        patch("picard.session.session_manager.export_session", return_value=newer_payload),
        patch("picard.session.session_manager.thread.run_task", side_effect=run_in_thread),
    ):
        save_session_to_path_async(Mock(), target, on_complete=lambda **kw: results.append(kw))
        assert worker_started.wait(timeout=5)

        # Simulate exit backup completing while the older autosave worker is still running.
        save_session_to_path(Mock(), target)
        allow_worker_finish.set()
        assert worker_thread is not None
        worker_thread.join(timeout=5)

    assert traceback_flags == [False]
    assert len(results) == 1
    assert isinstance(results[0]['error'], SessionOperationCancelled)
    assert SessionFileReader().read(target) == newer_payload
    assert list(tmp_path.iterdir()) == [target]


def test_load_session_from_path_async_parse_error_leaves_workspace_untouched(tmp_path: Path) -> None:
    bad = tmp_path / "broken.mbps"
    bad.write_text("version: [unclosed\n", encoding="utf-8")
    results = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        assert traceback is False
        try:
            res = func()
        except BaseException as exc:
            done(result=None, error=exc)
        else:
            done(result=res, error=None)

    with (
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
        patch("picard.session.session_manager.SessionLoader") as mock_loader_class,
    ):
        load_session_from_path_async(Mock(), bad, on_complete=lambda **kw: results.append(kw))

    assert len(results) == 1
    assert isinstance(results[0]['error'], yaml.YAMLError)
    mock_loader_class.assert_not_called()


def test_load_session_from_path_async_batched_error_cleans_up_loader(tmp_path: Path) -> None:
    good = tmp_path / "session.mbps"
    good.write_text("version: 1\nitems: []\n", encoding="utf-8")
    mock_loader = Mock()
    mock_loader.loaded_albums = {'a1': Mock()}
    mock_workspace = Mock(restoring_session=True)
    results = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        assert traceback is False
        res = func()
        done(result=res, error=None)

    def fail_batched(_ctx, on_progress=None, on_complete=None):
        on_complete(RuntimeError("batched boom"))

    mock_loader.load_from_context_batched.side_effect = fail_batched
    with (
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
        patch("picard.session.session_manager.SessionLoader", return_value=mock_loader),
        patch("picard.session.session_manager.workspace", return_value=mock_workspace),
    ):
        load_session_from_path_async(Mock(), good, on_complete=lambda **kw: results.append(kw))

    assert len(results) == 1
    assert isinstance(results[0]['error'], RuntimeError)
    assert mock_workspace.restoring_session is False
    assert mock_loader.loaded_albums == {}
    mock_loader.finalize_loading.assert_not_called()
    mock_loader.deleteLater.assert_called_once()


def test_load_session_from_path_async_batched_success_finalizes_loader(tmp_path: Path) -> None:
    good = tmp_path / "session.mbps"
    good.write_text("version: 1\nitems: []\n", encoding="utf-8")
    mock_loader = Mock()
    results = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        assert traceback is False
        res = func()
        done(result=res, error=None)

    def succeed_batched(_ctx, on_progress=None, on_complete=None):
        on_complete(None)

    mock_loader.load_from_context_batched.side_effect = succeed_batched
    with (
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
        patch("picard.session.session_manager.SessionLoader", return_value=mock_loader),
    ):
        load_session_from_path_async(Mock(), good, on_complete=lambda **kw: results.append(kw))

    assert results == [{'result': good, 'error': None}]
    mock_loader.finalize_loading.assert_called_once()
    mock_loader.deleteLater.assert_not_called()


def test_save_session_to_path_async_cancelled_clears_sources(tmp_path: Path) -> None:
    target = tmp_path / "cancelled.mbps.gz"
    sources = {'album-1': {'id': 'album-1'}}
    snapshot = SessionExportSnapshot(data={'version': 1, 'items': []}, mb_cache_sources=sources)
    cancel = threading.Event()
    cancel.set()
    results = []
    traceback_flags = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        traceback_flags.append(traceback)
        try:
            res = func()
        except BaseException as exc:
            done(result=None, error=exc)
        else:
            done(result=res, error=None)

    with (
        patch("picard.session.session_manager.SessionExporter.collect_export_snapshot", return_value=snapshot),
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
    ):
        save_session_to_path_async(Mock(), target, on_complete=lambda **kw: results.append(kw), cancel_event=cancel)

    assert traceback_flags == [False]
    assert len(results) == 1
    assert isinstance(results[0]['error'], SessionOperationCancelled)
    assert not target.exists()
    assert sources == {}


def test_load_session_from_path_async_cancelled_leaves_workspace_untouched(tmp_path: Path) -> None:
    good = tmp_path / "session.mbps"
    good.write_text("version: 1\nitems: []\n", encoding="utf-8")
    cancel = threading.Event()
    cancel.set()
    restore_started = []
    results = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        assert traceback is False
        try:
            res = func()
        except BaseException as exc:
            done(result=None, error=exc)
        else:
            done(result=res, error=None)

    with (
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
        patch("picard.session.session_manager.SessionLoader") as mock_loader_class,
    ):
        load_session_from_path_async(
            Mock(),
            good,
            on_complete=lambda **kw: results.append(kw),
            cancel_event=cancel,
            on_restore_started=lambda: restore_started.append(True),
        )

    assert len(results) == 1
    assert isinstance(results[0]['error'], SessionOperationCancelled)
    assert restore_started == []
    mock_loader_class.assert_not_called()


def test_load_session_from_path_async_calls_on_restore_started_before_restore(tmp_path: Path) -> None:
    good = tmp_path / "session.mbps"
    good.write_text("version: 1\nitems: []\n", encoding="utf-8")
    order: list[str] = []
    mock_loader = Mock()
    results = []

    def run_sync(func, done, priority=0, traceback=True):
        assert priority == 2
        assert traceback is False
        res = func()
        done(result=res, error=None)

    def fake_batched(_ctx, on_progress=None, on_complete=None):
        order.append('restore')
        on_complete(None)

    mock_loader.load_from_context_batched.side_effect = fake_batched
    with (
        patch("picard.session.session_manager.thread.run_task", side_effect=run_sync),
        patch("picard.session.session_manager.SessionLoader", return_value=mock_loader),
    ):
        load_session_from_path_async(
            Mock(),
            good,
            on_complete=lambda **kw: results.append(kw),
            on_restore_started=lambda: order.append('on_restore_started'),
        )

    assert order == ['on_restore_started', 'restore']
    assert results == [{'result': good, 'error': None}]
