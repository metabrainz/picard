# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Kelvin Olabanji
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

import os.path
from unittest.mock import Mock

from picard.config import get_config

import pytest

from picard.ui.options.renaming import RenamingOptionsPage
from picard.ui.util import FileDialog


@pytest.fixture()
def page(qapp, patch_tagger_instance):
    patch_tagger_instance('picard.ui.options')
    get_config().setting['enable_tagger_scripts'] = False
    page = RenamingOptionsPage()
    page._update_examples = Mock()
    return page


def test_browse_destination_updates_examples(page, monkeypatch, tmp_path):
    monkeypatch.setattr(FileDialog, 'getExistingDirectory', lambda **kwargs: str(tmp_path))

    page.move_files_to_browse()

    assert page.ui.move_files_to.text() == os.path.normpath(tmp_path)
    page._update_examples.assert_called_once()


def test_browse_cancel_keeps_destination(page, monkeypatch):
    page.ui.move_files_to.setText('/old')
    monkeypatch.setattr(FileDialog, 'getExistingDirectory', lambda **kwargs: '')
    page.move_files_to_browse()

    assert page.ui.move_files_to.text() == '/old'
    page._update_examples.assert_not_called()
