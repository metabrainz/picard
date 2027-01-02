# Picard, the next-generation MusicBrainz tagger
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

"""Definitions for the fields available in the Other versions menu."""

from typing import NamedTuple

from picard.i18n import N_


class VersionField(NamedTuple):
    heading: str
    default: bool = False


VERSION_FIELDS = {
    'tracks': VersionField(N_("Tracks"), True),
    'year': VersionField(N_("Year"), True),
    'country': VersionField(N_("Country"), True),
    'format': VersionField(N_("Format"), True),
    'label': VersionField(N_("Label"), True),
    'catnum': VersionField(N_("Cat No"), True),
    'packaging': VersionField(N_("Packaging")),
    'barcode': VersionField(N_("Barcode")),
    'disambiguation': VersionField(N_("Disambiguation")),
    'score': VersionField(N_("Score")),
}

DEFAULT_VERSION_COLUMNS = tuple(key for key, field in VERSION_FIELDS.items() if field.default)
