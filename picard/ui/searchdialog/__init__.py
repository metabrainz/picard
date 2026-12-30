# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2018-2023, 2026 Philipp Wolfer
# Copyright (C) 2018-2025 Laurent Monin
# Copyright (C) 2020 Ray Bouchard
# Copyright (C) 2025 Bob Swift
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


from collections import namedtuple
import math

from PyQt6 import (
    QtCore,
    QtGui,
    QtNetwork,
    QtWidgets,
)

from picard.config import get_config
from picard.const import PICARD_URLS
from picard.i18n import (
    gettext as _,
    ngettext,
)
from picard.util import (
    icontheme,
    restore_method,
)

from picard.ui.tablebaseddialog import TableBasedDialog


class SearchQLineEdit(QtWidgets.QLineEdit):
    def __init__(self, searchbox, parent=None):
        super().__init__(parent)
        self.searchbox = searchbox

    def focusInEvent(self, event):
        # When focus is on search edit box, need to disable
        # dialog's accept button. This would avoid closing of dialog when user
        # hits enter.
        parent = self.searchbox.parent()
        if parent.table:
            parent.table.clearSelection()
        parent.accept_button.setEnabled(False)
        super().focusInEvent(event)


class SearchBox(QtWidgets.QWidget):
    def __init__(self, force_advanced_search=None, parent=None):
        super().__init__(parent=parent)
        self.search_action = QtGui.QAction(icontheme.lookup('system-search'), _("Search"), self)
        self.search_action.setEnabled(False)
        self.search_action.triggered.connect(self.search)
        if force_advanced_search is None:
            config = get_config()
            self.force_advanced_search = False
            self.use_advanced_search = config.setting['use_adv_search_syntax']
        else:
            self.force_advanced_search = True
            self.use_advanced_search = force_advanced_search
        self.setupUi()

    def setupUi(self):
        self.layout = QtWidgets.QVBoxLayout(self)
        self.search_row_widget = QtWidgets.QWidget(self)
        self.search_row_layout = QtWidgets.QHBoxLayout(self.search_row_widget)
        self.search_row_layout.setContentsMargins(1, 1, 1, 1)
        self.search_row_layout.setSpacing(1)
        self.search_edit = SearchQLineEdit(self, parent=self.search_row_widget)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self.trigger_search_action)
        self.search_edit.textChanged.connect(self.enable_search)
        self.search_edit.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.search_row_layout.addWidget(self.search_edit)
        self.search_button = QtWidgets.QToolButton(self.search_row_widget)
        self.search_button.setAutoRaise(True)
        self.search_button.setDefaultAction(self.search_action)
        self.search_button.setIconSize(QtCore.QSize(22, 22))
        self.search_row_layout.addWidget(self.search_button)
        self.search_row_widget.setLayout(self.search_row_layout)
        self.layout.addWidget(self.search_row_widget)
        self.adv_opt_row_widget = QtWidgets.QWidget(self)
        self.adv_opt_row_layout = QtWidgets.QHBoxLayout(self.adv_opt_row_widget)
        self.adv_opt_row_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft)
        self.adv_opt_row_layout.setContentsMargins(1, 1, 1, 1)
        self.adv_opt_row_layout.setSpacing(1)
        self.use_adv_search_syntax = QtWidgets.QCheckBox(self.adv_opt_row_widget)
        self.use_adv_search_syntax.setText(_("Use advanced query syntax"))
        self.use_adv_search_syntax.setChecked(self.use_advanced_search)
        self.use_adv_search_syntax.stateChanged.connect(self.update_advanced_syntax_setting)
        self.adv_opt_row_layout.addWidget(self.use_adv_search_syntax)
        self.adv_syntax_help = QtWidgets.QLabel(self.adv_opt_row_widget)
        self.adv_syntax_help.setOpenExternalLinks(True)
        self.adv_syntax_help.setText(
            _('&#160;(<a href="{url}">Syntax Help</a>)').format(url=PICARD_URLS['mb_doc_search_syntax'])
        )
        self.adv_opt_row_layout.addWidget(self.adv_syntax_help)
        self.adv_opt_row_widget.setLayout(self.adv_opt_row_layout)
        self.layout.addWidget(self.adv_opt_row_widget)
        self.layout.setContentsMargins(1, 1, 1, 1)
        self.layout.setSpacing(1)
        self.setMaximumHeight(60)

    def search(self):
        self.parent().search(self.query)

    def restore_checkbox_state(self):
        self.use_adv_search_syntax.setChecked(self.use_advanced_search)

    def update_advanced_syntax_setting(self):
        self.use_advanced_search = self.use_adv_search_syntax.isChecked()
        if not self.force_advanced_search:
            config = get_config()
            config.setting['use_adv_search_syntax'] = self.use_advanced_search

    def enable_search(self):
        if self.query:
            self.search_action.setEnabled(True)
        else:
            self.search_action.setEnabled(False)

    def trigger_search_action(self):
        if self.search_action.isEnabled():
            self.search_action.trigger()

    def get_query(self):
        return self.search_edit.text()

    def set_query(self, query):
        return self.search_edit.setText(query)

    query = property(get_query, set_query)


Retry = namedtuple('Retry', ['function', 'query'])


class SearchDialog(TableBasedDialog):
    accept_button_title = ""

    def __init__(
        self, parent, window_title, accept_button_title, show_search=True, search_type=None, force_advanced_search=None
    ):
        self.accept_button_title = accept_button_title
        self.search_results = []
        self.show_search = show_search
        self.search_type = search_type
        self.force_advanced_search = force_advanced_search
        self.search_box = None
        self._search_task = None
        self._progress_label = None
        self._progress_movie = None
        self._retry_timer = None
        self._retry_remaining_seconds = 0
        super().__init__(parent)
        self.finished.connect(self._cleanup_search)
        self.setWindowTitle(_(window_title))

    @property
    def use_advanced_search(self):
        if self.show_search:
            return self.search_box.use_advanced_search
        elif self.force_advanced_search is not None:
            return self.force_advanced_search
        else:
            config = get_config()
            return config.setting['use_adv_search_syntax']

    def setupUi(self):
        self._retry_timer = QtCore.QTimer(self)
        self._retry_timer.setInterval(1000)
        self._retry_timer.timeout.connect(self._update_retry_countdown)
        self.verticalLayout = QtWidgets.QVBoxLayout(self)
        self.verticalLayout.setObjectName('vertical_layout')
        if self.show_search:
            self.search_box = SearchBox(force_advanced_search=self.force_advanced_search, parent=self)
            self.search_box.setObjectName('search_box')
            self.verticalLayout.addWidget(self.search_box)
        self.center_widget = QtWidgets.QWidget(self)
        self.center_widget.setObjectName('center_widget')
        self.center_layout = QtWidgets.QVBoxLayout(self.center_widget)
        self.center_layout.setObjectName('center_layout')
        self.center_layout.setContentsMargins(1, 1, 1, 1)
        self.center_widget.setLayout(self.center_layout)
        self.verticalLayout.addWidget(self.center_widget)
        self.buttonBox = QtWidgets.QDialogButtonBox(self)
        if self.show_search and self.search_type:
            self.search_browser_button = QtWidgets.QPushButton(_("Search in browser"), self.buttonBox)
            self.buttonBox.addButton(self.search_browser_button, QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
            self.search_browser_button.clicked.connect(self.search_browser)
        self.accept_button = QtWidgets.QPushButton(_(self.accept_button_title), self.buttonBox)
        self.accept_button.setEnabled(False)
        self.buttonBox.addButton(self.accept_button, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttonBox.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.buttonBox.accepted.connect(self.accept)
        self.buttonBox.rejected.connect(self.reject)
        self.verticalLayout.addWidget(self.buttonBox)

    def _stop_retry_timer(self):
        if self._retry_timer is not None:
            self._retry_timer.stop()
        self._retry_remaining_seconds = 0

    def _stop_progress_movie(self):
        if self._progress_movie is not None:
            self._progress_movie.stop()
            self._progress_movie = None

    def _abort_search_task(self):
        if self._search_task is not None:
            self.tagger.webservice.abort_task(self._search_task)
            self._search_task = None

    def add_widget_to_center_layout(self, widget):
        if widget.objectName() != 'progress_widget':
            self._stop_retry_timer()
            self._stop_progress_movie()
            self._progress_label = None
        super().add_widget_to_center_layout(widget)

    def _cleanup_search(self):
        self._stop_retry_timer()
        self._stop_progress_movie()
        self._abort_search_task()

    def show_progress(self):
        self._stop_retry_timer()
        self._stop_progress_movie()
        progress_widget = QtWidgets.QWidget(self)
        progress_widget.setObjectName('progress_widget')
        layout = QtWidgets.QVBoxLayout(progress_widget)
        text_label = QtWidgets.QLabel(_('<strong>Loading…</strong>'), progress_widget)
        text_label.setWordWrap(True)
        text_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignBottom)
        gif_label = QtWidgets.QLabel(progress_widget)
        movie = QtGui.QMovie(":/images/loader.gif", parent=gif_label)
        gif_label.setMovie(movie)
        movie.start()
        gif_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop)
        layout.addWidget(text_label)
        layout.addWidget(gif_label)
        layout.setContentsMargins(1, 1, 1, 1)
        progress_widget.setLayout(layout)
        self._progress_label = text_label
        self._progress_movie = movie
        self.add_widget_to_center_layout(progress_widget)

    def show_retry_progress(self, delay_ms: int | None = None):
        """Update the loading view when a search request is queued for retry."""
        self._stop_retry_timer()
        if self._progress_label is None:
            return
        if delay_ms is not None and delay_ms > 0:
            self._retry_remaining_seconds = max(1, math.ceil(delay_ms / 1000))
            self._set_retry_progress_text(self._retry_remaining_seconds)
            self._retry_timer.start()
        else:
            self._set_retry_progress_text(0)

    def _update_retry_countdown(self):
        self._retry_remaining_seconds -= 1
        if self._retry_remaining_seconds > 0:
            self._set_retry_progress_text(self._retry_remaining_seconds)
        else:
            self._stop_retry_timer()
            self._set_retry_progress_text(0)

    def _set_retry_progress_text(self, seconds: int):
        if self._progress_label is None:
            return
        if seconds > 0:
            status = ngettext(
                "Server busy, waiting {seconds} second…",
                "Server busy, waiting {seconds} seconds…",
                seconds,
            ).format(seconds=seconds)
        else:
            status = _("Server busy, waiting…")
        self._progress_label.setText(f"{_('<strong>Loading…</strong>')}<br>{status}")

    def show_error(self, error, show_retry_button=False):
        """Display the error string.

        Args:
            error -- Error string
            show_retry_button -- Whether to display retry button or not
        """
        error_widget = QtWidgets.QWidget(self)
        error_widget.setObjectName('error_widget')
        layout = QtWidgets.QVBoxLayout(error_widget)
        error_label = QtWidgets.QLabel(error, error_widget)
        error_label.setWordWrap(True)
        error_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        error_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(error_label)
        if show_retry_button:
            retry_widget = QtWidgets.QWidget(error_widget)
            retry_layout = QtWidgets.QHBoxLayout(retry_widget)
            retry_button = QtWidgets.QPushButton(_("Retry"), error_widget)
            retry_button.clicked.connect(self.retry)
            retry_button.setSizePolicy(
                QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Fixed)
            )
            retry_layout.addWidget(retry_button)
            retry_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop)
            retry_widget.setLayout(retry_layout)
            layout.addWidget(retry_widget)
        error_widget.setLayout(layout)
        self.add_widget_to_center_layout(error_widget)

    def network_error(self, reply, error):
        error_msg = _(
            "<strong>Following error occurred while fetching results:<br><br></strong>"
            "Network request error for {url}:<br>{error} (QT code {qtcode}, HTTP code {statuscode})<br>"
        ).format(
            url=reply.request().url().toString(QtCore.QUrl.UrlFormattingOption.RemoveUserInfo),
            error=reply.errorString(),
            qtcode=error,
            statuscode=reply.attribute(QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute),
        )
        self.show_error(error_msg, show_retry_button=True)

    def no_results_found(self):
        error_msg = _("<strong>No results found. Please try a different search query.</strong>")
        self.show_error(error_msg)

    def search_browser(self):
        self.tagger.search(self.search_box.query, self.search_type, adv=self.use_advanced_search, force_browser=True)

    @restore_method
    def restore_state(self):
        super().restore_state()
        if self.show_search:
            self.search_box.restore_checkbox_state()

    def search_box_text(self, text):
        if self.search_box:
            self.search_box.query = text
