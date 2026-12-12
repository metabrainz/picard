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

from unittest.mock import (
    Mock,
    patch,
)

from picard.file import File
from picard.track import Track

import pytest

from picard.ui.itemviews import FileItem
from picard.ui.match_icons import similarity_to_level


MATCH_ICONS = [f'match{level}' for level in range(6)]


@pytest.fixture(autouse=True)
def icons():
    with (
        patch.object(FileItem, 'icon_saved', 'saved', create=True),
        patch.object(
            FileItem,
            'match_icons_info',
            ['Bad', 'Poor', 'Ok', 'Good', 'Great', 'Excellent'],
            create=True,
        ),
        patch('picard.ui.itemviews.match_icons', MATCH_ICONS),
    ):
        yield


def _file(state, similarity, length_mismatch=False):
    file = Mock(spec=File)
    file.state = state
    file.similarity = similarity
    file.length_mismatch = length_mismatch
    file.parent_item = Mock(spec=Track)
    return file


def test_normal_perfect_match_shows_saved_icon():
    icon, tooltip = FileItem.decide_file_icon_info(_file(File.State.NORMAL, 1.0))
    assert icon == 'saved'
    assert tooltip == "Track saved"


def test_normal_length_mismatch_keeps_saved_icon_with_tooltip():
    # PICARD-3603: a saved file whose length differs from the track keeps the
    # saved icon (nothing to write), the tooltip tells the match is doubtful.
    icon, tooltip = FileItem.decide_file_icon_info(_file(File.State.NORMAL, 0.5, length_mismatch=True))
    assert icon == 'saved'
    assert tooltip == "Bad: track saved, but the file length differs from MusicBrainz"


def test_normal_lower_similarity_without_length_mismatch_has_neutral_tooltip():
    # Fallback: the tooltip must not blame the length if it is not the cause.
    icon, tooltip = FileItem.decide_file_icon_info(_file(File.State.NORMAL, 0.5))
    assert icon == 'saved'
    assert tooltip == "Bad: track saved"


def test_changed_shows_match_icon():
    similarity = 0.5
    icon, tooltip = FileItem.decide_file_icon_info(_file(File.State.CHANGED, similarity))
    assert icon == MATCH_ICONS[similarity_to_level(similarity)]
    assert tooltip == "Bad"
