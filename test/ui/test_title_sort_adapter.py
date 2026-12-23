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


from types import SimpleNamespace
from unittest.mock import patch

from picard.i18n import setup_i18n
from picard.i18n.collate import (
    _sort_key_qt,
    _sort_key_string,
    _sort_key_strxfrm,
)
from picard.util.bidi import BidiControl

import pytest

from picard.ui.itemviews.custom_columns import (
    TitleSortAdapter,
    make_callable_column,
)


@pytest.fixture(autouse=True)
def _setup_collators():
    # Other tests may leave the Qt collator in another locale
    setup_i18n(None, 'en')


COLLATORS = [_sort_key_string, _sort_key_qt, _sort_key_strxfrm]
# The string collator ignores the numeric flag
NUMERIC_COLLATORS = [_sort_key_qt, _sort_key_strxfrm]


def _item(displayed, title_text=None):
    item = SimpleNamespace(displayed=displayed)
    if title_text is not None:
        item.title_text = title_text
    return item


def _adapter():
    base = make_callable_column('Title', 'title', lambda obj: obj.displayed).provider
    return TitleSortAdapter(base)


def _sorted_displayed(items, collator):
    adapter = _adapter()
    with patch('picard.ui.itemviews.custom_columns.sorting_adapters._sort_key', collator):
        return [item.displayed for item in sorted(items, key=adapter.sort_key)]


@pytest.mark.parametrize('collator', COLLATORS)
def test_title_text_is_sorted_before_counters(collator):
    items = [_item('Foo 2 (1/1)', 'Foo 2'), _item('Foo (3/3)', 'Foo'), _item('Foo (2/2)', 'Foo')]
    # Same title: ordered by displayed text, before the longer title
    assert _sorted_displayed(items, collator) == ['Foo (2/2)', 'Foo (3/3)', 'Foo 2 (1/1)']


@pytest.mark.parametrize('collator', NUMERIC_COLLATORS)
def test_same_title_tiebreak_is_natural(collator):
    items = [_item('Foo (10/10)', 'Foo'), _item('Foo (2/2)', 'Foo')]
    assert _sorted_displayed(items, collator) == ['Foo (2/2)', 'Foo (10/10)']


@pytest.mark.parametrize('collator', NUMERIC_COLLATORS)
def test_natural_order_is_kept(collator):
    items = [_item('Album 10 (1)', 'Album 10'), _item('Album 2 (1)', 'Album 2')]
    assert _sorted_displayed(items, collator) == ['Album 2 (1)', 'Album 10 (1)']


@pytest.mark.parametrize('collator', COLLATORS)
def test_items_without_title_text_sort_on_displayed_text(collator):
    items = [_item('b'), _item('a'), _item('c')]
    assert _sorted_displayed(items, collator) == ['a', 'b', 'c']


@pytest.mark.parametrize('collator', COLLATORS)
def test_empty_title_does_not_break_sorting(collator):
    items = [_item('Foo (1/1)', 'Foo'), _item(' (0/1)', ''), _item('', '')]
    result = _sorted_displayed(items, collator)
    assert result[-1] == 'Foo (1/1)'
    assert sorted(result) == sorted(['Foo (1/1)', ' (0/1)', ''])


@pytest.mark.parametrize('mark', list(BidiControl))
def test_bidi_controls_are_ignored(mark):
    adapter = _adapter()
    with patch('picard.ui.itemviews.custom_columns.sorting_adapters._sort_key', _sort_key_string):
        marked = adapter.sort_key(_item(f'O{mark} (1/1)', f'O{mark}'))
        plain = adapter.sort_key(_item('O (1/1)', 'O'))
    assert marked == plain


def test_evaluate_delegates_to_base_provider():
    assert _adapter().evaluate(_item('Foo (1/1)', 'Foo')) == 'Foo (1/1)'
