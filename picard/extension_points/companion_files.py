# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 The MusicBrainz Team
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

"""Companion (sidecar) file extensions.

Track companions share the audio file's base name, like ``song.lrc`` next to
``song.mp3``. They are renamed and moved together with the audio file.

The extensions can be configured by the user and registered by plugins. File
formats can declare their own with ``File.COMPANION_EXTENSIONS``.
"""

import os

from picard.extension_points import ExtensionPoint
from picard.services import services


ext_point_track_companion_extensions = ExtensionPoint[str](label='track_companion_extensions')


# Wildcards and list separators, likely typed by users familiar with the
# "Move additional files" patterns. They would never match anything useful.
INVALID_CHARS = frozenset('*?,;')


def normalize_companion_extension(extension: str) -> str | None:
    """Returns the extension with a single leading dot, or None if it is invalid.

    The casing is kept. Entries that could point outside the file's own name,
    like ``a/b`` or ``../foo``, entries with whitespace, wildcards or separators
    inside, like ``. lrc``, ``*.lrc`` or ``.lrc,``, and empty entries are invalid.
    """
    if not isinstance(extension, str):
        return None
    ext = extension.strip().lstrip('.')
    if not ext:
        return None
    if os.sep in ext or (os.altsep and os.altsep in ext):
        return None
    if '..' in ext:
        return None
    if any(c.isspace() or c in INVALID_CHARS for c in ext):
        return None
    return '.' + ext


def is_supported_audio_extension(extension: str) -> bool:
    """Returns True if files with this extension can be loaded in Picard.

    Such files are audio files of their own and can't be companion files.
    """
    ext = os.path.splitext('name' + extension)[1].lower()
    return ext in services().format_registry.supported_extensions()


def register_track_companion_extension(module: str, extension: str) -> None:
    """Registers an extension for track companion files.

    Files named like the audio file with this extension (``song.lrc``), or with
    this extension appended to the full name (``song.mp3.lrc``), are renamed
    and moved together with the audio file. Extensions of supported audio
    formats are ignored, an audio file is never a companion of another one.

    Args:
        module: Module path of the registering plugin, used to group and
            unregister its extensions.
        extension: The extension, with or without leading dot (e.g. ``.lrc``).

    Raises:
        ValueError: If the extension is empty or contains path separators,
            ``..``, whitespace or any of ``*?,;``.
    """
    ext = normalize_companion_extension(extension)
    if ext is None:
        raise ValueError(f"Invalid companion file extension: {extension!r}")
    # Registering the same extension twice from one module is a no-op
    ext_point_track_companion_extensions.unregister(module, lambda item: item == ext)
    ext_point_track_companion_extensions.register(module, ext)


def track_companion_extensions() -> list[str]:
    """Returns the registered track companion extensions of enabled plugins."""
    return list(dict.fromkeys(ext_point_track_companion_extensions))
