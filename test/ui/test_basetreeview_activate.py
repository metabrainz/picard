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


from unittest.mock import Mock

from picard.album import Album
from picard.cluster import Cluster
from picard.config import get_config
from picard.file import File
from picard.options import FileDoubleClickAction
from picard.track import Track

import pytest

from picard.ui.itemviews.basetreeview import BaseTreeView


def _activate(obj, *, has_player=True):
    view = BaseTreeView.__new__(BaseTreeView)
    view.window = Mock()
    view.window.player = Mock() if has_player else None
    item = Mock(obj=obj)
    view.itemFromIndex = Mock(return_value=item)
    view.activate_item(Mock())
    return view.window


def _make_file(*, can_view_info=True):
    file_obj = Mock(spec=File)
    file_obj.can_view_info = can_view_info
    return file_obj


def _make_track(*, files=(), can_view_info=True):
    track = Mock(spec=Track)
    track.files = list(files)
    track.can_view_info = can_view_info
    return track


def _assert_activated_action(window, expected_method=None):
    counts = {m: getattr(window, m).call_count for m in ('view_info', 'play', 'play_file_external')}
    expected = {m: int(m == expected_method) for m in counts}
    assert counts == expected


@pytest.mark.parametrize(
    ('action', 'has_player', 'expected_method'),
    [
        (FileDoubleClickAction.INFO, True, 'view_info'),
        (FileDoubleClickAction.INTERNAL_PLAYER, True, 'play'),
        (FileDoubleClickAction.INTERNAL_PLAYER, False, 'view_info'),
        (FileDoubleClickAction.EXTERNAL_PLAYER, True, 'play_file_external'),
        (FileDoubleClickAction.EXTERNAL_PLAYER, False, 'play_file_external'),
    ],
)
def test_activate_file(qapp, action, has_player, expected_method):
    get_config().setting['file_double_click_action'] = action
    window = _activate(_make_file(), has_player=has_player)
    _assert_activated_action(window, expected_method)


@pytest.mark.parametrize(
    ('action', 'has_files', 'can_view_info', 'expected_method'),
    [
        (FileDoubleClickAction.INFO, True, True, 'view_info'),
        (FileDoubleClickAction.INFO, True, False, None),
        (FileDoubleClickAction.INFO, False, True, 'view_info'),
        (FileDoubleClickAction.INFO, False, False, None),
        (FileDoubleClickAction.INTERNAL_PLAYER, True, False, 'play'),
        (FileDoubleClickAction.INTERNAL_PLAYER, False, True, 'view_info'),
        (FileDoubleClickAction.INTERNAL_PLAYER, False, False, None),
        (FileDoubleClickAction.EXTERNAL_PLAYER, True, False, 'play_file_external'),
        (FileDoubleClickAction.EXTERNAL_PLAYER, False, True, 'view_info'),
        (FileDoubleClickAction.EXTERNAL_PLAYER, False, False, None),
    ],
)
def test_activate_track(qapp, action, has_files, can_view_info, expected_method):
    get_config().setting['file_double_click_action'] = action
    files = [_make_file()] if has_files else []
    window = _activate(_make_track(files=files, can_view_info=can_view_info), has_player=True)
    _assert_activated_action(window, expected_method)


@pytest.mark.parametrize('container_cls', [Album, Cluster])
@pytest.mark.parametrize('action', list(FileDoubleClickAction))
def test_activate_album_or_cluster_does_nothing(qapp, container_cls, action):
    get_config().setting['file_double_click_action'] = action
    obj = Mock(spec=container_cls)
    obj.can_view_info = True
    window = _activate(obj, has_player=True)
    _assert_activated_action(window)
