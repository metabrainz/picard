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

"""The login the main window asks for when a request needs one."""

from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.oauth_provider import (
    OAuthProvider,
    persist_storage,
)

from picard.ui.mainwindow import MainWindow


OTHER_PROVIDER = OAuthProvider(
    name='example', host='auth.example.org', client_id='id', storage=persist_storage('example')
)


class ShowAuthorizationDialogTest(PicardTestCase):
    def test_a_provider_without_a_login_in_the_gui_is_not_waited_for(self):
        window = MagicMock()
        with patch('picard.ui.mainwindow.QtWidgets.QMessageBox') as message_box:
            MainWindow._show_authorization_dialog(window, OTHER_PROVIDER)
        message_box.question.assert_not_called()
        window.tagger.mb_login.assert_not_called()
        window.tagger.webservice.discard_authorized_requests.assert_called_once_with(OTHER_PROVIDER)

    def test_musicbrainz_is_logged_in_when_the_user_agrees(self):
        self.set_config_values({'enable_ratings': False, 'enable_user_collections': False, 'use_genres': False})
        window = MagicMock()
        with patch('picard.ui.mainwindow.QtWidgets.QMessageBox') as message_box:
            message_box.question.return_value = message_box.StandardButton.Yes
            MainWindow._show_authorization_dialog(window, METABRAINZ_PROVIDER)
        window.tagger.mb_login.assert_called_once_with(window._on_mb_login_finished)
        window.tagger.webservice.discard_authorized_requests.assert_not_called()

    def test_musicbrainz_requests_are_discarded_when_the_user_declines(self):
        self.set_config_values({'enable_ratings': False, 'enable_user_collections': False, 'use_genres': False})
        window = MagicMock()
        with patch('picard.ui.mainwindow.QtWidgets.QMessageBox') as message_box:
            message_box.question.return_value = message_box.StandardButton.No
            MainWindow._show_authorization_dialog(window, METABRAINZ_PROVIDER)
        window.tagger.mb_login.assert_not_called()
        window.tagger.webservice.discard_authorized_requests.assert_called_once_with(METABRAINZ_PROVIDER)

    def test_the_login_of_musicbrainz_retries_its_requests(self):
        window = MagicMock()
        MainWindow._on_mb_login_finished(window, True, None)
        window.tagger.webservice.retry_authorized_requests.assert_called_once_with(METABRAINZ_PROVIDER)
