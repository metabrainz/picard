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

from types import SimpleNamespace
from unittest.mock import (
    MagicMock,
    patch,
)

from picard.album import (
    Album,
    AlbumStatus,
)
from picard.i18n import setup_i18n
from picard.i18n.collate import (
    _sort_key_qt,
    _sort_key_string,
    _sort_key_strxfrm,
)
from picard.util.bidi import BidiControl

import pytest

from picard.ui.itemviews import TreeItem
from picard.ui.itemviews.columns import ALBUMVIEW_COLUMNS


@pytest.fixture(autouse=True)
def i18n_locale():
    # Sorting with QCollator does not work for the C locale on macOS
    setup_i18n(None, 'en')


def _album_title(title):
    album = MagicMock()
    album.status = AlbumStatus.LOADED
    album.metadata = {'album': title}
    album.title_text = title
    album.tracks = [MagicMock()]
    album.get_num_matched_tracks.return_value = 1
    album.get_num_unmatched_files.return_value = 0
    album.get_num_unsaved_files.return_value = 0
    album.cover_art_description_detailed.return_value = ''
    return Album.column(album, 'title')


def _title_sortkey(text):
    item = SimpleNamespace(_sortkeys={}, columns=ALBUMVIEW_COLUMNS, text=lambda column: text)
    return TreeItem.sortkey(item, ALBUMVIEW_COLUMNS.pos('title'))


@pytest.mark.parametrize('collator', [_sort_key_string, _sort_key_qt, _sort_key_strxfrm])
def test_album_titles_sort_like_the_titles_alone(collator):
    # PICARD-2309: the counters after the title must not change the order
    titles = ['P', 'One', 'O', 'On', 'N']
    with patch('picard.ui.itemviews.sort_key', collator):
        by_title = sorted(titles, key=lambda title: _title_sortkey(_album_title(title)))
    assert by_title == ['N', 'O', 'On', 'One', 'P']


@pytest.mark.parametrize('mark', list(BidiControl))
def test_bidi_controls_are_ignored_when_sorting(mark):
    with patch('picard.ui.itemviews.sort_key', _sort_key_string):
        assert _title_sortkey(f'O{mark} (1/1)') == _title_sortkey('O (1/1)')


def test_zero_width_joiner_is_kept_when_sorting():
    with patch('picard.ui.itemviews.sort_key', _sort_key_string):
        assert _title_sortkey('O\u200d (1/1)') != _title_sortkey('O (1/1)')


def test_bidi_control_formats_as_its_character():
    assert f'{BidiControl.LRM}' == '\u200e'
    assert str(BidiControl.RLM) == '\u200f'
