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

from PyQt6 import QtCore

from picard import log
from picard.album import Album
from picard.file import File
from picard.session.constants import SessionConstants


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

        Parameters
        ----------
        album : Album
            The album containing the tracks.
        track_specs : list[tuple[Path, str]]
            List of (file_path, recording_id) tuples to move.

        Notes
        -----
        Uses one retry timer per album instead of one timer per file, rebuilding
        the recording-to-track lookup once per poll tick. Files in terminal
        states (``ERROR``/``REMOVED``) and recording IDs absent from the
        already-loaded album are dropped immediately instead of retried.
        Missing or still-pending files are retried up to
        ``SessionConstants.MAX_TRACK_MOVE_RETRIES`` attempts.
        """

        def run_when_album_ready() -> None:
            self._schedule_album_moves(album, track_specs)

        album.run_when_loaded(run_when_album_ready)

    def _schedule_album_moves(self, album: Album, track_specs: list[tuple[Path, str]]) -> None:
        """Drain ready file moves for an already-loaded album using a single timer."""
        if not track_specs:
            return

        pending: list[tuple[Path, str]] = list(track_specs)
        attempts = 0

        def _drain_ready() -> None:
            nonlocal attempts
            attempts += 1

            # Rebuild per tick so track-list refreshes during pending file loads aren't stale.
            rec_to_track = {t.id: t for t in album.tracks}
            remaining: list[tuple[Path, str]] = []
            moved_any = False
            for fpath, recording_id in pending:
                track = rec_to_track.get(recording_id)
                if track is None:
                    # Album is already loaded; a missing recording ID will not appear on retry.
                    continue
                file = self.tagger.files.get(str(fpath))
                if file is None or file.state == File.State.PENDING:
                    remaining.append((fpath, recording_id))
                    continue
                if file.state in _TERMINAL_FILE_STATES:
                    continue
                file.move(track)
                moved_any = True

            pending[:] = remaining
            if not pending:
                return
            if moved_any:
                attempts = 0
            elif attempts >= SessionConstants.MAX_TRACK_MOVE_RETRIES:
                log.debug(
                    "Giving up moving %d pending file(s) for album %s after %d attempts",
                    len(pending),
                    album.id,
                    attempts,
                )
                return
            QtCore.QTimer.singleShot(SessionConstants.FAST_RETRY_DELAY_MS, _drain_ready)

        _drain_ready()

    def move_file_to_nat(self, fpath: Path, recording_id: str) -> None:
        """Move a file to NAT (Non-Album Track) when ready.

        Parameters
        ----------
        fpath : Path
            The file path to move.
        recording_id : str
            The recording ID for the NAT.

        Notes
        -----
        Files in terminal states (``ERROR``/``REMOVED``) are dropped instead of
        moved. Missing or still-pending files are retried up to
        ``SessionConstants.MAX_TRACK_MOVE_RETRIES`` attempts.
        """
        attempts = 0

        def _attempt() -> None:
            nonlocal attempts
            attempts += 1

            file = self.tagger.files.get(str(fpath))
            if file is None or file.state == File.State.PENDING:
                if attempts >= SessionConstants.MAX_TRACK_MOVE_RETRIES:
                    log.debug(
                        "Giving up moving %s to NAT %s after %d attempts",
                        fpath,
                        recording_id,
                        attempts,
                    )
                    return
                QtCore.QTimer.singleShot(SessionConstants.DEFAULT_RETRY_DELAY_MS, _attempt)
                return
            if file.state in _TERMINAL_FILE_STATES:
                return
            self.tagger.move_file_to_nat(file, recording_id)

        _attempt()
