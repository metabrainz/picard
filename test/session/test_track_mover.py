# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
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


"""Tests for track mover."""

from pathlib import Path
from unittest.mock import (
    Mock,
    patch,
)

from picard.album import Album
from picard.file import File
from picard.session.constants import SessionConstants
from picard.session.track_mover import TrackMover

import pytest


@pytest.fixture
def track_mover() -> TrackMover:
    """Provide a TrackMover instance."""
    tagger_mock = Mock()
    return TrackMover(tagger_mock)


@pytest.fixture
def mock_album() -> Mock:
    """Provide a mock album instance."""
    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.tracks = []
    return album_mock


def test_track_mover_move_files_to_tracks(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test moving files to tracks."""
    track_specs = [(Path("/test/file1.mp3"), "recording-123"), (Path("/test/file2.mp3"), "recording-456")]

    with patch("picard.session.track_mover.retry_until"):
        track_mover.move_files_to_tracks(mock_album, track_specs)

        mock_album.run_when_loaded.assert_called_once()


def test_track_mover_schedule_move(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test scheduling file moves."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    mock_track = Mock()
    mock_track.id = recording_id
    mock_album.tracks = [mock_track]

    file_mock = Mock(spec=File)
    file_mock.state = File.State.PENDING
    track_mover.tagger.files.get.return_value = file_mock

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        track_mover.move_files_to_tracks(mock_album, [(fpath, recording_id)])

        mock_retry_until.assert_called_once()


def test_track_mover_move_file_to_nat(track_mover: TrackMover) -> None:
    """Test moving file to NAT."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        track_mover.move_file_to_nat(fpath, recording_id)

        mock_retry_until.assert_called_once()


def test_track_mover_schedule_move_file_pending(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test scheduling move when file is in PENDING state."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file in PENDING state
    file_mock = Mock(spec=File)
    file_mock.state = File.State.PENDING
    track_mover.tagger.files.get.return_value = file_mock

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until"):
        track_mover.move_files_to_tracks(mock_album, [(fpath, recording_id)])

        # Should not attempt move when file is pending
        file_mock.move.assert_not_called()


def test_track_mover_schedule_move_file_not_found(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test scheduling move when file is not found."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock track present on album, file not found yet
    mock_track = Mock()
    mock_track.id = recording_id
    mock_album.tracks = [mock_track]
    track_mover.tagger.files.get.return_value = None

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        track_mover.move_files_to_tracks(mock_album, [(fpath, recording_id)])

        # Should schedule retry when track exists and file is not loaded yet
        mock_retry_until.assert_called_once()


def test_track_mover_schedule_move_track_not_found(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test scheduling move when track is not found."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file ready
    file_mock = Mock(spec=File)
    file_mock.state = 0  # Not PENDING
    track_mover.tagger.files.get.return_value = file_mock

    # Mock album with no matching track
    mock_album.tracks = []  # No tracks

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until"):
        track_mover.move_files_to_tracks(mock_album, [(fpath, recording_id)])

        # Should not attempt move when track is not found
        file_mock.move.assert_not_called()


def test_track_mover_schedule_move_success(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test successful file move to track."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file ready
    file_mock = Mock(spec=File)
    file_mock.state = 1  # Not PENDING (PENDING = 0)
    track_mover.tagger.files.get.return_value = file_mock

    # Mock track
    track_mock = Mock()
    track_mock.id = recording_id
    mock_album.tracks = [track_mock]

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        # Mock retry_until to call the action function immediately if condition is met
        def mock_retry_until_impl(condition_fn, action_fn, delay_ms):
            if condition_fn():
                action_fn()

        mock_retry_until.side_effect = mock_retry_until_impl

        track_mover.move_files_to_tracks(mock_album, [(fpath, recording_id)])

        # Should attempt move when both file and track are ready
        file_mock.move.assert_called_once_with(track_mock)


def test_track_mover_move_file_to_nat_file_pending(track_mover: TrackMover) -> None:
    """Test moving file to NAT when file is in PENDING state."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file in PENDING state
    file_mock = Mock(spec=File)
    file_mock.state = File.State.PENDING
    track_mover.tagger.files.get.return_value = file_mock

    with patch("picard.session.track_mover.retry_until"):
        track_mover.move_file_to_nat(fpath, recording_id)

        # Should not attempt NAT move when file is pending
        track_mover.tagger.move_file_to_nat.assert_not_called()


def test_track_mover_move_file_to_nat_file_not_found(track_mover: TrackMover) -> None:
    """Test moving file to NAT when file is not found."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file not found
    track_mover.tagger.files.get.return_value = None

    with patch("picard.session.track_mover.retry_until"):
        track_mover.move_file_to_nat(fpath, recording_id)

        # Should not attempt NAT move when file is not found
        track_mover.tagger.move_file_to_nat.assert_not_called()


def test_track_mover_move_file_to_nat_success(track_mover: TrackMover) -> None:
    """Test successful file move to NAT."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file ready
    file_mock = Mock(spec=File)
    file_mock.state = 1  # Not PENDING (PENDING = 0)
    track_mover.tagger.files.get.return_value = file_mock

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        # Mock retry_until to call the action function immediately if condition is met
        def mock_retry_until_impl(condition_fn, action_fn, delay_ms):
            if condition_fn():
                action_fn()

        mock_retry_until.side_effect = mock_retry_until_impl

        track_mover.move_file_to_nat(fpath, recording_id)

        # Should attempt NAT move when file is ready
        track_mover.tagger.move_file_to_nat.assert_called_once_with(file_mock, recording_id)


def test_track_mover_move_files_to_tracks_empty_list(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test moving files to tracks with empty list."""
    track_mover.move_files_to_tracks(mock_album, [])

    mock_album.run_when_loaded.assert_called_once()


def test_track_mover_move_files_to_tracks_multiple_files(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test moving multiple files to tracks."""
    track_specs = [
        (Path("/test/file1.mp3"), "recording-123"),
        (Path("/test/file2.mp3"), "recording-456"),
        (Path("/test/file3.mp3"), "recording-789"),
    ]

    mock_album.tracks = [Mock(id=rid) for _fp, rid in track_specs]
    pending_file = Mock(spec=File)
    pending_file.state = File.State.PENDING
    track_mover.tagger.files.get.return_value = pending_file

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        track_mover.move_files_to_tracks(mock_album, track_specs)

        # Should schedule a single album-scoped retry loop for all files
        mock_retry_until.assert_called_once()


def test_track_mover_initialization() -> None:
    """Test TrackMover initialization."""
    tagger_mock = Mock()
    mover = TrackMover(tagger_mock)

    assert mover.tagger == tagger_mock


def test_track_mover_retry_until_condition_check(track_mover: TrackMover, mock_album: Mock) -> None:
    """Test that retry_until is called with correct condition function."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file pending initially so retry loop is scheduled
    file_mock = Mock(spec=File)
    file_mock.state = File.State.PENDING
    track_mover.tagger.files.get.return_value = file_mock

    # Mock track
    track_mock = Mock()
    track_mock.id = recording_id
    mock_album.tracks = [track_mock]

    # Mock the run_when_loaded to call the callback immediately
    def run_callback(callback):
        callback()

    mock_album.run_when_loaded.side_effect = run_callback

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        track_mover.move_files_to_tracks(mock_album, [(fpath, recording_id)])

        # Verify retry_until was called with correct parameters
        mock_retry_until.assert_called_once()
        call_args = mock_retry_until.call_args

        # Check that condition function returns True once file is ready
        file_mock.state = File.State.NORMAL
        condition_fn = call_args[1]['condition_fn']
        assert condition_fn() is True
        file_mock.move.assert_called_once_with(track_mock)

        # Check that action function is provided
        action_fn = call_args[1]['action_fn']
        assert callable(action_fn)

        # Check delay parameter
        assert call_args[1]['delay_ms'] == SessionConstants.FAST_RETRY_DELAY_MS


def test_track_mover_retry_until_condition_check_nat(track_mover: TrackMover) -> None:
    """Test that retry_until is called with correct condition function for NAT moves."""
    fpath = Path("/test/file.mp3")
    recording_id = "recording-123"

    # Mock file ready
    file_mock = Mock(spec=File)
    file_mock.state = 1  # Not PENDING (PENDING = 0)
    track_mover.tagger.files.get.return_value = file_mock

    with patch("picard.session.track_mover.retry_until") as mock_retry_until:
        track_mover.move_file_to_nat(fpath, recording_id)

        # Verify retry_until was called with correct parameters
        mock_retry_until.assert_called_once()
        call_args = mock_retry_until.call_args

        # Check that condition function returns True when file is ready
        condition_fn = call_args[1]['condition_fn']
        assert condition_fn() is True

        # Check that action function is provided
        action_fn = call_args[1]['action_fn']
        assert callable(action_fn)

        # Check delay parameter
        assert call_args[1]['delay_ms'] == SessionConstants.DEFAULT_RETRY_DELAY_MS


def test_track_mover_moves_ready_files_and_keeps_pending(track_mover: TrackMover, mock_album: Mock) -> None:
    """Ready files move immediately while pending files stay queued on the single timer."""
    track1 = Mock()
    track1.id = "rec-1"
    track2 = Mock()
    track2.id = "rec-2"
    mock_album.tracks = [track1, track2]
    mock_album.run_when_loaded.side_effect = lambda cb: cb()

    file_ready = Mock(spec=File)
    file_ready.state = File.State.NORMAL
    file_pending = Mock(spec=File)
    file_pending.state = File.State.PENDING

    path1 = Path("/test/f1.mp3")
    path2 = Path("/test/f2.mp3")
    files = {str(path1): file_ready, str(path2): file_pending}
    track_mover.tagger.files.get.side_effect = files.get

    captured = {}

    def fake_retry_until(condition_fn, action_fn, delay_ms, max_attempts=None):
        captured['condition_fn'] = condition_fn
        captured['action_fn'] = action_fn
        captured['delay_ms'] = delay_ms
        captured['max_attempts'] = max_attempts
        # First pass drains ready files
        assert condition_fn() is False

    with patch("picard.session.track_mover.retry_until", side_effect=fake_retry_until) as mock_retry:
        track_mover.move_files_to_tracks(
            mock_album,
            [(path1, "rec-1"), (path2, "rec-2")],
        )

    mock_retry.assert_called_once()
    file_ready.move.assert_called_once_with(track1)
    file_pending.move.assert_not_called()

    # Now mark the second file ready and run the condition again
    file_pending.state = File.State.NORMAL
    assert captured['condition_fn']() is True
    file_pending.move.assert_called_once_with(track2)


def test_track_mover_drops_missing_track_and_errored_or_removed_files(
    track_mover: TrackMover, mock_album: Mock
) -> None:
    """Unresolvable track IDs and ERROR/REMOVED files must stop retrying immediately."""
    track1 = Mock()
    track1.id = "rec-1"
    mock_album.tracks = [track1]
    mock_album.run_when_loaded.side_effect = lambda cb: cb()

    error_file = Mock(spec=File)
    error_file.state = File.State.ERROR
    removed_file = Mock(spec=File)
    removed_file.state = File.State.REMOVED
    normal_file = Mock(spec=File)
    normal_file.state = File.State.NORMAL

    err_path = Path("/test/err.mp3")
    rm_path = Path("/test/rm.mp3")
    no_track_path = Path("/test/no_track.mp3")
    files = {
        str(err_path): error_file,
        str(rm_path): removed_file,
        str(no_track_path): normal_file,
    }
    track_mover.tagger.files.get.side_effect = files.get

    with patch("picard.session.track_mover.retry_until", side_effect=lambda *a, **kw: None) as mock_retry:
        track_mover.move_files_to_tracks(
            mock_album,
            [
                (err_path, "rec-1"),
                (rm_path, "rec-1"),
                (no_track_path, "missing-rec"),
            ],
        )

    # First synchronous attempt drains everything immediately without scheduling a timer
    mock_retry.assert_called_once()
    condition_fn = mock_retry.call_args.kwargs['condition_fn']
    assert condition_fn() is True
    error_file.move.assert_not_called()
    removed_file.move.assert_not_called()
    normal_file.move.assert_not_called()


def test_track_mover_move_file_to_nat_stops_on_error_or_removed(track_mover: TrackMover) -> None:
    """NAT move must not poll forever if file errored or was removed."""
    error_file = Mock(spec=File)
    error_file.state = File.State.ERROR
    track_mover.tagger.files.get.return_value = error_file

    def fake_retry_until(condition_fn, action_fn, delay_ms, max_attempts=None):
        assert condition_fn() is True
        action_fn()

    with patch("picard.session.track_mover.retry_until", side_effect=fake_retry_until):
        track_mover.move_file_to_nat(Path("/test/err.mp3"), "rec-1")

    track_mover.tagger.move_file_to_nat.assert_not_called()


def test_track_mover_refreshes_track_mapping_when_album_updates(track_mover: TrackMover, mock_album: Mock) -> None:
    """Pending files must move to the current Track object after album.tracks is refreshed."""
    old_track = Mock()
    old_track.id = "rec-1"
    new_track = Mock()
    new_track.id = "rec-1"
    mock_album.tracks = [old_track]
    mock_album.run_when_loaded.side_effect = lambda cb: cb()

    file_pending = Mock(spec=File)
    file_pending.state = File.State.PENDING
    fpath = Path("/test/f1.mp3")
    files = {str(fpath): file_pending}
    track_mover.tagger.files.get.side_effect = files.get

    captured = {}

    def fake_retry_until(condition_fn, action_fn, delay_ms, max_attempts=None):
        captured['condition_fn'] = condition_fn
        assert condition_fn() is False

    with patch("picard.session.track_mover.retry_until", side_effect=fake_retry_until):
        track_mover.move_files_to_tracks(mock_album, [(fpath, "rec-1")])

    # Simulate an album refresh replacing Track instances
    mock_album.tracks = [new_track]
    file_pending.state = File.State.NORMAL
    assert captured['condition_fn']() is True
    file_pending.move.assert_called_once_with(new_track)
