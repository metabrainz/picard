# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 Laurent Monin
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


"""Session export functionality.

This module handles exporting current session data to a dictionary format,
separating the export logic from other session management concerns.
"""

import copy
from dataclasses import dataclass
import gzip
import json
from pathlib import Path
from typing import Any

from picard.album import NatAlbum
from picard.config import get_config
from picard.const.defaults import (
    EXCLUDED_OVERRIDE_TAGS,
    INTERNAL_TAG_PREFIX,
)
from picard.session.constants import (
    RESTORABLE_CONFIG_KEYS,
    SessionConstants,
)
from picard.session.location_detector import LocationDetector
from picard.session.metadata_handler import MetadataHandler
from picard.session.session_data import SessionItemLocation
from picard.session.types import (
    AlbumOverrides,
    AlbumTrackOverrides,
    MbReleaseCache,
    TagOverrideMap,
    UnmatchedAlbums,
)
from picard.util.datahash import DataHash


@dataclass
class SessionExportSnapshot:
    """Main-thread snapshot ready for worker-thread serialization.

    Attributes
    ----------
    data : dict[str, Any]
        Plain-Python session dictionary without inflated ``mb_cache`` entries.
    mb_cache_sources : dict[str, DataHash | dict[str, Any]]
        Strong references to album ``DataHash`` objects (read lazily on the
        worker thread) or deep-copied live release nodes.
    """

    data: dict[str, Any]
    mb_cache_sources: dict[str, DataHash | dict[str, Any]]


@dataclass
class MetadataOverridesResult:
    """Result of metadata overrides export operation.

    Contains track-level and album-level metadata overrides, as well as
    information about unmatched albums.

    Attributes
    ----------
    album_track_overrides : dict[str, dict[str, dict[str, list[Any]]]]
        Track-level metadata overrides per album, keyed by album ID.
    album_overrides : dict[str, dict[str, list[Any]]]
        Album-level metadata overrides, keyed by album ID.
    unmatched_albums : list[str]
        List of album IDs that are loaded but have no files matched to them.
    """

    album_track_overrides: AlbumTrackOverrides
    album_overrides: AlbumOverrides
    unmatched_albums: UnmatchedAlbums


class SessionExporter:
    """Handles exporting session data from the current Picard state."""

    def __init__(self) -> None:
        """Initialize the session exporter."""
        self.location_detector = LocationDetector()

    def export_session(self, tagger: Any) -> dict[str, Any]:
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
        snapshot = self.collect_export_snapshot(tagger)
        return self.materialize_snapshot(snapshot)

    def collect_export_snapshot(self, tagger: Any) -> SessionExportSnapshot:
        """Collect a main-thread session snapshot without decompressing DataHash blobs."""
        config = get_config()
        session_data: dict[str, Any] = {
            'version': SessionConstants.SESSION_FORMAT_VERSION,
            'options': self._export_options(config),
            'items': [],
            'album_track_overrides': {},
            'album_overrides': {},
            'unmatched_albums': [],
            'expanded_albums': [],
            # Optional: cache of MB release data keyed by album id
            'mb_cache': {},
        }

        # Export file items
        for file in tagger.iter_all_files():
            item = self._export_file_item(file)
            session_data['items'].append(item)

        # Export metadata overrides and unmatched albums
        metadata_result = self._export_metadata_overrides(tagger)
        if metadata_result.album_track_overrides:
            session_data['album_track_overrides'] = metadata_result.album_track_overrides
        if metadata_result.album_overrides:
            session_data['album_overrides'] = metadata_result.album_overrides
        if metadata_result.unmatched_albums:
            session_data['unmatched_albums'] = metadata_result.unmatched_albums

        # Capture DataHash refs (or copied nodes) without disk I/O on the GUI thread
        mb_cache_sources: dict[str, DataHash | dict[str, Any]] = {}
        if config.setting['session_include_mb_data']:
            mb_cache_sources = self._collect_mb_cache_sources(tagger)

        # Export UI state (expanded albums)
        expanded_albums = self._export_expanded_albums(tagger)
        if expanded_albums:
            session_data['expanded_albums'] = expanded_albums

        return SessionExportSnapshot(data=session_data, mb_cache_sources=mb_cache_sources)

    @staticmethod
    def materialize_snapshot(snapshot: SessionExportSnapshot) -> dict[str, Any]:
        """Inflate deferred ``mb_cache_sources`` into ``snapshot.data['mb_cache']``.

        Safe to run on a worker thread because it only reads immutable
        ``DataHash`` backing files (without dropping references, so
        ``DataHash.__del__`` stays on the main thread) and copied dicts.
        Idempotent: does not mutate ``snapshot.mb_cache_sources``.
        """
        cache: MbReleaseCache = {}
        for album_id, source in snapshot.mb_cache_sources.items():
            if isinstance(source, DataHash):
                try:
                    raw = source.data()
                except OSError:
                    continue
                cache[album_id] = json.loads(gzip.decompress(raw).decode('utf-8'))
            elif source:
                cache[album_id] = source
        snapshot.data['mb_cache'] = cache
        return snapshot.data

    def _collect_mb_cache_sources(self, tagger: Any) -> dict[str, DataHash | dict[str, Any]]:
        """Collect MB release cache sources without decoding DataHash files."""
        sources: dict[str, DataHash | dict[str, Any]] = {}
        for album_id, album in getattr(tagger, 'albums', {}).items():
            dh = getattr(album, '_release_node_cache_datahash', None)
            if isinstance(dh, DataHash):
                sources[album_id] = dh
                continue
            # Fallback for live nodes still in memory or stub albums in tests
            node = getattr(album, '_release_node_cache', None) or getattr(album, '_release_node', None)
            if node:
                sources[album_id] = copy.deepcopy(node)
        return sources

    def _export_mb_cache(self, tagger: Any) -> MbReleaseCache:
        """Export MB release data for currently loaded albums."""
        sources = self._collect_mb_cache_sources(tagger)
        return self.materialize_snapshot(SessionExportSnapshot(data={}, mb_cache_sources=sources))['mb_cache']

    def _export_expanded_albums(self, tagger: Any) -> list[str]:
        """Export UI expansion state for albums in album view.

        Parameters
        ----------
        tagger : Any
            The Picard tagger instance.

        Returns
        -------
        list[str]
            List of album IDs whose items are expanded in the album view.
        """
        expanded: list[str] = []
        for album in tagger.albums.values():
            ui_item = getattr(album, 'ui_item', None)
            if ui_item is not None and ui_item.isExpanded():
                expanded.append(album.id)
        return expanded

    def _export_options(self, config: Any) -> dict[str, Any]:
        """Export configuration options.

        Parameters
        ----------
        config : Any
            The Picard configuration object.

        Returns
        -------
        dict[str, Any]
            Dictionary containing the relevant configuration options. Values
            preserve their original types (not forced to bool).
        """
        return {key: config.setting[key] for key in RESTORABLE_CONFIG_KEYS}

    def _export_file_item(self, file: Any) -> dict[str, Any]:
        """Export a single file item.

        Parameters
        ----------
        file : Any
            The file object to export.

        Returns
        -------
        dict[str, Any]
            Dictionary containing the file item data.
        """
        loc = self.location_detector.detect(file)
        entry = {
            'file_path': str(Path(file.filename)),
            'location': self._serialize_location(loc),
        }

        # Persist unsaved tag changes as deltas vs base metadata
        if not file.is_saved():
            parent = getattr(file, 'parent_item', None)
            base_md = None
            # If the file is under a track, diff against the track's scripted metadata (user-visible basis)
            if parent is not None and hasattr(parent, 'album'):
                base_md = getattr(parent, 'scripted_metadata', getattr(parent, 'metadata', None))
            # Otherwise, diff against the file's original on-disk metadata
            if base_md is None:
                base_md = getattr(file, 'orig_metadata', None)

            if base_md is not None:
                diff = file.metadata.diff(base_md)
                delta_tags = self._extract_metadata_overrides(diff)
                if delta_tags:
                    entry['metadata'] = {'tags': delta_tags}

        return entry

    def _serialize_location(self, location: SessionItemLocation) -> dict[str, Any]:
        """Serialize a location object to a dictionary.

        Parameters
        ----------
        location : SessionItemLocation
            The location object to serialize.

        Returns
        -------
        dict[str, Any]
            Dictionary containing the location data.
        """
        location_data = {
            'type': location.type,
            'album_id': location.album_id,
            'recording_id': location.recording_id,
            'cluster_title': location.cluster_title,
            'cluster_artist': location.cluster_artist,
        }.items()
        return {k: v for k, v in location_data if v is not None}

    @staticmethod
    def _extract_metadata_overrides(diff: Any) -> TagOverrideMap:
        """Extract metadata overrides from a diff object.

        Parameters
        ----------
        diff : Any
            The metadata diff object.

        Returns
        -------
        dict[str, list[Any]]
            Dictionary of metadata overrides with values converted to lists.
        """
        # An empty value list represents an explicit deletion in the session.
        changes = {tag: [] for tag in sorted(diff.deleted_tags)}
        changes.update(diff.rawitems())
        return {
            tag: MetadataHandler.as_list(values)
            for tag, values in changes.items()
            if tag not in EXCLUDED_OVERRIDE_TAGS and not tag.startswith(INTERNAL_TAG_PREFIX)
        }

    def _export_metadata_overrides(self, tagger: Any) -> MetadataOverridesResult:
        """Export metadata overrides for albums and tracks.

        Parameters
        ----------
        tagger : Any
            The Picard tagger instance.

        Returns
        -------
        MetadataOverridesResult
            Result containing album track overrides, album overrides, and unmatched albums.
        """
        album_overrides: AlbumTrackOverrides = {}
        album_meta_overrides: AlbumOverrides = {}
        unmatched_albums: UnmatchedAlbums = []

        # Get all album IDs that have files matched to them
        albums_with_files = set()
        for file in tagger.iter_all_files():
            if getattr(file, 'parent_item', None):
                if getattr(file.parent_item, 'album', None):
                    albums_with_files.add(file.parent_item.album.id)

        for album in tagger.albums.values():
            if isinstance(album, NatAlbum):
                continue

            # Check if this album has any files matched to it
            has_files = album.id in albums_with_files

            # Album-level diffs vs orig_metadata
            album_diff = album.metadata.diff(album.orig_metadata)
            album_tags = self._extract_metadata_overrides(album_diff)
            if album_tags:
                album_meta_overrides[album.id] = album_tags

            # Track-level overrides
            overrides_for_album: dict[str, TagOverrideMap] = {}
            for track in album.tracks:
                # The difference to scripted_metadata are user edits made in UI
                diff = track.metadata.diff(track.scripted_metadata)
                track_tags = self._extract_metadata_overrides(diff)
                if track_tags:
                    overrides_for_album[track.id] = track_tags

            if overrides_for_album:
                album_overrides[album.id] = overrides_for_album

            # If album has no files matched and no overrides, it's an unmatched album
            if not has_files and not album_tags and not overrides_for_album:
                unmatched_albums.append(album.id)

        return MetadataOverridesResult(
            album_track_overrides=album_overrides,
            album_overrides=album_meta_overrides,
            unmatched_albums=unmatched_albums,
        )
