# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2027 The MusicBrainz Team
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
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.


from unittest.mock import (
    Mock,
    patch,
)

from PyQt5.QtCore import QPoint
from PyQt5.QtGui import (
    QTextCursor,
    QTextDocument,
)

from test.picardtestcase import PicardTestCase

from picard.script import script_function_documentation
from picard.util.tags import display_tag_name

from picard.ui.widgets import scripttextedit
from picard.ui.widgets.scripttextedit import (
    ScriptTextEdit,
    VariableScriptToken,
)


class ScriptTextEditTooltipTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values({'enabled_plugins': []})
        self.doc = QTextDocument()
        self.editor = Mock(spec=ScriptTextEdit)
        self.editor.document.return_value = self.doc

    def tooltip_at(self, position):
        cursor = QTextCursor(self.doc)
        cursor.setPosition(position)
        return ScriptTextEdit.get_tooltip_at_cursor(self.editor, cursor)

    def assert_tooltips(self, *parts):
        """Check every cursor position in a sequence of (text, tooltip) pairs."""
        script = ''.join(text for text, _tooltip in parts)
        self.doc.setPlainText(script)
        start = 0
        for text, expected in parts:
            # QTextCursor positions count UTF-16 code units.
            end = start + len(text.encode('utf-16-le')) // 2
            for position in range(start, end):
                self.assertEqual(self.tooltip_at(position), expected, (script, position))
            start = end
        self.assertIsNone(self.tooltip_at(start))

    def test_variable_boundaries(self):
        artist = ('%artist%', display_tag_name('artist'))
        title = ('%title%', display_tag_name('title'))
        self.assert_tooltips(artist, (' ', None), title)
        self.assert_tooltips(artist, ('tail', None), title)
        self.assert_tooltips(artist, ('%', None))
        self.assert_tooltips(artist, title, title)

    def test_adjacent_marker_does_not_own_next_variable(self):
        self.doc.setPlainText('%artist%%title%')
        token = VariableScriptToken(self.doc, 8)
        self.assertIsNone(token.get_tooltip(7))
        self.assertEqual(token.get_tooltip(8), 'Title')

    def test_closing_percent_uses_translated_label(self):
        self.doc.setPlainText('%artist%')
        translations = {'': 'PO header', 'Artist': 'Interpret'}
        with patch('builtins._', side_effect=translations.__getitem__) as translate:
            self.assertEqual(self.tooltip_at(7), 'Interpret')
            translate.assert_called_once_with('Artist')

    def test_empty_and_escaped_variables(self):
        with patch.object(scripttextedit, 'display_tag_name') as lookup:
            for text in ('', '%', '%%', '% %', '%:%', '%:role%', r'\%literal\%'):
                self.assert_tooltips((text, None))
            lookup.assert_not_called()
        self.assert_tooltips(('%%tail', None), ('%title%', 'Title'))
        self.assert_tooltips((r'\\', None), ('%artist%', 'Artist'))

    def test_custom_and_unfinished_variables(self):
        for name in ('_filename', 'my_tag2', 'lyrics:', 'performer:guitar', 'comment:eng:note'):
            self.assert_tooltips((f'%{name}%', display_tag_name(name)))
        self.assert_tooltips(('%art', 'art'))

    def test_unicode_and_block_offsets(self):
        self.assert_tooltips(('🎧 ', None), ('%artist%', 'Artist'), ('\n', None), ('%title%', 'Title'))
        self.assert_tooltips(('%café%', 'café'), ('tail', None), ('%title%', 'Title'))
        self.assert_tooltips(('%a𝟜b%', 'a𝟜b'), ('🎧', None), ('%title%', 'Title'))

    def test_same_position_after_edit(self):
        for text, expected in (('%title%', 'Title'), ('%album%', 'Album'), ('       ', None), ('%title%', 'Title')):
            self.doc.setPlainText(text)
            self.assertEqual(self.tooltip_at(6), expected)

    def test_update_tooltip_uses_viewport_position_after_edit(self):
        self.doc.setPlainText('%title%%artist%')
        self.editor.underMouse.return_value = True
        self.editor.toolTip.return_value = self.tooltip_at(6)

        # Model a one-pixel frame and one pixel per character. The pointer is
        # on the closing % at viewport x=6, just before the next variable.
        self.editor.mapFromGlobal.side_effect = lambda point: point
        self.editor.viewport.return_value.mapFromGlobal.side_effect = lambda point: point - QPoint(1, 1)
        self.editor.get_tooltip_at_mouse_position.side_effect = lambda point: self.tooltip_at(point.x())

        with patch.object(scripttextedit, 'QCursor') as cursor, patch.object(scripttextedit, 'QToolTip'):
            cursor.pos.return_value = QPoint(7, 1)
            self.doc.setPlainText('%album%%artist%')
            ScriptTextEdit.update_tooltip(self.editor)
        self.editor.setToolTip.assert_called_once_with('Album')

    def test_function_and_unicode_escape_tooltips(self):
        with patch.object(scripttextedit, 'script_function_documentation') as lookup:
            self.assert_tooltips(('$', None))
            lookup.assert_not_called()
        upper = script_function_documentation('upper', 'html')
        self.assert_tooltips(('$upper', upper), ('(', None), ('%title%', 'Title'), (')', None))
        self.assert_tooltips(('$upper', upper), ('$', None))
        self.assert_tooltips((r'\u0041', 'LATIN CAPITAL LETTER A: "A"'))
        self.assert_tooltips((r'$missing_function() \u12ZZ', None))
