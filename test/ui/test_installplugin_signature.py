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


from unittest.mock import (
    Mock,
    patch,
)

from PyQt6 import QtWidgets

from picard.plugin3.manager import PluginSignatureError

import pytest

from picard.ui.dialogs.installplugin import InstallPluginDialog


@pytest.fixture
def dialog():
    """An InstallPluginDialog shell without running its heavy __init__."""
    d = InstallPluginDialog.__new__(InstallPluginDialog)
    d.status_label = Mock()
    d.progress_bar = Mock()
    d._install_params = {
        'url': 'https://example/p.git',
        'ref': 'v1',
        'plugin': Mock(),
        'current_tab': 0,
        'no_git': False,
    }
    d._installing_plugin = Mock()
    d._proceed_with_install = Mock()
    d._enable_ui_after_installation = Mock()
    return d


def test_unverifiable_yes_retries_with_override(dialog):
    error = PluginSignatureError('https://example/p.git', 'unverifiable')
    with patch.object(QtWidgets.QMessageBox, 'warning', return_value=QtWidgets.QMessageBox.StandardButton.Yes):
        assert dialog._offer_install_unverified(error) is True
    dialog._proceed_with_install.assert_called_once()
    # The retry must set allow_unverified=True and reuse the stored params.
    _, kwargs = dialog._proceed_with_install.call_args
    assert kwargs['allow_unverified'] is True
    assert kwargs['url'] == 'https://example/p.git'


def test_unverifiable_no_declines(dialog):
    error = PluginSignatureError('https://example/p.git', 'unverifiable')
    with patch.object(QtWidgets.QMessageBox, 'warning', return_value=QtWidgets.QMessageBox.StandardButton.No):
        assert dialog._offer_install_unverified(error) is False
    dialog._proceed_with_install.assert_not_called()


@pytest.mark.parametrize('reason', ['no_match', 'unsigned', 'unsupported'])
def test_verified_bad_never_offers_override(dialog, reason):
    error = PluginSignatureError('https://example/p.git', reason)
    result = Mock(success=False, error=error)
    with (
        patch.object(QtWidgets.QMessageBox, 'warning') as mock_warning,
        patch('picard.ui.dialogs.installplugin.show_plugin_error') as mock_show_error,
    ):
        dialog._on_complete(result)
    # No override prompt for wrong, missing or unsupported signatures.
    mock_warning.assert_not_called()
    mock_show_error.assert_called_once()
    dialog._proceed_with_install.assert_not_called()
    dialog._enable_ui_after_installation.assert_called_once()


def test_unverifiable_declined_shows_no_second_error(dialog):
    # The prompt already told the user why: declining it must not pop up a
    # second dialog with the same message.
    result = Mock(success=False, error=PluginSignatureError('https://example/p.git', 'unverifiable'))
    with (
        patch.object(QtWidgets.QMessageBox, 'warning', return_value=QtWidgets.QMessageBox.StandardButton.No),
        patch('picard.ui.dialogs.installplugin.show_plugin_error') as mock_show_error,
    ):
        dialog._on_complete(result)
    mock_show_error.assert_not_called()
    dialog.status_label.setText.assert_called_once()
    dialog._enable_ui_after_installation.assert_called_once()
    dialog._proceed_with_install.assert_not_called()


def test_unverifiable_accepted_retries(dialog):
    result = Mock(success=False, error=PluginSignatureError('https://example/p.git', 'unverifiable'))
    with (
        patch.object(QtWidgets.QMessageBox, 'warning', return_value=QtWidgets.QMessageBox.StandardButton.Yes),
        patch('picard.ui.dialogs.installplugin.show_plugin_error') as mock_show_error,
    ):
        dialog._on_complete(result)
    mock_show_error.assert_not_called()
    dialog._proceed_with_install.assert_called_once()
    dialog._enable_ui_after_installation.assert_not_called()
