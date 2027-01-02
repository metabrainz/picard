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
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.

"""Tests for the file naming preview's highlights and item delegate."""

from unittest.mock import patch

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
    sip,
)
from PyQt6.QtTest import QSignalSpy

from test.ui.scripteditor import (
    marked_text,
    paint_preview,
)

import pytest

from picard.ui.metadatabox import DIFF_HTML_ROLE
from picard.ui.scripteditor import previewdiff


@pytest.fixture()
def preview_lists(qapp):
    views = (QtWidgets.QListWidget(), QtWidgets.QListWidget())
    for view in views:
        view.setItemDelegate(previewdiff.PreviewDiffDelegate(view))
    yield views
    for view in views:
        sip.delete(view)


@pytest.fixture()
def changed_pair(preview_lists):
    before, after = preview_lists
    before.addItem('Old.flac')
    after.addItem('New.flac')
    previewdiff.highlight_preview(before, after, valid=True)
    before.setCurrentRow(0)
    return before, after


@pytest.mark.parametrize(
    ('old', 'new', 'marked_old', 'marked_new'),
    [
        ('Song.FLAC', 'Song.flac', 'Song.[FLAC]', 'Song.[flac]'),
        ('Song.mp3', 'Song/Song.mp3', 'Song.mp3', '[Song/]Song.mp3'),
        ('C:/A//B.mp3', 'D:/A//B.mp3', '[C]:/A//B.mp3', '[D]:/A//B.mp3'),
        (
            '//host/share/東京/雪.flac',
            '//host/share/東京/音.flac',
            '//host/share/東京/[雪].flac',
            '//host/share/東京/[音].flac',
        ),
        ('أغنية 🎵.mp3', 'أغنية 🎶.mp3', 'أغنية [🎵].mp3', 'أغنية [🎶].mp3'),
        ('Cafe.flac', 'Cafe\u0301.flac', 'Cafe.flac', 'Cafe[\u0301].flac'),
    ],
    ids=['extension-case', 'new-folder', 'drive', 'network-share', 'rtl-emoji', 'combining-mark'],
)
def test_changed_path_components(preview_lists, old, new, marked_old, marked_new):
    before, after = preview_lists
    before.addItem(old)
    after.addItem(new)
    previewdiff.highlight_preview(before, after, valid=True)
    assert marked_text(before.item(0)) == marked_old
    assert marked_text(after.item(0)) == marked_new


@pytest.mark.parametrize('valid', [True, False], ids=['unchanged', 'invalid'])
def test_plain_rows_do_not_emit_item_changes(preview_lists, valid):
    before, after = preview_lists
    before.addItem('Old.flac')
    after.addItem('Old.flac' if valid else 'New.flac')
    changes = [QSignalSpy(view.itemChanged) for view in preview_lists]
    previewdiff.highlight_preview(before, after, valid=valid)
    assert all(len(spy) == 0 for spy in changes)


@pytest.mark.parametrize('reason', ['invalid', 'unpaired', 'reverted'])
def test_clear_old_highlights_without_replacing_the_items(changed_pair, reason):
    before, after = changed_pair
    items = [view.item(0) for view in changed_pair]
    assert all(item.data(DIFF_HTML_ROLE) for item in items)

    if reason == 'unpaired':
        after.addItem('Extra.flac')
    elif reason == 'reverted':
        after.item(0).setText(before.item(0).text())
    previewdiff.highlight_preview(before, after, valid=reason != 'invalid')
    for view, item in zip(changed_pair, items, strict=True):
        assert view.item(0) is item
        assert item.data(DIFF_HTML_ROLE) is None


@pytest.mark.parametrize(
    'separator',
    ['', '\t', '\r', '\n', '\r\n', '\u2028', '\u2029'],
    ids=['unchanged', 'tab', 'cr', 'lf', 'crlf', 'line-separator', 'paragraph-separator'],
)
def test_native_paint_skips_document_for_unchanged_or_special_text(preview_lists, separator):
    before, after = preview_lists
    before.addItem(f'a{separator}b')
    after.addItem('ab')
    previewdiff.highlight_preview(before, after, valid=True)
    before.setCurrentRow(0)
    with patch.object(previewdiff, 'create_diff_document', wraps=previewdiff.create_diff_document) as create:
        rendered = paint_preview(before)
    create.assert_not_called()
    assert rendered == paint_preview(before, delegate=QtWidgets.QStyledItemDelegate())


def test_replaced_item_text_uses_native_paint(changed_pair):
    before, _after = changed_pair
    before.item(0).setText('Replacement.flac')
    assert paint_preview(before) == paint_preview(before, delegate=QtWidgets.QStyledItemDelegate())


def test_fractional_document_fits_at_right_and_bottom_edges(changed_pair):
    before, _after = changed_pair
    before.item(0).setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignBottom)
    document = QtGui.QTextDocument()
    document.setHtml(before.item(0).data(DIFF_HTML_ROLE))
    with patch.object(previewdiff, 'create_diff_document', return_value=document):
        with patch.object(document, 'size', return_value=QtCore.QSizeF(60.25, 18.25)):
            fractional = paint_preview(before)
        with patch.object(document, 'size', return_value=QtCore.QSizeF(61, 19)):
            assert fractional == paint_preview(before)


@pytest.mark.parametrize(
    ('state', 'expected'),
    [
        (QtWidgets.QStyle.StateFlag.State_Selected, '#111111'),
        (QtWidgets.QStyle.StateFlag.State_Enabled, '#445566'),
        (QtWidgets.QStyle.StateFlag.State_None, '#778899'),
        (QtWidgets.QStyle.StateFlag.State_Enabled | QtWidgets.QStyle.StateFlag.State_Active, '#112233'),
    ],
    ids=['disabled-selected', 'inactive', 'disabled', 'active'],
)
def test_paint_uses_the_list_foreground(changed_pair, state, expected):
    before, _after = changed_pair
    option = QtWidgets.QStyleOptionViewItem()
    option.state = state
    group = QtGui.QPalette.ColorGroup
    role = QtGui.QPalette.ColorRole
    palette = QtGui.QPalette()
    palette.setColor(group.Active, role.HighlightedText, QtGui.QColor('#111111'))
    palette.setColor(group.Disabled, role.HighlightedText, QtGui.QColor('#ffffff'))
    palette.setColor(group.Active, role.Text, QtGui.QColor('#112233'))
    palette.setColor(group.Inactive, role.Text, QtGui.QColor('#445566'))
    palette.setColor(group.Disabled, role.Text, QtGui.QColor('#778899'))
    palette.setCurrentColorGroup(group.Active if state & QtWidgets.QStyle.StateFlag.State_Enabled else group.Disabled)
    option.palette = palette

    document = QtGui.QTextDocument()
    document.setHtml(before.item(0).data(DIFF_HTML_ROLE))
    with patch.object(previewdiff, 'create_diff_document', return_value=document):
        paint_preview(before, option)
    fmt = document.firstBlock().begin().fragment().charFormat()
    assert fmt.foreground().color().name() == expected
    assert fmt.background().style() != QtCore.Qt.BrushStyle.NoBrush
