# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Luis Ortega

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

from unittest.mock import MagicMock

from PyQt6 import QtCore, QtWidgets

from picard.metadata import Metadata
from picard.tagdiff import TagDiff

from picard.ui.metadatabox.edittagdialog import EditTagDialog, OriginalIndexRole, ReplaceInValues, UserRole
from picard.ui.metadatabox.replaceinvaluesdialog import CLEARED, ReplaceInValuesDialog


class FakeMetadataBox(QtWidgets.QWidget):
    def __init__(self, tag_diff, objects):
        super().__init__()
        self.tag_diff = tag_diff
        self.objects = objects
        self.files = set(objects)


def make_obj(**tags):
    obj = MagicMock()
    obj.metadata = Metadata()
    for tag, values in tags.items():
        obj.metadata[tag] = values
    return obj


def get_clear_button(dialog):
    box = dialog.ui.buttonBox
    clear = next(
        (b for b in box.buttons() if box.buttonRole(b) == QtWidgets.QDialogButtonBox.ButtonRole.ResetRole),
        None,
    )
    return clear


# Replace in Values dialog behaviours


def test_ok_disabled_for_empty_search(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    parent = QtWidgets.QWidget()
    dialog = ReplaceInValuesDialog(parent)
    ok = dialog.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
    clear = get_clear_button(dialog)

    assert not ok.isEnabled()
    assert clear is None

    dialog.ui.replace_text.setText("x")
    assert ok.isEnabled()

    dialog.ui.replace_text.setText("")
    assert not ok.isEnabled()


def test_clear_present_for_prefilled_dialog(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    parent = QtWidgets.QWidget()
    dialog = ReplaceInValuesDialog(parent, ReplaceInValues('x', '', 0, 'x'))
    ok = dialog.ui.buttonBox.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
    clear = get_clear_button(dialog)

    assert dialog.ui.replace_text.text() == "x"
    assert ok.isEnabled()
    assert clear is not None

    clear.click()

    assert dialog.result() == CLEARED


# Edit Tag dialog behaviours


def make_tag_diff(*files):
    """files: one dict per file, e.g. {'title': ['a', 'b']}. Old and new are the same."""
    td = TagDiff()
    for tags in files:
        for tag, values in tags.items():
            td.add(tag, old=values, new=values)
        td.objects += 1
    td.update_tag_names()
    return td


def set_replace(dialog, row, search, replace):
    """Simulate the user applying Replace in values to a row."""
    item = dialog.value_list.item(row)
    instruction = ReplaceInValues(search, replace, item.data(OriginalIndexRole), item.text())
    item.setData(UserRole, instruction)
    item.setText(instruction.display_text())
    item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
    dialog.value_selection_changed()
    return instruction


def assert_replace_row(dialog, row, expected_index, tag='title'):
    """Assert that a row is a well-formed replace row."""
    item = dialog.value_list.item(row)
    instruction = item.data(UserRole)
    assert isinstance(instruction, ReplaceInValues)
    assert instruction.index == expected_index
    assert item.data(OriginalIndexRole) == expected_index
    assert not (item.flags() & QtCore.Qt.ItemFlag.ItemIsEditable)
    assert item.text() == instruction.display_text()
    assert dialog.modified_tags[tag][row] == instruction
    return instruction


def assert_edit_row(dialog, row, text, expected_index, tag='title'):
    """Assert that a row is an edit row"""
    item = dialog.value_list.item(row)
    assert item.text() == text
    assert item.data(UserRole) is None
    assert item.data(OriginalIndexRole) == expected_index
    assert str(dialog.modified_tags[tag][row]) == text


def test_replace_survives_tag_switch(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags = {'title': ['t1'], 'artist': ['a1']}  # two tags so I can switch
    selected_files = [make_obj(**tags) for _ in range(2)]
    td = make_tag_diff(tags, tags)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')
    dialog.value_list.setCurrentRow(0)
    set_replace(dialog, 0, 't', 'X')

    # switch tag and back
    dialog.tag_changed('artist')
    dialog.tag_changed('title')

    # ensure state is consistent
    item = dialog.value_list.item(0)
    assert isinstance(item.data(UserRole), ReplaceInValues)
    assert not (item.flags() & QtCore.Qt.ItemFlag.ItemIsEditable)
    assert item.data(OriginalIndexRole) == 0


def test_edit_replace_row(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags = {'title': ['t1', 'n1']}
    selected_files = [make_obj(**tags) for _ in range(2)]
    td = make_tag_diff(tags, tags)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')
    dialog.value_list.setCurrentRow(0)
    set_replace(dialog, 0, 't', 'X')

    # ui is working properly
    assert not dialog.ui.edit_value.isEnabled()

    # Ensure programatic guard
    dialog.edit_value()

    assert_replace_row(dialog, 0, 0)

    # Other rows unaffected
    dialog.value_list.setCurrentRow(1)
    assert dialog.value_list.currentRow() == 1
    assert dialog.ui.edit_value.isEnabled()


def test_edit_plain_row(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags = {'title': ['t1', 'n1']}
    selected_files = [make_obj(**tags) for _ in range(2)]
    td = make_tag_diff(tags, tags)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')
    dialog.value_list.setCurrentRow(0)
    assert dialog.ui.replace_in_values.isEnabled()  # before edit
    item = dialog.value_list.item(0)
    item.setText('edited')
    assert not dialog.ui.replace_in_values.isEnabled()  # after edit

    # Other rows unaffected
    dialog.value_list.setCurrentRow(1)
    assert dialog.value_list.currentRow() == 1
    assert dialog.value_list.item(1).data(OriginalIndexRole) == 1
    assert dialog.ui.replace_in_values.isEnabled()


def test_move_replacement_row(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags = {'title': ['tm0', 'tm1', 'tm2']}  # Several tags so I can move them around
    selected_files = [make_obj(**tags) for _ in range(2)]
    td = make_tag_diff(tags, tags)

    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')
    set_replace(dialog, 0, 't', 'X')
    # row 1 remains an edit row
    set_replace(dialog, 2, 't', 'X')

    dialog.value_list.setCurrentRow(0)
    dialog.move_row_down()

    # Edit row 1 is now at index  0
    # Replace row 0 is now at index 1
    assert_edit_row(dialog, 0, 'tm1', 1)
    assert_replace_row(dialog, 1, 0)
    assert_replace_row(dialog, 2, 2)


def test_replace_row_when_diff_differs_from_metadata(monkeypatch, qapp):
    """ID3v2.3: the dialog row is 'xa/xb' while metadata holds two values.
    Replace must act on the row text, so no value is lost."""
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    file_tags = {'artists': ['xa', 'xb']}  # what the objects hold
    diff_tags = {'artists': ['xa/xb']}  # what the dialog shows
    selected_files = [make_obj(**file_tags) for _ in range(2)]
    td = make_tag_diff(diff_tags, diff_tags)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'artists')
    assert dialog.value_list.count() == 1
    assert dialog.value_list.item(0).text() == 'xa/xb'

    dialog.value_list.setCurrentRow(0)
    set_replace(dialog, 0, 'x', 'Y')
    assert_replace_row(dialog, 0, 0, tag='artists')

    dialog._update_metadata_with_modified_tags()

    for obj in selected_files:
        assert obj.metadata.getall('artists') == ['Ya/Yb']


def test_grouped_tag(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags1 = {'title': ['ax', 'bx']}
    tags2 = {'title': ['cx', 'dx', 'ex']}  # different values and a different length
    selected_files = [make_obj(**tags1), make_obj(**tags2)]
    td = make_tag_diff(tags1, tags2)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')

    assert dialog.is_grouped
    assert dialog.value_list.count() == 1  # the single placeholder row
    dialog.value_list.setCurrentRow(0)
    assert dialog.ui.replace_in_values.isEnabled()

    set_replace(dialog, 0, 'x', 'Y')
    dialog._update_metadata_with_modified_tags()

    assert_replace_row(dialog, 0, None)
    assert selected_files[0].metadata.getall('title') == ['aY', 'bY']
    assert selected_files[1].metadata.getall('title') == ['cY', 'dY', 'eY']


def test_clear_grouped_tag(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    file_a = {'title': ['ax', 'bx']}
    file_b = {'title': ['cx', 'dx', 'ex']}  # different values and a different length
    selected_files = [make_obj(**file_a), make_obj(**file_b)]
    td = make_tag_diff(file_a, file_b)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')

    assert dialog.is_grouped
    assert dialog.value_list.count() == 1  # the single placeholder row

    dialog.value_list.setCurrentRow(0)
    assert dialog.ui.replace_in_values.isEnabled()

    instruction = set_replace(dialog, 0, 'x', 'Y')

    item = dialog.value_list.item(0)
    dialog._clear_replace(item, instruction)

    #  The placeholder must not be stored as a tag value
    stored = dialog.modified_tags.get('title')
    assert stored is None or all(not isinstance(v, ReplaceInValues) and 'missing from' not in str(v) for v in stored)

    #  Row is a plain row again
    assert item.data(UserRole) is None
    assert item.flags() & QtCore.Qt.ItemFlag.ItemIsEditable

    # Saving after Clear leaves both objects untouched
    dialog._update_metadata_with_modified_tags()
    assert selected_files[0].metadata.getall('title') == ['ax', 'bx']
    assert selected_files[1].metadata.getall('title') == ['cx', 'dx', 'ex']


def test_clear(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags = {'title': ['tm1', 'tm2'], 'artist': ['a1']}
    selected_files = [make_obj(**tags) for _ in range(2)]
    td = make_tag_diff(tags, tags)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'title')
    dialog.value_list.setCurrentRow(0)
    assert dialog.ui.replace_in_values.isEnabled()
    assert dialog.ui.edit_value.isEnabled()

    instruction = set_replace(dialog, 0, 't', 'X')

    assert_replace_row(dialog, 0, 0)
    assert not dialog.ui.edit_value.isEnabled()  # replace rows can't be edited

    item = dialog.value_list.item(0)
    # Clear restores the original text, the original index and the button states, and saving afterwards changes nothing.
    dialog._clear_replace(item, instruction)

    assert_edit_row(dialog, 0, 'tm1', 0)
    dialog.value_list.setCurrentRow(0)
    assert selected_files[0].metadata.getall('title') == ['tm1', 'tm2']
    assert dialog.ui.replace_in_values.isEnabled()  # Replace is available again
    assert dialog.ui.edit_value.isEnabled()  # Edit is available again

    dialog._update_metadata_with_modified_tags()
    assert selected_files[0].metadata.getall('title') == ['tm1', 'tm2']

    # switch tag and back
    dialog.tag_changed('artist')
    dialog.tag_changed('title')

    assert_edit_row(dialog, 0, 'tm1', 0)


def test_single_file_selected(monkeypatch, qapp):
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    tags = {'title': ['t1']}
    selected_file = [make_obj(**tags)]
    td = make_tag_diff(tags)
    metadata_box = FakeMetadataBox(td, objects=selected_file)

    dialog = EditTagDialog(metadata_box, 'title')
    dialog.value_list.setCurrentRow(0)
    assert not dialog.ui.replace_in_values.isEnabled()


def test_replace_row_for_tag_only_in_original(monkeypatch, qapp):
    """Rows come from the original values while the new metadata lacks the tag."""
    monkeypatch.setattr('picard.ui.tagger_instance', lambda: qapp)
    diff_tags = {'artist': ['xa', 'xb']}
    file_tags = {'artist': ['xb']}
    selected_files = [make_obj(**file_tags) for _ in range(2)]
    td = make_tag_diff(diff_tags, diff_tags)
    metadata_box = FakeMetadataBox(td, objects=selected_files)

    dialog = EditTagDialog(metadata_box, 'artist')

    dialog.value_list.setCurrentRow(0)
    assert dialog.value_list.count() == 2
    assert [dialog.value_list.item(i).text() for i in range(2)] == ['xa', 'xb']

    set_replace(dialog, 0, 'x', 'Y')  # row 0 is 'xa'
    dialog._update_metadata_with_modified_tags()

    for obj in selected_files:
        assert obj.metadata.getall('artist') == ['Ya', 'xb']
