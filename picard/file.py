# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2004 Robert Kaye
# Copyright (C) 2006-2009, 2011-2013, 2017 Lukáš Lalinský
# Copyright (C) 2007-2011, 2015, 2018-2026 Philipp Wolfer
# Copyright (C) 2008 Gary van der Merwe
# Copyright (C) 2008-2009 Nikolai Prokoschenko
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2009 David Hilton
# Copyright (C) 2011-2014 Michael Wiencek
# Copyright (C) 2012 Erik Wasser
# Copyright (C) 2012 Johannes Weißl
# Copyright (C) 2012 noobie
# Copyright (C) 2012-2014 Wieland Hoffmann
# Copyright (C) 2013 Calvin Walton
# Copyright (C) 2013-2014 Ionuț Ciocîrlan
# Copyright (C) 2013-2014, 2017, 2021 Sophist-UK
# Copyright (C) 2013-2014, 2017-2026 Laurent Monin
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2016 Ville Skyttä
# Copyright (C) 2016-2018 Sambhav Kothari
# Copyright (C) 2017-2018 Antonio Larrosa
# Copyright (C) 2019 Joel Lintunen
# Copyright (C) 2020 Ray Bouchard
# Copyright (C) 2020-2021 Gabriel Ferreira
# Copyright (C) 2021 Petit Minion
# Copyright (C) 2021, 2023, 2025 Bob Swift
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024 Suryansh Shakya
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 frcooper
# Copyright (C) 2026 Bryan Roessler
# Copyright (C) 2026 Deepak Tiwari
# Copyright (C) 2026 Goldmaster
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


from collections import Counter
from collections.abc import (
    Iterable,
    Iterator,
)
from enum import (
    Enum,
    auto,
)
import filecmp
import fnmatch
from functools import partial
import hashlib
import os
import os.path
from pathlib import Path
import re
import shutil
from stat import S_IWUSR
import tempfile
import time
from typing import (
    IO,
    TYPE_CHECKING,
    ClassVar,
    NamedTuple,
)
import unicodedata
import weakref

from mutagen import (
    FileType,
    MutagenError,
)

from picard import (
    PICARD_APP_NAME,
    log,
)
from picard.config import (
    Config,
    get_config,
)
from picard.const.defaults import DEFAULT_TIME_FORMAT
from picard.const.sys import (
    IS_MACOS,
    IS_WIN,
)
from picard.debug_opts import DebugOpt
from picard.extension_points.companion_files import (
    is_supported_audio_extension,
    normalize_companion_extension,
    track_companion_extensions,
)
from picard.i18n import (
    N_,
    gettext as _,
)
from picard.item import MetadataItem
from picard.matching import (
    LENGTH_CHANGE_PENALTY_FLOOR,
    SimMatchTrack,
    _format_sim_breakdown,
    compare_to_track,
    find_best_match_with_margin,
    length_score,
)
from picard.metadata import Metadata
from picard.notification import notifier
from picard.plugin import PluginFunctions
from picard.script import get_file_naming_script
from picard.services import services
from picard.tags import (
    ALL_TAGS,
    calculated_tag_names,
    file_info_tag_names,
    preserved_tag_names,
)
from picard.tags.preserved import UserPreservedTags
from picard.util import (
    any_exception_isinstance,
    bytes2human,
    emptydir,
    format_time,
    is_absolute_path,
    normpath,
    resolve_fs_path,
    samefile,
    thread,
    tracknum_and_title_from_filename,
)
from picard.util.filenaming import (
    get_available_filename,
    is_filename_available,
    is_inside_directory,
    is_same_file_location,
    make_save_path,
    make_short_filename,
    move_ensure_casing,
    replace_extension,
)
from picard.util.imagelist import ImageList
from picard.util.scripttofilename import script_to_filename_with_metadata
from picard.workspace import workspace
from picard.workspace_events import workspace_events


if TYPE_CHECKING:
    from collections.abc import Callable

    from picard.cluster import Cluster
    from picard.track import Track


class CompanionMove(NamedTuple):
    """A possible companion file and where it moves to."""

    old_path: str
    new_path: str
    # Declared by the file format (e.g. WavPack .wvc), not configured
    is_format_companion: bool

    @property
    def names(self) -> set[str]:
        """The file names (without directory) before and after the move."""
        return {os.path.basename(self.old_path), os.path.basename(self.new_path)}


FILE_COMPARISON_WEIGHTS = {
    'identifiers': {
        'barcode': 28,
        'catno': 22,
        'isrc': 28,
    },
    'similarity': {
        'album': 5,
        'artist': 4,
        'date': 4,
        'length': 10,
        'title': 13,
        'totaltracks': 4,
        'tracknumber': 4,
    },
    'preferences': {
        'format': 2,
        'isvideo': 2,
        'releasecountry': 2,
        'releasetype': 14,
    },
}


class FileIdentityError(Exception):
    pass


class FileIdentity:
    _READ_SIZE = 8192

    def __init__(self, filename):
        self._filepath = Path(filename)
        try:
            stat = os.stat(self._filepath)
            self._inode = stat.st_ino
            self._size = stat.st_size
            self._mtime = stat.st_mtime
            self._exists = True

            try:
                self._hash = self._fast_hash()
            except FileIdentityError:
                self._hash = None
        except OSError:
            self._inode = self._size = self._mtime = self._hash = None
            self._exists = False

    def __eq__(self, other):
        if other is None or not self._exists == other._exists:
            return False

        # If both don't exist, they're equal
        if not self._exists:
            return True

        # Different inode or size means different file
        if self._inode != other._inode or self._size != other._size:
            return False

        # Different mtime means file changed
        if self._mtime != other._mtime:
            return False
        # Compute missing hash values, may error if unreadable
        try:
            _other_current_hash = other._fast_hash()
        except Exception as e:
            raise FileIdentityError from e
        try:
            if self._hash is None:
                self._hash = self._fast_hash()
        except Exception as e:
            raise FileIdentityError from e
        # Now both hashes exist, compare them
        return self._hash == other._hash

    def __bool__(self):
        return self._exists

    def _fast_hash(self):
        try:
            with open(self._filepath, "rb") as fh:
                data = fh.read(self._READ_SIZE)
                h = hashlib.blake2b()
                h.update(data)
                return h.hexdigest()
        except Exception as e:
            raise FileIdentityError(f"Failed to hash file {self._filepath}") from e


def _file_created_time(path: str) -> float:
    """Return the file's creation (birth) time where the platform exposes it.

    Checks st_birthtime (macOS, BSDs, Windows Python 3.12+), then os.statx
    with STATX_BTIME (Linux, Python 3.15+), and falls back to st_ctime.
    """
    stat_result = os.stat(path)
    birthtime = getattr(stat_result, 'st_birthtime', None)
    if birthtime is not None:
        return birthtime
    if hasattr(os, 'statx'):
        try:
            btime = os.statx(path, os.STATX_BTIME).stx_btime
        except OSError:
            btime = None
        if btime is not None:
            return btime
    return stat_result.st_ctime


class File(MetadataItem):
    NAME: str | None = None
    # Logical tag format key and description for the family of this handler.
    # Subclasses should override for format families (e.g. ID3, Vorbis, APEv2).
    FORMAT_KEY: str | None = None
    FORMAT_DESCRIPTION: str | None = None
    # Whether date sanitization can be toggled for this format family via settings
    DATE_SANITIZATION_TOGGLEABLE: bool = False

    EXTENSIONS: tuple[str, ...] = tuple()
    # Format specific companion files that must always match the audio file, like
    # WavPack correction files. They are moved and renamed with the audio file in
    # addition to the configured companion_file_extensions. If one of the names is
    # taken at the destination, a free name is used for the audio file and its
    # companions together.
    COMPANION_EXTENSIONS: tuple[str, ...] = tuple()

    # Paths of companion files that could not be moved with their audio file,
    # e.g. because of a name conflict. They must stay where they are when other
    # files from the same folder are saved. Shared by all files and only used
    # while saving, which happens in a single thread.
    _unmoved_companions: ClassVar[set[str]] = set()

    class State(Enum):
        UNDEFINED = -1
        PENDING = 0
        NORMAL = 1
        CHANGED = 2
        ERROR = 3
        REMOVED = 4

    class LookupType(Enum):
        METADATA = auto()
        ACOUSTID = auto()

    class ErrorType(Enum):
        UNKNOWN = auto()
        NOTFOUND = auto()
        NOACCESS = auto()
        PARSER = auto()

    class PreserveTimesStatError(Exception):
        pass

    class PreserveTimesUtimeError(Exception):
        pass

    # in order to significantly speed up performance, the number of pending
    # files is cached, set @state.setter
    num_pending_files = 0

    def __init__(self, filename: str):
        super().__init__()
        self.filename: str = filename
        self.base_filename: str = os.path.basename(filename)
        self._file_identity: FileIdentity | None = None
        self._state = File.State.UNDEFINED
        self.state = File.State.PENDING
        self.error_type: File.ErrorType = File.ErrorType.UNKNOWN

        self.similarity = 1.0
        # True if the file length differs from the track length by more than
        # the configured tolerance (set by update()).
        self.length_mismatch = False
        self.parent_item = None

        self._lookup_task = None

        self.acoustid_fingerprint = None
        self.acoustid_length = 0
        self.match_recordingid = None

        # User of the rating loaded as `~rating`, as found in the file. Set by the formats
        # that support ratings per user, empty for a rating without a user.
        self.rating_user_email = ''

    @property
    def parent_item(self) -> 'Cluster | Track | None':
        if self._parent_item is None:
            return None
        return self._parent_item()

    @parent_item.setter
    def parent_item(self, value: 'Cluster | Track | None'):
        self._parent_item = weakref.ref(value) if value is not None else None

    def __repr__(self):
        return '<%s %r>' % (type(self).__name__, self.base_filename)

    # pylint: disable=no-self-use
    def format_specific_metadata(self, metadata, tag, settings=None):
        """Can be overridden to customize how a tag is displayed in the UI.
        This is useful if a tag saved to the underlying format will differ from
        the internal representation in a way that would cause data loss. This is e.g.
        the case for some ID3v2.3 tags.

        Args:
            metadata: The metadata object to read the tag from
            tag: Name of the tag
            settings: Dictionary of settings. If not set, config.setting should be used

        Returns:
            An array of values for the tag
        """
        return metadata.getall(tag)

    def _format_specific_copy(self, metadata, settings=None):
        """Creates a copy of metadata, but applies format_specific_metadata() to the values."""
        copy = Metadata(
            deleted_tags=metadata.deleted_tags,
            images=metadata.images,
            length=metadata.length,
        )
        for name in metadata:
            copy[name] = self.format_specific_metadata(metadata, name, settings)
        return copy

    def _set_error(self, error):
        """Set the file state to ERROR and record an appropriate message.

        This updates the internal error state and logs a human-readable message.
        It does not interrupt execution or provide UI feedback directly; callers
        are responsible for acting on the error state.
        """
        self.state = File.State.ERROR
        if any_exception_isinstance(error, FileNotFoundError):
            self.error_type = File.ErrorType.NOTFOUND
            self.error_append(_("Cannot save file: the file no longer exists."))

        elif any_exception_isinstance(error, PermissionError):
            self.error_type = File.ErrorType.NOACCESS
            self.error_append(_("Cannot save file: permission denied."))

        elif any_exception_isinstance(error, MutagenError):
            self.error_type = File.ErrorType.PARSER
            self.error_append(
                _("The file failed to parse, either the file is damaged or has an unsupported file format.")
            )
        else:
            self.error_type = File.ErrorType.UNKNOWN
            self.error_append(str(error))

    def load(self, callback):
        thread.run_task(
            partial(self._load_check, self.filename),
            partial(self._loading_finished, callback),
            priority=1,
        )

    def _load_check(self, filename):
        # Check that file has not been removed since thread was queued
        # Don't load if we are stopping.
        if self.state != File.State.PENDING:
            log.debug("File not loaded because it was removed: %r", self.filename)
            return None
        if self.tagger.stopping:
            log.debug("File not loaded because %s is stopping: %r", PICARD_APP_NAME, self.filename)
            return None
        return self._load(filename)

    def _load(self, filename: str) -> Metadata:
        """Load metadata from the file."""
        raise NotImplementedError

    def _loading_finished(self, callback, result=None, error=None):
        if self.state == File.State.REMOVED:
            # Removed while loading: the caller still counts this file as
            # pending until its callback runs, so tell it, and let it see the
            # file is gone.
            callback(self)
            return
        if self.state != File.State.PENDING or self.tagger.stopping:
            return
        config = get_config()
        if error is not None:
            self._set_error(error)

            # If loading failed, force format guessing and try loading again
            try:
                alternative_file = services().format_registry.guess_format(self.filename)
            except (FileNotFoundError, OSError):
                log.error("Guessing format of %s failed", self.filename, exc_info=True)
                alternative_file = None

            if alternative_file:
                # Do not retry reloading exactly the same file format
                if type(alternative_file) != type(self):  # pylint: disable=unidiomatic-typecheck # noqa: E721
                    log.debug("Loading %r failed, retrying as %r", self, alternative_file)
                    self.remove()
                    alternative_file.load(callback)
                    return
                else:
                    alternative_file.remove()  # cleanup unused File object

            file_name, file_extension = os.path.splitext(self.base_filename)
            if file_extension not in services().format_registry.supported_extensions():
                log.error("Unsupported media file %r wrongly loaded. Removing …", self)
                callback(self, remove_file=True)
                return
        else:
            self.clear_errors()
            self.state = self.State.NORMAL
            postprocessors = []
            if config.setting['guess_tracknumber_and_title']:
                postprocessors.append(self._guess_tracknumber_and_title)
            self._copy_loaded_metadata(result, postprocessors)

        self._file_identity = FileIdentity(self.filename)
        # use cached fingerprint from file metadata
        if not config.setting['ignore_existing_acoustid_fingerprints']:
            fingerprints = self.metadata.getall('acoustid_fingerprint')
            if fingerprints:
                self.set_acoustid_fingerprint(fingerprints[0])
        run_file_post_load_processors(self)
        callback(self)
        workspace_events().file_loaded.emit(self)

    def _copy_loaded_metadata(self, metadata, postprocessors=None):
        metadata['~length'] = format_time(metadata.length)
        if postprocessors:
            for processor in postprocessors:
                processor(metadata)
        self.orig_metadata = metadata
        self.metadata.copy(metadata)

    def _guess_tracknumber_and_title(self, metadata):
        missing = {'tracknumber', 'title'} - set(metadata)
        if missing:
            guessed = tracknum_and_title_from_filename(self.base_filename)
            for m in missing:
                metadata[m] = getattr(guessed, m)

    def _copy_file_info_tags(self, to_metadata, from_metadata):
        for tag in file_info_tag_names():
            to_metadata[tag] = from_metadata[tag]

    def copy_metadata(self, metadata, preserve_deleted=True):
        saved_metadata = {}

        # Keep current value for special tags that got calculated from audio content
        for tag in calculated_tag_names():
            if tag not in metadata.deleted_tags and self.metadata[tag]:
                saved_metadata[tag] = self.metadata[tag]

        # Keep original values of preserved tags
        preserved_tags = UserPreservedTags()
        default_preserved_tags = set(preserved_tag_names())
        # Like all preserved tags, a preserved rating is not replaced by the one from MusicBrainz,
        # even if "Clear existing tags" is disabled.
        if preserved_tags.has_rating(self.rating_user_email):
            default_preserved_tags.add('~rating')
        for tag, values in self.orig_metadata.rawitems():
            if tag in preserved_tags or tag in default_preserved_tags:
                saved_metadata[tag] = values
        deleted_tags = self.metadata.deleted_tags
        images_changed = self.metadata.images != metadata.images
        self.metadata.copy(metadata)
        self._copy_file_info_tags(metadata, self.orig_metadata)
        if preserve_deleted:
            for tag in deleted_tags:
                del self.metadata[tag]
        self.metadata.update(saved_metadata)

        if images_changed:
            self.metadata_images_changed.emit()

    def keep_original_images(self):
        if self.metadata.images != self.orig_metadata.images:
            self.metadata.images = self.orig_metadata.images.copy()
            self.update(signal=False)
            self.metadata_images_changed.emit()

    def has_error(self):
        return self.state == File.State.ERROR

    def save(self):
        self.set_pending()
        run_file_pre_save_processors(self)
        # On Windows, ask the internal player to release this file before
        # writing or moving it (PICARD-3290).
        if IS_WIN:
            self._release_file_from_player(self.filename)
        metadata = Metadata()
        metadata.copy(self.metadata)
        # Track in-flight saves so _saving_finished can coalesce the expensive
        # selection/metadata-box refresh to once per batch (see PICARD
        # batch-save memory profiling).
        workspace().begin_save()
        try:
            thread.run_task(
                partial(self._save_and_rename, self.filename, metadata),
                self._saving_finished,
                thread_pool=self.tagger.save_thread_pool,
            )
        except Exception:
            # No task was queued, so _saving_finished will never balance the
            # begin_save() above.
            workspace().end_save()
            raise

    def _preserve_times(self, filename, func):
        """Save filename times before calling func, and set them again"""
        try:
            # https://docs.python.org/3/library/os.html#os.utime
            # Since Python 3.3, ns parameter is available
            # The best way to preserve exact times is to use the st_atime_ns and st_mtime_ns
            # fields from the os.stat() result object with the ns parameter to utime.
            st = os.stat(filename)
        except OSError as why:
            errmsg = "Couldn't read timestamps from %r: %s" % (filename, why)
            raise self.PreserveTimesStatError(errmsg) from None
            # if we can't read original times, don't call func and let caller handle this
        func()
        try:
            os.utime(filename, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError as why:
            errmsg = "Couldn't preserve timestamps for %r: %s" % (filename, why)
            raise self.PreserveTimesUtimeError(errmsg) from None
        return (st.st_atime_ns, st.st_mtime_ns)

    _PERMISSION_ERROR_RETRIES = 3
    _PERMISSION_ERROR_RETRY_DELAY = 1.0  # seconds

    def _retry_on_permission_error(self, func: 'Callable') -> None:
        """Call func, retrying on PermissionError (Windows file locking).

        This is safe to call from a worker thread.  On non-Windows platforms
        or when retries are exhausted, the exception propagates normally.
        """
        if not IS_WIN:
            return func()
        for attempt in range(1, self._PERMISSION_ERROR_RETRIES + 1):
            try:
                return func()
            except PermissionError:
                if attempt >= self._PERMISSION_ERROR_RETRIES:
                    raise
                log.warning(
                    "Permission denied on %r, retrying (%d/%d)…",
                    self.filename,
                    attempt,
                    self._PERMISSION_ERROR_RETRIES,
                )
                time.sleep(self._PERMISSION_ERROR_RETRY_DELAY)

    def _release_file_from_player(self, filename: str) -> None:
        """Ask the internal player to release the file handle if it holds it.

        Must be called from the main thread (e.g. from save()).

        The player is a GUI-only feature; in headless mode there is no window
        (and no player), so this is a no-op.
        """
        window = getattr(self.tagger, 'window', None)
        player = getattr(window, 'player', None)
        if player:
            player.release_file(filename)

    def _save_and_rename(self, old_filename, metadata):
        """Save the metadata."""
        config = get_config()
        # Check that file has not been removed since thread was queued
        # Also don't save if we are stopping.
        if self.state == File.State.REMOVED:
            log.debug("File not saved because it was removed: %r", self.filename)
            return None
        if self.tagger.stopping:
            log.debug("File not saved because %s is stopping: %r", PICARD_APP_NAME, self.filename)
            return None
        new_filename = old_filename
        keep_original = self._keeps_original(old_filename, config)
        if config.setting['enable_tag_saving']:
            # Detect source changes before saving (debug only)
            current = FileIdentity(old_filename)
            try:
                if current and current != self._file_identity:
                    log.warning("File externally modified: %r", old_filename)
                elif not current:
                    log.warning("File missing: %r", old_filename)
            except FileIdentityError:
                # Comparing identities may fail if the file became unreadable.
                # This is only a diagnostic check and must never abort the save.
                log.warning("Could not verify whether file was externally modified: %r", old_filename, exc_info=True)
            if not keep_original:
                self._write_tags(old_filename, metadata, config)
        # Rename files
        protected_names = set()
        companion_extensions = []
        if config.setting['rename_files'] or config.setting['move_files']:
            if keep_original:
                new_filename = self._save_copy(old_filename, metadata, config)
            else:
                new_filename = self._rename(old_filename, metadata, config.setting)
            # Rename companion files (lyrics, etc.) together with the audio file
            if new_filename != old_filename:
                companion_extensions = self._companion_extensions(config)
                protected_names = self._move_companion_files(
                    old_filename, new_filename, companion_extensions, config, keep_original=keep_original
                )
        # Move extra files (images, playlists, etc.), but leave the audio file
        # and its companions alone, they were already handled above
        self._move_additional_files(
            old_filename,
            new_filename,
            config,
            excluded_names=protected_names,
            companion_extensions=companion_extensions,
            keep_original=keep_original,
        )
        # Delete empty directories
        if config.setting['delete_empty_dirs'] and not keep_original:
            dirname = os.path.dirname(old_filename)
            try:
                emptydir.rm_empty_dir(dirname)
                head, tail = os.path.split(dirname)
                if not tail:
                    head, tail = os.path.split(head)
                while head and tail:
                    emptydir.rm_empty_dir(head)
                    head, tail = os.path.split(head)
            except OSError as why:
                log.warning("Error removing directory: %s", why)
            except emptydir.SkipRemoveDir as why:
                log.debug("Not removing empty directory: %s", why)
        # Save cover art images
        if config.setting['save_images_to_files']:
            self._save_images(os.path.dirname(new_filename), metadata)
        return new_filename

    def _write_tags(self, filename: str, metadata: Metadata, config: Config) -> None:
        """Write the metadata to the tags of filename."""
        save = partial(self._save, filename, metadata)
        if config.setting['preserve_timestamps']:
            try:
                self._retry_on_permission_error(partial(self._preserve_times, filename, save))
            except self.PreserveTimesUtimeError as why:
                log.warning(why)
        else:
            self._retry_on_permission_error(save)

    @staticmethod
    def _keeps_original(filename: str, config: Config) -> bool:
        """Returns True if saving must leave filename untouched and create a copy instead.

        Files which are already in the destination directory are saved in place,
        otherwise every save would create another copy."""
        if not config.setting['move_files'] or not config.setting['move_files_keep_originals']:
            return False
        return not is_inside_directory(filename, File._destination_directory(filename, config.setting))

    def _save_copy(self, old_filename: str, metadata: Metadata, config: Config) -> str:
        """Save the file as a tagged copy in the destination directory.

        The tags are written to a temporary file, which only gets its final name
        after everything succeeded. old_filename is never modified.

        Returns the file name of the copy."""
        new_filename = self.make_filename(old_filename, metadata, config.setting)
        new_dirname = os.path.dirname(new_filename)
        os.makedirs(new_dirname, exist_ok=True)
        new_filename = self._get_rename_destination(old_filename, new_filename, config.setting)
        log.debug("Copying file %r => %r", old_filename, new_filename)
        # Keep the extension, it can be needed to detect the format
        extension = os.path.splitext(new_filename)[1]
        fd, temp_filename = tempfile.mkstemp(prefix='.picard-', suffix=extension, dir=new_dirname)
        os.close(fd)
        try:
            shutil.copy2(old_filename, temp_filename)
            # The copy of a read-only file must still be writable
            os.chmod(temp_filename, os.stat(temp_filename).st_mode | S_IWUSR)
            if config.setting['enable_tag_saving']:
                self._write_tags(temp_filename, metadata, config)
            self._retry_on_permission_error(partial(os.replace, temp_filename, new_filename))
        except BaseException:
            try:
                os.remove(temp_filename)
            except OSError as why:
                log.warning("Failed to remove temporary file %r: %s", temp_filename, why)
            raise
        return new_filename

    def _expected_embedded_images(self) -> 'ImageList':
        """Images that should end up embedded in tags for the current metadata.

        Mirrors the rules applied when actually saving (see ImageList): per-file
        "never replace" filters may reject a new image for tags, or
        remove_images_from_tags may clear tags entirely while the image is kept
        only as an external file (and, for the CoverArtBox, in self.metadata).
        """
        images_to_save = list(self.metadata.images.to_be_saved_to_tags(previous_images=self.orig_metadata.images))
        if images_to_save:
            return ImageList(images_to_save)
        elif self.metadata.images.should_remove_images_from_tags(previous_images=self.orig_metadata.images):
            return ImageList()
        else:
            return self.orig_metadata.images.copy()

    def _saving_finished(self, result=None, error=None):
        # This save task has finished; mark it done so the selection/metadata-box
        # refresh can be coalesced to run only once, when the last file of a
        # batch save completes.
        wks = workspace()
        batch_done = wks.end_save()
        # Handle file removed before save
        # Result is None if save was skipped
        if (self.state == File.State.REMOVED or self.tagger.stopping) and result is None:
            # Still flush any deferred image aggregation if this was the last
            # file of the batch, so earlier files' parents are not left stale.
            if batch_done:
                wks.flush_saving_image_parents()
            return
        old_filename = new_filename = self.filename
        if error is not None:
            self._set_error(error)
        else:
            self.filename = new_filename = resolve_fs_path(result)
            self.base_filename = os.path.basename(new_filename)
            length = self.orig_metadata.length
            temp_info = {}
            self._copy_file_info_tags(temp_info, self.orig_metadata)
            embedded_images = self._expected_embedded_images()
            images_changed = self.orig_metadata.images != embedded_images
            # Copy new metadata to original metadata, applying format specific
            # conversions (e.g. for ID3v2.3)
            config = get_config()
            new_metadata = self._format_specific_copy(self.metadata, config.setting)
            if config.setting['clear_existing_tags']:
                self.orig_metadata = new_metadata
            else:
                self.orig_metadata.update(new_metadata)
            # Metadata.update() (and the plain replace above) leave images
            # untouched when the new list is empty, but an empty result here is
            # exactly what "removed from tags" means, so set it explicitly.
            self.orig_metadata.images = embedded_images
            # After saving deleted tags should no longer be marked deleted
            self.metadata.clear_deleted()
            self.orig_metadata.clear_deleted()
            self.orig_metadata.length = length
            self.orig_metadata['~length'] = format_time(length)
            self.orig_metadata.update(temp_info)
            self.clear_errors()
            self.clear_pending(signal=False)
            self._update_filesystem_metadata(self.orig_metadata)
            if images_changed:
                if batch_done:
                    self.metadata_images_changed.emit()
                else:
                    # During a batch save, defer cover-art re-aggregation:
                    # emitting here would make each parent container rebuild
                    # its image list over all children once per saved file
                    # (O(N^2)). Record the parents as dirty and rebuild each
                    # once when the batch finishes (see _flush_saving_image_parents).
                    self._defer_metadata_images_update()
            # run post save hook
            run_file_post_save_processors(self)

        self._file_identity = FileIdentity(self.filename)
        # Force update to ensure file status icon changes immediately after
        # save. During a batch save only refresh the (expensive)
        # selection-wide tag diff once, when the last file finishes; the
        # per-file item icon/text is always updated.
        self.update(update_selection=batch_done)

        if self.state != File.State.REMOVED:
            del wks.files[old_filename]
            wks.files[new_filename] = self

        if batch_done:
            wks.flush_saving_image_parents()

        if self.tagger.stopping:
            log.debug("Save of %r completed before stopping Picard", self.filename)

    def _defer_metadata_images_update(self):
        """Record this file's parent container(s) for a deferred, coalesced
        cover-art image re-aggregation at the end of a batch save.

        Instead of emitting metadata_images_changed now (which would make each
        parent rebuild its image list over all children), the parent chain is
        collected on the workspace and refreshed once when the batch finishes.
        """
        parent = self.parent_item
        while parent is not None:
            workspace().defer_image_parent(parent)
            # Both Cluster and Track expose the containing album via .album
            # (None when there is none), so the chain ends at the album.
            parent = getattr(parent, 'album', None)

    def _save(self, filename: str, metadata: Metadata) -> None:
        """Save the metadata."""
        raise NotImplementedError

    def _script_to_filename(self, naming_format, file_metadata, file_extension, settings=None):
        if settings is None:
            config = get_config()
            settings = config.setting
        metadata = Metadata()
        if settings['clear_existing_tags']:
            # script_to_filename_with_metadata guarantees this is not modified
            metadata = file_metadata
        else:
            metadata.copy(self.orig_metadata)
            metadata.update(file_metadata)
        (filename, new_metadata) = script_to_filename_with_metadata(
            naming_format, metadata, file=self, settings=settings
        )
        basename = os.path.basename(filename)
        if not basename:
            old_name = os.path.splitext(os.path.basename(self.filename))[0]
            filename = os.path.join(os.path.dirname(filename), old_name)
        # NOTE: the filename generated by the naming script does not have a file extension
        ext = new_metadata.get('~extension', file_extension)
        return filename + '.' + ext.lstrip('.')

    def _fixed_splitext(self, filename):
        # In case the filename is blank and only has the extension
        # the real extension is in new_filename and ext is blank
        new_filename, ext = os.path.splitext(filename)
        if ext == '' and new_filename.lower() in self.EXTENSIONS:
            ext = new_filename
            new_filename = ''
        return new_filename, ext

    def _clean_file_extension(self, filename):
        """Takes a filename and converts the extension to lowercase.

        If the file has no extension a default extension for the format is used.

        Args:
            filename: The filename

        Returns: A tuple containing the filename with fixed extension and the extension itself.
        """
        filename, ext = self._fixed_splitext(filename)
        if not ext and self.EXTENSIONS:
            ext = self.EXTENSIONS[0]
        ext = ext.lower()
        return (filename + ext, ext)

    def _format_filename(self, new_dirname, new_filename, metadata, settings, naming_format):
        old_filename = new_filename
        new_filename, ext = self._clean_file_extension(new_filename)

        if naming_format:
            new_filename = self._script_to_filename(naming_format, metadata, ext, settings)
            if not settings['rename_files']:
                new_filename = os.path.join(os.path.dirname(new_filename), old_filename)
            if not settings['move_files']:
                new_filename = os.path.basename(new_filename)
            win_compat = IS_WIN or settings['windows_compatibility']
            win_shorten_path = win_compat and not settings['windows_long_paths']
            new_filename = make_short_filename(new_dirname, new_filename, win_shorten_path=win_shorten_path)
            new_filename = make_save_path(new_filename, win_compat=win_compat, mac_compat=IS_MACOS)
        return new_filename

    @staticmethod
    def _destination_directory(filename: str, settings) -> str:
        """Returns the directory files are moved to. A relative one is relative to the folder of filename."""
        directory = settings['move_files_to']
        if not is_absolute_path(directory):
            directory = os.path.join(os.path.dirname(filename), directory)
        return directory

    def make_filename(self, filename, metadata, settings=None, naming_format=None):
        """Constructs file name based on metadata and file naming formats."""
        if settings is None:
            config = get_config()
            settings = config.setting
        if naming_format is None:
            naming_format = get_file_naming_script(settings)
        if settings['move_files']:
            new_dirname = self._destination_directory(filename, settings)
        else:
            new_dirname = os.path.dirname(filename)
        new_filename = os.path.basename(filename)

        if settings['rename_files'] or settings['move_files']:
            new_filename = self._format_filename(new_dirname, new_filename, metadata, settings, naming_format)

        new_path = os.path.join(new_dirname, new_filename)
        return normpath(new_path, realpath=False)

    def _rename(self, old_filename, metadata, settings):
        new_filename = self.make_filename(old_filename, metadata, settings)
        if old_filename == new_filename or is_same_file_location(old_filename, new_filename):
            return old_filename

        new_dirname = os.path.dirname(new_filename)
        os.makedirs(new_dirname, exist_ok=True)
        new_filename = self._get_rename_destination(old_filename, new_filename, settings)
        log.debug("Moving file %r => %r", old_filename, new_filename)
        self._move_with_retry(old_filename, new_filename)
        return new_filename

    def _get_rename_destination(self, old_filename, new_filename, settings):
        return get_available_filename(
            new_filename,
            old_filename,
            companion_extensions=self.COMPANION_EXTENSIONS,
            allow_overwrite=settings['move_overwrite_existing_files'],
        )

    def _move_with_retry(self, old_filename: str, new_filename: str) -> None:
        """Move a file, retrying on PermissionError (Windows).

        On cross-drive moves, shutil.move copies then deletes. If the delete
        fails (source locked), a copy is left at the destination. Clean it up
        before retrying.
        """
        if not IS_WIN:
            move_ensure_casing(old_filename, new_filename)
            return
        for attempt in range(1, self._PERMISSION_ERROR_RETRIES + 1):
            try:
                move_ensure_casing(old_filename, new_filename)
                return
            except PermissionError:
                if attempt >= self._PERMISSION_ERROR_RETRIES:
                    raise
                # Clean up partial copy at destination from failed cross-drive move
                if (
                    os.path.exists(new_filename)
                    and os.path.exists(old_filename)
                    and not samefile(old_filename, new_filename)
                ):
                    os.remove(new_filename)
                log.warning(
                    "Permission denied on %r, retrying (%d/%d)…",
                    old_filename,
                    attempt,
                    self._PERMISSION_ERROR_RETRIES,
                )
                time.sleep(self._PERMISSION_ERROR_RETRY_DELAY)

    def _save_images(self, dirname, metadata):
        """Save the cover images to disk."""
        counters = Counter()
        for image in metadata.images.to_be_saved_to_files(previous_images=self.orig_metadata.images):
            image.save(dirname, metadata, counters)

    @staticmethod
    def _companion_extensions(config: Config) -> list[str]:
        """Returns the companion file extensions, each with a single leading dot.

        These are the user configured extensions followed by the ones
        registered by plugins. The casing is kept, so on case sensitive file
        systems .LRC can be configured to match song.LRC. Invalid entries and
        extensions of supported audio formats are dropped with a warning."""
        extensions = []
        for entry in (*config.setting['companion_file_extensions'], *track_companion_extensions()):
            ext = normalize_companion_extension(entry)
            if ext is None:
                log.warning("Ignoring invalid companion file extension %r", entry)
            elif is_supported_audio_extension(ext):
                log.warning("Ignoring companion file extension %r, it belongs to an audio format", entry)
            elif ext not in extensions:
                extensions.append(ext)
        return extensions

    def _companion_files_moves(
        self, old_filename: str, new_filename: str, extensions: Iterable[str]
    ) -> Iterator[CompanionMove]:
        """Yields a CompanionMove for every possible companion file.

        Format specific companions (e.g. WavPack .wvc) replace the extension.
        Configured companions are checked both with the extension replaced
        (song.lrc) and, if the audio file has an extension, appended to the
        full file name (song.mp3.asd)."""
        has_extension = bool(os.path.splitext(old_filename)[1])
        for ext in self.COMPANION_EXTENSIONS:
            yield CompanionMove(replace_extension(old_filename, ext), replace_extension(new_filename, ext), True)
        for ext in extensions:
            yield CompanionMove(replace_extension(old_filename, ext), replace_extension(new_filename, ext), False)
            if has_extension:
                yield CompanionMove(old_filename + ext, new_filename + ext, False)

    @staticmethod
    def _path_identity(path: str) -> tuple[int, int] | None:
        """Returns (st_dev, st_ino) of an existing file, or None."""
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return (stat.st_dev, stat.st_ino)

    def _move_companion_files(
        self,
        old_filename: str,
        new_filename: str,
        extensions: Iterable[str],
        config: Config,
        *,
        keep_original: bool = False,
    ) -> set[str]:
        """Rename and move companion files, like lyrics, together with the audio file.

        With keep_original the companion files are copied instead.

        The new name always follows the audio file's new name, so the pair
        stays together. Only the exact file names are checked, there is no
        directory scan.

        extensions are the companion extensions in use, see _companion_extensions.

        Returns the file names the additional files move must leave alone.
        These are the old and new names of the audio file and of its
        companions, whether the companions were moved, skipped or failed."""
        if old_filename == new_filename:
            return set()
        protected_names = {os.path.basename(old_filename), os.path.basename(new_filename)}
        overwrite = config.setting['move_overwrite_existing_files']
        # The audio file itself is never a companion. It has already been
        # renamed, so check both names.
        audio_identities = {self._path_identity(old_filename), self._path_identity(new_filename)} - {None}
        # Different names can point to the same file: .lrc and .LRC both
        # configured on a case insensitive file system, or .wvc both configured
        # and built in. Each file is only handled once.
        seen = set()
        for move in self._companion_files_moves(old_filename, new_filename, extensions):
            old_path = move.old_path
            if move.is_format_companion:
                # Even without a companion an unrelated file must not take its name
                protected_names |= move.names
            if not os.path.isfile(old_path):
                continue
            identity = self._path_identity(old_path)
            if identity is None or identity in audio_identities or identity in seen:
                continue
            seen.add(identity)
            # FIXME we shouldn't do this from a thread!
            if workspace().files.get(old_path):
                log.debug("File loaded in the tagger, not moving %r", old_path)
                continue
            protected_names |= move.names
            self._move_companion_file(move, overwrite, keep_original=keep_original)
        return protected_names

    def _move_companion_file(self, move: CompanionMove, overwrite: bool, *, keep_original: bool = False) -> None:
        """Moves or copies one existing companion file, keeping any file at the new name unless overwrite is set."""
        old_path, new_path, is_format_companion = move
        # Forgotten again once it was moved
        self._unmoved_companions.add(old_path)
        try:
            if os.path.isdir(new_path):
                log.warning("%r is a directory, not moving %r", new_path, old_path)
                return
            # Without overwrite an existing file is kept, like for additional
            # files. Using another name like "song (1).lrc" would break the
            # pairing. The names of format companions were checked together
            # with the audio file and never replace an existing file.
            if (is_format_companion or not overwrite) and not is_filename_available(new_path, old_path):
                log.warning("File %r already exists, not moving %r", new_path, old_path)
                return
            if keep_original:
                log.debug("Copying companion file %r => %r", old_path, new_path)
                shutil.copy2(old_path, new_path)
            else:
                log.debug("Moving companion file %r => %r", old_path, new_path)
                move_ensure_casing(old_path, new_path)
            self._unmoved_companions.discard(old_path)
        except OSError as why:
            log.error("Failed to move companion file %r: %s", old_path, why)

    @staticmethod
    def _companion_names_of_loaded_files(path: str, folder_names: Iterable[str], extensions: Iterable[str]) -> set[str]:
        """Returns the possible companion file names of all files in path that are loaded in Picard.

        Those are moved when the file they belong to is saved."""
        names = set()
        for name in folder_names:
            filename = os.path.join(path, name)
            # FIXME we shouldn't do this from a thread!
            file = workspace().files.get(filename)
            if file:
                for move in file._companion_files_moves(filename, filename, extensions):
                    names |= move.names
        return names

    def _unmoved_companion_names(self, path: str) -> set[str]:
        """Returns the names of the companion files in path that could not be moved with their audio file."""
        names = set()
        for companion in tuple(self._unmoved_companions):
            folder, name = os.path.split(companion)
            if folder != path:
                continue
            if os.path.exists(companion):
                names.add(name)
            else:
                # Moved or deleted by the user, a new file with this name is unrelated
                self._unmoved_companions.discard(companion)
        return names

    def _move_additional_files(
        self,
        old_filename: str,
        new_filename: str,
        config: Config,
        *,
        excluded_names: Iterable[str] = (),
        companion_extensions: Iterable[str] = (),
        keep_original: bool = False,
    ) -> None:
        """Move extra files, like images, playlists…

        With keep_original the files are copied instead."""
        if config.setting['move_files'] and config.setting['move_additional_files']:
            new_path = os.path.dirname(new_filename)
            old_path = os.path.dirname(old_filename)
            if new_path != old_path and not self._is_same_directory(old_path, new_path):
                patterns_string = config.setting['move_additional_files_pattern']
                patterns = self._compile_move_additional_files_pattern(patterns_string)
                try:
                    moves = self._get_additional_files_moves(
                        old_path,
                        new_path,
                        patterns,
                        excluded_names=excluded_names,
                        companion_extensions=companion_extensions,
                    )
                    self._apply_additional_files_moves(
                        moves, config.setting['move_overwrite_existing_files'], keep_original=keep_original
                    )
                except OSError as why:
                    log.error("Failed to scan %r: %s", old_path, why)

    @staticmethod
    def _is_same_directory(path1, path2):
        """Returns True if both paths refer to the same existing directory.

        Different paths can point to the same directory, e.g. a network share
        accessed via UNC path and via a mapped drive letter on Windows.
        """
        try:
            return samefile(path1, path2)
        except OSError:
            return False

    @staticmethod
    def _compile_move_additional_files_pattern(patterns_string):
        return {
            (re.compile(fnmatch.translate(pattern), re.IGNORECASE), pattern.startswith('.'))
            for pattern in set(patterns_string.lower().split())
        }

    def _get_additional_files_moves(
        self,
        old_path: str,
        new_path: str,
        patterns: set[tuple[re.Pattern[str], bool]],
        *,
        excluded_names: Iterable[str] = (),
        companion_extensions: Iterable[str] = (),
    ) -> Iterator[tuple[str, str]]:
        if not patterns:
            return
        folder_names = os.listdir(old_path)
        excluded = {
            unicodedata.normalize("NFC", name).casefold()
            for name in (
                *excluded_names,
                *self._unmoved_companion_names(old_path),
                # Don't separate companion files from other loaded files
                *self._companion_names_of_loaded_files(old_path, folder_names, companion_extensions),
            )
        }
        for name in folder_names:
            old_file_path = os.path.join(old_path, name)
            if unicodedata.normalize("NFC", name).casefold() in excluded:
                log.debug("Skipping additional file with protected name: %r", old_file_path)
                continue
            is_hidden = name.startswith('.')
            for pattern_regex, match_hidden in patterns:
                if is_hidden and not match_hidden:
                    continue
                if pattern_regex.match(name):
                    yield (old_file_path, os.path.join(new_path, name))
                    break  # we are done with this file

    def _apply_additional_files_moves(self, moves, overwrite_existing_files=False, *, keep_original: bool = False):
        for old_file_path, new_file_path in moves:
            # FIXME we shouldn't do this from a thread!
            if workspace().files.get(old_file_path):
                log.debug("File loaded in the tagger, not moving %r", old_file_path)
                continue
            if keep_original and self._is_already_copied(old_file_path, new_file_path):
                continue
            if not overwrite_existing_files and os.path.exists(new_file_path):
                log.warning("File %r already exists, not moving %r", new_file_path, old_file_path)
                continue
            try:
                if keep_original:
                    log.debug("Copying %r to %r", old_file_path, new_file_path)
                    self._copy_additional_file(old_file_path, new_file_path)
                else:
                    log.debug("Moving %r to %r", old_file_path, new_file_path)
                    shutil.move(old_file_path, new_file_path)
            except OSError as why:
                log.error("Failed to move %r to %r: %s", old_file_path, new_file_path, why)

    @staticmethod
    def _is_already_copied(old_path: str, new_path: str) -> bool:
        """Returns True if new_path is a copy of old_path.

        The additional files stay in the source folder, so they are found again
        for every audio file saved from there. For directories only the
        existence is checked."""
        try:
            if os.path.isdir(old_path):
                return os.path.isdir(new_path)
            return os.path.isfile(new_path) and filecmp.cmp(old_path, new_path, shallow=False)
        except OSError:
            return False

    @staticmethod
    def _copy_additional_file(old_path: str, new_path: str) -> None:
        if os.path.isdir(old_path):
            shutil.copytree(old_path, new_path)
        else:
            shutil.copy2(old_path, new_path)

    def remove(self, from_parent_item=True):
        if from_parent_item and self.parent_item:
            log.debug("Removing %r from %r", self, self.parent_item)
            self.parent_item.remove_file(self)
        services().acoustid_manager.remove(self)
        services().isrc_submit_manager.remove(self)
        self.state = File.State.REMOVED

    def move(self, to_parent_item):
        # To be able to move a file the target must implement add_file(file)
        if hasattr(to_parent_item, 'add_file') and to_parent_item != self.parent_item:
            log.debug("Moving %r from %r to %r", self, self.parent_item, to_parent_item)
            self.clear_lookup_task()
            services().acoustid_client.stop_analyze(self)
            new_album = True
            if self.parent_item:
                new_album = self.parent_item.album != to_parent_item.album
                self.clear_pending()
                self.parent_item.remove_file(self, new_album=new_album)
            self.parent_item = to_parent_item
            if self.parent_item:
                self.parent_item.add_file(self, new_album=new_album)
            self.acoustid_update()
            self.isrc_update()
            return True
        else:
            return False

    def _move(self, to_parent_item):
        if to_parent_item != self.parent_item:
            log.debug("Moving %r from %r to %r", self, self.parent_item, to_parent_item)
            if self.parent_item:
                self.parent_item.remove_file(self)
            self.parent_item = to_parent_item
            self.acoustid_update()
            self.isrc_update()

    def set_acoustid_fingerprint(self, fingerprint, length=None):
        if not fingerprint:
            self.acoustid_fingerprint = None
            self.acoustid_length = 0
            services().acoustid_manager.remove(self)
        elif fingerprint != self.acoustid_fingerprint:
            self.acoustid_fingerprint = fingerprint
            self.acoustid_length = length or self.metadata.length // 1000
            services().acoustid_manager.add(self, None)
            self.acoustid_update()
        config = get_config()
        if config.setting['save_acoustid_fingerprints']:
            self.metadata['acoustid_fingerprint'] = fingerprint

    def acoustid_update(self):
        recording_id = None
        if self.parent_item and self.parent_item.can_link_fingerprint:
            recording_id = self.parent_item.orig_metadata['musicbrainz_recordingid']
            if not recording_id:
                recording_id = self.metadata['musicbrainz_recordingid']
        services().acoustid_manager.update(self, recording_id)
        self.update_item()

    def isrc_update(self):
        """Update ISRC submission state based on current file-to-track match."""
        if not self.parent_item or not self.parent_item.can_link_fingerprint:
            services().isrc_submit_manager.remove(self)
            return
        recording_id = self.parent_item.orig_metadata['musicbrainz_recordingid']
        if not recording_id:
            return
        file_isrcs = self.orig_metadata.getall('isrc')
        if not file_isrcs:
            return
        mb_isrcs = self.parent_item.orig_metadata.getall('isrc')
        if len(file_isrcs) > 1:
            log.debug(
                "ISRC submission: %r has %d ISRCs, checking for new ones against MB",
                self,
                len(file_isrcs),
            )
        log.debug_if(
            DebugOpt.ISRC,
            "ISRC isrc_update: %r, recording=%s, file_isrcs=%r, mb_isrcs=%r",
            self,
            recording_id,
            file_isrcs,
            mb_isrcs,
        )
        services().isrc_submit_manager.add(self, recording_id, file_isrcs, mb_isrcs)

    @classmethod
    def supports_tag(cls, name: str) -> bool:
        """Returns whether tag ``name`` can be saved to the file."""
        return True

    def is_saved(self) -> bool:
        # Only the state matters: a NORMAL file can have a similarity below 1.0
        # (e.g. a track length mismatch) although nothing needs to be written.
        return self.state == File.State.NORMAL

    def _tags_to_update(self, ignored_tags):
        for name in set(self.metadata) | set(self.orig_metadata):
            if name.startswith('~'):
                continue
            if name in ignored_tags:
                continue
            if not self.supports_tag(name):
                continue
            yield name

    def update(self, signal=True, update_selection=True):
        if not (self.state == File.State.ERROR and self.errors):
            config = get_config()
            clear_existing_tags = config.setting['clear_existing_tags']
            ignored_tags = set(config.setting['compare_ignore_tags'])
            min_length_diff_ms = config.setting['ignore_track_duration_difference_under'] * 1000

            # A length mismatch above the tolerance lowers the confidence in the
            # match, also if no tag will change (e.g. swapped audio in files with
            # otherwise correct tags, PICARD-3603). It is applied as a multiplier:
            # a weighted part would dilute the penalty of other changed tags,
            # and its effect would depend on the number of tags.
            length_factor = 1.0
            orig_length = self.orig_metadata.length
            new_length = self.metadata.length
            if orig_length and new_length and '~length' not in ignored_tags:
                length_score_value = length_score(orig_length, new_length, min_length_diff_ms)
                length_factor = LENGTH_CHANGE_PENALTY_FLOOR + (1.0 - LENGTH_CHANGE_PENALTY_FLOOR) * length_score_value
            self.length_mismatch = length_factor < 1.0

            for name in self._tags_to_update(ignored_tags):
                new_values = self.format_specific_metadata(self.metadata, name, config.setting)
                if not (new_values or clear_existing_tags or name in self.metadata.deleted_tags):
                    continue
                # Format the original values too, as picard/tagdiff.py does; ID3v2.3 joins multi-value tags on save
                orig_values = self.format_specific_metadata(self.orig_metadata, name, config.setting)
                if orig_values != new_values:
                    self.similarity = self.orig_metadata.compare_changes(self.metadata, ignored_tags) * length_factor
                    if self.state == File.State.NORMAL:
                        self.state = File.State.CHANGED
                    break
            else:
                self.similarity = length_factor
                if self.state in {File.State.CHANGED, File.State.NORMAL}:
                    if self.metadata.images and self.orig_metadata.images != self._expected_embedded_images():
                        self.state = File.State.CHANGED
                    else:
                        self.state = File.State.NORMAL
        if signal:
            log.debug("Updating file %r", self)
            self.update_item(update_selection=update_selection)

    @property
    def can_save(self) -> bool:
        """Return if this object can be saved."""
        return True

    @property
    def can_remove(self) -> bool:
        """Return if this object can be removed."""
        return True

    @property
    def can_edit_tags(self) -> bool:
        """Return if this object supports tag editing."""
        return True

    @property
    def can_analyze(self) -> bool:
        """Return if this object can be fingerprinted."""
        return True

    @property
    def can_autotag(self) -> bool:
        return True

    @property
    def can_refresh(self) -> bool:
        return False

    @property
    def can_view_info(self) -> bool:
        return True

    def _info(self, metadata: Metadata, file: FileType):
        if (length := getattr(file.info, 'length', None)) is not None:
            metadata.length = int(length * 1000)
        if bitrate := getattr(file.info, 'bitrate', None):
            metadata['~bitrate'] = bitrate / 1000.0
        if sample_rate := getattr(file.info, 'sample_rate', None):
            metadata['~sample_rate'] = sample_rate
        if channels := getattr(file.info, 'channels', None):
            metadata['~channels'] = channels
        if bits_per_sample := getattr(file.info, 'bits_per_sample', None):
            metadata['~bits_per_sample'] = bits_per_sample
        if self.NAME:
            metadata['~format'] = self.NAME
        else:
            metadata['~format'] = self.__class__.__name__.replace('File', '')
        self._update_filesystem_metadata(metadata)

    @classmethod
    def score(cls, filename: str, fileobj: IO[bytes], header_data: bytes) -> int:
        """Used to guess if the provided file matches this file format.

        If Picard needs to choose between multiple file formats it uses the returned
        score to select one. The score is an integer, and typically implementations
        check if the file extension matches and whether there are some expected
        magic bytes in the header data.

        When implementing a new file format by sub-classing `File`:

        1. If the new format is based on the mutagen library, set the class `_File`
           attribute to the mutagen file type class being used. You don't need to
           override this score method then. The default implementation will use the
           `score` method in the mutagen file type class.
        2. If you are implementing a file format without using mutagen, the default
           implementation of `score` will only check whether the file extension of the
           passed `filename` matches any extension in the class `EXTENSION` attribute.
           For better matching you can override `score`. A typical implementation will
           check for matching file extension and some magic bytes in the provided
           header_data.

        Example:

            @classmethod
            def score(cls, filename: str, fileobj: FileIO, header_data: bytes) -> int:
                filename = filename.lower()
                return return header.startswith(b"qoaf") + filename.lower().endswith(".qoa")

        Args:
            filename: Path to the file to check.
            fileobj: An open file handle for reading from the file.
            header_data: This will be passed some bytes form the file header. By
              default Picard passed in the first 128 bytes of data.
        """
        mutagen_file = getattr(cls, '_File', None)
        if mutagen_file and hasattr(mutagen_file, 'score'):
            return mutagen_file.score(str(filename), fileobj, header_data)
        else:
            _name, ext = os.path.splitext(filename)
            return ext.lower() in cls.EXTENSIONS

    def _update_filesystem_metadata(self, metadata):
        metadata['~filepath'] = self.filename
        metadata['~dirname'] = os.path.dirname(self.filename)
        filename_no_ext, extension = os.path.splitext(os.path.basename(self.filename))
        metadata['~filename'] = filename_no_ext
        metadata['~extension'] = extension.lower()[1:]

        filename_encoded = self.filename
        try:
            metadata['~filesize'] = os.path.getsize(filename_encoded)

            created = _file_created_time(filename_encoded)
            created_timestamp = time.strftime(DEFAULT_TIME_FORMAT, time.localtime(created))
            metadata['~file_created_timestamp'] = created_timestamp

            modified = os.path.getmtime(filename_encoded)
            modified_timestamp = time.strftime(DEFAULT_TIME_FORMAT, time.localtime(modified))
            metadata['~file_modified_timestamp'] = modified_timestamp
        except OSError as ex:
            log.error(f"File access error: {ex}")

    @property
    def state(self) -> 'File.State':
        """Current state of the File object"""
        return self._state

    @state.setter
    def state(self, state: 'File.State') -> None:
        if state == self._state:
            return
        if state == File.State.PENDING:
            File.num_pending_files += 1
            workspace_events().tagger_stats_changed.emit()
        elif self._state == File.State.PENDING:
            File.num_pending_files -= 1
            workspace_events().tagger_stats_changed.emit()
        self._state = state

    def column(self, column: str) -> str:
        value = super().column(column)
        if column == 'title' and not value:
            return self.base_filename
        if not value and not get_config().setting['clear_existing_tags']:
            value = self.orig_metadata[column]
        elif tagvar := ALL_TAGS.tagvar_from_name(column):
            if tagvar and tagvar.is_file_info:
                value = self.orig_metadata[column]
        if column == '~filesize':
            try:
                value = bytes2human.binary(value)
            except ValueError:
                pass
        elif column == '~bitrate':
            try:
                if value:
                    value = f"{float(value):.0f} kbps"
            except (ValueError, TypeError):
                pass
        return value

    def _lookup_finished(self, lookuptype, document, http, error):
        self._lookup_task = None

        if self.state == File.State.REMOVED:
            return
        if error:
            log.error(
                "Network error encountered during the lookup for %s. Error code: %s",
                self.filename,
                error,
            )
        try:
            tracks = document['recordings']
        except (KeyError, TypeError):
            tracks = None

        def statusbar(message):
            notifier().status_message(
                message,
                {'filename': self.filename},
                timeout=3000,
            )

        if tracks:
            if lookuptype == File.LookupType.ACOUSTID:
                min_similarity = 0
                min_margin = 0
            else:
                config = get_config()
                min_similarity = config.setting['match_min_similarity']
                min_margin = config.setting['match_min_margin']

            trackmatch, reason = self._match_to_track(tracks, min_similarity=min_similarity, min_margin=min_margin)
            if trackmatch is None:
                statusbar(N_('No matching tracks for file "%(filename)s"'))
            else:
                if reason == 'ambiguous':
                    statusbar(N_('Best match for file "%(filename)s" is ambiguous'))
                else:
                    statusbar(N_('File "%(filename)s" identified!'))
                (recording_id, release_group_id, release_id, acoustid, node) = trackmatch
                if lookuptype == File.LookupType.ACOUSTID:
                    self.metadata['acoustid_id'] = acoustid
                    services().acoustid_manager.add(self, recording_id)
                if release_group_id is not None:
                    wks = workspace()
                    releasegroup = wks.get_release_group_by_id(release_group_id)
                    releasegroup.loaded_albums.add(release_id)
                    wks.move_file_to_track(self, release_id, recording_id)
                else:
                    workspace().move_file_to_nat(self, recording_id)
        else:
            statusbar(N_('No matching tracks for file "%(filename)s"'))

        self.clear_pending()

    def _match_to_track(self, tracks, min_similarity=0, min_margin=0):
        """Match file to best track candidate.

        Returns:
            (trackmatch_tuple, None) on success,
            (None, reason) on rejection where reason is 'below_floor' or 'ambiguous'.
        """
        # multiple matches -- calculate similarities to each of them
        all_matches = [compare_to_track(self.metadata, track, FILE_COMPARISON_WEIGHTS) for track in tracks]
        all_matches.sort(key=lambda m: m.similarity, reverse=True)

        if dbg := log.debug_if(DebugOpt.MATCHING):
            dbg(
                "match_to_track: file=%r, %d candidates, min_sim=%.3f, min_margin=%.3f",
                self.filename,
                len(all_matches),
                min_similarity,
                min_margin,
            )
            dbg(
                "  file meta: title=%r artist=%r tracknumber=%r length=%r",
                self.metadata.get('title', ''),
                self.metadata.get('artist', ''),
                self.metadata.get('tracknumber', ''),
                self.metadata.length,
            )
            prefs = get_config().setting
            dbg(
                "  prefs: countries=%s formats=%s types=%s discouraged=%s",
                prefs['preferred_release_countries'],
                prefs['preferred_release_formats'],
                prefs['preferred_release_types'],
                prefs['discouraged_release_types'],
            )
            for i, m in enumerate(all_matches[:5]):
                title = '?'
                mbid = '?'
                if m.track:
                    title = m.track.get('title', '?')
                    mbid = m.track.get('id', '?')
                dbg("  #%d %s  %r (%s)", i + 1, _format_sim_breakdown(m), title, mbid)

        no_match = SimMatchTrack(similarity=-1, releasegroup=None, release=None, track=None)
        best_match = find_best_match_with_margin(
            iter(all_matches), no_match, min_similarity=min_similarity, min_margin=min_margin
        )

        if best_match.result is no_match:
            log.debug_if(
                DebugOpt.MATCHING,
                "  REJECTED (%s): best=%.4f",
                best_match.reason,
                best_match.similarity,
            )
            return None, best_match.reason
        else:
            if best_match.reason == 'ambiguous':
                log.debug_if(
                    DebugOpt.MATCHING,
                    "  AMBIGUOUS: best=%.4f",
                    best_match.similarity,
                )
            track_id = best_match.result.track['id']
            release_group_id, release_id, node = None, None, None
            acoustid = best_match.result.track.get('acoustid', None)

            if best_match.result.release:
                release_group_id = best_match.result.releasegroup['id']
                release_id = best_match.result.release['id']
            elif 'title' in best_match.result.track:
                node = best_match.result.track
            return (track_id, release_group_id, release_id, acoustid, node), best_match.reason

    def lookup_metadata(self):
        """Try to identify the file using the existing metadata."""
        if self._lookup_task:
            return
        notifier().status_message(
            N_("Looking up the metadata for file %(filename)s …"),
            {'filename': self.filename},
        )
        self.clear_lookup_task()
        metadata = self.metadata
        self.set_pending()
        config = get_config()
        self._lookup_task = services().mb_api.find_tracks(
            partial(self._lookup_finished, File.LookupType.METADATA),
            track=metadata['title'],
            artist=metadata['artist'],
            release=metadata['album'],
            tnum=metadata['tracknumber'],
            tracks=metadata['totaltracks'],
            qdur=str(metadata.length // 2000),
            isrc=metadata['isrc'],
            limit=config.setting['query_limit'],
        )

    def clear_lookup_task(self):
        if self._lookup_task:
            services().webservice.abort_task(self._lookup_task)
            self._lookup_task = None

    def set_pending(self):
        if self.state != File.State.REMOVED:
            self.state = File.State.PENDING
            self.update_item(update_selection=False)

    def clear_pending(self, signal=True):
        if self.state == File.State.PENDING:
            self.state = File.State.NORMAL
            # Update file to recalculate changed state
            self.update(signal=False)
            if signal:
                self.update_item(update_selection=False)

    def update_item(self, update_selection=True):
        if self.ui_item:
            self.ui_item.update(update_selection=update_selection)

    def iterfiles(self, save=False):
        yield self

    # --- Per-format feature toggles ---
    def is_date_sanitization_enabled(self) -> bool:
        """Determine whether date sanitization should be applied.

        Returns
        -------
        bool
            True if sanitization should be applied for this file's format, False otherwise.

        Notes
        -----
        This respects the per-format user configuration keyed by ``FORMAT_KEY``.
        If the current format does not support toggling (i.e.,
        ``DATE_SANITIZATION_TOGGLEABLE`` is False) or ``FORMAT_KEY`` is not set,
        this method returns True.
        """
        # If this format does not support toggling, always treat as enabled
        if not getattr(self.__class__, 'DATE_SANITIZATION_TOGGLEABLE', False):
            return True

        # If the format key is not set, always treat as enabled
        format_key = getattr(self.__class__, 'FORMAT_KEY', None)
        if not format_key:
            return True

        disabled = get_config().setting['disable_date_sanitization_formats']
        return format_key not in disabled


file_post_load_processors = PluginFunctions[[File], None](label='file_post_load_processors')
file_post_addition_to_track_processors = PluginFunctions[['Track', File], None](
    label='file_post_addition_to_track_processors'
)
file_post_removal_to_track_processors = PluginFunctions[['Track', File], None](
    label='file_post_removal_from_track_processors'
)
file_pre_save_processors = PluginFunctions[[File], None](label='file_pre_save_processors')
file_post_save_processors = PluginFunctions[[File], None](label='file_post_save_processors')


def run_file_post_load_processors(file_object: File):
    file_post_load_processors.run(file_object)


def run_file_post_addition_to_track_processors(track_object: 'Track', file_object: File):
    file_post_addition_to_track_processors.run(track_object, file_object)


def run_file_post_removal_from_track_processors(track_object: 'Track', file_object: File):
    file_post_removal_to_track_processors.run(track_object, file_object)


def run_file_pre_save_processors(file_object: File):
    file_pre_save_processors.run(file_object)


def run_file_post_save_processors(file_object: File):
    file_post_save_processors.run(file_object)
