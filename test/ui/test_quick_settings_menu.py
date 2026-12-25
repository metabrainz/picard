# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Debangshu Das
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


from PyQt6 import QtWidgets

from picard.config import (
    BoolOption,
    Config,
    ProfileConfigSection,
    register_quick_menu_item,
    unregister_quick_menu_section,
)

from picard.ui.mainwindow import MainWindow


SECTION = 'plugin.picard-3341-menu'
KEY = f'{SECTION}/enabled'


class _QuickSettingsWindow(QtWidgets.QMainWindow):
    _make_quick_settings_menu = MainWindow._make_quick_settings_menu
    _toggle_quick_setting = MainWindow._toggle_quick_setting

    def _schedule_profile_script_check(self):
        return None

    def _setup_quick_settings_menu(self):
        self.quick_settings_menu = QtWidgets.QMenu()
        self.quick_settings_menu.aboutToHide.connect(self._schedule_profile_script_check)
        self.quick_settings_menu.aboutToShow.connect(self._make_quick_settings_menu)
        self._make_quick_settings_menu()


def _checked(menu):
    for action in menu.actions():
        if action.toolTip() == 'Plugin: Test Plugin':
            return action.isChecked()
    raise AssertionError('quick settings menu has no plugin row')


def test_opening_quick_settings_refreshes_a_plugin_option(qapp, tmp_path, monkeypatch):
    config = Config.from_file(None, str(tmp_path / 'picard.ini'))
    monkeypatch.setattr('picard.ui.mainwindow.get_config', lambda: config)
    monkeypatch.setattr('picard.config.get_config', lambda: config)

    option = BoolOption(SECTION, 'enabled', False, title='Enabled')
    register_quick_menu_item(1, 'picard_3341_menu', 'plugins', 'Test Plugin', option)
    config.setting['quick_menu_items'] = [KEY]

    window = _QuickSettingsWindow()
    try:
        window._setup_quick_settings_menu()
        assert _checked(window.quick_settings_menu) is False

        section = ProfileConfigSection(config, SECTION)
        section['enabled'] = True
        assert _checked(window.quick_settings_menu) is False

        window.quick_settings_menu.aboutToShow.emit()
        assert _checked(window.quick_settings_menu) is True
    finally:
        unregister_quick_menu_section(SECTION)
        option.unregister()
        config.sync()
        window.close()
