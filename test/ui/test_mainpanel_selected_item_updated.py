# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 ayan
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


from types import SimpleNamespace
from unittest.mock import Mock

from picard.util import IgnoreUpdatesContext

from picard.ui.itemviews import MainPanel
from picard.ui.mainwindow import MainWindow


def _make_panel():
    """Bind the real MainPanel selection methods to a minimal stand-in.

    _update_selection is the expensive part (it walks view.selectedItems()),
    so it is mocked to count how often the selection is rebuilt.
    """
    panel = SimpleNamespace(
        window=SimpleNamespace(ignore_selection_changes=IgnoreUpdatesContext()),
        _selected_view=Mock(),
        _selection_items_changed=False,
        _update_selection=Mock(),
    )
    for name in ('update_current_view', 'selected_item_updated', 'resume_selection_changes'):
        setattr(panel, name, getattr(MainPanel, name).__get__(panel))
    return panel


def test_selected_item_updated_rebuilds_selection_immediately():
    panel = _make_panel()

    panel.selected_item_updated()
    panel.selected_item_updated()

    assert panel._update_selection.call_count == 2
    assert not panel.resume_selection_changes()


def test_selected_item_updated_is_deferred_while_ignoring_selection_changes():
    """Regression (PICARD-3504): updating N selected items in a batch must
    rebuild the selection once, not N times."""
    panel = _make_panel()

    with panel.window.ignore_selection_changes:
        for _i in range(50):
            panel.selected_item_updated()
    assert panel._update_selection.call_count == 0

    assert panel.resume_selection_changes()
    assert panel._update_selection.call_count == 1
    # Nothing left to rebuild.
    assert not panel.resume_selection_changes()
    assert panel._update_selection.call_count == 1


def _make_window(panel_rebuilt):
    window = SimpleNamespace(
        ignore_selection_changes=IgnoreUpdatesContext(),
        panel=SimpleNamespace(resume_selection_changes=Mock(return_value=panel_rebuilt)),
        update_selection=Mock(),
    )
    window._selection_changes_resumed = MainWindow._selection_changes_resumed.__get__(window)
    return window


def test_resume_updates_selection_when_nothing_was_deferred():
    window = _make_window(panel_rebuilt=False)

    window._selection_changes_resumed()

    window.update_selection.assert_called_once_with()


def test_resume_skips_second_update_when_panel_rebuilt_selection():
    # Rebuilding the selection already updated it.
    window = _make_window(panel_rebuilt=True)

    window._selection_changes_resumed()

    window.panel.resume_selection_changes.assert_called_once_with()
    window.update_selection.assert_not_called()


def test_resume_waits_for_outermost_context():
    window = _make_window(panel_rebuilt=True)

    with window.ignore_selection_changes:
        # Still inside an outer context: keep the deferred rebuild for later.
        window._selection_changes_resumed()

    window.panel.resume_selection_changes.assert_not_called()
    window.update_selection.assert_called_once_with()
