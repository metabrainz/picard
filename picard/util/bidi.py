# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Harsh Dubey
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


from enum import Enum


class BidiControl(str, Enum):
    """Unicode Bidi_Control characters: they change text direction and are not shown."""

    ALM = '\u061c'
    LRM = '\u200e'
    RLM = '\u200f'
    LRE = '\u202a'
    RLE = '\u202b'
    PDF = '\u202c'
    LRO = '\u202d'
    RLO = '\u202e'
    LRI = '\u2066'
    RLI = '\u2067'
    FSI = '\u2068'
    PDI = '\u2069'

    def __str__(self):
        # Without this, f'{BidiControl.LRM}' gives 'BidiControl.LRM' on Python 3.12+
        return self.value


BIDI_CONTROLS_TABLE = str.maketrans('', '', ''.join(BidiControl))
