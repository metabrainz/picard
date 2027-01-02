# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2013-2014 Ionuț Ciocîrlan
# Copyright (C) 2013-2014, 2018-2026 Laurent Monin
# Copyright (C) 2014 Michael Wiencek
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2017 Ville Skyttä
# Copyright (C) 2018 Antonio Larrosa
# Copyright (C) 2019-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2022 Bob Swift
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


from enum import IntEnum
import math
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import unicodedata

from PyQt6.QtCore import QStandardPaths

from picard.const.sys import (
    IS_LINUX,
    IS_MACOS,
    IS_WIN,
)
from picard.util import (
    WIN_MAX_DIRPATH_LEN,
    WIN_MAX_FILEPATH_LEN,
    WIN_MAX_NODE_LEN,
    _io_encoding,
    is_unc_path,
    samefile,
)


if IS_WIN:
    import pywintypes
    import win32api
else:
    pywintypes = None
    win32api = None


def _get_utf16_length(text: str | bytes) -> int:
    """Returns the number of code points used by a unicode object in its
    UTF-16 representation.
    """
    if isinstance(text, bytes):
        return len(text)
    # if this is a narrow Python build, len will in fact return exactly
    # what we're looking for
    if sys.maxunicode == 0xFFFF:
        return len(text)
    # otherwise, encode the string in UTF-16 using the system's endianness,
    # and divide the resulting length by 2
    return len(text.encode("utf-16%ce" % sys.byteorder[0])) // 2


def _shorten_to_utf16_length(text: str, length: int) -> str:
    """Truncates a str object to the given number of UTF-16 code points."""
    assert isinstance(text, str), "This function only works on unicode"
    # if this is a narrow Python build, regular slicing will do exactly
    # what we're looking for
    if sys.maxunicode == 0xFFFF:
        shortened = text[:length]
        # before returning, we need to check if we didn't cut in the middle
        # of a surrogate pair
        last = shortened[-1:]
        if last and 0xD800 <= ord(last) <= 0xDBFF:
            # it's a leading surrogate alright
            return shortened[:-1]
        # else...
        return shortened
    # otherwise, encode the string in UTF-16 using the system's endianness,
    # and shorten by twice the length
    enc = "utf-16%ce" % sys.byteorder[0]
    shortened = text.encode(enc)[: length * 2]
    # if we hit a surrogate pair, get rid of the last codepoint
    last = shortened[-2:]
    if last and 0xD800 <= struct.unpack("=H", last)[0] <= 0xDBFF:
        shortened = shortened[:-2]
    return shortened.decode(enc)


def _shorten_to_utf16_nfd_length(text: str, length: int) -> str:
    text = unicodedata.normalize('NFD', text)
    newtext = _shorten_to_utf16_length(text, length)
    # if the first cut-off character was a combining one, remove our last
    try:
        if unicodedata.combining(text[len(newtext)]):
            newtext = newtext[:-1]
    except IndexError:
        pass
    return unicodedata.normalize('NFC', newtext)


_re_utf8 = re.compile(r'^utf([-_]?8)$', re.IGNORECASE)


def _shorten_to_bytes_length(text: str, length: int) -> str:
    """Truncates a unicode object to the given number of bytes it would take
    when encoded in the "filesystem encoding".
    """
    assert isinstance(text, str), "This function only works on unicode"
    raw = os.fsencode(text)
    # maybe there's no need to truncate anything
    if len(raw) <= length:
        return text
    # or maybe there's nothing multi-byte here
    if len(raw) == len(text):
        return text[:length]
    # if we're dealing with utf-8, we can use an efficient algorithm
    # to deal with character boundaries
    if _re_utf8.match(_io_encoding):
        i = length
        # a UTF-8 intermediate byte starts with the bits 10xxxxxx,
        # so ord(char) & 0b11000000 = 0b10000000
        while i > 0 and (raw[i] & 0xC0) == 0x80:
            i -= 1
        return os.fsdecode(raw[:i])
    # finally, a brute force approach
    i = length
    while i > 0:
        try:
            return os.fsdecode(raw[:i])
        except UnicodeDecodeError:
            pass
        i -= 1
    # hmm. we got here?
    return ""


class ShortenMode(IntEnum):
    BYTES = 0
    UTF16 = 1
    UTF16_NFD = 2


def shorten_filename(filename: str | bytes, length: int, mode: ShortenMode) -> str | bytes:
    """Truncates a filename to the given number of thingies,
    as implied by `mode`.
    """
    if isinstance(filename, bytes):
        return filename[:length]
    if mode == ShortenMode.BYTES:
        return _shorten_to_bytes_length(filename, length)
    if mode == ShortenMode.UTF16:
        return _shorten_to_utf16_length(filename, length)
    if mode == ShortenMode.UTF16_NFD:
        return _shorten_to_utf16_nfd_length(filename, length)
    raise ValueError(f"string given with unknown shorten mode {mode}")


def shorten_path(path: str, length: int, mode: ShortenMode) -> str:
    """Reduce path nodes' length to given limit(s).

    path: Absolute or relative path to shorten.
    length: Maximum number of code points / bytes allowed in a node.
    mode: One of the enum values from ShortenMode.
    """

    def shorten(name, length):
        return name and shorten_filename(name, length, mode).strip() or ""

    dirpath, filename = os.path.split(path)
    fileroot, ext = os.path.splitext(filename)
    return os.path.join(
        os.path.join(*[shorten(node, length) for node in dirpath.split(os.path.sep)]),
        shorten(fileroot, length - len(ext)) + ext,
    )


def _shorten_to_utf16_ratio(text: str | bytes, ratio: float) -> str | bytes:
    """Shortens the string to the given ratio (and strips it)."""
    length = _get_utf16_length(text)
    limit = max(1, int(math.floor(length / ratio)))
    if isinstance(text, bytes):
        return text[:limit].strip()
    else:
        return _shorten_to_utf16_length(text, limit).strip()


class WinPathTooLong(OSError):
    pass


def _make_win_short_filename(relpath: str, reserved: int = 0) -> str:
    r"""Shorten a relative file path according to WinAPI quirks.

    relpath: The file's path.
    reserved: Number of characters reserved for the parent path to be joined with,
              e.g. 3 if it will be joined with "X:\", respectively 5 for "X:\y\".
              (note the inclusion of the final backslash)
    """
    # See:
    # http://msdn.microsoft.com/en-us/library/windows/desktop/aa365247(v=vs.85).aspx
    #
    # The MAX_PATH is 260 characters, with this possible format for a file:
    # "X:\<244-char dir path>\<12-char filename><NUL>".

    # Use a shorter max node length then the theoretically allowed 255 characters
    # to leave room for longer file names
    MAX_NODE_LENGTH = WIN_MAX_NODE_LEN - 29

    # to make predictable directory paths we need to fit the directories in
    # WIN_MAX_DIRPATH_LEN, and truncate the filename to whatever's left
    remaining = WIN_MAX_DIRPATH_LEN - reserved

    # to make things more readable...
    def shorten(path, length):
        return shorten_path(path, length, mode=ShortenMode.UTF16)

    xlength = _get_utf16_length

    # shorten to MAX_NODE_LENGTH from the beginning
    relpath = shorten(relpath, MAX_NODE_LENGTH)
    dirpath, filename = os.path.split(relpath)
    # what if dirpath is already the right size?
    dplen = xlength(dirpath)
    if dplen <= remaining:
        filename_max = WIN_MAX_FILEPATH_LEN - (reserved + dplen + 1)  # the final separator
        filename = shorten(filename, filename_max)
        return os.path.join(dirpath, filename)

    # compute the directory path and the maximum number of characters
    # in a filename, and cache them
    try:
        computed = _make_win_short_filename._computed
    except AttributeError:
        computed = _make_win_short_filename._computed = {}
    try:
        finaldirpath, filename_max = computed[(dirpath, reserved)]
    except KeyError as e:
        dirnames = dirpath.split(os.path.sep)
        # allocate space for the separators,
        # but don't include the final one
        remaining -= len(dirnames) - 1
        # make sure we can have at least single-character dirnames
        average = float(remaining) / len(dirnames)
        if average < 1:
            raise WinPathTooLong("Path too long. You need to move renamed files to a different directory.") from e

        # try to reduce directories exceeding average with a ratio proportional
        # to how much they exceed with; if not possible, reduce all dirs
        # proportionally to their initial length
        shortdirnames = [dn for dn in dirnames if len(dn) <= average]
        totalchars = sum(map(xlength, dirnames))
        shortdirchars = sum(map(xlength, shortdirnames))

        # do we have at least 1 char for longdirs?
        if remaining > shortdirchars + len(dirnames) - len(shortdirnames):
            ratio = float(totalchars - shortdirchars) / (remaining - shortdirchars)
            for i, dn in enumerate(dirnames):
                if len(dn) > average:
                    dirnames[i] = _shorten_to_utf16_ratio(dn, ratio)
        else:
            ratio = float(totalchars) / remaining
            dirnames = [_shorten_to_utf16_ratio(dn, ratio) for dn in dirnames]

        # here it is:
        finaldirpath = os.path.join(*dirnames)

        # did we win back some chars from .floor()s and .strip()s?
        recovered = remaining - sum(map(xlength, dirnames))
        # so how much do we have left for the filename?
        filename_max = WIN_MAX_FILEPATH_LEN - WIN_MAX_DIRPATH_LEN - 1 + recovered
        #                                                   ^ the final separator

        # and don't forget to cache
        computed[(dirpath, reserved)] = (finaldirpath, filename_max)

    # finally...
    filename = shorten(filename, filename_max)
    return os.path.join(finaldirpath, filename)


def _get_mount_point(target: str) -> str:
    """Finds the target's mountpoint."""
    # and caches it for future lookups
    try:
        mounts = _get_mount_point._mounts
    except AttributeError:
        mounts = _get_mount_point._mounts = {}
    try:
        mount = mounts[target]
    except KeyError:
        mount = target
        while mount and not os.path.ismount(mount):
            mount = os.path.dirname(mount)
        mounts[target] = mount
    return mount


# NOTE: this could be merged with the function above, and get all needed info
# in a single call, returning the filesystem type as well. (but python's
# posix.statvfs_result doesn't implement f_fsid)
def _get_filename_limit(target: str) -> int:
    """Finds the maximum filename length under the given directory."""
    # and caches it
    try:
        limits = _get_filename_limit._limits
    except AttributeError:
        limits = _get_filename_limit._limits = {}
    try:
        limit = limits[target]
    except KeyError:
        # statvfs needs an existing target, walk up to the parent on errors
        p = Path(target)
        # XXX http://bugs.python.org/issue18695
        limit = 0
        while not limit:
            try:
                try:
                    limit = os.statvfs(p).f_namemax
                except UnicodeEncodeError:
                    limit = os.statvfs(str(p).encode(_io_encoding)).f_namemax
            except (OSError, ValueError):
                if p == p.parent:  # we reached the root
                    raise
                p = p.parent
        limits[target] = limit
    return limit


def make_short_filename(basedir: str, relpath: str, win_shorten_path: bool = False, relative_to: str = "") -> str:
    """Shorten a filename's path to proper limits.

    basedir: Absolute path of the base directory where files will be moved.
    relpath: File path, relative from the base directory.
    win_shorten_path: Enforce 259 character limit for the path for Windows compatibility.
    relative_to: An ancestor directory of basedir, against which win_shorten_path
                 will be applied.
    """
    # only deal with absolute paths. it saves a lot of grief,
    # and is the right thing to do, even for renames.
    try:
        basedir = os.path.abspath(basedir)
    except FileNotFoundError:
        # os.path.abspath raises an exception if basedir is a relative path and
        # cwd doesn't exist anymore
        basedir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)
    # also, make sure the relative path is clean
    relpath = os.path.normpath(relpath)
    if win_shorten_path and relative_to:
        relative_to = os.path.abspath(relative_to)
        assert basedir.startswith(relative_to) and basedir.split(relative_to)[1][:1] in {os.path.sep, ''}, (
            "`relative_to` must be an ancestor of `basedir`"
        )
    # always strip the relpath parts
    relpath = os.path.join(*[part.strip() for part in relpath.split(os.path.sep)])
    # if we're on windows, delegate the work to a windows-specific function
    if IS_WIN:
        if win_shorten_path:
            reserved = len(basedir)
            if not basedir.endswith(os.path.sep):
                reserved += 1
            return _make_win_short_filename(relpath, reserved)
        else:
            return shorten_path(relpath, WIN_MAX_NODE_LEN, mode=ShortenMode.UTF16)
    # if we're being windows compatible, figure out how much
    # needs to be reserved for the basedir part
    elif win_shorten_path:
        # if a relative ancestor wasn't provided,
        # use the basedir's mount point
        if not relative_to:
            relative_to = _get_mount_point(basedir)
            # if it's root, presume the parent will be copied over
            # to windows, and hope for the best
            if relative_to == os.path.sep:
                relative_to = os.path.dirname(basedir)
        reserved = len(basedir) - len(relative_to) + 3 + 1
        #                             the drive name ^ + ^ the final separator
        relpath = _make_win_short_filename(relpath, reserved)
    # on *nix we can consider there is no path limit, but there is
    # a filename length limit.
    if IS_MACOS:
        # on OS X (i.e. HFS+), this is expressed in UTF-16 code points,
        # in NFD normalization form
        relpath = shorten_path(relpath, 255, mode=ShortenMode.UTF16_NFD)
    else:
        # on everything else the limit is expressed in bytes,
        # and filesystem-dependent
        limit = _get_filename_limit(basedir)
        relpath = shorten_path(relpath, limit, mode=ShortenMode.BYTES)
    return relpath


def samefile_different_casing(path1: str, path2: str) -> bool:
    """Returns True if path1 and path2 refer to the same file, but differ in casing of the filename.
    Returns False if path1 and path2 refer to different files or there case is identical.
    """
    path1 = os.path.normpath(path1)
    path2 = os.path.normpath(path2)
    if path1 == path2 or not os.path.exists(path1) or not os.path.exists(path2):
        return False
    dir1 = os.path.normcase(os.path.dirname(path1))
    dir2 = os.path.normcase(os.path.dirname(path2))
    try:
        dir1 = os.path.realpath(dir1)
        dir2 = os.path.realpath(dir2)
    except OSError:
        # os.path.realpath can fail if cwd does not exist and path is relative
        # or on Windows if drives are mounted without mount manager.
        pass
    if dir1 != dir2 or not samefile(path1, path2):
        return False
    file1 = os.path.basename(path1)
    file2 = os.path.basename(path2)
    return file1 != file2 and file1.lower() == file2.lower()


def is_same_file_location(path1: str, path2: str) -> bool:
    """Returns True if path1 and path2 are the same file, only reachable through different paths.

    This covers e.g. a Windows network share which is accessible both as UNC path
    and through a mapped drive letter. Paths differing only in the casing of the
    file name are not considered the same location, so case-only renames still work.
    Returns False if one of the paths cannot be accessed.
    """
    if os.path.basename(path1) != os.path.basename(path2):
        return False
    try:
        return samefile(path1, path2)
    except OSError:
        # One of the files does not exist or is not accessible
        return False


def _make_unique_temp_name(target_path: str) -> str:
    i = 0
    target_dir = os.path.dirname(target_path)
    target_filename = os.path.basename(target_path)
    while True:
        # Attempt to get a non-existant temporary name for the file
        # without changing path length.
        temp_filename = '.%s%02d' % (target_filename[:-3], i)
        temp_path = os.path.join(target_dir, temp_filename)
        if not os.path.exists(temp_path):
            return temp_path
        i += 1


def rename_directory_ensure_casing(
    source_dir: str,
    target_dir: str,
    base_dir: str,
) -> bool:
    """Rename directory components that differ only in casing.

    Only directories below base_dir are considered. Returns True if
    at least one directory component was renamed.
    """

    source_dir = os.path.abspath(os.path.normpath(source_dir))
    target_dir = os.path.abspath(os.path.normpath(target_dir))
    base_dir = os.path.abspath(os.path.normpath(base_dir))

    if source_dir == target_dir:
        return False

    try:
        source_common = os.path.commonpath([base_dir, source_dir])
        target_common = os.path.commonpath([base_dir, target_dir])

        if os.path.normcase(source_common) != os.path.normcase(base_dir) or os.path.normcase(
            target_common
        ) != os.path.normcase(base_dir):
            return False

        if os.path.normcase(source_dir) == os.path.normcase(base_dir):
            return False

        # Both paths must refer to the same existing directory.
        if not os.path.samefile(source_dir, target_dir):
            return False

        source_parts = os.path.relpath(source_dir, base_dir).split(os.sep)
        target_parts = os.path.relpath(target_dir, base_dir).split(os.sep)

    except (OSError, ValueError):
        return False

    if len(source_parts) != len(target_parts):
        return False

    # Every component must identify the same directory, differing
    # only in its requested spelling.
    if any(source.casefold() != target.casefold() for source, target in zip(source_parts, target_parts, strict=True)):
        return False

    current_dir = base_dir
    changes = []

    # Validate all changed components before performing any rename.
    for source_part, target_part in zip(source_parts, target_parts, strict=True):
        source_path = os.path.join(current_dir, source_part)
        target_path = os.path.join(current_dir, target_part)

        if source_part != target_part:
            try:
                if not os.path.samefile(source_path, target_path):
                    return False
            except OSError:
                return False

            changes.append((source_path, target_path))

        current_dir = target_path

    if not changes:
        return False

    renamed = []

    try:
        for source_path, target_path in changes:
            parent_dir = os.path.dirname(source_path)

            index = 0
            while True:
                temp_path = os.path.join(
                    parent_dir,
                    f'.picard-rename-{index}',
                )

                if not os.path.lexists(temp_path):
                    break

                index += 1

            os.rename(source_path, temp_path)

            try:
                os.rename(temp_path, target_path)
            except OSError:
                os.rename(temp_path, source_path)
                raise

            renamed.append((source_path, target_path))

    except OSError:
        # Attempt to restore previously renamed components.
        for source_path, target_path in reversed(renamed):
            parent_dir = os.path.dirname(target_path)

            index = 0
            while True:
                temp_path = os.path.join(
                    parent_dir,
                    f'.picard-rollback-{index}',
                )

                if not os.path.lexists(temp_path):
                    break

                index += 1

            try:
                os.rename(target_path, temp_path)
                os.rename(temp_path, source_path)
            except OSError:
                # Preserve the original filesystem error.
                pass

        raise

    return True


def _move_force_rename(source_path: str, target_path: str) -> None:
    """Moves a file by renaming it first to a temporary name.
    Ensure file casing changes on system's not natively supporting this.
    """
    temp_path = _make_unique_temp_name(target_path)
    shutil.move(source_path, temp_path)
    os.rename(temp_path, target_path)


def move_ensure_casing(source_path: str, target_path: str) -> None:
    """Moves a file from source_path to target_path.
    If the move would result just in the name changing the case apply workarounds
    for Linux and Windows to ensure the case change is applied on case-insensitive
    file systems. Otherwise use shutil.move to move the file.
    """
    source_path = os.path.normpath(source_path)
    target_path = os.path.normpath(target_path)
    if source_path == target_path:
        return
    # Special handling is only required if both paths refer to the same file
    # but the file name differs in casing.
    # Also macOS does allow renaming only the casing and does not need special
    # handling.
    if not IS_MACOS and samefile_different_casing(source_path, target_path):
        if IS_LINUX:
            # On Linux always force a double move
            _move_force_rename(source_path, target_path)
            return
        elif IS_WIN:
            # Windows supports case renaming for NTFS and SMB shares, but not
            # on FAT32 or exFAT file systems. Perform a normal move first,
            # then check the result.
            shutil.move(source_path, target_path)
            try:
                # Get the path in the actual casing as stored on disk
                actual_path = win32api.GetLongPathNameW(win32api.GetShortPathName(target_path))
                if samefile_different_casing(target_path, actual_path):
                    _move_force_rename(source_path, target_path)
            except pywintypes.error:
                pass
            return
    # Just perform a normal move
    try:
        shutil.move(source_path, target_path)
    except shutil.SameFileError:
        # Sometimes different paths refer to the same file (e.g. network path / local path on Windows)
        pass


UNC_HOST_SHARE_REGEX = re.compile(r'(?P<unc>\\\\(\?\\UNC\\)?[^?\\][^\\]*\\[^\\]+)(?P<path>.*)')


def split_unc_path(path: str) -> tuple[str | None, str]:
    r"""Splits a Windows UNC path into the part containing hostname and share and the actual path.

    For example `\\hostname\share\path` gets split into the tuple `('\\hostname\share', '\path')`.
    If the given path is not a UNC path the first element will be None.
    """
    if not is_unc_path(path):
        return None, path
    if match := UNC_HOST_SHARE_REGEX.match(path):
        return match.group('unc'), match.group('path')
    return None, path


def make_save_path(path: str, win_compat: bool = False, mac_compat: bool = False) -> str:
    """Performs a couple of cleanups on a path to avoid side effects and incompatibilities.

    - If win_compat is True, trailing dots in file and directory names will
      be removed, as they are unsupported on Windows (dot is a delimiter for the file extension)
    - If win_compat is True, forbidden filenames like "CON", "PRN", "AUX", "NUL", "COM1" etc. will
      be replaced with a trailing underscore.
    - Leading dots in file and directory names will be removed. These files cannot be properly
      handled by Windows Explorer and on Unix like systems they count as hidden
    - If mac_compat is True, normalize precomposed Unicode characters on macOS
    - Remove unicode zero-width space (\\u200B) from path

    Args:
        path: filename or path to clean
        win_compat: Set to True, if Windows compatibility is required
        mac_compat: Set to True, if macOS compatibility is required

    Returns: sanitized path
    """
    if IS_WIN:
        # Windows UNC paths always start with \\hostname\share. As neither hostname
        # nor share can be modified and are given, ignore them in the cleanup rules.
        # This only applies when running actually on Windows and not in win_compat mode,
        # as only on Windows this path syntax has a special meaning.
        unc, path = split_unc_path(path)
    if win_compat:
        # Windows file and directory names must not end with a dot
        path = path.replace('./', '_/').replace('.\\', '_\\')
        if path.endswith('.'):
            path = path[:-1] + '_'
        path = replace_windows_forbidden_names(path)
    # replace . at the beginning of file and directory names
    path = path.replace('/.', '/_').replace('\\.', '\\_')
    if path.startswith('.'):
        path = '_' + path[1:]
    # Fix for precomposed characters on macOS.
    if mac_compat:
        path = unicodedata.normalize("NFD", path)
    # Remove unicode zero-width space (\u200B) from path
    path = path.replace("\u200b", "")
    if IS_WIN and unc:
        path = unc + path
    return path


WINDOWS_FORBIDDEN_NAMES = {
    'CON',
    'PRN',
    'AUX',
    'NUL',
    *('COM%d' % i for i in range(1, 10)),
    'COM¹',
    'COM²',
    'COM³',
    *('LPT%d' % i for i in range(1, 10)),
    'LPT¹',
    'LPT²',
    'LPT³',
}

WINDOWS_FORBIDDEN_NAMES_RE = re.compile(
    r'(^|[{separators}])({names})(?=$|[\.{separators}])'.format(
        separators=re.escape(os.path.sep + (os.altsep if os.altsep else '')),
        names='|'.join(re.escape(name) for name in WINDOWS_FORBIDDEN_NAMES),
    ),
    re.IGNORECASE,
)


def replace_windows_forbidden_names(path: str) -> str:
    """Replaces Windows forbidden file names with a trailing underscore.

    Windows forbids the following file names:
    CON, PRN, AUX, NUL, COM1, COM2, COM3, COM4, COM5, COM6, COM7, COM8, COM9,
    COM¹, COM², COM³, LPT1, LPT2, LPT3, LPT4, LPT5, LPT6, LPT7, LPT8, LPT9,
    LPT¹, LPT², and LPT³.

    Args:
        path: filename or path to clean
    Returns: Path with escaped forbidden names
    """
    return WINDOWS_FORBIDDEN_NAMES_RE.sub(r'\1\2_', path)


def is_filename_available(new_path: str, old_path: str | None = None) -> bool:
    """Check whether a destination is unused or refers to the source."""
    return not os.path.lexists(new_path) or (
        old_path is not None and os.path.exists(old_path) and os.path.exists(new_path) and samefile(old_path, new_path)
    )


def get_available_filename(
    new_path: str,
    old_path: str | None = None,
    *,
    companion_extensions: tuple[str, ...] = (),
    allow_overwrite: bool = False,
) -> str:
    """Return an available filename, including any companion files.

    Companion files share the selected basename and must not overwrite
    existing unrelated files. When overwriting is enabled, only the
    originally requested audio destination may be overwritten.
    """
    tmp_filename, ext = os.path.splitext(new_path)
    i = 1
    while (not (allow_overwrite and i == 1) and not is_filename_available(new_path, old_path)) or any(
        not is_filename_available(
            replace_extension(new_path, extension),
            replace_extension(old_path, extension) if old_path else None,
        )
        for extension in companion_extensions
    ):
        new_path = "%s (%d)%s" % (tmp_filename, i, ext)
        i += 1
    return new_path


def replace_extension(filename: Path | str, new_ext: str) -> str:
    """Replaces the extension in filename with new_ext.

    If the file has no extension the extension is added.

    Args:
        filename: A file name
        new_ext: New file extension

    Returns: filename with replaced file extension
    """
    name, ext = os.path.splitext(filename)
    return name + '.' + new_ext.lstrip('.')
