# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025 Francisco Lisboa
# Copyright (C) 2025 João Sousa
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2025-2026 Philipp Wolfer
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


from dataclasses import dataclass
from typing import ClassVar

from PyQt6 import (
    QtCore,
    QtWidgets,
)

from picard import (
    log,
)
from picard.config import get_config
from picard.i18n import (
    N_,
    gettext as _,
)
from picard.tags import (
    ALL_TAGS,
    filterable_tag_names,
)
from picard.tags.docs import display_tag_tooltip
from picard.workspace_events import workspace_events

from picard.ui import PicardDialog
from picard.ui.util import (
    font_scaled_size,
    get_text_width,
)


@dataclass
class StatusFilters:
    modified: bool = True
    unmodified: bool = True
    complete: bool = True
    incomplete: bool = True

    def all_active(self) -> bool:
        """
        Return true if all the filters are true
        """
        return self.modified and self.unmodified and self.complete and self.incomplete

    def to_dict(self) -> dict[str, bool]:
        """Return a plain dict suitable for storage in the config (QSettings)."""
        return {
            'modified': self.modified,
            'unmodified': self.unmodified,
            'complete': self.complete,
            'incomplete': self.incomplete,
        }

    @classmethod
    def from_dict(cls, data) -> 'StatusFilters':
        """Build a StatusFilters from a stored dict.

        Unknown or non-dict values (e.g. a missing or legacy config entry) and
        missing keys fall back to the all-active default, so a filter is only
        disabled when it was explicitly stored as such.
        """
        if not isinstance(data, dict):
            return cls()
        return cls(
            modified=bool(data.get('modified', True)),
            unmodified=bool(data.get('unmodified', True)),
            complete=bool(data.get('complete', True)),
            incomplete=bool(data.get('incomplete', True)),
        )


class Filter(QtWidgets.QWidget):
    filterChanged = QtCore.pyqtSignal(str, set, StatusFilters)
    filterable_tags: ClassVar[set[str]] = set()
    instances: ClassVar[set] = set()
    suspended = False
    _file_loaded_connected: ClassVar[bool] = False

    def __init__(self, parent=None):
        super().__init__(parent)
        Filter.instances.add(self)
        self._connect_file_loaded()
        self.saved_filters_key = f"filters_{type(parent).__name__}"
        self.initializing = True
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)

        self.default_filter_button_label = N_("Filters")

        self.load_filterable_tags()
        self.default_filters = set()  # Default to selecting no filters
        self.selected_filters = self._get_saved_selected_filters()

        # filter button
        self.filter_button = QtWidgets.QPushButton(Filter.make_button_text(self.selected_filters), self)
        self.filter_button.setMaximumWidth(get_text_width(self.filter_button.font(), '0' * 16) + 20)
        self.filter_button.clicked.connect(self._show_filter_dialog)
        layout.addWidget(self.filter_button)

        # filter input
        self.filter_query_box = QtWidgets.QLineEdit(self)
        self.filter_query_box.setPlaceholderText(_("Type to filter…"))
        self.filter_query_box.setClearButtonEnabled(True)
        self.filter_query_box.textChanged.connect(self._query_changed)
        layout.addWidget(self.filter_query_box)

        self.initializing = False

    def _get_saved_selected_filters(self):
        config = get_config()
        temp = config.persist[self.saved_filters_key]
        if temp is not None:
            temp = set(temp).intersection(Filter.filterable_tags)
        return temp or self.default_filters.copy()

    def __del__(self):
        Filter.instances.discard(self)

    def _show_filter_dialog(self):
        """Show dialog to select multiple filters"""
        # Show dialog and process result
        dialog = FilterDialog(self.selected_filters, parent=self)
        if dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.selected_filters = dialog.get_selected_tags()

            # Update persistent list of selected filters
            config = get_config()
            config.persist[self.saved_filters_key] = list(self.selected_filters)

            # Update button text
            self.set_filter_button_label(self.make_button_text(self.selected_filters))

            self._query_changed(self.filter_query_box.text())

    @classmethod
    def _connect_file_loaded(cls):
        """Connect the tagger's file_loaded signal to re-apply filters.

        Connected once for the whole class (filters are applied globally
        across all instances), the first time a Filter is created. This keeps
        the "a file finished loading" event flowing from core (picard.file)
        to the UI via a Tagger signal, instead of core calling into the UI.
        """
        if cls._file_loaded_connected:
            return
        workspace_events().file_loaded.connect(cls._on_file_loaded)
        cls._file_loaded_connected = True

    @classmethod
    def _on_file_loaded(cls, file):
        cls.apply_filters()

    @classmethod
    def apply_filters(cls):
        if cls.suspended:
            return
        for item in cls.instances:
            item: Filter
            text = item.filter_query_box.text()
            item._query_changed(text)

    @classmethod
    def load_filterable_tags(cls, force: bool = False):
        if cls.filterable_tags and not force:
            return
        old_filterable_tags = cls.filterable_tags.copy()
        cls.filterable_tags = set(filterable_tag_names())
        if cls.filterable_tags == old_filterable_tags:
            return
        log.debug("Loaded filterable tags: %r", cls.filterable_tags)
        for item in cls.instances:
            item.filterable_tags_updated()

    def filterable_tags_updated(self):
        if self.initializing:
            return

        # Check if selected filters were removed and re-apply the filter
        old_filters = self.selected_filters.copy()
        temp = old_filters.difference(Filter.filterable_tags)
        if temp:
            new = old_filters - temp
            self.selected_filters = new
            self.set_filter_button_label(self.make_button_text(self.selected_filters))
            self._query_changed(self.filter_query_box.text())

    @classmethod
    def make_button_text(cls, selected_filters):
        if not selected_filters:
            return None

        if len(selected_filters) == 1:
            return ALL_TAGS.display_name(list(selected_filters)[0])

        return _("{num} filters").format(num=len(selected_filters))

    def set_filter_button_label(self, label=None):
        if label is None:
            label = _(self.default_filter_button_label)
        self.filter_button.setText(label)

    def _query_changed(self, text):
        # The base Filter has no status filtering; emit the all-active default.
        self.filterChanged.emit(text, self.selected_filters, StatusFilters())

    def clear(self):
        self.filter_query_box.clear()
        self.selected_filters = self._get_saved_selected_filters()
        self.set_filter_button_label(Filter.make_button_text(self.selected_filters))

    def set_focus(self):
        self.filter_query_box.setFocus()


class FilterDialog(PicardDialog):
    help_url = "/getting_started/screen_main.html#filtering-the-main-screen"
    defaultsize = QtCore.QSize(400, 500)

    def __init__(self, selected_filters, parent=None):
        super().__init__(parent)
        self._selected_filters = selected_filters
        self.setWindowTitle(_("Select Filters"))
        self.setMinimumSize(font_scaled_size(self, 40, 20))
        self._setup_ui()

    def get_selected_tags(self):
        return set(tag for tag, checkbox in self.checkboxes.items() if checkbox.isChecked())

    def _setup_ui(self):
        layout = QtWidgets.QVBoxLayout(self)

        header_layout = QtWidgets.QHBoxLayout()

        # Offset to line up checkbox with checkboxes in scroll area below
        spacer = QtWidgets.QSpacerItem(9, 0, QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Minimum)
        header_layout.addItem(spacer)

        self.check_all_box = QtWidgets.QCheckBox(_('Select / clear all filters'))
        self.check_all_box.clicked.connect(self._check_all_box_clicked)
        header_layout.addWidget(self.check_all_box)
        layout.addLayout(header_layout)

        # Scroll area for tags
        scroll = QtWidgets.QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll_content = QtWidgets.QWidget(scroll)
        scroll_layout = QtWidgets.QVBoxLayout(scroll_content)

        self.checkboxes = {}

        # Add checkboxes for all tags
        for tag in sorted(Filter.filterable_tags, key=lambda t: ALL_TAGS.display_name(t).lower()):
            checkbox = QtWidgets.QCheckBox(ALL_TAGS.display_name(str(tag)), scroll_content)
            checkbox.setChecked(str(tag) in self._selected_filters)
            checkbox.clicked.connect(self._update_check_all_box)
            checkbox.setToolTip(display_tag_tooltip(tag))
            scroll_layout.addWidget(checkbox)
            self.checkboxes[str(tag)] = checkbox

        self._update_check_all_box()
        scroll_content.setLayout(scroll_layout)
        scroll.setWidget(scroll_content)
        layout.addWidget(scroll)

        # Buttons
        button_box = QtWidgets.QDialogButtonBox()
        button_box.addButton(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        button_box.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        button_box.addButton(QtWidgets.QDialogButtonBox.StandardButton.Help)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        button_box.helpRequested.connect(self.show_help)
        layout.addWidget(button_box)

    def _update_check_all_box(self):
        selected = len(self.get_selected_tags())
        partial = 0 < selected < len(self.checkboxes)
        self.check_all_box.setTristate(partial)
        if partial:
            self.check_all_box.setCheckState(QtCore.Qt.CheckState.PartiallyChecked)
        else:
            self.check_all_box.setChecked(bool(selected))

    def _check_all_box_clicked(self):
        state = self.check_all_box.checkState() == QtCore.Qt.CheckState.Checked
        for checkbox in self.checkboxes.values():
            checkbox.setChecked(state)
        self._update_check_all_box()
