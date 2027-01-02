# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 The MusicBrainz Team
# Copyright (C) 2026 Philipp Wolfer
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


from PyQt6 import (
    QtCore,
    sip,
)

from picard.album import (
    Album,
    AlbumStatus,
)
from picard.file import File
from picard.track import Track
from picard.workspace_events import workspace_events

import pytest

from picard.ui.columns import (
    ColumnGroup,
    ColumnSortType,
)
from picard.ui.itemviews import (
    AlbumItem,
    AlbumTreeView,
    TreeItem,
)
from picard.ui.itemviews.columns import (
    ALBUMVIEW_COLUMNS,
    FILEVIEW_COLUMNS,
)
from picard.ui.itemviews.custom_columns import DelegateColumn
from picard.ui.itemviews.custom_columns.boolean_providers import BoolColumnState
from picard.ui.itemviews.events import header_events


@pytest.fixture
def album_keys() -> list[str]:
    return [c.key for c in ALBUMVIEW_COLUMNS]


@pytest.fixture
def file_keys() -> list[str]:
    return [c.key for c in FILEVIEW_COLUMNS]


@pytest.mark.parametrize(
    ("key", "expected_present"),
    [
        ("~match_quality", True),
        ("~modified", True),
        ("~complete", True),
        ("~track_count_matches", True),
        ("title", True),
        ("albumartist", True),
    ],
)
def test_album_view_expected_columns(album_keys: list[str], key: str, expected_present: bool) -> None:
    assert (key in album_keys) is expected_present


@pytest.mark.parametrize(
    ("key", "expected_present"),
    [
        ("~match_quality", False),
        ("~modified", False),
        ("~complete", False),
        ("~track_count_matches", False),
        ("title", True),
        ("albumartist", True),
    ],
)
def test_file_view_expected_columns(file_keys: list[str], key: str, expected_present: bool) -> None:
    assert (key in file_keys) is expected_present


def _index_of(columns_keys: list[str], key: str) -> int:
    return next(i for i, k in enumerate(columns_keys) if k == key)


def test_album_view_match_after_albumartist(album_keys: list[str]) -> None:
    idx_albumartist: int = _index_of(album_keys, "albumartist")
    idx_match: int = _index_of(album_keys, "~match_quality")
    assert idx_match == idx_albumartist + 1


def test_album_view_match_is_delegate_column_type() -> None:
    # Ensure the actual column instance at the expected index is DelegateColumn
    keys: list[str] = [c.key for c in ALBUMVIEW_COLUMNS]
    idx_match: int = _index_of(keys, "~match_quality")
    assert isinstance(ALBUMVIEW_COLUMNS[idx_match], DelegateColumn)


def test_album_view_modified_is_after_match_quality(album_keys: list[str]) -> None:
    idx_albumartist: int = _index_of(album_keys, "~match_quality")
    idx_match: int = _index_of(album_keys, "~modified")
    assert idx_match == idx_albumartist + 1


def test_album_view_complete_is_after_modified(album_keys: list[str]) -> None:
    idx_albumartist: int = _index_of(album_keys, "~modified")
    idx_match: int = _index_of(album_keys, "~complete")
    assert idx_match == idx_albumartist + 1


def test_track_count_matches_column() -> None:
    index, column = ALBUMVIEW_COLUMNS.get_column_by_key('~track_count_matches')
    assert index == ALBUMVIEW_COLUMNS.pos('~complete') + 1
    assert column.title == 'Track Count Matches'
    assert column.column_group == ColumnGroup.MISC
    assert not column.is_default
    assert column.sort_type == ColumnSortType.SORTKEY
    assert column.provider.evaluate(Track('t1')) == ''


@pytest.fixture
def album_tree(qapp, patch_tagger_instance):
    tagger = patch_tagger_instance('picard.ui.itemviews.basetreeview', 'picard.util')
    tree = AlbumTreeView(ALBUMVIEW_COLUMNS, tagger.window)
    yield tree
    workspace_events().album_added.disconnect(tree.add_album)
    workspace_events().album_removed.disconnect(tree.remove_album)
    header_events.headers_updated.disconnect(tree._on_header_updated)
    sip.delete(tree)


def _add_album(tree, total):
    album = Album('album')
    album.status = AlbumStatus.LOADED
    album.metadata['~totalalbumtracks'] = '1'
    track = Track('t1', album)
    track.orig_metadata['totaldiscs'] = '1'
    track.orig_metadata['totaltracks'] = '1'
    album.tracks.append(track)
    file = File('one.flac')
    file.state = File.State.NORMAL
    file.orig_metadata['totaltracks'] = total
    track.files.append(file)
    item = AlbumItem(album, sortable=True, parent=tree)
    item.update_colums_text()
    return item, file


def test_track_count_matches_sorting_and_refresh(qapp, album_tree) -> None:
    tree = album_tree
    index = tree.columns.pos('~track_count_matches')
    assert tree.isColumnHidden(index)
    matched, _matched_file = _add_album(tree, '1')
    mismatch, _mismatched_file = _add_album(tree, '2')
    unknown, file = _add_album(tree, '')

    tree.setColumnHidden(index, False)
    assert matched.text(index) == BoolColumnState.YES.display()
    assert mismatch.text(index) == BoolColumnState.NO.display()
    assert unknown.text(index) == ''

    tree.sortByColumn(index, QtCore.Qt.SortOrder.AscendingOrder)
    assert [tree.topLevelItem(i) for i in range(3)] == [unknown, mismatch, matched]
    tree.sortByColumn(index, QtCore.Qt.SortOrder.DescendingOrder)
    assert [tree.topLevelItem(i) for i in range(3)] == [matched, mismatch, unknown]

    # Hiding the active sort column must still allow rows to move.
    tree.setColumnHidden(index, True)
    file.orig_metadata['totaltracks'] = '1'
    unknown.update_colums_text()
    qapp.processEvents()
    assert tree.topLevelItem(2) is mismatch
    tree.setColumnHidden(index, False)
    assert unknown.text(index) == matched.text(index)
    assert unknown.sortkey(index) == matched.sortkey(index)


@pytest.mark.parametrize('reveal', ['showColumn', 'setSectionHidden', 'restoreState'])
def test_track_count_matches_refreshes_while_hidden(album_tree, reveal) -> None:
    tree = album_tree
    index = tree.columns.pos('~track_count_matches')
    tree.setColumnHidden(index, False)
    item, file = _add_album(tree, '1')
    assert item.text(index) == BoolColumnState.YES.display()
    assert item.sortkey(index) == BoolColumnState.YES.value
    header = tree.header()
    state = header.saveState()
    tree.setColumnHidden(index, True)
    file.orig_metadata['totaltracks'] = '2'
    item.update_colums_text()

    if reveal == 'showColumn':
        tree.showColumn(index)
    elif reveal == 'setSectionHidden':
        header.setSectionHidden(index, False)
    else:
        assert header.restoreState(state)
    assert not tree.isColumnHidden(index)
    assert item.sortkey(index) == BoolColumnState.NO.value
    assert item.text(index) == BoolColumnState.NO.display()


def test_track_count_matches_reorders_all_hidden_rows(qapp, album_tree) -> None:
    tree = album_tree
    index = tree.columns.pos('~track_count_matches')
    tree.setColumnHidden(index, False)
    rows = [_add_album(tree, total) for total in ('', '', '1')]
    tree.sortByColumn(index, QtCore.Qt.SortOrder.AscendingOrder)
    assert tree.topLevelItem(2) is rows[2][0]
    tree.setColumnHidden(index, True)
    for (item, file), total in zip(rows, ('1', '1', ''), strict=True):
        file.orig_metadata['totaltracks'] = total
        item.update_colums_text()
    qapp.processEvents()
    tree.setColumnHidden(index, False)
    assert tree.topLevelItem(0) is rows[2][0]
    assert [item.text(index) for item, _file in rows] == [BoolColumnState.YES.display()] * 2 + ['']


class _DummyObj:
    # Minimal object to satisfy TreeItem expectations
    ui_item: TreeItem | None = None

    def column(self, key: str) -> str:
        return ""


def test_treeitem_columns_fallback_when_detached() -> None:
    # When item is not attached to any view, it should safely fall back to FILEVIEW_COLUMNS
    item: TreeItem = TreeItem(_DummyObj(), parent=None)
    # Force detach simulation: ensure treeWidget() returns None
    assert item.treeWidget() is None
    assert item.columns is FILEVIEW_COLUMNS


def test_treeitem_columns_uses_tree_widget_columns() -> None:
    # When item is attached (or treeWidget returns a holder with a 'columns' attr), it should use those
    item: TreeItem = TreeItem(_DummyObj(), parent=None)

    class _Holder:
        def __init__(self, cols):
            self.columns = cols

    # Monkeypatch instance method treeWidget to return our holder
    item.treeWidget = lambda: _Holder(ALBUMVIEW_COLUMNS)  # type: ignore[method-assign]
    assert item.columns is ALBUMVIEW_COLUMNS


@pytest.mark.parametrize(
    ("keys", "must_exist"),
    [
        (["title", "~length", "artist", "albumartist"], True),
        (["~bitrate", "genre"], True),
    ],
)
def test_required_keys_present(keys: list[str], must_exist: bool, album_keys: list[str], file_keys: list[str]) -> None:
    for key in keys:
        assert (key in album_keys) is must_exist
        assert (key in file_keys) is must_exist
