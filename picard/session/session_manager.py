# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 The MusicBrainz Team
# Copyright (C) 2026 Laurent Monin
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


"""Session management for Picard.

This module provides functionality to save and restore Picard sessions,
including file locations, metadata overrides, and configuration options.
Sessions allow users to preserve their work state across application restarts.

This module serves as the main entry point for session operations, delegating
to specialized modules for specific functionality.

Functions
---------
export_session
    Export current session data to a dictionary.
save_session_to_path
    Save session data to a file.
save_session_to_path_async
    Snapshot on the main thread and save session data on a worker thread.
load_session_from_path
    Load session data from a file.

Notes
-----
Session files use the .mbps.gz extension and contain gzip-compressed YAML data
with version information, options, file locations, and metadata overrides.
"""

from collections.abc import Callable
import gzip
import io
import os
from pathlib import Path
import threading
from typing import Any

from picard.session.constants import SessionConstants
from picard.session.session_exporter import SessionExporter
from picard.session.session_loader import (
    SessionLoadContext,
    SessionLoader,
    SessionOperationCancelled,
    prepare_load_context,
)
from picard.util import (
    atomic_write_stream,
    thread,
)
from picard.workspace import workspace


_save_lock = threading.Lock()
_save_generations: dict[str, int] = {}


def _save_path_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _next_save_generation(path_key: str) -> int:
    # Shared with commit_lock, which workers hold only around the final
    # generation check and atomic rename syscall (never during YAML/gzip work).
    with _save_lock:
        gen = _save_generations.get(path_key, 0) + 1
        _save_generations[path_key] = gen
        return gen


def _check_save_generation(path_key: str, generation: int) -> None:
    if _save_generations.get(path_key) != generation:
        raise SessionOperationCancelled("Superseded by a newer save")


def _normalize_session_path(path: str | Path) -> Path:
    p = Path(path)
    if not str(p).lower().endswith(SessionConstants.SESSION_FILE_EXTENSION):
        p = Path(str(p) + SessionConstants.SESSION_FILE_EXTENSION)
    return p


def _dump_yaml_gzip(raw_fh: Any, data: dict[str, Any], yaml_mod: Any, dumper: Any) -> None:
    with gzip.GzipFile(filename='', fileobj=raw_fh, mode='wb') as gz_fh:
        with io.TextIOWrapper(gz_fh, encoding='utf-8', newline='\n') as text_fh:
            yaml_mod.dump(
                data,
                stream=text_fh,
                Dumper=dumper,
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )


def _write_session_data_to_path(
    path: Path,
    data: dict[str, Any],
    cancel_event: threading.Event | None = None,
    generation: int | None = None,
    path_key: str | None = None,
) -> None:
    # Local import to avoid module-level dependency during static analysis
    import yaml

    def _before_replace() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise SessionOperationCancelled()
        if generation is not None and path_key is not None:
            _check_save_generation(path_key, generation)

    dumper = getattr(yaml, 'CSafeDumper', yaml.SafeDumper)
    commit_lock = _save_lock if generation is not None and path_key is not None else None
    with atomic_write_stream(path, before_replace=_before_replace, commit_lock=commit_lock) as raw_fh:
        try:
            _dump_yaml_gzip(raw_fh, data, yaml, dumper)
        except UnicodeEncodeError:
            if dumper is yaml.SafeDumper:
                raise
            # CSafeDumper rejects surrogateescape paths (non-UTF-8 Linux filenames);
            # retry with SafeDumper, which escapes them as \uDCxx sequences.
            raw_fh.seek(0)
            raw_fh.truncate()
            _dump_yaml_gzip(raw_fh, data, yaml, yaml.SafeDumper)


def export_session(tagger: Any) -> dict[str, Any]:
    """Export current session data to a dictionary.

    Parameters
    ----------
    tagger : Any
        The Picard tagger instance to export session data from.

    Returns
    -------
    dict[str, Any]
        Dictionary containing session data with the following keys:
        - version: Session format version (currently 1)
        - options: Configuration options (rename_files, move_files, enable_tag_saving)
        - items: List of file items with paths and locations
        - album_track_overrides: Track-level metadata overrides per album
        - album_overrides: Album-level metadata overrides
        - unmatched_albums: List of album IDs that are loaded but have no files matched

    Notes
    -----
    Only user-visible tags are exported, internal tags (starting with ~) are excluded.
    The function captures manual metadata overrides made in the UI.
    Unmatched albums are preserved so they can be restored even when no files are matched to them.
    """
    exporter = SessionExporter()
    return exporter.export_session(tagger)


def save_session_to_path(tagger: Any, path: str | Path) -> None:
    """Save session data to a file.

    Parameters
    ----------
    tagger : Any
        The Picard tagger instance to save session data from.
    path : str | Path
        The file path to save the session to. If the extension does not end with
        .mbps.gz, it will be automatically added.

    Notes
    -----
    The session is saved as YAML (UTF-8) and gzip-compressed. If the
    file already exists, it will be overwritten. The write operation is atomic
    to prevent file corruption in case of crashes.
    """
    p = _normalize_session_path(path)
    path_key = _save_path_key(p)
    generation = _next_save_generation(path_key)
    data = export_session(tagger)
    _write_session_data_to_path(p, data, generation=generation, path_key=path_key)


def save_session_to_path_async(
    tagger: Any,
    path: str | Path,
    on_complete: Callable[..., Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """Snapshot on the main thread and serialize/write on a background worker.

    ``on_complete`` is invoked on the main thread with ``result=Path`` on
    success or ``error=BaseException`` on failure. If ``cancel_event`` is set
    or a newer save to the same path supersedes this one before the atomic
    replace, the target file is left untouched and ``SessionOperationCancelled``
    is reported.
    """
    p = _normalize_session_path(path)
    path_key = _save_path_key(p)
    generation = _next_save_generation(path_key)
    snapshot = SessionExporter().collect_export_snapshot(tagger)

    def _is_superseded() -> bool:
        with _save_lock:
            return _save_generations.get(path_key) != generation

    def _worker() -> Path:
        if cancel_event is not None and cancel_event.is_set():
            raise SessionOperationCancelled()
        if _is_superseded():
            raise SessionOperationCancelled("Superseded by a newer save")
        data = SessionExporter.materialize_snapshot(snapshot)
        if cancel_event is not None and cancel_event.is_set():
            raise SessionOperationCancelled()
        if _is_superseded():
            raise SessionOperationCancelled("Superseded by a newer save")
        _write_session_data_to_path(p, data, cancel_event=cancel_event, generation=generation, path_key=path_key)
        return p

    def _done(result: Path | None = None, error: BaseException | None = None) -> None:
        # Release DataHash references on the main thread so DataHash.__del__()
        # never touches periodictouch's QTimer/global set from a worker thread.
        snapshot.mb_cache_sources.clear()
        if on_complete is not None:
            on_complete(result=result, error=error)

    thread.run_task(_worker, _done, traceback=False)


def load_session_from_path(tagger: Any, path: str | Path) -> None:
    """Load session data from a file.

    Parameters
    ----------
    tagger : Any
        The Picard tagger instance to load session data into.
    path : str | Path
        The file path to load the session from.

    Notes
    -----
    This function will:
    - Clear the current session
    - Restore configuration options
    - Load files to their original locations (unclustered, clusters, albums, tracks)
    - Apply saved metadata overrides
    - Handle NAT (Non-Album Track) items

    The function respects the session_safe_restore configuration setting
    to prevent overwriting unsaved changes.
    """
    loader = SessionLoader(tagger)
    try:
        loader.load_from_path(path)
    except BaseException:
        workspace().restoring_session = False
        loader.deleteLater()
        raise
    loader.finalize_loading()


def load_session_from_path_async(
    tagger: Any,
    path: str | Path,
    on_complete: Callable[..., Any] | None = None,
    on_progress: Callable[[str, int, int], Any] | None = None,
    batched: bool = False,
    cancel_event: threading.Event | None = None,
    on_restore_started: Callable[[], Any] | None = None,
) -> None:
    """Read, validate, and group a session file on a worker, then restore on main thread.

    If reading or parsing fails (or ``cancel_event`` is set before restoration
    begins), the existing workspace is left untouched and ``on_complete``
    receives ``error=<exception>``. Once restoration is about to clear the old
    workspace, ``on_restore_started`` is invoked on the main thread so callers
    can disable Cancel (Option A).
    """
    p = Path(path)

    def _worker() -> SessionLoadContext:
        return prepare_load_context(p, cancel_event=cancel_event)

    def _cleanup_failed_loader(loader: SessionLoader) -> None:
        workspace().restoring_session = False
        loader.loaded_albums.clear()
        loader.deleteLater()

    def _done(result: SessionLoadContext | None = None, error: BaseException | None = None) -> None:
        if error is not None or result is None:
            if on_complete is not None:
                on_complete(result=None, error=error)
            return
        if cancel_event is not None and cancel_event.is_set():
            if on_complete is not None:
                on_complete(result=None, error=SessionOperationCancelled())
            return
        if on_restore_started is not None:
            on_restore_started()
        loader = SessionLoader(tagger)
        try:
            if batched:

                def _batched_done(error: BaseException | None = None) -> None:
                    if error is not None:
                        _cleanup_failed_loader(loader)
                        if on_complete is not None:
                            on_complete(result=None, error=error)
                        return
                    loader.finalize_loading()
                    if on_complete is not None:
                        on_complete(result=p, error=None)

                loader.load_from_context_batched(
                    result,
                    on_progress=on_progress,
                    on_complete=_batched_done,
                )
            else:
                loader.load_from_context(result)
                loader.finalize_loading()
                if on_complete is not None:
                    on_complete(result=p, error=None)
        except BaseException as exc:
            _cleanup_failed_loader(loader)
            if on_complete is not None:
                on_complete(result=None, error=exc)

    thread.run_task(_worker, _done, traceback=False)
