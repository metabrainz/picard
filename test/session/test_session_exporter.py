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


"""Tests for session exporter."""

import gzip
import json
from pathlib import Path
from unittest.mock import (
    Mock,
    patch,
)

from picard.album import (
    Album,
    NatAlbum,
)
import picard.config as picard_config
from picard.file import File
from picard.metadata import Metadata
from picard.session.constants import SessionConstants
from picard.session.metadata_handler import MetadataHandler
from picard.session.session_data import SessionItemLocation
from picard.session.session_exporter import SessionExporter
from picard.session.session_loader import (
    ItemGrouper,
    OverrideApplicator,
)
from picard.util.datahash import DataHash

import pytest


@pytest.fixture
def session_exporter() -> SessionExporter:
    """Provide a SessionExporter instance."""
    return SessionExporter()


@pytest.fixture
def mock_tagger() -> Mock:
    """Provide a mock tagger instance."""
    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {}
    return tagger_mock


def test_session_exporter_export_session_empty(
    session_exporter: SessionExporter, mock_tagger: Mock, cfg_options
) -> None:
    """Test exporting an empty session."""
    data = session_exporter.export_session(mock_tagger)

    assert data['version'] == SessionConstants.SESSION_FORMAT_VERSION
    assert data['options'] == {
        'rename_files': False,
        'move_files': False,
        'enable_tag_saving': False,
    }
    assert data['items'] == []
    assert data['album_track_overrides'] == {}
    assert data['album_overrides'] == {}
    assert data['unmatched_albums'] == []
    assert data['expanded_albums'] == []


def test_session_exporter_export_file_item_saved(session_exporter: SessionExporter, cfg_options) -> None:
    """Test exporting a saved file item."""

    file_mock = Mock()
    file_mock.filename = str(Path("/test/file.mp3"))
    file_mock.is_saved.return_value = True
    file_mock.parent_item = None

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = [file_mock]
    tagger_mock.albums = {}

    with patch.object(session_exporter.location_detector, "detect") as mock_detect:
        mock_detect.return_value = SessionItemLocation(type="unclustered")
        data = session_exporter.export_session(tagger_mock)

    assert len(data['items']) == 1
    item = data['items'][0]
    assert item['file_path'] == str(Path("/test/file.mp3"))
    assert "metadata" not in item


def test_session_exporter_export_file_item_unsaved(session_exporter: SessionExporter, cfg_options) -> None:
    """Test exporting an unsaved file item with metadata (delta vs orig_metadata)."""

    file_mock = Mock()
    file_mock.filename = str(Path("/test/file.mp3"))
    file_mock.is_saved.return_value = False
    file_mock.parent_item = None
    file_mock.metadata = Metadata()
    file_mock.metadata['title'] = "Test Song"
    # Provide an original metadata baseline so exporter can compute a delta
    file_mock.orig_metadata = Metadata()

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = [file_mock]
    tagger_mock.albums = {}

    with patch.object(session_exporter.location_detector, "detect") as mock_detect:
        mock_detect.return_value = SessionItemLocation(type="unclustered")
        data = session_exporter.export_session(tagger_mock)

    assert len(data['items']) == 1
    item = data['items'][0]
    assert item['file_path'] == str(Path("/test/file.mp3"))
    assert "metadata" in item
    assert item['metadata']['tags']['title'] == ["Test Song"]


@pytest.mark.parametrize('edit_title', [False, True])
def test_file_tag_deletion_round_trip(session_exporter, tmp_path, edit_title, monkeypatch):
    monkeypatch.setattr(File, 'tagger', Mock(), raising=False)
    path = tmp_path / 'song.mp3'
    file = File(str(path))
    file.orig_metadata.update({'title': 'Song', 'composer': 'Original composer'})
    file.metadata.copy(file.orig_metadata)
    file.state = File.State.NORMAL
    del file.metadata['composer']
    if edit_title:
        file.metadata['title'] = 'Edited title'
    file.update()

    item = session_exporter._export_file_item(file)
    changes = ItemGrouper().extract_metadata([item])
    file.metadata.copy(file.orig_metadata)
    file.update()
    MetadataHandler.apply_tag_deltas_if_any(Mock(files={str(path): file}), changes)

    assert 'composer' not in file.metadata
    assert 'composer' in file.metadata.deleted_tags
    assert file.metadata['title'] == ('Edited title' if edit_title else 'Song')
    assert file.state == File.State.CHANGED


@pytest.mark.parametrize('edit_title', [False, True])
@pytest.mark.parametrize('tag', ['length', '~internal'])
def test_file_excluded_tag_deletion_ignored(session_exporter, tmp_path, tag, edit_title, monkeypatch):
    """Deleting an excluded or internal tag on a file must not be exported."""
    monkeypatch.setattr(File, 'tagger', Mock(), raising=False)
    file = File(str(tmp_path / 'song.mp3'))
    file.orig_metadata.update({'title': 'Song', tag: 'value'})
    file.metadata.copy(file.orig_metadata)
    file.state = File.State.NORMAL
    del file.metadata[tag]
    if edit_title:
        file.metadata['title'] = 'Edited title'
    file.update()
    assert tag in file.metadata.deleted_tags

    item = session_exporter._export_file_item(file)

    if edit_title:
        assert item['metadata'] == {'tags': {'title': ['Edited title']}}
    else:
        assert 'metadata' not in item


def test_session_exporter_export_ui_state(session_exporter: SessionExporter, cfg_options) -> None:
    """Test exporting UI expansion state."""

    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.tracks = []
    ui_item_mock = Mock()
    ui_item_mock.isExpanded.return_value = True
    album_mock.ui_item = ui_item_mock

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-123': album_mock}

    data = session_exporter.export_session(tagger_mock)

    assert data['expanded_albums'] == ["album-123"]


def test_session_exporter_export_ui_state_no_ui_item(session_exporter: SessionExporter, cfg_options) -> None:
    """Test exporting UI state when album has no UI item."""

    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.tracks = []
    album_mock.ui_item = None

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-123': album_mock}

    data = session_exporter.export_session(tagger_mock)

    assert data['expanded_albums'] == []


def test_session_exporter_export_metadata_overrides(session_exporter: SessionExporter, cfg_options) -> None:
    """Test exporting metadata overrides."""

    # Create album with overrides
    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.metadata['albumartist'] = "New Artist"
    album_mock.orig_metadata['albumartist'] = "Old Artist"

    # Create track with overrides
    track_mock = Mock()
    track_mock.id = "track-456"
    track_mock.metadata = Metadata()
    track_mock.scripted_metadata = Metadata()
    track_mock.metadata['title'] = "New Title"
    track_mock.scripted_metadata['title'] = "Old Title"
    album_mock.tracks = [track_mock]

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-123': album_mock}

    data = session_exporter.export_session(tagger_mock)

    assert "album-123" in data['album_overrides']
    assert data['album_overrides']['album-123']['albumartist'] == ["New Artist"]
    assert "album-123" in data['album_track_overrides']
    assert data['album_track_overrides']['album-123']['track-456']['title'] == ["New Title"]


@pytest.mark.parametrize('level', ['album', 'track'])
@pytest.mark.parametrize('edit_title', [False, True])
def test_override_deletion_round_trip(session_exporter, mock_tagger, cfg_options, level, edit_title):
    track = Mock(id='track-1', metadata=Metadata(), scripted_metadata=Metadata())
    album = Mock(spec=Album)
    album.id = 'album-1'
    album.metadata = Metadata()
    album.orig_metadata = Metadata()
    album.tracks = [track]
    album.run_when_loaded.side_effect = lambda callback: callback()
    mock_tagger.albums = {album.id: album}

    item, original = (album, album.orig_metadata) if level == 'album' else (track, track.scripted_metadata)
    original.update({'composer': 'Original composer', 'title': 'Original title'})
    item.metadata.copy(original)
    item.metadata['composer'] = []
    if edit_title:
        item.metadata['title'] = 'Edited title'

    data = session_exporter.export_session(mock_tagger)
    assert data['unmatched_albums'] == []

    # The reloaded metadata may already lack Composer. Its deletion must still be recorded.
    item.metadata = Metadata({'title': 'Original title'})
    OverrideApplicator(Mock(loaded_albums=mock_tagger.albums)).apply(data, {})
    assert 'composer' not in item.metadata
    assert 'composer' in item.metadata.deleted_tags
    assert item.metadata['title'] == ('Edited title' if edit_title else 'Original title')


@pytest.mark.parametrize('level', ['album', 'track'])
@pytest.mark.parametrize('tag', ['length', '~internal'])
def test_session_exporter_export_excluded_tag_deletion_ignored(
    session_exporter: SessionExporter, cfg_options, level: str, tag: str
) -> None:
    """Deleting an excluded or internal tag must not be exported as an override."""
    track = Mock(id='track-1', metadata=Metadata(), scripted_metadata=Metadata())
    album = Mock(spec=Album)
    album.id = 'album-1'
    album.metadata = Metadata()
    album.orig_metadata = Metadata()
    album.tracks = [track]

    item, original = (album, album.orig_metadata) if level == 'album' else (track, track.scripted_metadata)
    original[tag] = 'value'
    item.metadata.copy(original)
    del item.metadata[tag]
    assert tag in item.metadata.deleted_tags

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {album.id: album}

    data = session_exporter.export_session(tagger_mock)

    assert data['album_overrides'] == {}
    assert data['album_track_overrides'] == {}
    assert data['unmatched_albums'] == [album.id]


def test_session_exporter_export_unmatched_albums(session_exporter: SessionExporter, cfg_options) -> None:
    """Test exporting unmatched albums."""

    # Create album with no files and no overrides
    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.tracks = []

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-123': album_mock}

    data = session_exporter.export_session(tagger_mock)

    assert data['unmatched_albums'] == ["album-123"]


def test_session_exporter_export_skips_nat_albums(session_exporter: SessionExporter, cfg_options) -> None:
    """Test that NAT albums are skipped in metadata overrides export."""

    # Create NAT album
    nat_album_mock = Mock(spec=NatAlbum)
    nat_album_mock.id = "nat-album-123"

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'nat-album-123': nat_album_mock}

    data = session_exporter.export_session(tagger_mock)

    assert data['album_overrides'] == {}
    assert data['album_track_overrides'] == {}
    assert data['unmatched_albums'] == []


def test_session_exporter_export_albums_with_files(session_exporter: SessionExporter, cfg_options) -> None:
    """Test that albums with files are not included in unmatched_albums."""

    # Create album
    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.tracks = []

    # Create file with parent item pointing to album
    file_mock = Mock()
    file_mock.filename = str(Path("/test/file.mp3"))
    file_mock.is_saved.return_value = True
    parent_item_mock = Mock()
    parent_item_mock.album = album_mock
    file_mock.parent_item = parent_item_mock

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = [file_mock]
    tagger_mock.albums = {'album-123': album_mock}

    with patch.object(session_exporter.location_detector, "detect") as mock_detect:
        mock_detect.return_value = SessionItemLocation(type="track", album_id="album-123")
        data = session_exporter.export_session(tagger_mock)

    assert data['unmatched_albums'] == []


def test_session_exporter_serialize_location() -> None:
    """Test location serialization."""
    exporter = SessionExporter()

    location = SessionItemLocation(
        type="track",
        album_id="album-123",
        recording_id="recording-456",
        cluster_title=None,
        cluster_artist=None,
    )

    serialized = exporter._serialize_location(location)

    assert serialized == {
        'type': "track",
        'album_id': "album-123",
        'recording_id': "recording-456",
    }


def test_session_exporter_serialize_location_with_none_values() -> None:
    """Test location serialization with None values."""
    exporter = SessionExporter()

    location = SessionItemLocation(
        type="unclustered",
        album_id=None,
        recording_id=None,
        cluster_title=None,
        cluster_artist=None,
    )

    serialized = exporter._serialize_location(location)

    assert serialized == {'type': "unclustered"}


def test_session_exporter_serialize_location_with_cluster_info() -> None:
    """Test location serialization with cluster information."""
    exporter = SessionExporter()

    location = SessionItemLocation(
        type="cluster",
        album_id=None,
        recording_id=None,
        cluster_title="Test Album",
        cluster_artist="Test Artist",
    )

    serialized = exporter._serialize_location(location)

    assert serialized == {
        'type': "cluster",
        'cluster_title': "Test Album",
        'cluster_artist': "Test Artist",
    }


def test_session_exporter_export_options() -> None:
    """Test exporting configuration options."""
    exporter = SessionExporter()

    config_mock = Mock()
    config_mock.setting = {
        'rename_files': True,
        'move_files': False,
        'enable_tag_saving': True,
    }

    options = exporter._export_options(config_mock)

    assert options == {
        'rename_files': True,
        'move_files': False,
        'enable_tag_saving': True,
    }


def test_session_exporter_export_options_with_falsy_values() -> None:
    """Test exporting configuration options with falsy values."""
    exporter = SessionExporter()

    config_mock = Mock()
    config_mock.setting = {
        'rename_files': 0,
        'move_files': "",
        'enable_tag_saving': None,
    }

    options = exporter._export_options(config_mock)

    assert options == {
        'rename_files': 0,
        'move_files': "",
        'enable_tag_saving': None,
    }


def test_session_exporter_export_metadata_overrides_excludes_length(
    session_exporter: SessionExporter, cfg_options
) -> None:
    """Test that length tags are excluded from metadata overrides."""

    # Create album with length override
    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.metadata['length'] = "300000"
    album_mock.orig_metadata['length'] = "250000"
    album_mock.metadata['albumartist'] = "New Artist"
    album_mock.orig_metadata['albumartist'] = "Old Artist"
    album_mock.tracks = []

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-123': album_mock}

    data = session_exporter.export_session(tagger_mock)

    # Only the real edit is exported, length is excluded
    assert data['album_overrides'] == {'album-123': {'albumartist': ["New Artist"]}}


def test_session_exporter_export_metadata_overrides_excludes_internal_tags(
    session_exporter: SessionExporter, cfg_options
) -> None:
    """Test that internal tags are excluded from metadata overrides."""

    # Create track with internal tag override
    track_mock = Mock()
    track_mock.id = "track-456"
    track_mock.metadata = Metadata()
    track_mock.scripted_metadata = Metadata()
    track_mock.metadata['~internal'] = "new_value"
    track_mock.scripted_metadata['~internal'] = "old_value"

    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.metadata = Metadata()
    album_mock.orig_metadata = Metadata()
    album_mock.tracks = [track_mock]

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-123': album_mock}

    data = session_exporter.export_session(tagger_mock)

    assert data['album_track_overrides'] == {}
    assert data['unmatched_albums'] == [album_mock.id]


def test_collect_export_snapshot_defers_datahash_and_is_idempotent(
    session_exporter: SessionExporter, cfg_options
) -> None:
    """collect_export_snapshot keeps DataHash refs; materialize_snapshot doesn't mutate them."""
    picard_config.get_config().setting['session_include_mb_data'] = True
    release_node = {'id': 'album-dh', 'title': 'Cached'}
    blob = gzip.compress(json.dumps(release_node).encode('utf-8'))
    dh = Mock(spec=DataHash)
    dh.data.return_value = blob

    album = Mock(spec=Album)
    album.id = 'album-dh'
    album.metadata = Metadata()
    album.orig_metadata = Metadata()
    album.tracks = []
    album.ui_item = None
    album._release_node_cache_datahash = dh

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-dh': album}

    snapshot = session_exporter.collect_export_snapshot(tagger_mock)
    dh.data.assert_not_called()
    assert snapshot.mb_cache_sources == {'album-dh': dh}

    first = SessionExporter.materialize_snapshot(snapshot)
    second = SessionExporter.materialize_snapshot(snapshot)
    assert first['mb_cache'] == {'album-dh': release_node}
    assert second['mb_cache'] == {'album-dh': release_node}
    assert snapshot.mb_cache_sources == {'album-dh': dh}


def test_collect_export_snapshot_deepcopies_live_node(session_exporter: SessionExporter, cfg_options) -> None:
    """Live _release_node fallback is deep-copied so main-thread edits don't race."""
    picard_config.get_config().setting['session_include_mb_data'] = True
    live_node = {'id': 'album-live', 'media': [{'tracks': [{'title': 'A'}]}]}
    album = Mock(spec=Album)
    album.id = 'album-live'
    album.metadata = Metadata()
    album.orig_metadata = Metadata()
    album.tracks = []
    album.ui_item = None
    album._release_node_cache_datahash = None
    album._release_node_cache = None
    album._release_node = live_node

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-live': album}

    snapshot = session_exporter.collect_export_snapshot(tagger_mock)
    live_node['media'][0]['tracks'][0]['title'] = 'Mutated'

    data = SessionExporter.materialize_snapshot(snapshot)
    assert data['mb_cache']['album-live']['media'][0]['tracks'][0]['title'] == 'A'


def test_materialize_snapshot_skips_unreadable_datahash(session_exporter: SessionExporter, cfg_options) -> None:
    """Unreadable DataHash backing files are skipped cleanly."""
    picard_config.get_config().setting['session_include_mb_data'] = True
    dh = Mock(spec=DataHash)
    dh.data.side_effect = OSError("missing temp file")
    album = Mock(spec=Album)
    album.id = 'album-gone'
    album.metadata = Metadata()
    album.orig_metadata = Metadata()
    album.tracks = []
    album.ui_item = None
    album._release_node_cache_datahash = dh

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = []
    tagger_mock.albums = {'album-gone': album}

    snapshot = session_exporter.collect_export_snapshot(tagger_mock)
    data = SessionExporter.materialize_snapshot(snapshot)

    assert data['mb_cache'] == {}


def test_collect_export_snapshot_isolates_live_metadata_mutations(
    session_exporter: SessionExporter, cfg_options
) -> None:
    """Mutating live file/album/track metadata after snapshot does not affect materialized data."""
    file_mock = Mock(spec=File)
    file_mock.filename = "/test/song.mp3"
    file_mock.is_saved.return_value = False
    file_mock.parent_item = None
    file_mock.orig_metadata = Metadata({'title': 'Orig'})
    file_mock.metadata = Metadata({'title': 'Edited', 'artist': ['A1', 'A2']})

    track_mock = Mock()
    track_mock.id = 'track-1'
    track_mock.scripted_metadata = Metadata({'title': 'Scripted'})
    track_mock.metadata = Metadata({'title': 'Track Edit', 'genre': ['Rock']})

    album_mock = Mock(spec=Album)
    album_mock.id = 'album-1'
    album_mock.orig_metadata = Metadata({'albumartist': 'Old'})
    album_mock.metadata = Metadata({'albumartist': 'New', 'comment': ['Keep']})
    album_mock.tracks = [track_mock]
    album_mock.ui_item = None
    album_mock._release_node_cache_datahash = None
    album_mock._release_node_cache = None
    album_mock._release_node = None

    tagger_mock = Mock()
    tagger_mock.iter_all_files.return_value = [file_mock]
    tagger_mock.albums = {'album-1': album_mock}
    tagger_mock.unclustered_files.files = [file_mock]
    tagger_mock.clusters = []

    snapshot = session_exporter.collect_export_snapshot(tagger_mock)

    # Mutate every live Metadata dict and underlying value list in place after snapshotting.
    dict(file_mock.metadata.rawitems())['artist'].append('InPlace')
    file_mock.metadata['extra'] = 'Added'
    dict(track_mock.metadata.rawitems())['genre'].append('Jazz')
    track_mock.metadata['new_tag'] = 'X'
    dict(album_mock.metadata.rawitems())['comment'].append('Changed')
    album_mock.metadata['extra_album'] = 'Y'

    # Also verify no live list object is shared between snapshot and Metadata internals.
    data = SessionExporter.materialize_snapshot(snapshot)
    assert data['items'][0]['metadata']['tags']['artist'] == ['A1', 'A2']
    assert 'extra' not in data['items'][0]['metadata']['tags']
    assert data['album_track_overrides']['album-1']['track-1']['genre'] == ['Rock']
    assert 'new_tag' not in data['album_track_overrides']['album-1']['track-1']
    assert data['album_overrides']['album-1']['comment'] == ['Keep']
    assert 'extra_album' not in data['album_overrides']['album-1']
