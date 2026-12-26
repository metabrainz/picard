# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Karunya Muddana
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

from unittest.mock import Mock

from picard.config import get_config

import pytest

from picard.ui.options.renaming import RenamingOptionsPage


@pytest.fixture()
def page(qapp, patch_tagger_instance):
    patch_tagger_instance('picard.ui.options')
    config = get_config()
    config.setting['enable_tagger_scripts'] = False
    config.setting['rename_files'] = False
    config.setting['move_files'] = False
    config.setting['move_files_to'] = '/music'
    config.setting['companion_file_extensions'] = ['.lrc']
    page = RenamingOptionsPage()
    page._update_examples = Mock()
    return page


def test_load_shows_extensions_space_separated(page):
    get_config().setting['companion_file_extensions'] = ['.lrc', '.cue']
    page.load()

    assert page.ui.companion_file_extensions.text() == '.lrc .cue'


def test_save_splits_on_whitespace(page):
    page.load()
    page.ui.companion_file_extensions.setText('  .lrc   .cue\t.asd ')
    page.save()

    assert get_config().setting['companion_file_extensions'] == ['.lrc', '.cue', '.asd']


def test_save_empty_disables_companion_files(page):
    page.load()
    page.ui.companion_file_extensions.setText('   ')
    page.save()

    assert get_config().setting['companion_file_extensions'] == []


@pytest.mark.parametrize(
    ('rename_files', 'move_files', 'enabled'),
    [
        (False, False, False),
        (True, False, True),
        (False, True, True),
        (True, True, True),
    ],
)
def test_enabled_follows_rename_and_move(page, rename_files, move_files, enabled):
    config = get_config()
    config.setting['rename_files'] = rename_files
    config.setting['move_files'] = move_files
    page.load()

    assert page.ui.companion_file_extensions.isEnabled() is enabled
    assert page.ui.companion_file_extensions_label.isEnabled() is enabled


def test_enabled_updates_when_toggled(page):
    page.load()
    assert not page.ui.companion_file_extensions.isEnabled()

    page.ui.rename_files.setChecked(True)
    assert page.ui.companion_file_extensions.isEnabled()

    page.ui.rename_files.setChecked(False)
    page.ui.move_files.setChecked(True)
    assert page.ui.companion_file_extensions.isEnabled()

    page.ui.move_files.setChecked(False)
    assert not page.ui.companion_file_extensions.isEnabled()
