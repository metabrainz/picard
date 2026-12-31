# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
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


from collections import deque
from collections.abc import (
    Iterable,
    Iterator,
)
from functools import partial
from typing import NamedTuple

from PyQt6.QtNetwork import QNetworkReply

from picard import log
from picard.const.actions import MainAction
from picard.debug_opts import DebugOpt
from picard.file import File
from picard.i18n import N_
from picard.notification import notifier
from picard.track import Track
from picard.util import mbid_validate
from picard.util.isrc import (
    NormalizedISRC,
    normalized_isrcs,
    valid_isrc,
)
from picard.util.mbserver import (
    ServerTuple,
    build_submission_url,
    get_submission_server,
)


class ISRCTrackDetail(NamedTuple):
    """Details for a track in the ISRC submission dialog."""

    track_number: str
    title: str
    existing_isrcs: list[str]
    new_isrcs: list[str]
    submittable: bool
    disabled_reason: str = ''
    entries: tuple['ISRCSubmitEntry', ...] = ()


class ISRCReleaseDetail(NamedTuple):
    """Presentation fields for one matched release."""

    album: str
    albumartist: str
    tracks: list[ISRCTrackDetail]


class ISRCSubmitEntry:
    """A file or disc track's pending ISRCs for one match."""

    def __init__(self, source, recording_id: str, new_isrcs: set[NormalizedISRC]):
        self.source = source
        self.track = getattr(source, 'parent_item', source)
        self.release_id = getattr(self.album, 'id', None)
        self.recording_id = recording_id
        self.new_isrcs = new_isrcs

    @property
    def album(self):
        return getattr(self.source, 'album', None) or getattr(self.track, 'album', None)

    @property
    def is_submitted(self) -> bool:
        return not self.new_isrcs


class _Batch(NamedTuple):
    """Approved codes per original entry, kept separate even for shared recordings."""

    release_id: str | None
    entries: dict[ISRCSubmitEntry, frozenset[NormalizedISRC]]

    def payload(self) -> dict[str, list[str]]:
        recordings: dict[str, set[str]] = {}
        for entry, codes in self.entries.items():
            recordings.setdefault(entry.recording_id, set()).update(codes)
        return {recording: sorted(codes) for recording, codes in recordings.items()}

    def edit_note(self) -> str | None:
        # Identify how Picard obtained the codes, without exposing any local metadata.
        lines = []
        files = any(isinstance(entry.source, File) for entry in self.entries)
        discs = any(isinstance(entry.source, Track) for entry in self.entries)
        if files and discs:
            lines.append("Picard read ISRCs from file tags and disc data.")
        elif files:
            lines.append("Picard read these ISRCs from file tags.")
        elif discs:
            lines.append("Picard read these ISRCs from a disc.")
        if self.release_id is not None:
            url = build_submission_url(f'/release/{self.release_id}')
            lines.append(f"Picard matched the recordings to {url}")
        return '\n'.join(lines) or None


class ISRCSubmitManager:
    """Manages pending ISRC submissions to MusicBrainz.

    Tracks ISRCs found in files that are not yet associated with their
    matched recordings in MusicBrainz.  Provides methods to add, update,
    and remove entries as files are matched/unmatched, and to submit
    pending ISRCs one release or standalone recording at a time.
    """

    def __init__(self, mb_api):
        self._mb_api = mb_api
        self._entries: dict[object, ISRCSubmitEntry] = {}
        self._queue: deque[_Batch] = deque()
        self._active_batch: _Batch | None = None
        self._submission_server: ServerTuple | None = None
        self._succeeded = self._failed = 0
        self._skipped = False

    def add(self, file, recording_id: str, file_isrcs: list[str], mb_isrcs: list[str]) -> None:
        """Register ISRCs from a file that are not yet in MusicBrainz.

        Args:
            file: The matched file object (used as key).
            recording_id: The MBID of the matched recording.
            file_isrcs: ISRCs found in the file's metadata.
            mb_isrcs: ISRCs already associated with the recording in MB.
        """
        mb_isrcs_set = normalized_isrcs(mb_isrcs)
        new_isrcs: set[NormalizedISRC] = set()
        for isrc in file_isrcs:
            normalized = valid_isrc(isrc)
            if not normalized:
                log.warning("Skipping invalid ISRC: %r", isrc)
            elif normalized not in mb_isrcs_set:
                new_isrcs.add(normalized)
        self._update_entry(file, recording_id, new_isrcs)

    def update(self, file, recording_id: str, mb_isrcs: list[str]) -> None:
        """Update recording association for a file.

        Called when a file is re-matched to a different recording.
        Re-evaluates which ISRCs are new for the updated recording.
        """
        entry = self._entries.get(file)
        if entry is None:
            return
        mb_isrcs_set = normalized_isrcs(mb_isrcs)
        # Recalculate new ISRCs against the new recording
        new_isrcs = entry.new_isrcs - mb_isrcs_set
        self._update_entry(file, recording_id, new_isrcs)

    def _update_entry(self, file, recording_id: str, new_isrcs: set[NormalizedISRC]) -> None:
        """Update or remove the entry for a file based on new ISRCs.

        If new_isrcs is non-empty, creates or replaces the entry.
        Otherwise, removes any existing entry for the file.
        """
        if new_isrcs:
            self._entries[file] = ISRCSubmitEntry(file, recording_id, new_isrcs)
            log.debug_if(
                DebugOpt.ISRC,
                "ISRC entry: %r → recording %s, new: %s",
                file,
                recording_id,
                sorted(new_isrcs),
            )
        elif file in self._entries:
            del self._entries[file]
            log.debug_if(
                DebugOpt.ISRC,
                "ISRC entry: %r → recording %s, no new ISRCs, removed entry",
                file,
                recording_id,
            )
        self._check_unsubmitted()

    def remove(self, file) -> None:
        """Remove a file's pending ISRCs (e.g., when unmatched)."""
        self.remove_entries((file,))

    def remove_entries(self, sources: Iterable[object]) -> None:
        """Forget the given files or disc tracks and update the action once."""
        previous_count = len(self._entries)
        for source in sources:
            self._entries.pop(source, None)
        if len(self._entries) != previous_count:
            self._check_unsubmitted()

    def remove_album(self, album) -> None:
        """Remove all pending ISRCs for an album (e.g., when album is removed)."""
        to_remove = [obj for obj, entry in self._entries.items() if entry.album is album]
        self.remove_entries(to_remove)

    def is_submitted(self, file) -> bool:
        """Return True if the file or disc track has no ISRCs pending for its current match."""
        entry = self._entries.get(file)
        return entry is None or entry.is_submitted or not self._is_current(entry)

    def _pending_entries(self) -> Iterator[ISRCSubmitEntry]:
        for source, entry in self._entries.items():
            if not self.is_submitted(source):
                yield entry

    @property
    def unsubmitted_count(self) -> int:
        """Number of currently matched files and disc tracks with pending ISRCs."""
        return sum(1 for _entry in self._pending_entries())

    def _collect_pending(self) -> tuple[dict[object, list[ISRCSubmitEntry]], set[NormalizedISRC]]:
        """Group current sources by track and identify conflicting recordings in one pass."""
        pending_map: dict[object, list[ISRCSubmitEntry]] = {}
        recordings: dict[NormalizedISRC, str] = {}
        duplicates = set()
        for entry in self._pending_entries():
            pending_map.setdefault(entry.track, []).append(entry)
            for code in entry.new_isrcs:
                if recordings.setdefault(code, entry.recording_id) != entry.recording_id:
                    duplicates.add(code)
        return pending_map, duplicates

    def find_duplicate_isrcs(self) -> set[NormalizedISRC]:
        """Find ISRCs that are pending for multiple different recordings."""
        _pending_map, duplicates = self._collect_pending()
        return duplicates

    def pending_details(self) -> dict[str, ISRCReleaseDetail]:
        """Group all tracks on affected albums by release ID, including disabled rows."""
        pending_map, duplicate_isrcs = self._collect_pending()
        albums = {}
        for entries in pending_map.values():
            album = entries[0].album
            if album is not None:
                albums[album.id] = album

        if duplicate_isrcs:
            log.debug_if(
                DebugOpt.ISRC,
                "ISRC pending_details: duplicate ISRCs across recordings: %s",
                sorted(duplicate_isrcs),
            )

        return {
            release_id: ISRCReleaseDetail(
                album.metadata.get('album', ''),
                album.metadata.get('albumartist', ''),
                self._build_album_track_details(album, pending_map, duplicate_isrcs),
            )
            for release_id, album in albums.items()
        }

    @staticmethod
    def _album_isrcs(album) -> dict[NormalizedISRC, str]:
        """Collect existing ISRCs for both review and dispatch."""
        album_isrcs: dict[NormalizedISRC, str] = {}  # ISRC -> track title
        for track in album.tracks:
            for isrc in normalized_isrcs(track.metadata.getall('isrc')):
                album_isrcs[isrc] = track.metadata.get('title', '')
        return album_isrcs

    def _build_album_track_details(
        self,
        album,
        pending_map: dict[object, list[ISRCSubmitEntry]],
        duplicate_isrcs: set[NormalizedISRC],
    ) -> list[ISRCTrackDetail]:
        """Build ISRCTrackDetail list for all tracks on an album."""
        album_isrcs = self._album_isrcs(album)
        details = []
        for track in album.tracks:
            track_number = track.metadata.get('tracknumber', '?')
            title = track.metadata.get('title', '')
            existing_isrcs = track.metadata.getall('isrc')
            entries = tuple(pending_map.get(track, ()))
            new_isrcs = {code for entry in entries for code in entry.new_isrcs}
            existing = [isrc for isrc in existing_isrcs if valid_isrc(isrc) not in new_isrcs]
            submittable, reason = self.check_track_submittable(
                track, new_isrcs, existing_isrcs, duplicate_isrcs, album_isrcs
            )
            if not submittable and new_isrcs:
                log.debug_if(
                    DebugOpt.ISRC,
                    "ISRC pending_details: track %s %r not submittable: %s (new: %s)",
                    track_number,
                    title,
                    reason,
                    sorted(new_isrcs),
                )
            details.append(
                ISRCTrackDetail(track_number, title, existing, sorted(new_isrcs), submittable, reason, entries)
            )
        details.sort(key=lambda x: int(x.track_number) if x.track_number.isdigit() else 999)
        return details

    @staticmethod
    def check_track_submittable(
        track,
        new_isrcs: set[NormalizedISRC],
        existing_isrcs: list[str],
        duplicate_isrcs: set[NormalizedISRC],
        album_isrcs: dict[NormalizedISRC, str] | None = None,
    ) -> tuple[bool, str]:
        """Determine if a track's ISRCs can be submitted.

        Returns (submittable, reason) where reason is a translatable string
        explaining why the track is disabled, or empty if submittable.
        """
        if new_isrcs:
            dupes = new_isrcs & duplicate_isrcs
            if dupes:
                return False, N_("Same ISRC found for different recordings")
            # Check if the ISRC is already assigned to another track on this release
            if album_isrcs:
                track_own_isrcs = normalized_isrcs(existing_isrcs)
                for isrc in new_isrcs:
                    if isrc in album_isrcs and isrc not in track_own_isrcs:
                        return False, N_("ISRC already assigned to another track on this release")
            return True, ''
        elif existing_isrcs:
            return False, N_("ISRC already submitted")
        else:
            files = getattr(track, 'files', [])
            has_multi = any(len(f.orig_metadata.getall('isrc')) > 1 for f in files)
            if has_multi:
                return False, N_("File has multiple ISRCs (uncertain source)")
            return False, ''

    def _is_current(self, entry: ISRCSubmitEntry) -> bool:
        # add() and update() replace the entry, even if a new match shares the same ISRC.
        if self._entries.get(entry.source) is not entry:
            return False
        if getattr(entry.source, 'parent_item', entry.source) is not entry.track:
            return False
        if getattr(entry.album, 'id', None) != entry.release_id:
            return False
        # Match the metadata used by File.isrc_update() and Album._submit_disc_isrcs().
        if isinstance(entry.source, File):
            metadata = getattr(entry.track, 'orig_metadata', {})
        elif isinstance(entry.source, Track):
            metadata = entry.source.metadata
        else:
            return True
        recording_id = metadata.get('musicbrainz_recordingid')
        return bool(recording_id) and recording_id == entry.recording_id

    def submit(
        self, isrcs_to_submit: set[str] | None = None, *, selected_rows: list[ISRCTrackDetail] | None = None
    ) -> None:
        """Queue one request per release or standalone recording, limited to approved codes."""
        if self._active_batch is not None:
            return

        # A code alone cannot identify the selected release or even the checked track.
        selection = None
        if selected_rows is not None:
            selection = {entry: row.new_isrcs for row in selected_rows if row.submittable for entry in row.entries}

        # Keep reviewed entries until dispatch so we can report matches that changed in the dialog.
        candidates = self._pending_entries() if selection is None else selection
        groups: dict[tuple[str | None, str | None], dict[ISRCSubmitEntry, frozenset[NormalizedISRC]]] = {}
        for entry in candidates:
            codes = entry.new_isrcs
            if selection is not None:
                codes = codes.intersection(selection[entry])
            if isrcs_to_submit is not None:
                codes = codes.intersection(isrcs_to_submit)
            if not codes:
                continue
            if isinstance(entry.release_id, str) and mbid_validate(entry.release_id):
                key = (entry.release_id, None)
            else:
                # NATS and missing or invalid release IDs provide no release link.
                key = (None, entry.recording_id)
            groups.setdefault(key, {})[entry] = frozenset(codes)

        self._submission_server = get_submission_server()
        self._queue.extend(_Batch(release, entries) for (release, _recording), entries in groups.items())
        self._succeeded = self._failed = 0
        self._skipped = False
        self._submit_next()

    def _eligible_batch(self, queued: _Batch) -> _Batch:
        """Recheck the approved entries without adding any newly matched files."""
        pending_map, duplicate_isrcs = self._collect_pending()
        albums = {}
        entries = {}
        for track in dict.fromkeys(entry.track for entry in queued.entries):
            sources = pending_map.get(track)
            if not sources:
                continue
            album = sources[0].album
            existing = []
            album_isrcs = None
            if album is not None:
                if album not in albums:
                    albums[album] = set(album.tracks), self._album_isrcs(album)
                tracks, album_isrcs = albums[album]
                if track not in tracks:
                    continue
                existing = track.metadata.getall('isrc')
            # All current sources determine eligibility, but only approved entries may be sent.
            new_isrcs = {code for entry in sources for code in entry.new_isrcs}
            eligible, _reason = self.check_track_submittable(track, new_isrcs, existing, duplicate_isrcs, album_isrcs)
            if eligible:
                for entry in sources:
                    approved = queued.entries.get(entry)
                    if approved and (codes := approved.intersection(entry.new_isrcs)):
                        entries[entry] = codes
        return _Batch(queued.release_id, entries)

    def _submit_next(self) -> None:
        """Skip stale entries and send the next non-empty batch through the web service."""
        # The API resolves its destination at dispatch time. Approval only covers the original server.
        if self._queue and get_submission_server() != self._submission_server:
            self._finish_submission(N_("The submission server changed. Review the remaining ISRCs and submit again."))
            return

        while self._queue:
            queued = self._queue.popleft()
            batch = self._eligible_batch(queued)
            if batch.entries != queued.entries:
                self._skipped = True
            if not batch.entries:
                continue
            self._active_batch = batch
            if not self._succeeded and not self._failed:
                self._check_unsubmitted()
                notifier().status_message(N_("Submitting ISRCs …"), echo=None)
            payload = batch.payload()
            total = sum(len(codes) for codes in payload.values())
            log.debug("ISRC submission: submitting %d ISRCs for %d recordings", total, len(payload))
            log.debug_if(DebugOpt.ISRC, "ISRC submission for release %s: %r", batch.release_id, payload)
            self._mb_api.submit_isrcs(payload, partial(self._submission_finished, batch), edit_note=batch.edit_note())
            return

        if self._failed and self._succeeded:
            message = N_("Some ISRC submissions failed")
        elif self._failed:
            message = N_("ISRC submission failed")
        elif self._skipped:
            message = N_("Some ISRCs were skipped because the pending data changed")
        elif self._succeeded:
            message = N_("ISRC submission finished successfully")
        else:
            message = None
        self._finish_submission(message)

    def _finish_submission(self, message: str | None) -> None:
        self._active_batch = None
        self._queue.clear()
        self._submission_server = None
        if message:
            log.debug(message)
            notifier().status_message(message, echo=None, timeout=3000)
        self._check_unsubmitted()

    def _submission_finished(self, batch: _Batch, document, http, error) -> None:
        """A reply can only acknowledge entries from the request that produced it."""
        if batch is not self._active_batch:
            return
        if error in {
            QNetworkReply.NetworkError.AuthenticationRequiredError,
            QNetworkReply.NetworkError.OperationCanceledError,
        }:
            self.cancel_submission()
            return

        self._active_batch = None
        if error:
            self._failed += 1
            log.error(
                "ISRC submission for release %s failed: %r", batch.release_id, http.errorString() if http else error
            )
        else:
            self._succeeded += 1
            for entry, codes in batch.entries.items():
                # A metadata edit can temporarily hide the entry. A rematch replaces it.
                if self._entries.get(entry.source) is entry:
                    entry.new_isrcs.difference_update(codes)
                    if entry.is_submitted:
                        del self._entries[entry.source]
        self._submit_next()

    def cancel_submission(self) -> None:
        """Forget outstanding requests when network activity is stopped."""
        if self._active_batch is not None:
            self._finish_submission(N_("ISRC submission stopped"))

    def track_updated(self, track: Track) -> None:
        """A disc track's recording ID can change without a new match."""
        if track in self._entries:
            self._check_unsubmitted()

    def _check_unsubmitted(self) -> None:
        """Update the UI action state based on pending submissions."""
        enabled = self._active_batch is None and any(self._pending_entries())
        notifier().enable_action(MainAction.SUBMIT_ISRC, enabled)
