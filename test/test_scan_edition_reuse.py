from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from picard.file import File


def _make_file_lookup_harness(loaded_albums, albums_by_id, move_to_track_mock):
    file_obj = File.__new__(File)
    file_obj._state = File.State.NORMAL
    file_obj.filename = "song.flac"
    file_obj.metadata = {}
    file_obj.clear_pending = MagicMock()
    file_obj._match_to_track = MagicMock(return_value=(("rec-1", "rg-1", "rel-b", "acoustid-1", None), None))

    releasegroup = SimpleNamespace(loaded_albums=set(loaded_albums))
    wks = SimpleNamespace(
        albums=albums_by_id,
        get_release_group_by_id=MagicMock(return_value=releasegroup),
        move_file_to_track=move_to_track_mock,
    )
    acoustid_manager = MagicMock()
    return file_obj, releasegroup, wks, acoustid_manager


def test_scan_reuses_loaded_edition_with_matching_recording():
    album_a = SimpleNamespace(loaded=True, tracks=[SimpleNamespace(id="rec-1")])
    move_to_track = MagicMock()
    file_obj, releasegroup, wks, acoustid_manager = _make_file_lookup_harness(
        loaded_albums={"rel-a"},
        albums_by_id={"rel-a": album_a},
        move_to_track_mock=move_to_track,
    )
    document = {"recordings": [object()]}

    with (
        patch("picard.file.workspace", return_value=wks),
        patch("picard.file.services", return_value=SimpleNamespace(acoustid_manager=acoustid_manager)),
        patch("picard.file.notifier", return_value=SimpleNamespace(status_message=MagicMock())),
        patch("picard.file.get_config", return_value=SimpleNamespace(setting={})),
    ):
        file_obj._lookup_finished(File.LookupType.ACOUSTID, document, None, None)

    move_to_track.assert_called_once_with(file_obj, "rel-a", "rec-1")
    assert "rel-a" in releasegroup.loaded_albums
    assert "rel-b" not in releasegroup.loaded_albums


def test_scan_falls_back_to_candidate_release_when_loaded_album_lacks_recording():
    album_a = SimpleNamespace(loaded=True, tracks=[SimpleNamespace(id="rec-other")])
    move_to_track = MagicMock()
    file_obj, releasegroup, wks, acoustid_manager = _make_file_lookup_harness(
        loaded_albums={"rel-a"},
        albums_by_id={"rel-a": album_a},
        move_to_track_mock=move_to_track,
    )
    document = {"recordings": [object()]}

    with (
        patch("picard.file.workspace", return_value=wks),
        patch("picard.file.services", return_value=SimpleNamespace(acoustid_manager=acoustid_manager)),
        patch("picard.file.notifier", return_value=SimpleNamespace(status_message=MagicMock())),
        patch("picard.file.get_config", return_value=SimpleNamespace(setting={})),
    ):
        file_obj._lookup_finished(File.LookupType.ACOUSTID, document, None, None)

    move_to_track.assert_called_once_with(file_obj, "rel-b", "rec-1")
    assert "rel-b" in releasegroup.loaded_albums
