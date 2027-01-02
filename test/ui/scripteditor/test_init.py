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
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.

"""File naming script editor preview and validation tests."""

from functools import partial
from html import escape
import os
from unittest.mock import (
    Mock,
    patch,
)

from PyQt6 import (
    QtCore,
    QtWidgets,
    sip,
)
from PyQt6.QtTest import QSignalSpy

from test.ui.scripteditor import (
    marked_text,
    paint_preview,
)

from picard.config import (
    Config,
    SettingConfigSection,
    get_config,
)
from picard.file import File
from picard.script import get_file_naming_script_presets

import pytest

from picard.ui.colors import InterfaceColors
from picard.ui.mainwindow import MainWindow
from picard.ui.metadatabox import (
    DIFF_HIGHLIGHT_ALPHA_DARK,
    DIFF_HTML_ROLE,
)
from picard.ui.scripteditor import (
    ScriptEditorDialog,
    previewdiff,
)
from picard.ui.scripteditor.examples import ScriptEditorExamples
from picard.ui.theme import theme


@pytest.fixture()
def naming_config(qapp, tmp_path, monkeypatch):
    config = Config.from_file(None, str(tmp_path / 'picard.ini'))
    monkeypatch.setattr(get_config(), 'setting', config.setting)
    monkeypatch.setattr(get_config(), 'profiles', config.profiles)
    yield config
    config.sync()


@pytest.fixture()
def editor(naming_config, patch_tagger_instance, tmp_path):
    setting = naming_config.setting
    setting['rename_files'] = True
    setting['move_files'] = True
    setting['move_files_to'] = str(tmp_path)
    setting['enable_tagger_scripts'] = False
    preset = next(get_file_naming_script_presets())
    setting['file_renaming_scripts'] = {preset.id: preset.to_dict()}
    setting['active_file_naming_script_id'] = preset.id

    tagger = patch_tagger_instance('picard.ui', 'picard.ui.widgets.scriptdocumentation', 'picard.util')
    tagger.window.selected_objects = []
    file = File(str(tmp_path / 'Artist - Album' / 'Artist - Album - 01 Title.flac'))
    file.metadata['album'] = 'Artist - Album - Deluxe'
    file.metadata['title'] = '01 Title'
    file.orig_metadata.copy(file.metadata)
    tagger.files[file.filename] = file

    parent = QtWidgets.QMainWindow()
    try:
        dialog = ScriptEditorDialog(parent=parent, examples=ScriptEditorExamples(tagger))
        dialog.ui.file_naming_format.setPlainText('%album%/%title%')
        yield dialog
    finally:
        sip.delete(parent)


def _views(editor):
    return editor.ui.example_filename_before, editor.ui.example_filename_after


def _assert_validation(editor, *, valid):
    assert bool(editor.ui.renaming_error.text()) != valid
    assert editor.save_button.isEnabled() is valid
    assert editor.save_action.isEnabled() is valid


@pytest.fixture()
def main_window(editor):
    window = Mock(spec=MainWindow, script_editor_dialog=editor)
    window._update_script_editor_examples = partial(MainWindow._update_script_editor_examples, window)
    return window


@pytest.fixture()
def editor_config(editor, main_window, naming_config):
    """Connect the open editor to the real settings signals through the main window handlers."""
    naming_config.setting['quick_menu_items'] = []
    settings_changed = partial(MainWindow.handle_settings_changed, main_window)
    profiles_changed = partial(MainWindow.handle_profiles_changed, main_window)
    naming_config.setting.setting_changed.connect(settings_changed)
    naming_config.profiles.setting_changed.connect(profiles_changed)
    editor.show()
    yield naming_config
    naming_config.setting.setting_changed.disconnect(settings_changed)
    naming_config.profiles.setting_changed.disconnect(profiles_changed)


def test_repeated_artist_is_removed_from_filename_only(editor, tmp_path):
    before, after = _views(editor)
    assert isinstance(before.itemDelegate(), previewdiff.PreviewDiffDelegate)
    assert isinstance(after.itemDelegate(), previewdiff.PreviewDiffDelegate)
    assert before.itemDelegate() is not after.itemDelegate()
    folder = str(tmp_path / 'Artist - Album')
    assert before.item(0).text() == folder + os.sep + 'Artist - Album - 01 Title.flac'
    assert after.item(0).text() == folder + ' - Deluxe' + os.sep + '01 Title.flac'
    assert marked_text(before.item(0)) == folder + os.sep + '[Artist - Album - ]01 Title.flac'
    assert marked_text(after.item(0)) == folder + '[ - Deluxe]' + os.sep + '01 Title.flac'

    editor.ui.file_naming_format.setPlainText('Artist - Album/%title%')
    assert marked_text(before.item(0)) == folder + os.sep + '[Artist - Album - ]01 Title.flac'
    assert marked_text(after.item(0)) == folder + os.sep + '01 Title.flac'


def test_duplicate_destinations_follow_the_current_sorted_pairs(editor):
    before, after = _views(editor)
    examples = editor.examples
    updates = QSignalSpy(editor.signal_update)
    with patch.object(examples, 'update_examples') as recalculate:
        examples.example_list = [('B - Sun.flac', 'Sun.flac'), ('A - Sun.flac', 'Sun.flac'), ('01.flac', '02.flac')]
        editor.display_examples()
        assert [marked_text(before.item(i)) for i in range(3)] == ['0[1].flac', '[B - ]Sun.flac', '[A - ]Sun.flac']
        assert marked_text(after.item(0)) == '0[2].flac'
        before.setCurrentRow(1)
        assert after.currentRow() == 1
        after.setCurrentRow(2)
        assert before.currentRow() == 2

        examples.example_list = [('A - Sun.flac', 'Sun.flac'), ('Z - Sun.flac', 'Sun.flac'), ('01.flac', '03.flac')]
        editor.display_examples()
        assert [marked_text(before.item(i)) for i in range(3)] == ['0[1].flac', '[A - ]Sun.flac', '[Z - ]Sun.flac']
        assert marked_text(after.item(0)) == '0[3].flac'

        examples.example_list[-1] = ('01.flac', '01.flac')
        examples.example_list.append(('00 old.flac', '00.flac'))
        editor.display_examples()
        assert marked_text(before.item(0)) == '00[ old].flac'
        assert before.item(1).text() == '01.flac'
        assert before.item(1).data(DIFF_HTML_ROLE) is None
        assert after.item(1).data(DIFF_HTML_ROLE) is None

    recalculate.assert_not_called()
    assert len(updates) == 3


def test_invalid_edits_clear_highlights_and_recover(editor):
    views = _views(editor)
    original = [view.item(0).text() for view in views]
    # Clearing the script retains the last example. A parse error produces a blank pair.
    for script, expected in [('', original), ('$missing()', ['', ''])]:
        editor.ui.file_naming_format.setPlainText(script)
        _assert_validation(editor, valid=False)
        assert not editor.ui.preset_naming_scripts.isEnabled()
        assert [view.item(0).text() for view in views] == expected
        assert all(view.item(0).data(DIFF_HTML_ROLE) is None for view in views)

        editor.ui.file_naming_format.setPlainText('%album%/%title%')
        _assert_validation(editor, valid=True)
        assert editor.ui.preset_naming_scripts.isEnabled()
        assert [view.item(0).text() for view in views] == original
        assert all(view.item(0).data(DIFF_HTML_ROLE) for view in views)


@pytest.mark.parametrize('invalid', ['', '$missing()', '$set(title'], ids=['empty', 'unknown-function', 'syntax-error'])
def test_invalid_preset_allows_switching_but_not_saving_after_load_and_revert(editor, naming_config, invalid):
    setting = naming_config.setting
    presets = get_file_naming_script_presets()
    broken, valid = next(presets), next(presets)
    scripts = {preset.id: preset.to_dict() for preset in (broken, valid)}
    scripts[broken.id]['script'] = invalid
    scripts[valid.id]['script'] = '%album%/%title%'
    setting['file_renaming_scripts'] = scripts
    setting['active_file_naming_script_id'] = broken.id

    def check_invalid_preset():
        assert editor.get_script() == invalid
        assert editor.ui.script_title.text() == broken.title
        assert editor.get_selected_item()['script'] == invalid
        _assert_validation(editor, valid=False)
        assert editor.ui.preset_naming_scripts.isEnabled()
        assert editor.import_action.isEnabled()
        assert all(view.item(0).data(DIFF_HTML_ROLE) is None for view in _views(editor))

    editor.load(reload=True)
    check_invalid_preset()
    editor.ui.file_naming_format.setPlainText('%title%')
    editor.ui.script_title.setText('Discard this title')
    _assert_validation(editor, valid=True)
    with patch('picard.ui.scripteditor.confirmation_dialog', return_value=True):
        editor.revert_script()
    check_invalid_preset()

    editor.set_selected_script_id(valid.id)
    _assert_validation(editor, valid=True)
    assert all(view.item(0).data(DIFF_HTML_ROLE) for view in _views(editor))

    # Saving another preset writes every item in the selector, including the reverted one.
    editor.ui.file_naming_format.setPlainText('New/%title%')
    with patch.object(editor, '_ask_activate_script', return_value=False):
        editor.save_button.click()
    naming_config.sync()
    reopened = Config.from_file(None, naming_config.fileName())
    assert reopened.setting['active_file_naming_script_id'] == broken.id
    assert reopened.setting['file_renaming_scripts'][valid.id]['script'] == 'New/%title%'
    restored = reopened.setting['file_renaming_scripts'][broken.id]
    assert restored['title'] == broken.title
    assert restored['script'] == invalid


@pytest.mark.parametrize('saved', [True, False], ids=['saved-preset', 'unsaved-edit'])
def test_reparent_preserves_selector_state_for_invalid_script(editor, naming_config, saved):
    if saved:
        scripts = naming_config.setting['file_renaming_scripts']
        scripts[editor.selected_script_id]['script'] = '$missing()'
        naming_config.setting['file_renaming_scripts'] = scripts
        editor.load(reload=True)
    else:
        editor.ui.file_naming_format.setPlainText('$missing()')
    _assert_validation(editor, valid=False)
    assert editor.ui.preset_naming_scripts.isEnabled() is saved

    parent = editor.parent()
    editor.setParent(None)
    editor.setParent(parent)
    _assert_validation(editor, valid=False)
    assert editor.ui.preset_naming_scripts.isEnabled() is saved


@pytest.mark.parametrize('blank', ['', '  \n '], ids=['empty', 'whitespace'])
def test_clearing_move_only_script_does_not_highlight_the_last_script(editor, editor_config, blank):
    views = _views(editor)
    editor_config.setting['rename_files'] = False
    previous = [view.item(0).text() for view in views]
    assert all(view.item(0).data(DIFF_HTML_ROLE) for view in views)

    editor.ui.file_naming_format.setPlainText(blank)
    _assert_validation(editor, valid=True)
    assert [view.item(0).text() for view in views] == previous
    assert all(view.item(0).data(DIFF_HTML_ROLE) is None for view in views)

    updates = QSignalSpy(editor.signal_update)
    editor_config.setting['rename_files'] = True
    assert len(updates) == 1
    _assert_validation(editor, valid=False)
    assert not editor.ui.preset_naming_scripts.isEnabled()
    assert all(view.item(0).data(DIFF_HTML_ROLE) is None for view in views)

    editor.ui.file_naming_format.setPlainText('%album%/%title%')
    _assert_validation(editor, valid=True)
    assert all(view.item(0).data(DIFF_HTML_ROLE) for view in views)


def test_turning_off_rename_accepts_the_previously_invalid_empty_draft(editor, editor_config):
    editor.ui.file_naming_format.clear()
    _assert_validation(editor, valid=False)
    assert editor.get_selected_item()['script']
    saves = QSignalSpy(editor.signal_save)
    editor_config.setting['rename_files'] = False
    _assert_validation(editor, valid=True)
    assert editor.get_selected_item()['script'] == ''
    assert len(saves) == 1
    assert all(view.item(0).data(DIFF_HTML_ROLE) is None for view in _views(editor))


def test_empty_draft_is_only_written_when_rename_is_off(editor, editor_config):
    setting = editor_config.setting
    script_id = editor.selected_script_id
    original = setting['file_renaming_scripts'][script_id]['script']
    setting['rename_files'] = False
    editor.ui.file_naming_format.clear()
    setting['rename_files'] = True
    editor.save_button.click()
    editor.save_action.trigger()
    assert editor.isVisible()
    assert setting['file_renaming_scripts'][script_id]['script'] == original

    setting['rename_files'] = False
    editor.save_button.click()
    assert not editor.isVisible()
    editor_config.sync()
    reopened = Config.from_file(None, editor_config.fileName())
    assert reopened.setting['active_file_naming_script_id'] == script_id
    assert reopened.setting['file_renaming_scripts'][script_id]['script'] == ''


def test_settings_refresh_before_first_preview(editor):
    with patch.object(ScriptEditorDialog, 'display_examples'):
        dialog = ScriptEditorDialog(parent=editor, examples=ScriptEditorExamples(editor.examples.tagger))

    updates = QSignalSpy(dialog.signal_update)
    dialog.update_examples_for_settings()
    before, after = _views(dialog)
    assert before.count() == after.count() == 1
    dialog.update_examples_for_settings()
    assert len(updates) == 1


def test_settings_changes_skip_unnecessary_validation(editor, editor_config):
    saves = QSignalSpy(editor.signal_save)
    editor_config.setting['rename_files'] = False
    assert len(saves) == 0
    editor.ui.file_naming_format.clear()
    saves = QSignalSpy(editor.signal_save)
    editor_config.setting['move_files'] = False
    assert len(saves) == 0
    _assert_validation(editor, valid=True)


def test_profile_changes_revalidate_an_empty_script_only_when_rename_changes(editor, editor_config):
    profiles = editor_config.profiles
    profiles[SettingConfigSection.SETTINGS_KEY] = {'music': {'rename_files': False}}
    editor.ui.file_naming_format.clear()
    _assert_validation(editor, valid=False)
    updates = QSignalSpy(editor.signal_update)

    profile = {'id': 'music', 'title': 'Music', 'enabled': True}
    profiles[SettingConfigSection.PROFILES_KEY] = [profile]
    _assert_validation(editor, valid=True)
    assert len(updates) == 1

    before, after = _views(editor)
    before.setCurrentRow(0)
    profiles[SettingConfigSection.PROFILES_KEY] = [dict(profile, title='Collection')]
    assert len(updates) == 1
    assert before.currentRow() == after.currentRow() == 0

    profiles[SettingConfigSection.SETTINGS_KEY] = {'music': {'rename_files': True}}
    _assert_validation(editor, valid=False)
    assert len(updates) == 2


def test_first_profile_change_updates_a_valid_preview_without_editing_the_script(editor, editor_config):
    profiles = editor_config.profiles
    before, after = _views(editor)
    saves = QSignalSpy(editor.signal_save)
    updates = QSignalSpy(editor.signal_update)
    assert os.path.basename(after.item(0).text()) == '01 Title.flac'

    profiles[SettingConfigSection.SETTINGS_KEY] = {'music': {'rename_files': False}}
    profiles[SettingConfigSection.PROFILES_KEY] = [{'id': 'music', 'title': 'Music', 'enabled': True}]
    assert os.path.basename(after.item(0).text()) == os.path.basename(before.item(0).text())
    assert before.item(0).data(DIFF_HTML_ROLE)

    profiles[SettingConfigSection.SETTINGS_KEY] = {'music': {'rename_files': False, 'move_files': False}}
    assert before.item(0).text() == after.item(0).text()
    assert before.item(0).data(DIFF_HTML_ROLE) is None
    assert len(updates) == 2
    assert len(saves) == 0


def test_resampling_refreshes_filenames_with_unchanged_options(editor, editor_config, main_window):
    editor_config.setting['move_files'] = False
    sample = next(iter(editor.examples.tagger.files.values()))
    sample.metadata['title'] = '02 Title'
    updates = QSignalSpy(editor.signal_update)
    MainWindow._update_script_editor_example_files(main_window)
    assert len(updates) == 1
    assert editor.ui.example_filename_after.item(0).text() == '02 Title.flac'
    assert editor.ui.example_filename_after.item(0).data(DIFF_HTML_ROLE)


@pytest.mark.parametrize('blank', ['', '  \n  '], ids=['empty', 'whitespace'])
def test_saved_blank_script_can_preview_moves_but_not_renames(editor, editor_config, tmp_path, blank):
    setting = editor_config.setting
    setting['rename_files'] = False
    scripts = setting['file_renaming_scripts']
    scripts[setting['active_file_naming_script_id']]['script'] = blank
    setting['file_renaming_scripts'] = scripts
    editor.examples = ScriptEditorExamples(editor.examples.tagger)
    editor.load(reload=True)
    before, after = _views(editor)
    assert after.item(0).text() == str(tmp_path / 'Artist - Album - 01 Title.flac')
    assert before.item(0).data(DIFF_HTML_ROLE)

    # A preview override can also arrive before the setting itself changes.
    editor.examples.update_examples(override={'rename_files': True})
    editor.display_examples()
    assert before.item(0).data(DIFF_HTML_ROLE) is None

    selector = editor.ui.preset_naming_scripts
    selector.setFocus()
    updates = QSignalSpy(editor.signal_update)
    saves = QSignalSpy(editor.signal_save)
    setting['rename_files'] = True
    _assert_validation(editor, valid=False)
    assert selector.isEnabled()
    assert editor.focusWidget() is selector
    assert len(updates) == 1
    assert editor.import_action.isEnabled()
    assert before.item(0).data(DIFF_HTML_ROLE) is None

    setting['rename_files'] = False
    _assert_validation(editor, valid=True)
    assert before.item(0).data(DIFF_HTML_ROLE)
    assert len(updates) == 2
    assert len(saves) == 0


def test_blocked_replacement_does_not_turn_a_theme_change_into_an_edit(editor, tmp_path):
    script = editor.ui.file_naming_format
    with QtCore.QSignalBlocker(script):
        script.setPlainText('01')
    editor.check_formats()
    before, after = _views(editor)
    before.setCurrentRow(0)
    updates = QSignalSpy(editor.signal_update)
    saves = QSignalSpy(editor.signal_save)
    theme.colors_changed.emit()
    assert len(updates) == len(saves) == 0
    assert before.currentRow() == after.currentRow() == 0

    script.setPlainText('02')
    assert len(updates) == len(saves) == 1
    assert after.item(0).text() == str(tmp_path / '02.flac')


def test_equal_length_edit_undo_and_redo_after_recoloring(editor, tmp_path):
    script = editor.ui.file_naming_format
    script.setPlainText('01')
    updates = QSignalSpy(editor.signal_update)
    theme.colors_changed.emit()
    script.selectAll()
    script.insertPlainText('02')
    after = editor.ui.example_filename_after
    assert after.item(0).text() == str(tmp_path / '02.flac')
    script.undo()
    assert after.item(0).text() == str(tmp_path / '01.flac')
    script.redo()
    assert after.item(0).text() == str(tmp_path / '02.flac')
    assert len(updates) == 3


def test_recoloring_updates_existing_validation_error(editor):
    editor.ui.file_naming_format.setPlainText('$missing()')
    error = editor.ui.renaming_error
    message = error.text()
    assert message
    style = 'QWidget { background-color: #cc4444; }'
    # Error colors must update even when the highlighter emits no textChanged.
    with (
        QtCore.QSignalBlocker(editor.ui.file_naming_format),
        patch('picard.ui.scripteditor.stylesheet_validation_error', return_value=style),
    ):
        theme.colors_changed.emit()
    assert error.styleSheet() == style
    assert error.text() == message
    assert not editor.save_button.isEnabled()


def test_naming_modes_and_disabled_message(editor):
    before, after = _views(editor)
    setting = get_config().setting
    setting['move_files'] = False
    editor.update_examples()
    assert marked_text(before.item(0)) == '[Artist - Album - ]01 Title.flac'
    assert marked_text(after.item(0)) == '01 Title.flac'

    setting['rename_files'] = False
    editor.update_examples()
    assert before.item(0).text() == after.item(0).text() != ''
    assert before.item(0).data(DIFF_HTML_ROLE) is None
    assert after.item(0).data(DIFF_HTML_ROLE) is None

    setting['move_files'] = True
    editor.update_examples()
    assert marked_text(after.item(0)).endswith('Artist - Album[ - Deluxe]' + os.sep + 'Artist - Album - 01 Title.flac')


def test_preview_preserves_literal_paths_and_leaves_other_consumers_plain(editor):
    examples = editor.examples
    folder = '//<b>  & "Café"/🎼//'
    name = 'A\u00a0&  <i> 東京.flac'
    examples.example_list = [(folder + '01 ' + name, folder + name), ('old/' + name, 'new/' + name)]
    tooltip = examples.get_examples_tooltip()
    editor.display_examples()
    before, after = _views(editor)
    assert marked_text(before.item(0)) == folder + '[01 ]' + name
    assert marked_text(after.item(0)) == folder + name
    assert marked_text(before.item(1)) == '[old]/' + name
    assert marked_text(after.item(1)) == '[new]/' + name

    # The same examples also supply the Options page and script menu.
    plain_before, plain_after = QtWidgets.QListWidget(editor), QtWidgets.QListWidget(editor)
    examples.update_example_listboxes(plain_before, plain_after)
    for row, (old, new) in enumerate(examples.get_examples()):
        for view, expected in ((plain_before, old), (plain_after, new)):
            item = view.item(row)
            assert item is not None
            assert item.text() == expected
            assert item.data(DIFF_HTML_ROLE) is None
    assert examples.get_examples_tooltip() == tooltip
    assert escape(folder + name) in tooltip


def test_custom_colors_repaint_selected_rows_without_recalculating(editor, monkeypatch):
    editor.examples.example_list = [('Old.flac', 'New.flac')]
    editor.display_examples()
    before, after = _views(editor)
    before.setCurrentRow(0)
    updates = QSignalSpy(editor.signal_update)
    saves = QSignalSpy(editor.signal_save)
    colors = InterfaceColors(dark_theme=True)
    colors.set_color('tagstatus_removed', '#123456')
    colors.set_color('tagstatus_added', '#789abc')
    monkeypatch.setattr(previewdiff, 'interface_colors', colors)
    old_images = [paint_preview(view) for view in (before, after)]

    with (
        patch.object(editor.examples, 'update_examples', wraps=editor.examples.update_examples) as refresh,
        patch.object(previewdiff, 'compute_diff', wraps=previewdiff.compute_diff) as compare,
    ):
        theme.colors_changed.emit()

    refresh.assert_not_called()
    assert len(updates) == len(saves) == 0
    for view, old_image, key in zip((before, after), old_images, ('tagstatus_removed', 'tagstatus_added'), strict=True):
        assert view.currentRow() == 0
        expected_color = colors.get_color_css_rgba(key, alpha=DIFF_HIGHLIGHT_ALPHA_DARK)
        assert expected_color in view.item(0).data(DIFF_HTML_ROLE)
        assert paint_preview(view) != old_image
    assert compare.call_count == 1


def test_theme_change_after_editor_destruction(editor):
    delegates = [view.itemDelegate() for view in _views(editor)]
    sip.delete(editor)
    assert all(sip.isdeleted(delegate) for delegate in delegates)
    # A later theme change must not try to access the deleted widgets (PICARD-3509).
    theme.colors_changed.emit()
