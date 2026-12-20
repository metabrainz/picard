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


from PyQt6 import (
    QtCore,
    QtGui,
)

from picard.ui.colors import interface_colors
from picard.ui.widgets.scriptdocumentation import htmldoc


def _fragment_colors(document):
    """Return the foreground color name of each text fragment of `document`, by text."""
    colors = {}
    block = document.begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            brush = fragment.charFormat().foreground()
            colors[fragment.text()] = brush.color().name() if brush.style() != QtCore.Qt.BrushStyle.NoBrush else None
            iterator += 1
        block = block.next()
    return colors


def test_example_result_is_colored(qapp):
    document = QtGui.QTextDocument()
    document.setHtml(htmldoc('<pre><code>$f()</code>\n<code class="result">⇒ "x"</code></pre>', rtl=False))
    colors = _fragment_colors(document)
    assert colors['⇒ "x"'] == interface_colors.get_qcolor('syntax_hl_var').name()
    assert colors['$f()'] is None
