# Picard, the next-generation MusicBrainz tagger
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

"""Selected tree items must report updates through
MainPanel.selected_item_updated() so the selection rebuild can be deferred
while selection changes are ignored (PICARD-3504).

Calling update_current_view() directly from an item update would walk the whole
selection once per item again (O(N^2) on large selections).
"""

from unittest.mock import (
    Mock,
    patch,
)

import pytest

from picard.ui.itemviews import (
    AlbumItem,
    ClusterItem,
    FileItem,
    TrackItem,
    TreeItem,
)


def _cluster_item(selected):
    item = Mock(spec=ClusterItem)
    item.obj = Mock(special=False)
    item.isSelected.return_value = selected
    return item


def _album_item(selected):
    item = Mock(spec=AlbumItem)
    # An album with errors takes the short icon branch; the icons are class
    # attributes only loaded by the real application.
    item.obj = Mock(errors=True)
    item.isSelected.return_value = selected
    return item


def _track_item(selected):
    item = Mock(spec=TrackItem)
    item.obj = Mock(num_linked_files=0, errors=False)
    item.obj.is_video.return_value = False
    item.obj.is_data.return_value = False
    item._item_colors.return_value = (None, None)
    item.isSelected.return_value = selected
    return item


def _file_item(selected):
    item = Mock(spec=FileItem)
    item.obj = Mock()
    item._item_colors.return_value = (None, None)
    item.parent.return_value = None
    item.isSelected.return_value = selected
    return item


# (item class, factory, kwargs making update() touch only the item itself)
ITEM_CASES = {
    'cluster': (ClusterItem, _cluster_item, {}),
    'album': (AlbumItem, _album_item, {'update_tracks': False}),
    'track': (TrackItem, _track_item, {'update_album': False, 'update_files': False}),
    'file': (FileItem, _file_item, {'update_track': False}),
}


@pytest.fixture()
def panel(qapp):
    window = Mock()
    with (
        patch.object(TreeItem, 'window', window, create=True),
        patch.object(TrackItem, 'icon_audio', Mock(), create=True),
        patch.object(AlbumItem, 'icon_error', Mock(), create=True),
        patch.object(FileItem, 'decide_file_icon_info', return_value=(Mock(), '')),
        patch.object(FileItem, 'decide_fingerprint_icon_info', return_value=(Mock(), '')),
    ):
        yield window.panel


@pytest.mark.parametrize('name', ITEM_CASES)
def test_selected_item_update_defers_to_selected_item_updated(panel, name):
    cls, make_item, kwargs = ITEM_CASES[name]
    item = make_item(selected=True)

    cls.update(item, **kwargs)

    panel.selected_item_updated.assert_called_once_with()
    panel.update_current_view.assert_not_called()


@pytest.mark.parametrize('name', ITEM_CASES)
def test_unselected_item_update_does_not_touch_selection(panel, name):
    cls, make_item, kwargs = ITEM_CASES[name]
    item = make_item(selected=False)

    cls.update(item, **kwargs)

    panel.selected_item_updated.assert_not_called()
    panel.update_current_view.assert_not_called()


@pytest.mark.parametrize('name', ITEM_CASES)
def test_update_selection_false_does_not_touch_selection(panel, name):
    cls, make_item, kwargs = ITEM_CASES[name]
    item = make_item(selected=True)

    cls.update(item, update_selection=False, **kwargs)

    panel.selected_item_updated.assert_not_called()
    panel.update_current_view.assert_not_called()
