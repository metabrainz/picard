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
from picard.ui.savewarningdialog import SaveWarningDialog


@pytest.fixture()
def page(qapp, patch_tagger_instance):
    patch_tagger_instance('picard.ui.options')
    config = get_config()
    config.setting['enable_tagger_scripts'] = False
    config.setting['companion_file_extensions'] = []
    config.setting['rename_files'] = False
    config.setting['move_files'] = True
    config.setting['move_files_to'] = '/music'
    config.setting['move_files_keep_originals'] = False
    page = RenamingOptionsPage()
    page._update_examples = Mock()
    return page


@pytest.mark.parametrize('value', [True, False])
def test_load_and_save(page, value):
    config = get_config()
    config.setting['move_files_keep_originals'] = value
    page.load()
    assert page.ui.move_files_keep_originals.isChecked() is value

    config.setting['move_files_keep_originals'] = not value
    page.save()
    assert config.setting['move_files_keep_originals'] is value


def test_delete_empty_dirs_is_disabled_if_originals_are_kept(page):
    page.load()
    assert page.ui.delete_empty_dirs.isEnabled()
    page.ui.move_files_keep_originals.setChecked(True)
    assert not page.ui.delete_empty_dirs.isEnabled()
    page.ui.move_files_keep_originals.setChecked(False)
    assert page.ui.delete_empty_dirs.isEnabled()


@pytest.mark.parametrize(
    ('move_files', 'keep_originals', 'expected'),
    [(True, True, True), (True, False, False), (False, True, False)],
)
def test_save_warning_mentions_kept_original(qapp, move_files, keep_originals, expected):
    config = get_config()
    config.setting['enable_tag_saving'] = True
    config.setting['rename_files'] = True
    config.setting['move_files'] = move_files
    config.setting['move_files_keep_originals'] = keep_originals
    text = SaveWarningDialog(None, 1).text()

    assert ('keep the original file unchanged' in text) is expected
    assert ('overwrite existing metadata' in text) is not expected
