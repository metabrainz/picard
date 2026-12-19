# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Luis Ortega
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

from PyQt6 import QtWidgets

from picard.i18n import gettext as _

from picard.ui import PicardDialog
from picard.ui.forms.ui_replaceInValuesDialog import Ui_ReplaceInValuesDialog


CLEARED = 2  # distinct from Accepted (1) and Rejected (0)


class ReplaceInValuesDialog(PicardDialog):
    def __init__(self, parent=None, instruction=None):
        super().__init__(parent)
        self.ui = Ui_ReplaceInValuesDialog()
        self.ui.setupUi(self)

        if instruction is not None:
            self.ui.replace_text.setText(instruction.search)
            self.ui.with_text.setText(instruction.replacement)
            clear_button = self.ui.buttonBox.addButton(_("Clear"), QtWidgets.QDialogButtonBox.ButtonRole.ResetRole)
            clear_button.clicked.connect(lambda: self.done(CLEARED))

        self._initialize_ui()

    def _initialize_ui(self):
        self.replace_text = self.ui.replace_text
        self.with_text = self.ui.with_text
        self.ui.replace_text.textChanged.connect(self._update_ok_button_state)
        self._update_ok_button_state()
        self.replace_text.setFocus()

    def _update_ok_button_state(self):
        self.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setEnabled(
            bool(self.ui.replace_text.text())
        )
