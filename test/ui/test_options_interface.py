# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 The MusicBrainz Team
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


from picard.config import (
    Config,
    get_config,
)
from picard.options import FileDoubleClickAction

import pytest

from picard.ui.options.interface import InterfaceOptionsPage


def _combo_actions(page):
    combo = page.ui.file_double_click_action
    return [combo.itemData(i) for i in range(combo.count())]


@pytest.fixture()
def interface_options_page(qapp, patch_tagger_instance):
    patch_tagger_instance('picard.ui.options')
    page = InterfaceOptionsPage()
    page.load()
    return page


@pytest.fixture()
def interface_options_page_no_player(qapp, patch_tagger_instance):
    tagger = patch_tagger_instance('picard.ui.options')
    tagger.window.player = None
    page = InterfaceOptionsPage()
    page.load()
    return page


def test_double_click_action_choices_with_player(interface_options_page):
    assert _combo_actions(interface_options_page) == [
        FileDoubleClickAction.INFO,
        FileDoubleClickAction.INTERNAL_PLAYER,
        FileDoubleClickAction.EXTERNAL_PLAYER,
    ]


def test_double_click_action_choices_without_player(interface_options_page_no_player):
    assert _combo_actions(interface_options_page_no_player) == [
        FileDoubleClickAction.INFO,
        FileDoubleClickAction.EXTERNAL_PLAYER,
    ]


@pytest.mark.parametrize('action', list(FileDoubleClickAction))
def test_load_double_click_action(interface_options_page, action):
    get_config().setting['file_double_click_action'] = action
    interface_options_page.load()
    assert interface_options_page.ui.file_double_click_action.currentData() == action


@pytest.mark.parametrize('action', list(FileDoubleClickAction))
def test_save_double_click_action(interface_options_page, action):
    config = get_config()
    combo = interface_options_page.ui.file_double_click_action
    combo.setCurrentIndex(combo.findData(action))
    interface_options_page.save()
    assert config.setting['file_double_click_action'] == action


def test_load_falls_back_to_info_when_player_unavailable(interface_options_page_no_player):
    config = get_config()
    config.setting['file_double_click_action'] = FileDoubleClickAction.INTERNAL_PLAYER

    interface_options_page_no_player.load()
    assert interface_options_page_no_player.ui.file_double_click_action.currentData() == FileDoubleClickAction.INFO
    interface_options_page_no_player.save()
    assert config.setting['file_double_click_action'] == FileDoubleClickAction.INTERNAL_PLAYER


def test_save_updates_unmatched_action_after_user_change(interface_options_page_no_player):
    config = get_config()
    config.setting['file_double_click_action'] = FileDoubleClickAction.INTERNAL_PLAYER

    interface_options_page_no_player.load()
    combo = interface_options_page_no_player.ui.file_double_click_action
    idx = combo.findData(FileDoubleClickAction.EXTERNAL_PLAYER)
    combo.setCurrentIndex(idx)
    combo.activated.emit(idx)
    interface_options_page_no_player.save()
    assert config.setting['file_double_click_action'] == FileDoubleClickAction.EXTERNAL_PLAYER


@pytest.fixture()
def real_config(qapp, tmp_path):
    cfg = Config.from_file(None, str(tmp_path / 'Picard.ini'))
    yield cfg
    cfg.sync()


def test_double_click_action_default():
    assert get_config().setting['file_double_click_action'] is FileDoubleClickAction.INFO


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('info', FileDoubleClickAction.INFO),
        ('internal_player', FileDoubleClickAction.INTERNAL_PLAYER),
        ('external_player', FileDoubleClickAction.EXTERNAL_PLAYER),
        ('invalid_action', FileDoubleClickAction.INFO),
    ],
)
def test_double_click_action_config_conversion(real_config, raw, expected):
    real_config.setting['file_double_click_action'] = raw
    assert real_config.setting['file_double_click_action'] is expected
