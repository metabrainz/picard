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


"""Helpers shared by the tests of the script functions."""

from picard.extension_points.script_functions import (
    DEFAULT_CATEGORY,
    ScriptFunctionCategory,
)


# A category which is not the default one. The tests don't name a category,
# so that renaming one doesn't break them.
OTHER_CATEGORY = next(category for category in ScriptFunctionCategory if category is not DEFAULT_CATEGORY)
