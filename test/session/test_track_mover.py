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

from collections import deque
from pathlib import Path
from unittest.mock import Mock

from picard.album import Album
from picard.file import File
from picard.session.constants import SessionConstants
from picard.session.track_mover import TrackMover

import pytest


@pytest.fixture
def track_mover() -> TrackMover:
    """Provide a TrackMover instance."""
    tagger_mock = Mock()
    tagger_mock.files = {}
    return TrackMover(tagger_mock)


@pytest.fixture
def mock_album() -> Mock:
    """Provide a mock album instance with immediate run_when_loaded."""
    album_mock = Mock(spec=Album)
    album_mock.id = "album-123"
    album_mock.tracks = []
    album_mock.run_when_loaded.side_effect = lambda callback: callback()
    return album_mock


def _make_file(state: File.State = File.State.NORMAL) -> Mock:
    file_mock = Mock(spec=File)
    file_mock.state = state
    return file_mock


def _make_track(recording_id: str) -> Mock:
    track_mock = Mock()
    track_mock.id = recording_id
    return track_mock


def test_track_mover_initialization() -> None:
    """Test TrackMover initialization."""
    tagger_mock = Mock()
    mover = TrackMover(tagger_mock)

    assert mover.tagger == tagger_mock


def test_track_mover_move_files_to_tracks_empty_list(track_mover: TrackMover, mock_album: Mock) -> None:
    """Empty track_specs registers callback without scheduling a timer."""
    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_files_to_tracks(mock_album, [])

        mock_album.run_when_loaded.assert_called_once()
        mock_single_shot.assert_not_called()


def test_track_mover_moves_ready_files_immediately(track_mover: TrackMover, mock_album: Mock) -> None:
    """Files already ready when the album loads are moved synchronously without timers."""
    fpath1 = Path("/test/file1.mp3")
    fpath2 = Path("/test/file2.mp3")
    file1 = _make_file(File.State.NORMAL)
    file2 = _make_file(File.State.CHANGED)
    track1 = _make_track("recording-1")
    track2 = _make_track("recording-2")
    track_mover.tagger.files = {str(fpath1): file1, str(fpath2): file2}
    mock_album.tracks = [track1, track2]

    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_files_to_tracks(mock_album, [(fpath1, "recording-1"), (fpath2, "recording-2")])

        file1.move.assert_called_once_with(track1)
        file2.move.assert_called_once_with(track2)
        mock_single_shot.assert_not_called()


def test_track_mover_uses_single_retry_timer_per_album(track_mover: TrackMover, mock_album: Mock) -> None:
    """Multiple pending files on an album share one retry timer instead of one per file."""
    track_specs = [
        (Path("/test/file1.mp3"), "recording-1"),
        (Path("/test/file2.mp3"), "recording-2"),
        (Path("/test/file3.mp3"), "recording-3"),
    ]
    mock_album.tracks = [_make_track(rid) for _fp, rid in track_specs]
    track_mover.tagger.files = {str(fp): _make_file(File.State.PENDING) for fp, _rid in track_specs}

    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_files_to_tracks(mock_album, track_specs)

        mock_single_shot.assert_called_once()
        assert mock_single_shot.call_args.args[0] == SessionConstants.FAST_RETRY_DELAY_MS


def test_track_mover_drains_across_ticks_and_rebuilds_track_map(track_mover: TrackMover, mock_album: Mock) -> None:
    """Pending files drain over retries and pick up refreshed album tracks on later ticks."""
    fpath1 = Path("/test/file1.mp3")
    fpath2 = Path("/test/file2.mp3")
    file1 = _make_file(File.State.NORMAL)
    file2 = _make_file(File.State.PENDING)
    track1 = _make_track("recording-1")
    track2_old = _make_track("recording-2")
    track2_new = _make_track("recording-2")
    track_mover.tagger.files = {str(fpath1): file1, str(fpath2): file2}
    mock_album.tracks = [track1, track2_old]

    scheduled = []

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", lambda delay, cb: scheduled.append((delay, cb)))

        track_mover.move_files_to_tracks(mock_album, [(fpath1, "recording-1"), (fpath2, "recording-2")])

        # First file moved synchronously; second waits on one scheduled retry.
        file1.move.assert_called_once_with(track1)
        file2.move.assert_not_called()
        assert len(scheduled) == 1
        assert scheduled[0][0] == SessionConstants.FAST_RETRY_DELAY_MS

        # Refresh track object and mark file2 ready before running the retry callback.
        mock_album.tracks = [track1, track2_new]
        file2.state = File.State.NORMAL
        _delay, retry_cb = scheduled.pop()
        retry_cb()

        file2.move.assert_called_once_with(track2_new)
        assert scheduled == []


@pytest.mark.parametrize("terminal_state", [File.State.ERROR, File.State.REMOVED])
def test_track_mover_drops_terminal_state_files_without_moving(
    track_mover: TrackMover, mock_album: Mock, terminal_state: File.State
) -> None:
    """Files in ERROR or REMOVED state are dropped instead of moved to tracks or retried."""
    fpath = Path("/test/bad.mp3")
    bad_file = _make_file(terminal_state)
    track_mover.tagger.files = {str(fpath): bad_file}
    mock_album.tracks = [_make_track("recording-1")]

    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_files_to_tracks(mock_album, [(fpath, "recording-1")])

        bad_file.move.assert_not_called()
        mock_single_shot.assert_not_called()


def test_track_mover_drops_missing_recording_id_immediately(track_mover: TrackMover, mock_album: Mock) -> None:
    """A recording ID absent from the already-loaded album is dropped without retrying."""
    fpath = Path("/test/file.mp3")
    ready_file = _make_file(File.State.NORMAL)
    track_mover.tagger.files = {str(fpath): ready_file}
    mock_album.tracks = [_make_track("other-recording")]

    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_files_to_tracks(mock_album, [(fpath, "missing-recording")])

        ready_file.move.assert_not_called()
        mock_single_shot.assert_not_called()


def _drain_single_shot_queue(monkeypatch: pytest.MonkeyPatch, action) -> int:
    """Execute scheduled QTimer.singleShot callbacks iteratively to avoid recursion limits."""
    queue: deque = deque()
    scheduled = 0

    def enqueue(_delay: int, cb) -> None:
        nonlocal scheduled
        scheduled += 1
        queue.append(cb)

    monkeypatch.setattr("PyQt6.QtCore.QTimer.singleShot", enqueue)
    action()
    while queue:
        queue.popleft()()
    return scheduled


def test_track_mover_stops_polling_missing_album_files_after_cap(track_mover: TrackMover, mock_album: Mock) -> None:
    """Files that never appear in tagger.files stop polling after MAX_TRACK_MOVE_RETRIES."""
    fpath = Path("/test/missing.mp3")
    mock_album.tracks = [_make_track("recording-1")]

    with pytest.MonkeyPatch.context() as mp:
        attempts = _drain_single_shot_queue(
            mp, lambda: track_mover.move_files_to_tracks(mock_album, [(fpath, "recording-1")])
        )

    # Attempt 1 runs synchronously, then MAX_TRACK_MOVE_RETRIES - 1 timer retries.
    assert attempts == SessionConstants.MAX_TRACK_MOVE_RETRIES - 1


def test_track_mover_resets_retry_cap_when_file_moves(track_mover: TrackMover, mock_album: Mock) -> None:
    """Moving at least one file resets the retry counter so active albums keep draining."""
    fpath1 = Path("/test/file1.mp3")
    fpath2 = Path("/test/file2.mp3")
    file1 = _make_file(File.State.PENDING)
    file2 = _make_file(File.State.PENDING)
    track1 = _make_track("recording-1")
    track2 = _make_track("recording-2")
    track_mover.tagger.files = {str(fpath1): file1, str(fpath2): file2}
    mock_album.tracks = [track1, track2]

    queue: deque = deque()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", lambda _delay, cb: queue.append(cb))

        track_mover.move_files_to_tracks(mock_album, [(fpath1, "recording-1"), (fpath2, "recording-2")])

        # Advance to the tick right before the cap, where file1 finally finishes.
        for _unused in range(SessionConstants.MAX_TRACK_MOVE_RETRIES - 2):
            queue.popleft()()
        file1.state = File.State.NORMAL
        queue.popleft()()
        file1.move.assert_called_once_with(track1)
        file2.move.assert_not_called()

        # Advance past the original cap; file2 should still move because attempts reset.
        queue.popleft()()
        file2.state = File.State.NORMAL
        queue.popleft()()
        file2.move.assert_called_once_with(track2)
        assert not queue


def test_track_mover_move_file_to_nat_success(track_mover: TrackMover) -> None:
    """Ready file is moved to NAT immediately without scheduling a retry timer."""
    fpath = Path("/test/nat.mp3")
    file_mock = _make_file(File.State.NORMAL)
    track_mover.tagger.files = {str(fpath): file_mock}

    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_file_to_nat(fpath, "recording-123")

        track_mover.tagger.move_file_to_nat.assert_called_once_with(file_mock, "recording-123")
        mock_single_shot.assert_not_called()


def test_track_mover_move_file_to_nat_retries_until_ready(track_mover: TrackMover) -> None:
    """NAT move retries with DEFAULT_RETRY_DELAY_MS while file is pending or absent."""
    fpath = Path("/test/nat.mp3")
    scheduled = []

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", lambda delay, cb: scheduled.append((delay, cb)))

        track_mover.move_file_to_nat(fpath, "recording-123")

        track_mover.tagger.move_file_to_nat.assert_not_called()
        assert len(scheduled) == 1
        assert scheduled[0][0] == SessionConstants.DEFAULT_RETRY_DELAY_MS

        file_mock = _make_file(File.State.PENDING)
        track_mover.tagger.files = {str(fpath): file_mock}
        scheduled.pop()[1]()

        track_mover.tagger.move_file_to_nat.assert_not_called()
        assert len(scheduled) == 1

        file_mock.state = File.State.NORMAL
        scheduled.pop()[1]()

        track_mover.tagger.move_file_to_nat.assert_called_once_with(file_mock, "recording-123")
        assert scheduled == []


@pytest.mark.parametrize("terminal_state", [File.State.ERROR, File.State.REMOVED])
def test_track_mover_move_file_to_nat_drops_terminal_state(track_mover: TrackMover, terminal_state: File.State) -> None:
    """Files in ERROR or REMOVED state are dropped instead of moved to NAT or retried."""
    fpath = Path("/test/bad_nat.mp3")
    bad_file = _make_file(terminal_state)
    track_mover.tagger.files = {str(fpath): bad_file}

    with pytest.MonkeyPatch.context() as mp:
        mock_single_shot = Mock()
        mp.setattr("PyQt6.QtCore.QTimer.singleShot", mock_single_shot)

        track_mover.move_file_to_nat(fpath, "recording-123")

        track_mover.tagger.move_file_to_nat.assert_not_called()
        mock_single_shot.assert_not_called()


def test_track_mover_move_file_to_nat_stops_polling_after_cap(track_mover: TrackMover) -> None:
    """Missing NAT file stops polling after MAX_TRACK_MOVE_RETRIES attempts."""
    fpath = Path("/test/missing_nat.mp3")

    with pytest.MonkeyPatch.context() as mp:
        attempts = _drain_single_shot_queue(mp, lambda: track_mover.move_file_to_nat(fpath, "recording-123"))

    track_mover.tagger.move_file_to_nat.assert_not_called()
    assert attempts == SessionConstants.MAX_TRACK_MOVE_RETRIES - 1
