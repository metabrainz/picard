# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2008, 2011-2012 Lukáš Lalinský
# Copyright (C) 2007 Robert Kaye
# Copyright (C) 2008 Gary van der Merwe
# Copyright (C) 2008 Hendrik van Antwerpen
# Copyright (C) 2008-2011, 2014-2015, 2018-2026 Philipp Wolfer
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2009 Nikolai Prokoschenko
# Copyright (C) 2011 Tim Blechmann
# Copyright (C) 2011-2012 Chad Wilson
# Copyright (C) 2011-2013 Michael Wiencek
# Copyright (C) 2012 Your Name
# Copyright (C) 2012-2013 Wieland Hoffmann
# Copyright (C) 2013-2014, 2016, 2018-2026 Laurent Monin
# Copyright (C) 2013-2014, 2017, 2020 Sophist-UK
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2016 Simon Legner
# Copyright (C) 2016 Suhas
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2020-2021 Gabriel Ferreira
# Copyright (C) 2021 Louis Sautier
# Copyright (C) 2021 Petit Minion
# Copyright (C) 2021, 2025 Bob Swift
# Copyright (C) 2023 certuna
# Copyright (C) 2024 Suryansh Shakya
# Copyright (C) 2025 João Sousa
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2026 Kajal Soni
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


from collections import defaultdict
from functools import partial
import re
from weakref import WeakKeyDictionary

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard import (
    log,
    tagger_instance,
)
from picard.album import NatAlbum
from picard.cluster import (
    Cluster,
    ClusterList,
)
from picard.file import File
from picard.i18n import (
    N_,
    gettext as _,
    ngettext,
    sort_key,
)
from picard.item import MetadataItem
from picard.track import Track
from picard.util import icontheme
from picard.util.bidi import BIDI_CONTROLS_TABLE
from picard.workspace_events import workspace_events

from picard.ui.colors import interface_colors
from picard.ui.columns import (
    ColumnAlign,
    ColumnSortType,
    ImageColumn,
)
from picard.ui.itemviews.basetreeview import BaseTreeView
from picard.ui.itemviews.columns import (
    ALBUMVIEW_COLUMNS,
    FILEVIEW_COLUMNS,
)
from picard.ui.itemviews.custom_columns import DelegateColumn
from picard.ui.match_icons import (
    NUM_LEVELS,
    load_match_icons,
    match_icons,
    match_pending_icons,
    similarity_to_level,
)
from picard.ui.theme import theme


# Sentinel for update_colums_text(): reset a column's foreground/background to
# the automatic, palette-driven rendering instead of baking a concrete color.
# Distinct from None, which means "leave this role untouched".
_AUTO_COLOR = object()


# Maximum alpha (0-255) for the match-similarity row tint, i.e. the strength of
# the tint applied to the *poorest* match. Better matches scale down from this.
# The light/dark split mirrors the metadata box diff highlights so the tint has
# a comparable, subtle strength across themes.
MATCH_TINT_ALPHA_LIGHT = 60
MATCH_TINT_ALPHA_DARK = 90


def _match_bgcolor(similarity):
    """Return the background tint for a given match similarity.

    The tint is quantised to the same discrete match levels as the Match column
    icon (see similarity_to_level), so the row background reinforces the
    indicator and each quality band is clearly perceptible.

    The strength scales with how poor the match is: the ``match_similarity_low``
    colour is composited over ``base_color`` at an alpha that runs from
    MATCH_TINT_ALPHA_* (the poorest match) down toward 0 (a near-perfect match),
    mirroring the subtle, alpha-based highlights used by the metadata box. The
    item background brush is opaque, so the composite is computed here rather
    than relying on a translucent brush.

    The top level (an exact 1.0 match) needs no tint: return _AUTO_COLOR so the
    row uses the automatic, palette-driven background and follows the widget's
    colour group (e.g. greyed while the window is disabled). Lower levels are
    recomputed against the current colour group (see _refresh_colors /
    BaseTreeView.changeEvent) so they never band against the automatic rows.
    """
    level = similarity_to_level(similarity)
    top_level = NUM_LEVELS - 1
    if level >= top_level:
        return _AUTO_COLOR

    # level 0 (poorest) -> full alpha; level top_level-1 (great) -> smallest.
    max_alpha = MATCH_TINT_ALPHA_DARK if interface_colors.dark_theme else MATCH_TINT_ALPHA_LIGHT
    alpha = max_alpha * (top_level - level) / top_level

    base = TreeItem.base_color
    low = interface_colors.get_qcolor('match_similarity_low')
    t = alpha / 255
    return QtGui.QColor(
        int(base.red() + (low.red() - base.red()) * t),
        int(base.green() + (low.green() - base.green()) * t),
        int(base.blue() + (low.blue() - base.blue()) * t),
    )


def _refresh_item_colors(view):
    """Recompute foreground and background colors for all items in a view.

    Called after a theme or color change to update baked-in item colors
    that were set via setBackground()/setForeground().
    """
    for i in range(view.topLevelItemCount()):
        _refresh_item_colors_recursive(view.topLevelItem(i))


def _refresh_item_colors_recursive(item):
    """Recursively refresh theme-dependent visuals for all items."""
    item.refresh_theme()
    for i in range(item.childCount()):
        _refresh_item_colors_recursive(item.child(i))


def _cursor_candidates(view, limit=5):
    """Return the objects whose rows may get the cursor once the selection is removed.

    In order of preference:

    1. The last selected object itself, if removing it does not remove its row
       (not removable, a track, or a special cluster).
    2. If the last selected row is the last child of its parent, the nearest
       previous sibling that is not removed, or the parent if there is none.
    3. Up to ``limit`` rows below the selection, the current row, then up to
       ``limit`` rows above the selection.

    Selected rows and their descendants are skipped in the rows below and above.
    A few rows are kept in each direction because some may be removed too
    (e.g. a cluster whose files were all removed).

    The current row comes before the rows above: if it survives the removal
    (e.g. a track whose files were removed) and nothing follows it, the cursor
    stays on it, instead of bouncing between the last rows on repeated removals.

    Objects are returned rather than rows because rows get reused: removing a
    file from a track reassigns the remaining files to the existing child rows,
    and a track with a single file displays it in the track row.
    """
    selected = {QtCore.QPersistentModelIndex(index) for index in view.selectedIndexes() if index.column() == 0}
    if not selected:
        return []

    def is_removed(index):
        while index.isValid():
            if QtCore.QPersistentModelIndex(index) in selected:
                return True
            index = index.parent()
        return False

    def collect(index, move):
        found = []
        index = move(index)
        while index.isValid() and len(found) < limit:
            if not is_removed(index):
                found.append(index)
            index = move(index)
        return found

    def row_path(index):
        # The model is in display order, so the path of row numbers from the
        # root orders indexes as they are displayed.
        path = []
        while index.isValid():
            path.append(index.row())
            index = index.parent()
        return path[::-1]

    def is_candidate_obj(item):
        return isinstance(item, TreeItem) and item.obj is not None

    indexes = sorted((QtCore.QModelIndex(i) for i in selected), key=row_path)
    # indexBelow() / indexAbove() follow the displayed rows, skipping collapsed and hidden ones
    last = indexes[-1]
    below = collect(last, view.indexBelow)
    above = collect(indexes[0], view.indexAbove)
    candidates = []

    last_item = view.itemFromIndex(last)

    # For not-removable items keep the item selected
    if is_candidate_obj(last_item):
        obj = last_item.obj
        if not obj.can_remove or isinstance(obj, Track) or (isinstance(obj, Cluster) and obj.special):
            candidates.append(obj)

    # For child items, select a close sibling or the parent
    parent = last_item.parent() if last_item is not None else None
    if parent is not None:
        if is_candidate_obj(parent):
            child_index = parent.indexOfChild(last_item)
            # Is this the last child item?
            if child_index + 1 == parent.childCount():
                # Select the nearest previous sibling that is not removed
                for i in range(child_index - 1, -1, -1):
                    sibling = parent.child(i)
                    if is_candidate_obj(sibling) and not is_removed(view.indexFromItem(sibling)):
                        candidates.append(sibling.obj)
                        break
                # If there is none, select the parent
                else:
                    candidates.append(parent.obj)

    # Otherwise select the item after the last one
    for index in below + [view.currentIndex()] + above:
        item = view.itemFromIndex(index)
        if is_candidate_obj(item):
            candidates.append(item.obj)

    return candidates


class MainPanel(QtWidgets.QSplitter):
    def __init__(self, window, parent=None):
        super().__init__(parent=parent)
        self.tagger = tagger_instance()
        self.setChildrenCollapsible(False)
        self.window = window
        self.create_icons()
        self._views = [
            FileTreeView(FILEVIEW_COLUMNS, window, parent=self),
            AlbumTreeView(ALBUMVIEW_COLUMNS, window, parent=self),
        ]
        self._selected_view = self._views[0]
        self._ignore_selection_changes = False
        self._selection_items_changed = False
        self._sort_enabled = None  # None at start, bool once set_sorting is called

        # Create a layout for each view to include the filter box
        for view in self._views:
            container = QtWidgets.QWidget(self)
            layout = QtWidgets.QVBoxLayout(container)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)

            # Create and add filter box
            filter_box = view.setup_filter_box()
            layout.addWidget(filter_box)

            # Add view
            layout.addWidget(view)

            # Add the container to the splitter
            self.addWidget(container)

        def _view_update_selection(view):
            if not self._ignore_selection_changes:
                self._ignore_selection_changes = True
                self._update_selection(view)
                self._ignore_selection_changes = False

        for view in self._views:
            view.itemSelectionChanged.connect(partial(_view_update_selection, view))

        TreeItem.window = window
        self._refresh_colors()

        theme.colors_changed.connect(self._refresh_colors)

    def _refresh_colors(self):
        """Refresh cached color attributes after a theme or color change."""
        # base_color is the base the match-similarity tint is composited over
        # (see _match_bgcolor). Take it from the palette's *current* colour group
        # (Active/Inactive/Disabled) rather than pinning it to Active, so the
        # baked great-match tints follow the widget state like the automatic
        # (perfect-match / normal-text) rendering does. Pinning to Active made
        # near-perfect rows keep a light tint while perfect rows greyed out with
        # the disabled group, producing visible banding whenever the window was
        # disabled (e.g. while the options dialog is open). Callers re-run this
        # on palette-group changes (see BaseTreeView.changeEvent) to re-tint.
        palette = self.palette()
        TreeItem.base_color = palette.color(palette.currentColorGroup(), QtGui.QPalette.ColorRole.Base)
        TreeItem.text_color_secondary = palette.brush(
            QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.Text
        ).color()
        # For the default (normal / changed) foreground we do NOT bake a color.
        # _AUTO_COLOR resets the item to automatic, palette-driven rendering so
        # the track names follow the widget's colour group — greyed while the
        # options dialog disables the window, normal again once it closes.
        # Baking the theme's text colour here previously froze the greyed
        # disabled colour into the items until Picard was restarted.
        TrackItem.track_colors = defaultdict(
            lambda: _AUTO_COLOR,
            {
                File.State.NORMAL: interface_colors.get_qcolor('entity_saved'),
                File.State.CHANGED: _AUTO_COLOR,
                File.State.PENDING: interface_colors.get_qcolor('entity_pending'),
                File.State.ERROR: interface_colors.get_qcolor('entity_error'),
            },
        )
        FileItem.file_colors = defaultdict(
            lambda: _AUTO_COLOR,
            {
                File.State.NORMAL: _AUTO_COLOR,
                File.State.CHANGED: _AUTO_COLOR,
                File.State.PENDING: interface_colors.get_qcolor('entity_pending'),
                File.State.ERROR: interface_colors.get_qcolor('entity_error'),
            },
        )
        for view in self._views:
            _refresh_item_colors(view)
            view.viewport().update()

    def set_processing(self, processing=True):
        self._ignore_selection_changes = processing

    def tab_order(self, tab_order, before, after):
        prev = before
        for view in self._views:
            tab_order(prev, view)
            prev = view
        tab_order(prev, after)

    def save_state(self):
        for view in self._views:
            view.save_state()

    def create_icons(self):
        ClusterItem.icon_dir = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_DirIcon)
        AlbumItem.icon_cd = icontheme.lookup('media-optical', icontheme.ICON_SIZE_MENU)
        AlbumItem.icon_cd_modified = icontheme.lookup('media-optical-modified', icontheme.ICON_SIZE_MENU)
        AlbumItem.icon_cd_saved = icontheme.lookup('media-optical-saved', icontheme.ICON_SIZE_MENU)
        AlbumItem.icon_cd_saved_modified = icontheme.lookup('media-optical-saved-modified', icontheme.ICON_SIZE_MENU)
        AlbumItem.icon_error = icontheme.lookup('media-optical-error', icontheme.ICON_SIZE_MENU)
        TrackItem.icon_audio = QtGui.QIcon(":/images/track-audio.png")
        TrackItem.icon_video = QtGui.QIcon(":/images/track-video.png")
        TrackItem.icon_data = QtGui.QIcon(":/images/track-data.png")
        TrackItem.icon_error = icontheme.lookup('dialog-error', icontheme.ICON_SIZE_MENU)
        FileItem.icon_file = QtGui.QIcon(":/images/file.png")
        FileItem.icon_file_pending = QtGui.QIcon(":/images/file-pending.png")
        FileItem.icon_error = icontheme.lookup('dialog-error', icontheme.ICON_SIZE_MENU)
        FileItem.icon_error_not_found = icontheme.lookup('error-not-found', icontheme.ICON_SIZE_MENU)
        FileItem.icon_error_no_access = icontheme.lookup('error-no-access', icontheme.ICON_SIZE_MENU)
        FileItem.icon_saved = QtGui.QIcon(":/images/track-saved.png")
        FileItem.icon_fingerprint = icontheme.lookup('fingerprint', icontheme.ICON_SIZE_MENU)
        FileItem.icon_fingerprint_gray = icontheme.lookup('fingerprint-gray', icontheme.ICON_SIZE_MENU)
        FileItem.match_icons_info = [
            N_("Bad match"),
            N_("Poor match"),
            N_("Ok match"),
            N_("Good match"),
            N_("Great match"),
            N_("Excellent match"),
        ]
        load_match_icons()

    def _update_selection(self, selected_view):
        for view in self._views:
            if view != selected_view:
                view.clearSelection()
            else:
                self._selected_view = view
                self.window.update_selection([item.obj for item in view.selectedItems()])

    def update_current_view(self):
        self._selection_items_changed = False
        self._update_selection(self._selected_view)

    def selected_item_updated(self):
        """Called when a selected tree item was updated.

        The selection is rebuilt from the view so it references the items'
        current objects (PICARD-3325). Rebuilding walks the whole selection,
        so while selection changes are ignored it is only marked as needed
        and done once when they resume (PICARD-3504), see
        resume_selection_changes().
        """
        if self.window.ignore_selection_changes:
            self._selection_items_changed = True
        else:
            self.update_current_view()

    def resume_selection_changes(self):
        """Rebuild the selection once if selected items were updated while
        selection changes were ignored. Returns True if it did."""
        if not self._selection_items_changed:
            return False
        self.update_current_view()
        return True

    def _remove_keeping_cursor(self, remove_func, objects):
        """Call ``remove_func(objects)``, then move the cursor past the removed rows.

        The cursor stays on items that remain (e.g. tracks or non-removable
        items). Otherwise it goes to the row following the selection, or for the
        last child of an item to the previous sibling or the parent. See
        _cursor_candidates().
        """
        view = self._selected_view
        candidates = _cursor_candidates(view)

        self._ignore_selection_changes = True
        remove_func(objects)
        self._ignore_selection_changes = False

        for obj in candidates:
            item = obj.ui_item
            try:
                if item is not None and item.treeWidget() is view:
                    view.setCurrentIndex(view.indexFromItem(item))
                    return
            except RuntimeError:
                # The item was deleted along with the C++ object
                pass

        index = view.currentIndex()
        if index.isValid():
            # select the current index
            view.setCurrentIndex(index)
        else:
            self.update_current_view()

    def remove(self, objects):
        self._remove_keeping_cursor(self.tagger.remove, objects)

    def trash_files(self, files):
        self._remove_keeping_cursor(self.tagger.trash_files, files)

    def set_sorting(self, sort=True):
        if sort != self._sort_enabled:
            self._sort_enabled = sort
            for view in self._views:
                view.setSortingEnabled(sort)

    def select_object(self, obj):
        item = obj.ui_item
        for view in self._views:
            if view.indexFromItem(item).isValid():
                view.setCurrentItem(item)
                self._update_selection(view)
                break

    def show_filter_bars(self, show_state: bool):
        """Toggle visibility of filter bars in both views."""
        for view in self._views:
            view.filter_box.setVisible(show_state)
            if show_state and view.hasFocus():
                view.filter_box.set_focus()
            else:
                view.filter_box.clear()


class FileTreeView(BaseTreeView):
    NAME = N_("File view")
    DESCRIPTION = N_("Contains unmatched files and clusters")

    header_state = 'file_view_header_columns'
    header_locked = 'file_view_header_locked'

    def __init__(self, columns, window, parent=None):
        super().__init__(columns, window, parent=parent)
        self.unmatched_files = ClusterItem(self.tagger.unclustered_files, filterable=False, parent=self)
        self.unmatched_files.update()
        self.unmatched_files.setExpanded(True)
        self.clusters = ClusterListItem(self.tagger.clusters, filterable=False, parent=self)
        self.clusters.update()
        self.clusters.setExpanded(True)
        workspace_events().cluster_added.connect(self.add_file_cluster)
        workspace_events().cluster_removed.connect(self.remove_file_cluster)

    def add_file_cluster(self, cluster, parent_item=None):
        self.add_cluster(cluster, parent_item)
        self.clusters.update()

    def remove_file_cluster(self, cluster):
        cluster.ui_item.setSelected(False)
        self.clusters.removeChild(cluster.ui_item)
        self.clusters.update()

    @property
    def default_drop_target(self):
        return self.tagger.unclustered_files


_FIELD_COLUMN_KEY_CACHE: WeakKeyDictionary = WeakKeyDictionary()


def _field_column_key(column) -> str | None:
    """Return normalized field key when column directly evaluates obj.column(key)."""
    try:
        return _FIELD_COLUMN_KEY_CACHE[column]
    except KeyError:
        cacheable = True
    except TypeError:
        cacheable = False

    result: str | None = None
    if not isinstance(column, (ImageColumn, DelegateColumn)):
        # Local imports to avoid circular dependency with custom_columns
        from picard.script.parser import normalize_tagname

        from picard.ui.itemviews.custom_columns.providers import FieldReferenceProvider
        from picard.ui.itemviews.custom_columns.sorting_adapters import _AdapterBase

        provider = getattr(column, 'provider', None)
        while isinstance(provider, _AdapterBase):
            provider = provider._base
        if isinstance(provider, FieldReferenceProvider):
            lookup_key = provider.key.strip()
            m = re.fullmatch(r"%(.+)%", lookup_key)
            if m:
                lookup_key = m.group(1)
            result = normalize_tagname(lookup_key)

    if cacheable:
        _FIELD_COLUMN_KEY_CACHE[column] = result
    return result


class AlbumTreeView(BaseTreeView):
    NAME = N_("Album view")
    DESCRIPTION = N_("Contains albums and matched files")

    header_state = 'album_view_header_columns'
    header_locked = 'album_view_header_locked'

    def __init__(self, columns, window, parent=None):
        super().__init__(columns, window, parent=parent)
        workspace_events().album_added.connect(self.add_album)
        workspace_events().album_removed.connect(self.remove_album)

    def add_album(self, album):
        if isinstance(album, NatAlbum):
            item = NatAlbumItem(album, sortable=True)
            self.insertTopLevelItem(0, item)
        else:
            item = AlbumItem(album, sortable=True, parent=self)
        item.setIcon(self.columns.status_icon_column, AlbumItem.icon_cd)
        field_pairs = [(i, key) for i, column in enumerate(self.columns) if (key := _field_column_key(column))]
        column_values = album.columns_values([key for _, key in field_pairs]) if field_pairs else {}
        field_keys_by_col = dict(field_pairs)
        for i, column in enumerate(self.columns):
            font = item.font(i)
            font.setBold(True)
            item.setFont(i, font)
            if i in field_keys_by_col:
                item.setText(i, column_values[field_keys_by_col[i]])
            elif not isinstance(column, (ImageColumn, DelegateColumn)):
                if hasattr(column, 'provider'):
                    try:
                        item.setText(i, column.provider.evaluate(album))
                    except (AttributeError, TypeError, ValueError, KeyError, NotImplementedError) as exc:
                        log.debug("Custom column '%s' evaluate failed: %r", column.key, exc)
                else:
                    item.setText(i, album.column(column.key))
        self.add_cluster(album.unmatched_files, item)
        self.window.tutorial.show('album_loaded')

    def remove_album(self, album):
        album.ui_item.setSelected(False)
        self.takeTopLevelItem(self.indexOfTopLevelItem(album.ui_item))


class TreeItem(QtWidgets.QTreeWidgetItem):
    """
    Wrapper for items displayed in the main tree view.

    Inherits from QtWidgets.QTreeWidgetItem and associates a data object
    (Album, Track, File) with a visual row. Handles sorting/filtering flags.
    """

    def __init__(self, obj, sortable=False, filterable=True, parent=None):
        super().__init__(parent)
        self._obj = None
        self.obj = obj
        self.sortable = sortable
        self.filterable = filterable
        self._sortkeys = {}
        self.post_init()

    @property
    def columns(self):
        """Get columns from the tree widget this item belongs to.
        Falls back to file-view columns while the item is not yet attached."""
        # Different views use different column sets: file view uses FILEVIEW_COLUMNS; album view uses ALBUMVIEW_COLUMNS (with the Match column)
        tree_widget = self.treeWidget()
        if tree_widget and hasattr(tree_widget, 'columns'):
            return tree_widget.columns
        # During construction some items call update() before being added to a view
        # Return a safe default to avoid crashes; once attached, the view columns apply
        return FILEVIEW_COLUMNS

    def _column_pos(self, key):
        """Return the index of a column by key, or ``-1`` if it is not present.

        Unlike ``Columns.pos`` (which raises ``KeyError``), this is safe to call
        for optional columns that may be absent from the current view.
        """
        try:
            return self.columns.pos(key)
        except KeyError:
            return -1

    @property
    def obj(self):
        return self._obj

    @obj.setter
    def obj(self, obj):
        if self._obj is not None and self._obj.ui_item == self:
            self._obj.ui_item = None
        self._obj = obj
        if obj is not None:
            obj.ui_item = self

    def post_init(self):
        pass

    def update(self):
        # gets implemented by sub classes
        pass

    # Subclasses override this to refresh theme-dependent visuals
    # (colors, icons, etc.) after a theme or color change.
    def refresh_theme(self):
        pass

    def setText(self, column, text):
        self._sortkeys[column] = None
        return super().setText(column, text)

    def __lt__(self, other):
        tree_widget = self.treeWidget()
        if not self.sortable or not tree_widget:
            return False
        column = tree_widget.sortColumn()
        return self.sortkey(column) < other.sortkey(column)

    def sortkey(self, column):
        sortkey = self._sortkeys.get(column)
        if sortkey is not None:
            return sortkey

        this_column = self.columns[column]

        if this_column.sort_type == ColumnSortType.SORTKEY:
            sortkey = this_column.sortkey(self.obj)
        else:
            # Ignore bidi control characters, such as the left-to-right mark put before
            # the counters of an album title: they would sort after letters (PICARD-2309).
            text = self.text(column).translate(BIDI_CONTROLS_TABLE)
            if this_column.sort_type == ColumnSortType.NAT:
                sortkey = sort_key(text, numeric=True)
            else:
                sortkey = sort_key(text)
        self._sortkeys[column] = sortkey
        return sortkey

    def update_colums_text(self, color=None, bgcolor=None):
        # Local import to avoid cycles
        from picard.ui.itemviews.custom_columns import CustomColumn

        is_group_row = isinstance(self.obj, ClusterList) or (isinstance(self.obj, Cluster) and self.obj.special)
        field_keys = [
            key
            for column in self.columns
            if (key := _field_column_key(column)) is not None
            and not (is_group_row and key != 'title' and not column.status_icon)
        ]
        column_values = self.obj.columns_values(field_keys) if field_keys and isinstance(self.obj, MetadataItem) else {}

        for i, column in enumerate(self.columns):
            if color is _AUTO_COLOR:
                # Reset to automatic, palette-driven rendering so the item
                # follows the widget's colour group (e.g. greyed while the
                # window is disabled, normal otherwise).
                self.setForeground(i, QtGui.QBrush())
            elif color is not None:
                self.setForeground(i, color)
            if bgcolor is _AUTO_COLOR:
                self.setBackground(i, QtGui.QBrush())
            elif bgcolor is not None:
                self.setBackground(i, bgcolor)
            if isinstance(column, ImageColumn):
                self.setSizeHint(i, column.size)
            elif isinstance(column, DelegateColumn):
                # Delegate columns are handled by delegate, just set size hint
                if hasattr(column, 'size'):
                    self.setSizeHint(i, column.size)
            else:
                if column.align == ColumnAlign.RIGHT:
                    self.setTextAlignment(i, QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)

                if isinstance(column, CustomColumn):
                    # Invalidate caches for this object to reflect tag changes
                    column.invalidate_cache(self.obj)
                    # Hide custom column values for container/group rows, but preserve Title and status icon.
                    # - ClusterList: Represents the "Clusters" root. Title is set elsewhere.
                    # - Special Cluster instances (e.g. "Unclustered Files"): Should show their Title
                    #   but no other per-entity values in custom columns.
                    if is_group_row and (column.key != 'title' and not column.status_icon):
                        self.setText(i, "")
                        continue

                    if (field_key := _field_column_key(column)) is not None and field_key in column_values:
                        self.setText(i, column_values[field_key])
                        continue

                    try:
                        self.setText(i, column.provider.evaluate(self.obj))
                    except (AttributeError, TypeError, ValueError, KeyError, NotImplementedError) as exc:
                        log.debug("Custom column '%s' evaluate failed: %r", column.key, exc)
                    continue

                self.setText(i, column_values.get(column.key, self.obj.column(column.key)))


class ClusterListItem(TreeItem):
    def post_init(self):
        self.setIcon(self.columns.status_icon_column, ClusterItem.icon_dir)

    def update(self, update_selection=True):
        self.update_colums_text()


class ClusterItem(TreeItem):
    def post_init(self):
        self.setIcon(self.columns.status_icon_column, ClusterItem.icon_dir)

    def update(self, update_selection=True):
        self.update_colums_text()
        album = self.obj.album
        if self.obj.special and album and album.loaded:
            album.ui_item.update(update_tracks=False)
        if update_selection and self.isSelected():
            TreeItem.window.panel.selected_item_updated()

    def add_file(self, file):
        self.add_files([file])

    def add_files(self, files):
        if self.obj.hide_if_empty and self.obj.files:
            self.setHidden(False)
        self.update()
        # addChild used (rather than building an items list and adding with addChildren)
        # to be certain about item order in the cluster (addChildren adds in reverse order).
        # Benchmarked performance was not noticeably different.
        for file in files:
            item = FileItem(file, sortable=True)
            self.addChild(item)
            item.update()

    def remove_file(self, file):
        file.ui_item.setSelected(False)
        self.removeChild(file.ui_item)
        self.update()
        if self.obj.hide_if_empty and not self.obj.files:
            self.setHidden(True)


class AlbumItem(TreeItem):
    def update(self, update_tracks=True, update_selection=True):
        album = self.obj
        selection_changed = self.isSelected()
        if update_tracks:
            oldnum = self.childCount() - 1
            newnum = len(album.tracks)
            if oldnum > newnum:  # remove old items
                for _i in range(oldnum - newnum):
                    item = self.child(newnum)
                    selection_changed |= item.isSelected()
                    self.takeChild(newnum)
                oldnum = newnum
            # update existing items
            for i in range(oldnum):
                item = self.child(i)
                track = album.tracks[i]
                selection_changed |= item.isSelected() and item.obj != track
                item.obj = track
                item.update(update_album=False)
            if newnum > oldnum:  # add new items
                items = []
                for i in range(oldnum, newnum):
                    item = TrackItem(album.tracks[i])
                    item.setHidden(False)  # Workaround to make sure the parent state gets updated
                    items.append(item)
                # insertChildren behaves differently if sorting is disabled / enabled, which results
                # in different sort order of tracks in unsorted state. As we sort the tracks later
                # anyway make sure sorting is disabled here.
                tree_widget = self.treeWidget()
                if tree_widget:
                    sorting_enabled = tree_widget.isSortingEnabled()
                    tree_widget.setSortingEnabled(False)
                self.insertChildren(oldnum, items)
                if tree_widget:
                    tree_widget.setSortingEnabled(sorting_enabled)
                for item in items:  # Update after insertChildren so that setExpanded works
                    item.update(update_album=False)
        if album.errors:
            self.setIcon(self.columns.status_icon_column, AlbumItem.icon_error)
            self.setToolTip(
                self.columns.status_icon_column, _("Processing error(s): See the Error tab in the Info dialog")
            )
        else:
            # Compute once; reused for the status icon and the column tooltips
            # below to avoid repeated (non-trivial) scans over tracks/files.
            is_complete = album.is_complete()
            is_modified = album.is_modified()
            if is_complete:
                if is_modified:
                    self.setIcon(self.columns.status_icon_column, AlbumItem.icon_cd_saved_modified)
                    self.setToolTip(self.columns.status_icon_column, _("Album modified and complete"))
                else:
                    self.setIcon(self.columns.status_icon_column, AlbumItem.icon_cd_saved)
                    self.setToolTip(self.columns.status_icon_column, _("Album unchanged and complete"))
            elif is_modified:
                self.setIcon(self.columns.status_icon_column, AlbumItem.icon_cd_modified)
                self.setToolTip(self.columns.status_icon_column, _("Album modified"))
            else:
                self.setIcon(self.columns.status_icon_column, AlbumItem.icon_cd)
                self.setToolTip(self.columns.status_icon_column, _("Album unchanged"))

            modified_column = self._column_pos('~modified')
            if modified_column >= 0:
                self.setToolTip(modified_column, _("Album is modified") if is_modified else _("Album is unchanged"))
            complete_column = self._column_pos('~complete')
            if complete_column >= 0:
                self.setToolTip(complete_column, _("Album is complete") if is_complete else _("Album is incomplete"))

        self.update_colums_text()
        if selection_changed and update_selection:
            TreeItem.window.panel.selected_item_updated()
        # Workaround for PICARD-1446: Expand/collapse indicator for the release
        # is briefly missing on Windows
        self.emitDataChanged()

    def __lt__(self, other):
        # Always show NAT entry on top, see also NatAlbumItem.__lt__
        if isinstance(other, NatAlbumItem):
            return not other.__lt__(self)
        return super().__lt__(other)


class NatAlbumItem(AlbumItem):
    def __lt__(self, other):
        # Always show NAT entry on top
        tree_widget = self.treeWidget()
        if not tree_widget:
            return True
        order = tree_widget.header().sortIndicatorOrder()
        return order == QtCore.Qt.SortOrder.AscendingOrder


class TrackItem(TreeItem):
    def update(self, update_album=True, update_files=True, update_selection=True):
        track = self.obj
        num_linked_files = track.num_linked_files
        fingerprint_column = self.columns.pos('~fingerprint')
        if num_linked_files == 1:
            file = track.files[0]
            file.ui_item = self
            icon, icon_tooltip = FileItem.decide_file_icon_info(file)
            self.takeChildren()
            self.setExpanded(False)
            fingerprint_icon, fingerprint_tooltip = FileItem.decide_fingerprint_icon_info(file)
            self.setToolTip(fingerprint_column, fingerprint_tooltip)
            self.setIcon(fingerprint_column, fingerprint_icon)
        else:
            if num_linked_files == 0:
                icon_tooltip = _("There are no files matched to this track")
            else:
                icon_tooltip = ngettext('%i matched file', '%i matched files', num_linked_files) % num_linked_files
            self.setToolTip(fingerprint_column, "")
            self.setIcon(fingerprint_column, QtGui.QIcon())
            if track.is_video():
                icon = TrackItem.icon_video
            elif track.is_data():
                icon = TrackItem.icon_data
            else:
                icon = TrackItem.icon_audio
            if update_files:
                oldnum = self.childCount()
                newnum = track.num_linked_files
                if oldnum > newnum:  # remove old items
                    for _i in range(oldnum - newnum):
                        self.takeChild(newnum).obj = None
                    oldnum = newnum
                for i in range(oldnum):  # update existing items
                    item = self.child(i)
                    item.obj = track.files[i]
                    item.update(update_track=False)
                if newnum > oldnum:  # add new items
                    items = []
                    for i in range(newnum - 1, oldnum - 1, -1):
                        item = FileItem(track.files[i])
                        items.append(item)
                    self.addChildren(items)
                    # Update after addChildren so items use the attached view's
                    # column set, not the detached file-view fallback (PICARD-3515).
                    for item in items:
                        item.update(update_track=False, update_selection=update_selection)

            self.setExpanded(True)
        if track.errors:
            self.setIcon(self.columns.status_icon_column, TrackItem.icon_error)
            self.setToolTip(
                self.columns.status_icon_column, _("Processing error(s): See the Error tab in the Info dialog")
            )
        else:
            self.setIcon(self.columns.status_icon_column, icon)
            self.setToolTip(self.columns.status_icon_column, icon_tooltip)
        color, bgcolor = self._item_colors()
        self.update_colums_text(color=color, bgcolor=bgcolor)
        if update_selection and self.isSelected():
            TreeItem.window.panel.selected_item_updated()
        if update_album:
            self.parent().update(update_tracks=False, update_selection=update_selection)

    def refresh_theme(self):
        if self.obj:
            color, bgcolor = self._item_colors()
            self.update_colums_text(color=color, bgcolor=bgcolor)

    def _item_colors(self):
        """Return (foreground, background) colors for this track item."""
        track = self.obj
        if track.num_linked_files == 1:
            file = track.files[0]
            color = TrackItem.track_colors[file.state]
            bgcolor = _match_bgcolor(file.similarity)
        else:
            if track.ignored_for_completeness():
                color = TreeItem.text_color_secondary
            else:
                color = _AUTO_COLOR
            bgcolor = _match_bgcolor(1)
        return color, bgcolor


class FileItem(TreeItem):
    def update(self, update_track=True, update_selection=True):
        file = self.obj
        icon, icon_tooltip = FileItem.decide_file_icon_info(file)
        self.setIcon(self.columns.status_icon_column, icon)
        self.setToolTip(self.columns.status_icon_column, icon_tooltip)

        fingerprint_column = self.columns.pos('~fingerprint')
        fingerprint_icon, fingerprint_tooltip = FileItem.decide_fingerprint_icon_info(file)
        self.setToolTip(fingerprint_column, fingerprint_tooltip)
        self.setIcon(fingerprint_column, fingerprint_icon)

        color, bgcolor = self._item_colors()
        self.update_colums_text(color=color, bgcolor=bgcolor)
        if update_selection and self.isSelected():
            TreeItem.window.panel.selected_item_updated()
        parent = self.parent()
        if isinstance(parent, TrackItem) and update_track:
            parent.update(update_files=False, update_selection=update_selection)

    def refresh_theme(self):
        if self.obj:
            color, bgcolor = self._item_colors()
            self.update_colums_text(color=color, bgcolor=bgcolor)

    def _item_colors(self):
        """Return (foreground, background) colors for this file item."""
        file = self.obj
        color = FileItem.file_colors[file.state]
        bgcolor = _match_bgcolor(file.similarity)
        return color, bgcolor

    @staticmethod
    def decide_file_icon_info(file):
        tooltip = ""
        if file.state == File.State.ERROR:
            if file.error_type == File.ErrorType.NOTFOUND:
                icon = FileItem.icon_error_not_found
                tooltip = _("File not found")
            elif file.error_type == File.ErrorType.NOACCESS:
                icon = FileItem.icon_error_no_access
                tooltip = _("File permission error")
            else:
                icon = FileItem.icon_error
                tooltip = _("Processing error(s): See the Error tab in the Info dialog")
        elif isinstance(file.parent_item, Track):
            if file.state == File.State.NORMAL:
                icon = FileItem.icon_saved
                if file.similarity < 1.0:
                    # Nothing to write, but the match is doubtful (PICARD-3603).
                    # The row background shows the match level.
                    match = _(FileItem.match_icons_info[similarity_to_level(file.similarity)])
                    if file.length_mismatch:
                        tooltip = _("%(match)s: track saved, but the file length differs from MusicBrainz") % {
                            'match': match,
                        }
                    else:
                        tooltip = _("%(match)s: track saved") % {'match': match}
                else:
                    tooltip = _("Track saved")
            elif file.state == File.State.PENDING:
                level = similarity_to_level(file.similarity)
                icon = match_pending_icons[level]
                tooltip = _("Pending")
            else:
                level = similarity_to_level(file.similarity)
                icon = match_icons[level]
                tooltip = _(FileItem.match_icons_info[level])
        elif file.state == File.State.PENDING:
            icon = FileItem.icon_file_pending
            tooltip = _("Pending")
        else:
            icon = FileItem.icon_file
        return (icon, tooltip)

    @staticmethod
    def decide_fingerprint_icon_info(file):
        if file.acoustid_fingerprint:
            tagger = tagger_instance()
            if tagger.acoustid_manager.is_submitted(file):
                icon = FileItem.icon_fingerprint_gray
                tooltip = _("Fingerprint has already been submitted")
            else:
                icon = FileItem.icon_fingerprint
                tooltip = _("Unsubmitted fingerprint")
        else:
            icon = QtGui.QIcon()
            tooltip = _(
                'No fingerprint was calculated for this file, use "Scan" or "Generate AcoustID Fingerprints" to calculate the fingerprint.'
            )
        return (icon, tooltip)
