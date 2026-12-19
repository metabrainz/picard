# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 Laurent Monin
# Copyright (C) 2025 The MusicBrainz Team
# Copyright (C) 2025-2026 Philipp Wolfer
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


"""Session loading functionality.

This module handles loading and restoring Picard sessions from files,
breaking down the complex loading logic into focused, manageable components.
"""

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
import gzip
import io
from pathlib import Path
import threading
from typing import (
    TYPE_CHECKING,
    Any,
    Protocol,
)

import yaml

from PyQt6 import QtCore

from picard.album import Album
from picard.album_requests import TaskType
from picard.config import get_config
from picard.const.defaults import (
    EXCLUDED_OVERRIDE_TAGS,
    INTERNAL_TAG_PREFIX,
)
from picard.i18n import gettext as _
from picard.metadata import Metadata
from picard.services import services
from picard.session.constants import (
    RESTORABLE_CONFIG_KEYS,
    SessionConstants,
)
from picard.session.metadata_handler import MetadataHandler
from picard.session.session_data import (
    AlbumItems,
    GroupedItems,
)
from picard.session.track_mover import TrackMover
from picard.util import thread
from picard.view_updates import view_updates
from picard.workspace import workspace
from picard.workspace_events import workspace_events


if TYPE_CHECKING:
    from picard.tagger import Tagger


_YAML_LOADER = getattr(yaml, 'CSafeLoader', yaml.SafeLoader)


class SessionOperationCancelled(Exception):
    """Raised when a session save or load operation is cancelled."""


class ProgressReporter(Protocol):
    """Protocol for emitting session loading progress updates."""

    def emit(self, stage: str, details: dict[str, Any] | None = None) -> None:  # pragma: no cover - interface
        """Emit a progress update for a given stage.

        Parameters
        ----------
        stage : str
            Identifier of the current stage.
        details : dict[str, Any] | None, optional
            Additional details for the stage, by default None.
        """
        ...


class TaggerProgressReporter:
    """Progress reporter that routes updates to the Picard UI when available."""

    def __init__(self, tagger: Any) -> None:
        self._tagger = tagger

    def emit(self, stage: str, details: dict[str, Any] | None = None) -> None:
        # Avoid letting UI progress errors break loading flow
        with suppress(AttributeError, RuntimeError, TypeError):
            # Forward to status indicators if present
            if hasattr(self._tagger, 'window') and hasattr(self._tagger.window, 'status_indicators'):
                for indicator in self._tagger.window.status_indicators:
                    if hasattr(indicator, 'session_progress'):
                        indicator.session_progress(stage, details or {})

            # Additionally update statusbar text
            if hasattr(self._tagger, 'window') and hasattr(self._tagger.window, 'set_statusbar_message'):
                msg = self._format_stage_message(stage, details)
                if msg:
                    self._tagger.window.set_statusbar_message(msg)

    def _format_stage_message(self, stage: str, details: dict[str, Any] | None) -> str | None:
        def msg_preload(d: dict[str, Any] | None) -> str:
            return _("Preloading albums from cache ({albums})…").format(albums=(d or {}).get('albums', 0))

        def msg_load_items(d: dict[str, Any] | None) -> str:
            return _("Loading files and albums ({files} files)…").format(files=(d or {}).get('files', 0))

        def msg_finalize(details_unused: dict[str, Any] | None) -> str:
            pending = getattr(services().webservice, 'num_pending_web_requests', 0)
            if pending:
                return _("Waiting on network ({requests} requests)…").format(requests=pending)
            return _("Finalizing…")

        dispatch: dict[str, Any] = {
            'read': _("Reading session…"),
            'apply_overrides': _("Applying overrides…"),
            'preload_cache': msg_preload,
            'load_items': msg_load_items,
            'finalize': msg_finalize,
            'restored': _("Session restored"),
        }

        entry = dispatch.get(stage)
        if entry is None:
            return None
        return entry(details) if callable(entry) else entry


class SessionFileReader:
    """Read and parse session files (YAML or gzipped YAML)."""

    def read(self, path: str | Path) -> dict[str, Any]:
        """Read and parse a session file.

        Parameters
        ----------
        path : str | Path
            Path to the session file.

        Returns
        -------
        dict[str, Any]
            Parsed session data.

        Raises
        ------
        FileNotFoundError
            If the path does not exist.
        yaml.YAMLError
            If the file cannot be parsed as YAML.
        """

        def _load_file(file_path: Path, loader: Any) -> dict[str, Any]:
            with file_path.open('rb') as raw_fh:
                is_gzip = raw_fh.read(2) == b'\x1f\x8b'
                raw_fh.seek(0)
                if is_gzip:
                    with gzip.GzipFile(fileobj=raw_fh, mode='rb') as gz_fh:
                        with io.TextIOWrapper(gz_fh, encoding='utf-8') as text_fh:
                            return yaml.load(text_fh, Loader=loader)
                with io.TextIOWrapper(raw_fh, encoding='utf-8') as text_fh:
                    return yaml.load(text_fh, Loader=loader)

        p = Path(path)
        try:
            return _load_file(p, _YAML_LOADER)
        except yaml.YAMLError:
            if _YAML_LOADER is yaml.SafeLoader:
                raise
            # CSafeLoader rejects surrogateescape \uDCxx escapes emitted by SafeDumper;
            # retry with SafeLoader for backward compatibility with older session files.
            return _load_file(p, yaml.SafeLoader)


class ConfigurationManager:
    """Restore configuration and manage safe-restore lifecycle flags."""

    def prepare_session(self, tagger: Any) -> None:
        """Clear current session and set restoring flag when configured.

        Parameters
        ----------
        tagger : Any
            The Picard tagger instance.
        """
        tagger.clear_session()
        if get_config().setting['session_safe_restore']:
            workspace().restoring_session = True

    def restore_options(self, options: dict[str, Any]) -> None:
        """Restore core configuration options from the session payload.

        Parameters
        ----------
        options : dict[str, Any]
            Options mapping from the session file.
        """
        config = get_config()
        for key in RESTORABLE_CONFIG_KEYS:
            config.setting[key] = options.get(key, config.setting[key])


class ItemGrouper:
    """Group raw session items and extract metadata deltas."""

    def group(self, items: list[dict[str, Any]]) -> GroupedItems:
        """Group items by their destination (unclustered, clusters, albums, NAT).

        Parameters
        ----------
        items : list[dict[str, Any]]
            Raw item entries from the session payload.

        Returns
        -------
        GroupedItems
            Items grouped by location type.
        """
        by_unclustered: list[Path] = []
        by_cluster: dict[tuple[str, str], list[Path]] = {}
        by_album: dict[str, AlbumItems] = {}
        nat_items: list[tuple[Path, str]] = []

        acc = _GroupAccumulators(
            unclustered=by_unclustered,
            by_cluster=by_cluster,
            by_album=by_album,
            nat_items=nat_items,
        )

        dispatch = self._build_dispatch()

        for item in items:
            file_path = Path(item['file_path']).expanduser()
            location = item.get('location', {})
            location_type = str(location.get('type', SessionConstants.LOCATION_UNCLUSTERED))

            handler = dispatch.get(location_type, self._handle_default)
            handler(file_path, location, acc)

        return GroupedItems(
            unclustered=by_unclustered,
            by_cluster=by_cluster,
            by_album=by_album,
            nat_items=nat_items,
        )

    def extract_metadata(self, items: list[dict[str, Any]]) -> dict[Path, dict[str, list[Any]]]:
        """Extract per-path metadata deltas from item entries.

        Parameters
        ----------
        items : list[dict[str, Any]]
            Raw item entries from the session payload.

        Returns
        -------
        dict[Path, dict[str, list[Any]]]
            Mapping of file path to tag delta list.
        """
        metadata_by_path: dict[Path, dict[str, list[Any]]] = {}
        for it in items:
            fpath = Path(it['file_path']).expanduser()
            md = it.get('metadata', {})
            if 'tags' in md:
                tags = {k: MetadataHandler.as_list(v) for k, v in md['tags'].items()}
                metadata_by_path[fpath] = tags
        return metadata_by_path

    # --- Internal strategy handlers -------------------------------------------------

    def _build_dispatch(self):
        """Build the dispatch table for location handlers.

        Returns
        -------
        dict[str, Any]
            Mapping of location type to handler.
        """
        return {
            SessionConstants.LOCATION_UNCLUSTERED: self._handle_unclustered,
            SessionConstants.LOCATION_CLUSTER: self._handle_cluster,
            SessionConstants.LOCATION_ALBUM_UNMATCHED: self._handle_album_unmatched,
            SessionConstants.LOCATION_TRACK: self._handle_track,
            SessionConstants.LOCATION_NAT: self._handle_nat,
        }

    def _handle_unclustered(self, file_path: Path, location: dict[str, Any], acc: "_GroupAccumulators") -> None:
        acc.unclustered.append(file_path)

    def _handle_cluster(self, file_path: Path, location: dict[str, Any], acc: "_GroupAccumulators") -> None:
        title = str(location.get('cluster_title', ""))
        artist = str(location.get('cluster_artist', ""))
        acc.by_cluster.setdefault((title, artist), []).append(file_path)

    def _handle_album_unmatched(self, file_path: Path, location: dict[str, Any], acc: "_GroupAccumulators") -> None:
        album_id = str(location.get('album_id'))
        entry = acc.by_album.setdefault(album_id, AlbumItems(unmatched=[], tracks=[]))
        entry.unmatched.append(file_path)

    def _handle_track(self, file_path: Path, location: dict[str, Any], acc: "_GroupAccumulators") -> None:
        album_id = str(location.get('album_id'))
        recording_id = str(location.get('recording_id'))
        entry = acc.by_album.setdefault(album_id, AlbumItems(unmatched=[], tracks=[]))
        entry.tracks.append((file_path, recording_id))

    def _handle_nat(self, file_path: Path, location: dict[str, Any], acc: "_GroupAccumulators") -> None:
        recording_id = str(location.get('recording_id'))
        acc.nat_items.append((file_path, recording_id))

    def _handle_default(self, file_path: Path, location: dict[str, Any], acc: "_GroupAccumulators") -> None:
        acc.unclustered.append(file_path)


@dataclass
class _GroupAccumulators:
    """Mutable accumulators passed between grouping handlers.

    Attributes
    ----------
    unclustered : list[Path]
        Paths destined for the unclustered section.
    by_cluster : dict[tuple[str, str], list[Path]]
        Mapping from (cluster title, cluster artist) to file paths.
    by_album : dict[str, AlbumItems]
        Mapping from album ID to album grouping (unmatched and track-bound items).
    nat_items : list[tuple[Path, str]]
        List of (file path, recording ID) destined for the NAT area.
    """

    unclustered: list[Path]
    by_cluster: dict[tuple[str, str], list[Path]]
    by_album: dict[str, AlbumItems]
    nat_items: list[tuple[Path, str]]


class UIStateManager:
    """Manage UI-related state such as album expansion and delayed updates."""

    def __init__(self, tagger: Any, default_delay_ms: int) -> None:
        self._tagger = tagger
        self._delay_ms = default_delay_ms

    def ensure_album_visible(self, album: Album, saved_expanded: set[str] | None) -> None:
        """Ensure an album node is visible and expanded according to saved state.

        Parameters
        ----------
        album : Album
            Album whose UI node should be expanded/updated.
        saved_expanded : set[str] | None
            Saved expanded album IDs; if None, expand by default.
        """

        def run() -> None:
            album.update(update_tracks=True)
            if album.ui_item:
                if saved_expanded is not None:
                    album.ui_item.setExpanded(album.id in saved_expanded)
                else:
                    album.ui_item.setExpanded(True)

        album.run_when_loaded(run)

    def apply_expansions_later(self, expanded_albums: set[str]) -> None:
        """Apply album expansion states after a short delay to avoid flicker.

        Parameters
        ----------
        expanded_albums : set[str]
            Album IDs that should be expanded.
        """

        def set_expansions() -> None:
            for album_id, album in self._tagger.albums.items():
                ui_item = getattr(album, 'ui_item', None)
                if ui_item is None:
                    continue
                ui_item.setExpanded(album_id in expanded_albums)

        QtCore.QTimer.singleShot(self._delay_ms, set_expansions)


class AlbumManager:
    """Manage album loading and caching strategies."""

    def __init__(self, tagger: Any, ui_state: UIStateManager) -> None:
        self._tagger = tagger
        self._ui_state = ui_state
        self.loaded_albums: dict[str, Album] = {}
        self._suppress_network: bool = False
        self._saved_expanded_albums: set[str] | None = None

    def configure(self, suppress_network: bool, saved_expanded_albums: set[str] | None) -> None:
        """Set runtime behavior flags for album loading.

        Parameters
        ----------
        suppress_network : bool
            Whether to suppress MB web requests.
        saved_expanded_albums : set[str] | None
            Saved UI expansion state from session.
        """
        self._suppress_network = suppress_network
        self._saved_expanded_albums = saved_expanded_albums

    def _preload_single_album(self, album_id: str, mb_cache: dict[str, Any]) -> None:
        node = mb_cache.pop(album_id, None)
        if not node:
            return
        album = self._tagger.albums.get(album_id)
        if not album:
            album = self._build_from_cache(album_id, node)
        self.loaded_albums[album_id] = album
        self._ui_state.ensure_album_visible(album, self._saved_expanded_albums)
        if not self._suppress_network:
            album.load()

    def preload_from_cache(self, mb_cache: dict[str, Any], grouped_items: GroupedItems) -> None:
        """Preload albums using embedded MB cache data if available."""
        needed_album_ids = set(grouped_items.by_album.keys()) | set(mb_cache.keys())
        for album_id in needed_album_ids:
            self._preload_single_album(album_id, mb_cache)

    def preload_from_cache_batched(
        self,
        mb_cache: dict[str, Any],
        grouped_items: GroupedItems,
        on_progress: Callable[[int, int], Any] | None = None,
        on_complete: Callable[[], Any] | None = None,
        cancel_event: threading.Event | None = None,
        on_error: Callable[[BaseException], Any] | None = None,
    ) -> None:
        """Preload albums from embedded MB cache incrementally across event-loop ticks."""
        needed_album_ids = set(grouped_items.by_album.keys()) | set(mb_cache.keys())
        album_ids = [album_id for album_id in needed_album_ids if mb_cache.get(album_id)]
        total = len(album_ids)
        if total == 0:
            if on_complete is not None:
                on_complete()
            return

        done = 0
        first_error: BaseException | None = None

        def _step(album_id: str) -> None:
            nonlocal done, first_error
            if cancel_event is not None and cancel_event.is_set():
                album_ids.clear()
                return
            try:
                self._preload_single_album(album_id, mb_cache)
                done += 1
                if on_progress is not None:
                    on_progress(done, total)
            except Exception as exc:
                first_error = exc
                album_ids.clear()

        def _done() -> None:
            if first_error is not None:
                if on_error is not None:
                    on_error(first_error)
                elif on_complete is not None:
                    on_complete()
                return
            if on_complete is not None:
                on_complete()

        thread.process_in_batches(
            album_ids,
            _step,
            "Session album preload",
            on_complete=_done,
        )

    def load_needed_albums(self, grouped_items: GroupedItems, mb_cache: dict[str, Any]) -> None:
        """Ensure albums referenced by grouped items are available."""
        for album_id in set(grouped_items.by_album.keys()):
            if album_id in self.loaded_albums:
                continue
            node = mb_cache.get(album_id)
            album = self.load_album_with_strategy(album_id, node)
            if album:
                self.loaded_albums[album_id] = album

    def load_unmatched_albums(self, album_ids: list[str], mb_cache: dict[str, Any]) -> None:
        """Load albums that have no files matched to them."""
        for album_id in album_ids:
            if album_id in self.loaded_albums:
                continue
            node = mb_cache.get(album_id)
            album = self.load_album_with_strategy(album_id, node)
            if album:
                self.loaded_albums[album_id] = album

    def load_album_files(self, by_album: dict[str, AlbumItems], track_mover: TrackMover) -> None:
        """Add files to albums and move them to specific tracks as needed."""
        for album_id, groups in by_album.items():
            album = self.loaded_albums.get(album_id)
            if album is None:
                # Album not available (e.g., network suppressed and no cache). Skip gracefully.
                continue
            all_paths = list(groups.unmatched) + [fp for (fp, _rid) in groups.tracks]
            if all_paths:
                self._tagger.add_files([str(p) for p in all_paths], target=album.unmatched_files)

            self._ui_state.ensure_album_visible(album, self._saved_expanded_albums)

            if groups.tracks:
                track_mover.move_files_to_tracks(album, groups.tracks)

    def ensure_loaded_for_overrides(self, album_ids: set[str], mb_cache: dict[str, Any]) -> None:
        """Ensure albums referenced by overrides are available and visible."""
        for album_id in album_ids:
            if album_id in self.loaded_albums:
                continue
            node = mb_cache.get(album_id)
            album = self.load_album_with_strategy(album_id, node)
            if album:
                self.loaded_albums[album_id] = album

    def load_album_with_strategy(self, album_id: str, cached_node: dict[str, Any] | None) -> Album | None:
        """Load an album using cache if available and optionally the network.

        Parameters
        ----------
        album_id : str
            The MusicBrainz release ID.
        cached_node : dict[str, Any] | None
            Cached release tree if available.

        Returns
        -------
        Album | None
            The loaded album, or None if suppressed and no cache exists.
        """
        if cached_node is not None:
            album = self._build_from_cache(album_id, cached_node)
            self._ui_state.ensure_album_visible(album, self._saved_expanded_albums)
            if not self._suppress_network:
                album.load()
            return album

        if self._suppress_network:
            return None

        album = self._tagger.load_album(album_id)
        self._ui_state.ensure_album_visible(album, self._saved_expanded_albums)
        return album

    def _build_from_cache(self, album_id: str, node: dict[str, Any]) -> Album:
        """Construct and finalize an album from cached MB data without network."""
        album = self._tagger.albums.get(album_id)
        if not album:
            album = Album(album_id)
            self._tagger.albums[album_id] = album
            workspace_events().album_added.emit(album)

        album.loaded = False
        album.metadata.clear()
        album.genres.clear()
        album._new_metadata = Metadata()
        album._new_tracks = []
        album._pending_tasks.clear()
        album.add_task('session_restore', TaskType.CRITICAL, f'Session restore for {album_id}')

        with suppress(KeyError, TypeError, ValueError):
            album._parse_release(node)
            album._run_album_metadata_processors()
            album.complete_task('session_restore')
            album._finalize_loading(error=False)

        return album


class OverrideApplicator:
    """Apply album and track metadata overrides from the session payload."""

    def __init__(self, album_manager: AlbumManager) -> None:
        self._albums = album_manager

    def apply(self, data: dict[str, Any], mb_cache: dict[str, Any]) -> None:
        """Apply overrides, ensuring referenced albums are loaded.

        Parameters
        ----------
        data : dict[str, Any]
            Session data containing overrides.
        mb_cache : dict[str, Any]
            Cached MB data to avoid network when possible.
        """
        track_overrides_by_album = data.get('album_track_overrides', {})
        album_meta_overrides = data.get('album_overrides', {})

        referenced_album_ids = set(track_overrides_by_album.keys()) | set(album_meta_overrides.keys())
        self._albums.ensure_loaded_for_overrides(referenced_album_ids, mb_cache)

        for album_id, track_overrides in track_overrides_by_album.items():
            album = self._albums.loaded_albums.get(album_id)
            if album:
                self._apply_track_overrides(album, track_overrides)

        for album_id, overrides in album_meta_overrides.items():
            album = self._albums.loaded_albums.get(album_id)
            if album:
                self._apply_album_overrides(album, overrides)

    def _apply_track_overrides(self, album: Album, overrides: dict[str, dict[str, list[Any]]]) -> None:
        def run() -> None:
            track_by_id = {t.id: t for t in album.tracks}
            for track_id, tags in overrides.items():
                tr = track_by_id.get(track_id)
                if not tr:
                    continue
                for tag, values in tags.items():
                    if tag in EXCLUDED_OVERRIDE_TAGS or tag.startswith(INTERNAL_TAG_PREFIX):
                        continue
                    MetadataHandler.set_tag_or_delete(tr.metadata, tag, values)
                tr.update()

        album.run_when_loaded(run)

    def _apply_album_overrides(self, album: Album, overrides: dict[str, list[Any]]) -> None:
        def run() -> None:
            for tag, values in overrides.items():
                if tag in EXCLUDED_OVERRIDE_TAGS or tag.startswith(INTERNAL_TAG_PREFIX):
                    continue
                MetadataHandler.set_tag_or_delete(album.metadata, tag, values)
            album.update(update_tracks=False)

        album.run_when_loaded(run)


class SessionLoader(QtCore.QObject):
    """Orchestrate loading and restoring Picard sessions."""

    def __init__(self, tagger: 'Tagger') -> None:
        """Initialize the session loader.

        Parameters
        ----------
        tagger : Any
            The Picard tagger instance.
        """
        super().__init__(tagger)
        self.tagger = tagger
        self._progress: ProgressReporter = TaggerProgressReporter(tagger)
        self._file_reader = SessionFileReader()
        self._config_mgr = ConfigurationManager()
        self._grouper = ItemGrouper()
        self._ui_state = UIStateManager(tagger, SessionConstants.DEFAULT_RETRY_DELAY_MS)
        self._albums = AlbumManager(tagger, self._ui_state)
        self._overrides = OverrideApplicator(self._albums)
        self.track_mover = TrackMover(tagger)
        # Module-level state bound to a single session load
        self._mb_cache: dict[str, Any] = {}
        self._suppress_mb_requests: bool = False

    @property
    def loaded_albums(self) -> dict[str, Album]:
        """Expose albums loaded during the session.

        Returns
        -------
        dict[str, Album]
            Mapping of MusicBrainz release ID to `Album`.
        """
        return self._albums.loaded_albums

    @loaded_albums.setter
    def loaded_albums(self, value: dict[str, Album]) -> None:
        self._albums.loaded_albums = value

    # Note: Previously exposed internal methods are now encapsulated in
    # dedicated components (SessionFileReader, ConfigurationManager,
    # ItemGrouper, UIStateManager, AlbumManager, OverrideApplicator).

    def load_from_path(self, path: str | Path) -> None:
        """Load and restore a Picard session from file.

        Reads and groups session data before clearing the current workspace, so
        a read or parse error leaves existing state untouched.
        """
        p = Path(path)
        self._progress.emit("read", details={'path': str(p)})
        ctx = prepare_load_context(p, file_reader=self._file_reader, grouper=self._grouper)
        self.load_from_context(ctx)

    def load_from_context(self, ctx: "SessionLoadContext") -> None:
        """Restore a session from an already-parsed ``SessionLoadContext``.

        Must be called on the main Qt thread.
        """
        self._apply_context_settings(ctx.data)
        try:
            # Preload albums from embedded cache if available
            if self._mb_cache:
                self._progress.emit("preload_cache", details={'albums': len(self._mb_cache)})
                self._albums.preload_from_cache(self._mb_cache, ctx.grouped_items)

            # Emit progress and ensure needed albums are present
            self._progress.emit("load_items", details={'files': self._compute_total_files(ctx.grouped_items)})
            self._albums.load_needed_albums(ctx.grouped_items, self._mb_cache)

            # Place files into their destinations (unclustered, clusters, albums, NAT)
            self._load_grouped_items(ctx.grouped_items)

            # Unmatched albums without items
            self._albums.load_unmatched_albums(ctx.data.get('unmatched_albums', []), self._mb_cache)

            # Apply overrides and deferred file metadata
            self._progress.emit("apply_overrides")
            self._overrides.apply(ctx.data, self._mb_cache)
            if ctx.metadata_map:
                self._schedule_metadata_application(ctx.metadata_map)

            # Finalize UI state
            self._progress.emit("finalize")
            expanded = set(ctx.data.get('expanded_albums', []))
            self._ui_state.apply_expansions_later(expanded)
        finally:
            # Release parsed mb_cache so SessionLoader (parented to Tagger)
            # does not pin full release JSON dicts in RAM after restore.
            self._mb_cache.clear()

    def load_from_context_batched(
        self,
        ctx: "SessionLoadContext",
        on_complete: Callable[[BaseException | None], Any] | None = None,
        on_progress: Callable[[str, int, int], Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        """Restore a session incrementally on the main Qt thread.

        Suspends expensive view updates for the duration of the restore and
        preloads cached albums in time-budgeted batches so the event loop stays
        responsive. ``on_complete`` is invoked once with ``None`` on success or
        the raised exception on failure. Cancelling before start leaves the
        existing session intact; cancelling mid-preload clears the partial
        restore, restores the previous ``RESTORABLE_CONFIG_KEYS`` values, and
        clears ``last_session_path`` so a later autosave cannot overwrite the
        previous session file with an empty workspace.
        """
        if cancel_event is not None and cancel_event.is_set():
            if on_complete is not None:
                on_complete(SessionOperationCancelled())
            return

        config = get_config()
        previous_options = {key: config.setting[key] for key in RESTORABLE_CONFIG_KEYS}
        vu = view_updates()
        vu.suspend_while_loading_enter()
        finished = False

        def _restore_previous_options() -> None:
            for key, value in previous_options.items():
                config.setting[key] = value

        def _finish(error: BaseException | None = None) -> None:
            nonlocal finished
            if finished:
                return
            finished = True
            self._mb_cache.clear()
            vu.suspend_while_loading_exit()
            if on_complete is not None:
                on_complete(error)

        def _after_preload() -> None:
            try:
                if cancel_event is not None and cancel_event.is_set():
                    previous_last_session = config.persist['last_session_path']
                    self.tagger.clear_session()
                    _restore_previous_options()
                    # Previous workspace is already cleared; match close_session() so
                    # a later autosave cannot overwrite the previous session file.
                    config.persist['last_session_path'] = ''
                    if previous_last_session and config.persist['session_autosave_path'] == previous_last_session:
                        config.persist['session_autosave_path'] = ''
                    workspace().restoring_session = False
                    _finish(SessionOperationCancelled())
                    return

                self._progress.emit("load_items", details={'files': self._compute_total_files(ctx.grouped_items)})
                self._albums.load_needed_albums(ctx.grouped_items, self._mb_cache)
                self._load_grouped_items(ctx.grouped_items)
                self._albums.load_unmatched_albums(ctx.data.get('unmatched_albums', []), self._mb_cache)

                self._progress.emit("apply_overrides")
                self._overrides.apply(ctx.data, self._mb_cache)
                if ctx.metadata_map:
                    self._schedule_metadata_application(ctx.metadata_map)

                self._progress.emit("finalize")
                expanded = set(ctx.data.get('expanded_albums', []))
                self._ui_state.apply_expansions_later(expanded)
            except Exception as exc:
                _finish(exc)
            else:
                _finish(None)

        try:
            self._apply_context_settings(ctx.data)
            if self._mb_cache:
                self._progress.emit("preload_cache", details={'albums': len(self._mb_cache)})

                def _preload_progress(done: int, total: int) -> None:
                    if on_progress is not None:
                        on_progress('preload_cache', done, total)

                self._albums.preload_from_cache_batched(
                    self._mb_cache,
                    ctx.grouped_items,
                    on_progress=_preload_progress,
                    on_complete=_after_preload,
                    cancel_event=cancel_event,
                    on_error=_finish,
                )
            else:
                _after_preload()
        except Exception as exc:
            _finish(exc)

    # --- Internal pipeline helpers --------------------------------------------------

    def _apply_context_settings(self, data: dict[str, Any]) -> None:
        """Clear current session and apply options/configuration from parsed data."""
        self._config_mgr.prepare_session(self.tagger)
        self._config_mgr.restore_options(data.get('options', {}))

        # Only make web requests if MB data is included and the user has not disabled them
        config = get_config()
        self._suppress_mb_requests = (
            config.setting['session_include_mb_data'] and config.setting['session_no_mb_requests_on_load']
        )

        saved_expanded_albums = set(data.get('expanded_albums', [])) if 'expanded_albums' in data else None
        self._albums.configure(self._suppress_mb_requests, saved_expanded_albums)
        self._mb_cache = data.get('mb_cache', {})

    def _build_context(self, path: Path) -> "SessionLoadContext":
        """Build immutable inputs and compute initial grouping context."""
        self._progress.emit("read", details={'path': str(path)})
        ctx = prepare_load_context(path, file_reader=self._file_reader, grouper=self._grouper)
        self._apply_context_settings(ctx.data)
        return ctx

    def _compute_total_files(self, grouped_items: GroupedItems) -> int:
        """Compute total number of files to be loaded from grouped items.

        Parameters
        ----------
        grouped_items : GroupedItems
            Items grouped by destination.

        Returns
        -------
        int
            Total count of files across all groups.
        """
        return (
            len(grouped_items.unclustered)
            + sum(len(v) for v in grouped_items.by_cluster.values())
            + sum(len(g.unmatched) + len(g.tracks) for g in grouped_items.by_album.values())
        )

    def _load_grouped_items(self, grouped_items: GroupedItems) -> None:
        """Load grouped files into the tagger model (unclustered, clusters, albums, NAT).

        Parameters
        ----------
        grouped_items : GroupedItems
            Items grouped by destination.
        """
        if grouped_items.unclustered:
            self.tagger.add_files([str(p) for p in grouped_items.unclustered], target=self.tagger.unclustered_files)

        for (title, artist), paths in grouped_items.by_cluster.items():
            cluster = self.tagger.load_cluster(title, artist)
            self.tagger.add_files([str(p) for p in paths], target=cluster)

        self._albums.load_album_files(grouped_items.by_album, self.track_mover)

        for fpath, rid in grouped_items.nat_items:
            self.track_mover.move_file_to_nat(fpath, rid)

    # The following block of methods are retained for scheduling and lifecycle.

    def _schedule_metadata_application(self, metadata_map: dict[Path, dict[str, list[Any]]]) -> None:
        """Schedule metadata application after files are loaded.

        Parameters
        ----------
        metadata_map : dict[Path, dict[str, list[Any]]]
            Mapping of file paths to their metadata tag deltas.
        """
        QtCore.QTimer.singleShot(
            SessionConstants.DEFAULT_RETRY_DELAY_MS,
            lambda: MetadataHandler.apply_tag_deltas_if_any(self.tagger, metadata_map),
        )

    def _unset_restoring_flag_when_idle(self) -> None:
        """Unset the restoring flag when all operations are complete.

        Notes
        -----
        This method checks if all file loads and web requests are finished
        before unsetting the session restoring flag.
        """
        wks = workspace()
        if wks.pending_files_count == 0 and not services().webservice.num_pending_web_requests:
            wks.restoring_session = False
            self._progress.emit('restored')
            self.deleteLater()
        else:
            QtCore.QTimer.singleShot(SessionConstants.DEFAULT_RETRY_DELAY_MS, self._unset_restoring_flag_when_idle)

    def finalize_loading(self) -> None:
        """Finalize the loading process.

        Notes
        -----
        This method should be called after the main loading is complete
        to handle cleanup tasks like unsetting the restoring flag.
        """
        QtCore.QTimer.singleShot(SessionConstants.DEFAULT_RETRY_DELAY_MS, self._unset_restoring_flag_when_idle)


@dataclass(frozen=True)
class SessionLoadContext:
    """Immutable context for a single session load operation.

    Attributes
    ----------
    path : Path
        Path to the session file.
    data : dict[str, Any]
        Parsed session data.
    grouped_items : GroupedItems
        Items grouped by destination.
    metadata_map : dict[Path, dict[str, list[Any]]]
        Per-file tag deltas to apply after load.
    """

    path: Path
    data: dict[str, Any]
    grouped_items: GroupedItems
    metadata_map: dict[Path, dict[str, list[Any]]]


def prepare_load_context(
    path: str | Path,
    file_reader: SessionFileReader | None = None,
    grouper: ItemGrouper | None = None,
    cancel_event: threading.Event | None = None,
) -> SessionLoadContext:
    """Read, validate, and group a session file without touching Qt or Workspace state.

    Safe to execute on a worker thread.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise SessionOperationCancelled()

    p = Path(path)
    reader = file_reader or SessionFileReader()
    item_grouper = grouper or ItemGrouper()
    data = reader.read(p)

    if cancel_event is not None and cancel_event.is_set():
        raise SessionOperationCancelled()

    if not isinstance(data, dict):
        raise ValueError("Invalid session file: expected a mapping")

    items = data.get('items', [])
    grouped_items = item_grouper.group(items)
    metadata_map = item_grouper.extract_metadata(items)
    return SessionLoadContext(
        path=p,
        data=data,
        grouped_items=grouped_items,
        metadata_map=metadata_map,
    )
