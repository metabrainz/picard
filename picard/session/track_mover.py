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


"""Track movement functionality for session management.

This module handles moving files to their designated tracks when loading sessions,
separating the complex file-to-track movement logic from other concerns.
"""

from pathlib import Path
from typing import Any

from picard.album import Album
from picard.file import File
from picard.session.constants import SessionConstants
from picard.session.retry_helper import retry_until


_TERMINAL_FILE_STATES = {File.State.ERROR, File.State.REMOVED}


class TrackMover:
    """Handles moving files to their target tracks."""

    def __init__(self, tagger: Any) -> None:
        """Initialize the track mover.

        Parameters
        ----------
        tagger : Any
            The Picard tagger instance.
        """
        self.tagger = tagger

    def move_files_to_tracks(self, album: Album, track_specs: list[tuple[Path, str]]) -> None:
        """Move files to their designated tracks when ready.

        Uses a single album-scoped retry loop and builds the recording-to-track
        lookup map once when the album finishes loading, avoiding one timer and
        dict rebuild per file. Files in terminal states (``ERROR``/``REMOVED``)
        and recording IDs absent from the loaded album are dropped immediately.

        Parameters
        ----------
        album : Album
            The album containing the tracks.
        track_specs : list[tuple[Path, str]]
            List of (file_path, recording_id) tuples to move.
        """

        def run_when_album_ready() -> None:
            self._schedule_album_moves(album, track_specs)

        album.run_when_loaded(run_when_album_ready)

    def _schedule_album_moves(self, album: Album, track_specs: list[tuple[Path, str]]) -> None:
        """Schedule moves for all files belonging to an already-loaded album."""
        if not track_specs:
            return

        pending: list[tuple[Path, str]] = list(track_specs)

        def _drain_ready() -> bool:
            rec_to_track = {t.id: t for t in album.tracks}
            remaining: list[tuple[Path, str]] = []
            for fpath, recording_id in pending:
                track = rec_to_track.get(recording_id)
                if track is None:
                    continue
                file = self.tagger.files.get(str(fpath))
                if file is None or file.state == File.State.PENDING:
                    remaining.append((fpath, recording_id))
                    continue
                if file.state in _TERMINAL_FILE_STATES:
                    continue
                file.move(track)
            pending[:] = remaining
            return not pending

        def _noop() -> None:
            return

        # retry_until() invokes _drain_ready() synchronously on attempt 1.
        retry_until(
            condition_fn=_drain_ready,
            action_fn=_noop,
            delay_ms=SessionConstants.FAST_RETRY_DELAY_MS,
        )

    def move_file_to_nat(self, fpath: Path, recording_id: str) -> None:
        """Move a file to NAT (Non-Album Track) when ready.

        Parameters
        ----------
        fpath : Path
            The file path to move.
        recording_id : str
            The recording ID for the NAT.
        """

        def attempt_nat_move() -> None:
            file = self.tagger.files.get(str(fpath))
            if not file or file.state == File.State.PENDING or file.state in _TERMINAL_FILE_STATES:
                return
            self.tagger.move_file_to_nat(file, recording_id)

        def is_file_ready() -> bool:
            file = self.tagger.files.get(str(fpath))
            return file is not None and file.state != File.State.PENDING

        retry_until(
            condition_fn=is_file_ready, action_fn=attempt_nat_move, delay_ms=SessionConstants.DEFAULT_RETRY_DELAY_MS
        )
