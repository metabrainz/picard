# Picard, the next-generation MusicBrainz tagger
# Copyright (C) 2026 Kelvin Olabanji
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

from unittest.mock import Mock

from PyQt6 import (
    QtCore,
    QtGui,
)

import pytest

from picard.ui import filebrowser


class _FileModel(QtGui.QStandardItemModel):
    """Provide file paths without asynchronous filesystem scanning."""

    def filePath(self, index):
        return index.data(QtCore.Qt.ItemDataRole.UserRole)


@pytest.fixture()
def browser(qapp, config, monkeypatch):
    monkeypatch.setattr(filebrowser, 'get_config', lambda: config)
    tagger = Mock()
    monkeypatch.setattr(filebrowser, 'tagger_instance', lambda: tagger)
    widget = filebrowser.FileBrowser()
    widget.setModel(_FileModel(widget))
    yield widget
    widget.close()
    widget.deleteLater()


def _select(browser, path):
    item = QtGui.QStandardItem(path.name)
    item.setData(str(path), QtCore.Qt.ItemDataRole.UserRole)
    browser.model().appendRow(item)
    browser.selectionModel().select(item.index(), QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)


def test_set_as_starting_directory_enables_setting(browser, config, tmp_path):
    config.setting['starting_directory'] = False
    config.setting['starting_directory_path'] = ''
    _select(browser, tmp_path)

    browser.set_as_starting_directory_action.trigger()

    assert config.setting['starting_directory_path'] == str(tmp_path)
    assert config.setting['starting_directory'] is True


def test_set_as_starting_directory_without_selection(browser, config):
    config.setting['starting_directory'] = False
    config.setting['starting_directory_path'] = ''

    browser.set_as_starting_directory_action.trigger()

    assert config.setting['starting_directory_path'] == ''
    assert config.setting['starting_directory'] is False
