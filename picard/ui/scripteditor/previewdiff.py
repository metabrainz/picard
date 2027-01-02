# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Naman Gulati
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

"""Highlight file naming changes without replacing the list items' plain text."""

from html import escape
import math
import os

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QStyle

from picard.ui.colors import interface_colors
from picard.ui.metadatabox import (
    DIFF_HIGHLIGHT_ALPHA_DARK,
    DIFF_HIGHLIGHT_ALPHA_LIGHT,
    DIFF_HTML_ROLE,
)
from picard.ui.metadatabox.difftextdocument import create_diff_document
from picard.ui.metadatabox.tagdiffhtml import compute_diff


def _split_path(path: str) -> tuple[str, str]:
    """Keep the directory prefix verbatim, including its trailing separators."""
    name = os.path.basename(path)
    return path.removesuffix(name), name


def _diff_paths(
    before: str, after: str, removed_bg: str, added_bg: str, text_color: str
) -> tuple[str | None, str | None]:
    if before == after:
        return None, None

    # A repeated artist or album in the filename must never match its directory.
    before_html = after_html = ''
    for old, new in zip(_split_path(before), _split_path(after), strict=True):
        if old == new:
            if not old:
                continue
            old_html = new_html = f'<span style="white-space: pre;">{escape(old)}</span>'
        else:
            old_html, new_html = compute_diff(old, new, removed_bg, added_bg, text_color)
        before_html += old_html or ''
        after_html += new_html or ''
    return before_html, after_html


def _set_markup(item: QtWidgets.QListWidgetItem, markup: str | None) -> None:
    # Even writing None to an unset role emits itemChanged on a new list item.
    if item.data(DIFF_HTML_ROLE) != markup:
        item.setData(DIFF_HTML_ROLE, markup)


def highlight_preview(before, after, *, valid: bool) -> None:
    """Decorate the pairs in their current display order, including duplicate destinations."""
    if not valid or before.count() != after.count():
        # Clearing the script can leave the previous preview visible.
        for view in (before, after):
            for row in range(view.count()):
                _set_markup(view.item(row), None)
        return

    alpha = DIFF_HIGHLIGHT_ALPHA_DARK if interface_colors.dark_theme else DIFF_HIGHLIGHT_ALPHA_LIGHT
    removed_bg = interface_colors.get_color_css_rgba('tagstatus_removed', alpha=alpha)
    added_bg = interface_colors.get_color_css_rgba('tagstatus_added', alpha=alpha)
    text_color = before.palette().text().color().name()
    for row in range(before.count()):
        old, new = before.item(row), after.item(row)
        old_html, new_html = _diff_paths(old.text(), new.text(), removed_bg, added_bg, text_color)
        _set_markup(old, old_html)
        _set_markup(new, new_html)


def _text_brush(option: QtWidgets.QStyleOptionViewItem) -> QtGui.QBrush:
    if option.state & QStyle.StateFlag.State_Selected:
        # synchronize_vertical_scrollbars uses the active selection colors for both lists.
        return option.palette.brush(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText)
    if not option.state & QStyle.StateFlag.State_Enabled:
        group = QPalette.ColorGroup.Disabled
    elif option.state & QStyle.StateFlag.State_Active:
        group = QPalette.ColorGroup.Active
    else:
        group = QPalette.ColorGroup.Inactive
    return option.palette.brush(group, QPalette.ColorRole.Text)


class PreviewDiffDelegate(QtWidgets.QStyledItemDelegate):
    """Paint single-line highlights using the list's normal size hints and selection."""

    def paint(
        self, painter: QtGui.QPainter | None, option: QtWidgets.QStyleOptionViewItem, index: QtCore.QModelIndex
    ) -> None:
        if painter is None:
            return

        markup = index.data(DIFF_HTML_ROLE)
        if not markup:
            return super().paint(painter, option, index)

        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QtWidgets.QApplication.style()
        if style is None or not opt.text or any(char in opt.text for char in '\r\n\t\u2028\u2029'):
            return super().paint(painter, option, index)

        doc = create_diff_document(markup, opt.font)
        if doc.toRawText() != opt.text:
            return super().paint(painter, option, index)

        doc.setDocumentMargin(0)
        text_option = doc.defaultTextOption()
        text_option.setWrapMode(QtGui.QTextOption.WrapMode.NoWrap)
        text_option.setTextDirection(opt.direction)
        doc.setDefaultTextOption(text_option)

        # Override only the foreground so the diff backgrounds survive selection.
        fmt = QtGui.QTextCharFormat()
        fmt.setForeground(_text_brush(opt))
        cursor = QtGui.QTextCursor(doc)
        cursor.select(QtGui.QTextCursor.SelectionType.Document)
        cursor.mergeCharFormat(fmt)

        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        # Match the text inset used by QCommonStyle for plain rows.
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, opt, opt.widget) + 1
        area.adjust(margin, 0, -margin, 0)

        # Let the style draw the focus and selection, then draw the text once.
        opt.text = ''
        painter.save()
        try:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
            painter.setClipRect(area, QtCore.Qt.ClipOperation.IntersectClip)
            # Keep fractional edges inside the clip when aligning right or bottom.
            size = doc.size()
            bounds = QtCore.QSize(math.ceil(size.width()), math.ceil(size.height()))
            rect = QStyle.alignedRect(opt.direction, opt.displayAlignment, bounds, area)
            painter.translate(rect.topLeft())
            doc.drawContents(painter)
        finally:
            painter.restore()
