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


SORTING_ADAPTERS_SORT_KEY = 'picard.ui.itemviews.custom_columns.sorting_adapters._sort_key'


def _album_mock(title):
    album = MagicMock()
    album.status = AlbumStatus.LOADED
    album.metadata = {'album': title}
    album.title_text = title
    album.tracks = [MagicMock()]
    album.get_num_matched_tracks.return_value = 1
    album.get_num_unmatched_files.return_value = 0
    album.get_num_unsaved_files.return_value = 0
    album.cover_art_description_detailed.return_value = ''
    return album


def _album_title(title):
    return Album.column(_album_mock(title), 'title')


def _text_sortkey(text):
    # 'album' is a plain text column sorted on its displayed text
    item = SimpleNamespace(_sortkeys={}, columns=ALBUMVIEW_COLUMNS, text=lambda column: text)
    return TreeItem.sortkey(item, ALBUMVIEW_COLUMNS.pos('album'))


@pytest.mark.parametrize('collator', [_sort_key_string, _sort_key_qt, _sort_key_strxfrm])
def test_album_titles_sort_like_the_titles_alone(collator):
    # PICARD-2309: the counters after the title must not change the order
    titles = ['P', 'One', 'O', 'On', 'N']
    with patch('picard.ui.itemviews.sort_key', collator):
        by_title = sorted(titles, key=lambda title: _text_sortkey(_album_title(title)))
    assert by_title == ['N', 'O', 'On', 'One', 'P']


@pytest.mark.parametrize('mark', list(BidiControl))
def test_bidi_controls_are_ignored_when_sorting(mark):
    with patch('picard.ui.itemviews.sort_key', _sort_key_string):
        assert _text_sortkey(f'O{mark} (1/1)') == _text_sortkey('O (1/1)')


def test_zero_width_joiner_is_kept_when_sorting():
    with patch('picard.ui.itemviews.sort_key', _sort_key_string):
        assert _text_sortkey('O\u200d (1/1)') != _text_sortkey('O (1/1)')


def test_bidi_control_formats_as_its_character():
    assert f'{BidiControl.LRM}' == '\u200e'
    assert str(BidiControl.RLM) == '\u200f'


def _title_column_sortkey(obj):
    # Use the real column text and sort type, as the views do
    column = ALBUMVIEW_COLUMNS.pos('title')
    item = SimpleNamespace(
        _sortkeys={},
        columns=ALBUMVIEW_COLUMNS,
        obj=obj,
        text=lambda col: obj.column('title'),
    )
    return TreeItem.sortkey(item, column)


def _album(title, matched=1, total=1):
    album = _album_mock(title)
    album.tracks = [MagicMock() for _ in range(total)]
    album.get_num_matched_tracks.return_value = matched
    album.column = lambda column: Album.column(album, column)
    return album


def _cluster(title, nfiles=1):
    cluster = SimpleNamespace(title_text=title)
    cluster.column = lambda column: f'{title} ({nfiles})'
    return cluster


def _ignore_punctuation(string, numeric=False):
    # Like collators that ignore spaces and punctuation at the first level
    # (e.g. glibc strxfrm in most locales): "Foo (2/2)" becomes "foo22"
    return ''.join(char for char in string.casefold() if char.isalnum())


COLLATORS = [_sort_key_string, _sort_key_qt, _sort_key_strxfrm, _ignore_punctuation]


@pytest.mark.parametrize('collator', COLLATORS)
def test_albums_sort_on_the_title_before_the_counters(collator):
    # PICARD-3639: with such a collator "Foo 2 (1/1)" would sort before "Foo (2/2)"
    albums = [_album('Foo 2', 1, 1), _album('Foo', 2, 2), _album('Foo', 1, 2)]
    with patch('picard.ui.itemviews.sort_key', collator), patch(SORTING_ADAPTERS_SORT_KEY, collator):
        ordered = sorted(albums, key=_title_column_sortkey)
    assert [album.title_text for album in ordered] == ['Foo', 'Foo', 'Foo 2']


@pytest.mark.parametrize('collator', COLLATORS)
def test_clusters_sort_on_the_title_before_the_counter(collator):
    clusters = [_cluster('Foo 2', 1), _cluster('Foo', 2)]
    with patch('picard.ui.itemviews.sort_key', collator), patch(SORTING_ADAPTERS_SORT_KEY, collator):
        ordered = sorted(clusters, key=_title_column_sortkey)
    assert [cluster.title_text for cluster in ordered] == ['Foo', 'Foo 2']
