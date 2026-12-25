# Picard, the next-generation MusicBrainz tagger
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

from typing import ClassVar

from PyQt6 import QtWidgets

from picard.config import get_config
from picard.extension_points.options_pages import register_options_page
from picard.i18n import (
    N_,
    gettext as _,
)
from picard.releasegroup import version_columns
from picard.version_fields import (
    DEFAULT_VERSION_COLUMNS,
    VERSION_FIELDS,
)

from picard.ui.options import (
    OptionsPage,
    PageOptionConfigs,
)
from picard.ui.widgets.preferencelistwidget import PreferenceListWidget


class OtherVersionsOptionsPage(OptionsPage):
    NAME = 'interface_other_versions'
    TITLE = N_("Other versions")
    PARENT = 'interface'
    SORT_ORDER = 45
    ACTIVE = True

    OPTIONS: ClassVar[PageOptionConfigs] = {
        'other_versions_columns': {'widgets': ['columns']},
        'other_versions_auto_disambiguate': {'widgets': ['auto_disambiguate']},
    }

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(_("Fields to display, in order"), self))
        self.columns = PreferenceListWidget(self)
        self.columns.set_available_items({key: _(field.heading) for key, field in VERSION_FIELDS.items()})
        self.columns.setObjectName('columns')
        layout.addWidget(self.columns)
        self.columns.changed.connect(self._keep_one_column)
        self.auto_disambiguate = QtWidgets.QCheckBox(_("Automatically distinguish versions"), self)
        self.auto_disambiguate.setObjectName('auto_disambiguate')
        self.auto_disambiguate.setToolTip(_("Show differing fields that are not selected when version names match."))
        layout.addWidget(self.auto_disambiguate)

    def load(self):
        config = get_config()
        self.columns.set_selected_keys(version_columns(config))
        self.auto_disambiguate.setChecked(config.setting['other_versions_auto_disambiguate'])

    def save(self):
        config = get_config()
        config.setting['other_versions_columns'] = self.columns.selected_keys()
        config.setting['other_versions_auto_disambiguate'] = self.auto_disambiguate.isChecked()

    def restore_defaults(self):
        self.columns.set_selected_keys(list(DEFAULT_VERSION_COLUMNS))
        self.auto_disambiguate.setChecked(True)

    def _keep_one_column(self):
        if not self.columns.selected_keys():
            self.columns.set_selected_keys(['tracks'])


register_options_page(OtherVersionsOptionsPage)
