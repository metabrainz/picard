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


"""Utility functions for custom column parsing and formatting."""

import re


def parse_bitrate(bitrate_str: str) -> float:
    """Parse bitrate format (e.g., '320 kbps', '128 kbps') to kbps.

    Parameters
    ----------
    bitrate_str : str
        Bitrate string with numeric value.

    Returns
    -------
    float
        Bitrate in kbps.

    Raises
    ------
    ValueError
        If the bitrate format is invalid.
    """
    if not bitrate_str:
        return 0.0
    # Match a standalone number or '<number> kbps' so aggregated labels like
    # '2 values' are rejected and fall back to natural string sorting.
    match = re.match(r'^\s*(\d+(?:\.\d+)?)(?:\s*kbps)?\s*$', bitrate_str, re.IGNORECASE)
    if not match:
        raise ValueError(f"Invalid bitrate format: {bitrate_str}")
    return float(match.group(1))


_FILESIZE_UNITS = {
    '': 1,
    'b': 1,
    'kb': 1000,
    'kib': 1024,
    'mb': 1000**2,
    'mib': 1024**2,
    'gb': 1000**3,
    'gib': 1024**3,
    'tb': 1000**4,
    'tib': 1024**4,
    'pb': 1000**5,
    'pib': 1024**5,
}


def parse_filesize(size_str: str) -> float:
    """Parse raw byte count or formatted size (e.g., '5 MiB') to bytes.

    Rejects non-size strings such as aggregated labels like '2 values'.
    """
    if not size_str:
        return 0.0
    match = re.match(
        r'^\s*(\d+(?:[.,]\d+)?)\s*(B|kB|KiB|MB|MiB|GB|GiB|TB|TiB|PB|PiB)?\s*$',
        size_str,
        re.IGNORECASE,
    )
    if not match:
        raise ValueError(f"Invalid filesize format: {size_str}")
    num = float(match.group(1).replace(',', '.'))
    unit = (match.group(2) or '').lower()
    return num * _FILESIZE_UNITS[unit]
