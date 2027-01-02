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

"""Helpers for testing the file naming script editor and its preview."""

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard.ui.metadatabox import DIFF_HTML_ROLE


def marked_text(item):
    """Show where the actual Qt text fragments have a background."""
    markup = item.data(DIFF_HTML_ROLE)
    assert markup is not None
    document = QtGui.QTextDocument()
    document.setHtml(markup)
    assert document.toRawText() == item.text()
    result = ''
    it = document.firstBlock().begin()
    while not it.atEnd():
        fragment = it.fragment()
        if fragment.charFormat().background().style() != QtCore.Qt.BrushStyle.NoBrush:
            result += f'[{fragment.text()}]'
        else:
            result += fragment.text()
        it += 1
    return result


def paint_preview(view, option=None, delegate=None):
    image = QtGui.QImage(320, 32, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtCore.Qt.GlobalColor.white)
    if option is None:
        option = QtWidgets.QStyleOptionViewItem()
        option.initFrom(view)
        option.state |= QtWidgets.QStyle.StateFlag.State_Selected
    option.widget = view
    option.rect = image.rect()
    with QtGui.QPainter(image) as painter:
        (delegate or view.itemDelegate()).paint(painter, option, view.currentIndex())
    return image
