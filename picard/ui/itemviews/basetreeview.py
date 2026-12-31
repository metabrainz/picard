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
# Copyright (C) 2025 Francisco Lisboa
# Copyright (C) 2025 João Sousa
# Copyright (C) 2025 Khoa Nguyen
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


from functools import partial

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard import (
    log,
    tagger_instance,
)
from picard.album import (
    Album,
    NatAlbum,
)
from picard.cluster import (
    Cluster,
    ClusterList,
    UnclusteredFiles,
)
from picard.config import get_config
from picard.const.tags import ALL_TAGS
from picard.extension_points.item_actions import (
    add_action_to_menu,
    ext_point_album_actions,
    ext_point_cluster_actions,
    ext_point_clusterlist_actions,
    ext_point_file_actions,
    ext_point_track_actions,
)
from picard.file import File
from picard.i18n import gettext as _
from picard.options import FileDoubleClickAction
from picard.releasegroup import (
    alternative_versions,
    version_columns,
    version_heading,
)
from picard.script import iter_tagging_scripts_from_tuples
from picard.track import (
    NonAlbumTrack,
    Track,
)
from picard.util import (
    icontheme,
    iter_files_from_objects,
    normpath,
    restore_method,
)
from picard.util.qt import cancel_on_destroyed

from picard.ui.album_filter import create_filter_for_tree_view
from picard.ui.collectionmenu import CollectionMenu
from picard.ui.columns import Columns
from picard.ui.enums import MainAction
from picard.ui.filter import StatusFilters
from picard.ui.itemviews.custom_columns import (
    DelegateColumn,
    IconColumn,
)
from picard.ui.itemviews.custom_columns.shared import get_recognized_view_columns
from picard.ui.itemviews.events import header_events
from picard.ui.itemviews.fixed_row_height import FixedRowHeightDelegate
from picard.ui.ratingwidget import RatingWidget
from picard.ui.scriptsmenu import ScriptsMenu
from picard.ui.util import (
    context_menu_global_pos,
    context_menu_item,
    menu_builder,
)
from picard.ui.widgets.configurablecolumnsheader import ConfigurableColumnsHeader


FILE_FILTERS = {'~filename', '~filepath'}


def _build_other_versions_actions(releases_menu, album, alternative_versions, configure, columns=None):
    headings = version_heading(version_columns() if columns is None else columns)
    heading = QtGui.QAction(headings, parent=releases_menu)
    heading.setDisabled(True)
    font = heading.font()
    font.setBold(True)
    heading.setFont(font)
    yield heading

    prev_group = None
    for group, version in alternative_versions:
        if group != prev_group:
            if prev_group is not None:
                sep = QtGui.QAction(parent=releases_menu)
                sep.setSeparator(True)
                yield sep
            prev_group = group
        # A single & in the text of a menu item marks its shortcut key.
        action = QtGui.QAction(version['name'].replace('&', '&&'), parent=releases_menu)
        action.setCheckable(True)
        if version['extra']:
            action.setToolTip(version['extra'])
        if album.id == version['id']:
            action.setChecked(True)
        action.triggered.connect(partial(album.switch_release_version, version['id']))
        yield action
    separator = QtGui.QAction(parent=releases_menu)
    separator.setSeparator(True)
    yield separator
    action = QtGui.QAction(_("Configure…"), parent=releases_menu)
    action.triggered.connect(lambda _checked=False: configure())
    yield action


def _add_other_versions(releases_menu, album, action_loading, configure):
    if album.release_group.load_error:
        # Say so instead of showing an empty list; reopening the menu asks again.
        action_loading.setText(_("Could not load other versions"))
        return
    if album.release_group.versions_count is not None:
        releases_menu.setTitle(_("&Other versions (%d)") % album.release_group.versions_count)

    columns = version_columns()
    actions = _build_other_versions_actions(
        releases_menu, album, alternative_versions(album, columns=columns), configure, columns
    )
    releases_menu.insertActions(action_loading, actions)
    releases_menu.removeAction(action_loading)


def _load_other_versions(releases_menu, album, before, webservice, configure):
    action_loading = QtGui.QAction(_("Loading…"), parent=releases_menu)
    action_loading.setDisabled(True)
    action_other_versions_separator = QtGui.QAction(parent=releases_menu)
    action_other_versions_separator.setSeparator(True)
    releases_menu.insertActions(before, [action_loading, action_other_versions_separator])

    # A failed request (e.g. a timeout) leaves the release group loaded but
    # without versions: ask again instead of showing an empty list.
    if album.release_group.loaded and not album.release_group.load_error:
        _add_other_versions(releases_menu, album, action_loading, configure)
    else:
        # If the menu is destroyed before the async version lookup
        # completes, disarm the callback and abort the pending
        # request so its captured objects are freed immediately.
        versions_request = None

        def _abort_versions_request():
            if versions_request is not None:
                webservice.abort_task(versions_request)

        callback = cancel_on_destroyed(
            releases_menu,
            partial(_add_other_versions, releases_menu, album, action_loading, configure),
            on_destroyed=_abort_versions_request,
        )
        versions_request = album.release_group.load_versions(callback)


class BaseTreeView(QtWidgets.QTreeWidget):
    def __init__(self, columns, window, parent=None):
        super().__init__(parent=parent)
        self.columns = columns
        self.setAccessibleName(_(self.NAME))
        self.setAccessibleDescription(_(self.DESCRIPTION))
        self.tagger = tagger_instance()
        self.window = window

        # Subscribe to header update events
        header_events.headers_updated.connect(self._on_header_updated)

        # Should multiple files dropped be assigned to tracks sequentially?
        self._move_to_multi_tracks = True

        self._init_header()

        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDropIndicatorShown(True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)

        self.setSortingEnabled(True)

        self.expand_all_action = QtGui.QAction(_("&Expand all"), self)
        self.expand_all_action.triggered.connect(self.expandAll)
        self.collapse_all_action = QtGui.QAction(_("&Collapse all"), self)
        self.collapse_all_action.triggered.connect(self.collapseAll)
        self.select_all_action = QtGui.QAction(_("Select &all"), self)
        self.select_all_action.triggered.connect(self.selectAll)
        self.select_all_action.setShortcut(QtGui.QKeySequence(_("Ctrl+A")))
        self.doubleClicked.connect(self.activate_item)
        self.setUniformRowHeights(True)
        self.setItemDelegate(FixedRowHeightDelegate(self))

        self.icon_plugins = icontheme.lookup('applications-system', icontheme.ICON_SIZE_MENU)

    def changeEvent(self, event):
        # When the widget's palette color group changes at runtime — e.g. the
        # window is disabled while the options dialog is open and enabled again
        # on "Make It So", or it (de)activates — item colors must be
        # recomputed:
        #   * Automatic (palette-driven) cells — normal/changed text, perfect
        #     matches — follow the group at paint time but Qt does not always
        #     repaint the viewport, so they need a forced repaint.
        #   * Baked match-similarity tints (great matches) are frozen against
        #     the group that was current when they were computed, so they must
        #     be re-tinted against the new group or they band against the
        #     automatic cells.
        # Re-running the panel's color refresh recomputes base_color for the
        # current group and re-applies every item's tint, then repaints.
        if event.type() in {
            QtCore.QEvent.Type.EnabledChange,
            QtCore.QEvent.Type.ActivationChange,
            QtCore.QEvent.Type.PaletteChange,
        }:
            panel = getattr(self.window, 'panel', None)
            if panel is not None:
                panel._refresh_colors()
            else:
                self.viewport().update()
        super().changeEvent(event)

    def contextMenuEvent(self, event):
        item = context_menu_item(self, event)
        if not item:
            return
        config = get_config()
        obj = item.obj
        plugin_actions = None
        can_view_info = self.window.action_map[MainAction.VIEW_INFO].isEnabled()
        can_play = self.window.player is not None
        menu = QtWidgets.QMenu(self)
        menu.setToolTipsVisible(True)
        menu.setSeparatorsCollapsible(True)

        def add_actions(*args):
            menu_builder(menu, self.window.action_map, *args)

        if isinstance(obj, Track):
            add_actions(
                MainAction.VIEW_INFO if can_view_info else None,
                MainAction.PLAY if can_play else None,
            )
            plugin_actions = list(ext_point_track_actions)
            if obj.num_linked_files == 1:
                add_actions(
                    MainAction.PLAY_FILE_EXTERNAL,
                    MainAction.OPEN_FOLDER,
                    MainAction.TRACK_SEARCH,
                    self.window.create_lookup_by_menu(menu),
                )
                # Extend with file actions, avoiding duplicates
                file_actions = list(ext_point_file_actions)
                plugin_actions.extend(a for a in file_actions if a not in plugin_actions)
            add_actions(
                MainAction.BROWSER_LOOKUP,
                MainAction.GENERATE_FINGERPRINTS if obj.num_linked_files > 0 else None,
                '-',
                MainAction.REFRESH if isinstance(obj, NonAlbumTrack) else None,
            )
        elif isinstance(obj, Cluster):
            add_actions(
                MainAction.VIEW_INFO if can_view_info else None,
                MainAction.PLAY if can_play else None,
                MainAction.BROWSER_LOOKUP,
                MainAction.SUBMIT_CLUSTER,
                '-',
                MainAction.AUTOTAG,
                MainAction.ANALYZE,
                MainAction.CLUSTER if isinstance(obj, UnclusteredFiles) else MainAction.ALBUM_SEARCH,
                MainAction.GENERATE_FINGERPRINTS,
            )
            plugin_actions = list(ext_point_cluster_actions)
        elif isinstance(obj, ClusterList):
            add_actions(
                MainAction.AUTOTAG,
                MainAction.ANALYZE,
                MainAction.GENERATE_FINGERPRINTS,
                '-',
                MainAction.PLAY if can_play else None,
            )
            plugin_actions = list(ext_point_clusterlist_actions)
        elif isinstance(obj, File):
            add_actions(
                MainAction.VIEW_INFO if can_view_info else None,
                MainAction.PLAY if can_play else None,
                MainAction.PLAY_FILE_EXTERNAL,
                MainAction.OPEN_FOLDER,
                MainAction.BROWSER_LOOKUP,
                MainAction.SUBMIT_FILE_AS_RECORDING,
                MainAction.SUBMIT_FILE_AS_RELEASE,
                '-',
                MainAction.AUTOTAG,
                MainAction.ANALYZE,
                MainAction.TRACK_SEARCH,
                self.window.create_lookup_by_menu(menu),
                MainAction.GENERATE_FINGERPRINTS,
            )
            plugin_actions = list(ext_point_file_actions)
        elif isinstance(obj, Album):
            add_actions(
                MainAction.VIEW_INFO if can_view_info else None,
                MainAction.PLAY if can_play else None,
                MainAction.BROWSER_LOOKUP,
                MainAction.GENERATE_FINGERPRINTS if obj.get_num_total_files() > 0 else None,
                '-',
                MainAction.REFRESH,
            )
            plugin_actions = list(ext_point_album_actions)

        add_actions(
            '-',
            MainAction.SAVE,
            MainAction.REMOVE,
            MainAction.TRASH,
        )

        if isinstance(obj, Album) and not isinstance(obj, NatAlbum) and obj.loaded:
            releases_menu = QtWidgets.QMenu(_("&Other versions"), menu)
            releases_menu.setToolTipsVisible(True)
            releases_menu.setEnabled(False)
            add_actions(
                '-',
                releases_menu,
            )
            action_more_details = releases_menu.addAction(_("Show &more details…"))
            action_more_details.triggered.connect(self.window.action_map[MainAction.ALBUM_OTHER_VERSIONS].trigger)

            album = obj
            if len(self.selectedItems()) == 1 and album.release_group:
                _load_other_versions(
                    releases_menu,
                    album,
                    action_more_details,
                    self.tagger.webservice,
                    partial(self.window.show_options, 'interface_other_versions'),
                )
                releases_menu.setEnabled(True)

        if config.setting['enable_ratings'] and len(self.window.selected_objects) == 1 and isinstance(obj, Track):
            action = QtWidgets.QWidgetAction(menu)
            action.setDefaultWidget(RatingWidget(obj, parent=menu))
            add_actions(
                '-',
                action,
            )

        # Using type here is intentional. isinstance will return true for the
        # NatAlbum instance, which can't be part of a collection.
        selected_albums = [a for a in self.window.selected_objects if type(a) == Album]  # pylint: disable=C0123 # noqa: E721
        if selected_albums and config.setting['enable_user_collections']:
            add_actions(
                '-',
                CollectionMenu(selected_albums, _("Collections"), parent=menu),
            )

        if plugin_actions:
            plugin_menu = QtWidgets.QMenu(_("P&lugins"), menu)
            plugin_menu.setIcon(self.icon_plugins)
            add_actions(
                '-',
                plugin_menu,
            )

            plugin_menus = {}
            for ActionClass in plugin_actions:
                try:
                    add_action_to_menu(ActionClass, plugin_menu, plugin_menus)
                except Exception:
                    log.error("Failed to add plugin action %r", ActionClass, exc_info=True)

        scripts = config.setting['list_of_scripts']
        if scripts:
            scripts_menu = ScriptsMenu(iter_tagging_scripts_from_tuples(scripts), _("&Run scripts"), parent=menu)
            scripts_menu.setIcon(self.icon_plugins)
            add_actions(
                '-',
                scripts_menu,
            )

        if isinstance(obj, Cluster) or isinstance(obj, ClusterList) or isinstance(obj, Album):
            add_actions(
                '-',
                self.expand_all_action,
                self.collapse_all_action,
            )

        add_actions(self.select_all_action)
        menu.exec(context_menu_global_pos(self, event))
        event.accept()
        # The menu is parented to this (session-lived) tree view, so it would
        # otherwise persist until app exit, keeping its QActions and their
        # partial() callbacks — and every album/track/file those capture —
        # alive. Delete it now to break that retention chain.
        menu.deleteLater()

    @restore_method
    def restore_state(self):
        config = get_config()
        header = self.header()
        header_state = config.persist[self.header_state]
        if header_state:
            header.restore_columns_state(header_state)
        header.lock(config.persist[self.header_locked])

    def save_state(self):
        config = get_config()
        header = self.header()
        if not header:
            return
        config.persist[self.header_state] = header.get_columns_state()
        config.persist[self.header_locked] = header.is_locked

    def _set_header_labels(self, update_column_count=False):
        """Set header labels based on current columns.

        Parameters
        ----------
        update_column_count : bool, optional
            Whether to update the column count to match the number of columns,
            by default False.
        """
        cols = self.columns
        if isinstance(cols, Columns):
            if update_column_count:
                self.setColumnCount(len(cols))
            labels = []
            header_tooltips = {}
            for i, c in enumerate(cols):
                if isinstance(c, IconColumn):
                    labels.append('')
                    header_tooltips[i] = _(c.title)
                else:
                    labels.append(_(c.title))
            self.setHeaderLabels(labels)
            if header_tooltips:
                header_item = self.headerItem()
                for i, tooltip in header_tooltips.items():
                    header_item.setToolTip(i, tooltip)

    def restore_default_columns(self):
        self._set_header_labels(update_column_count=False)

        header = self.header()
        header.setStretchLastSection(True)
        header.setDefaultAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter)
        header.setDefaultSectionSize(self.columns.default_width)

        for i, c in enumerate(self.columns):
            header.show_column(i, c.is_default)
            if c.width is not None:
                header.resizeSection(i, c.width)
            if c.resizeable:
                header.setSectionResizeMode(i, QtWidgets.QHeaderView.ResizeMode.Interactive)
            else:
                header.setSectionResizeMode(i, QtWidgets.QHeaderView.ResizeMode.Fixed)

        self.sortByColumn(-1, QtCore.Qt.SortOrder.AscendingOrder)

    def _refresh_header_labels(self):
        """Refresh header labels (and count) based on current columns."""
        self._set_header_labels(update_column_count=True)
        # Sync visible columns state in the header to ensure context menu checkboxes
        # reflect the actual visibility state, especially for newly added columns
        header = self.header()
        header.sync_visible_columns()
        # Restore fixed size for non-resizeable columns, e.g. after being
        # stretched by stretchLastSection when they were the last column.
        for i, c in enumerate(self.columns):
            if not c.resizeable and c.width is not None:
                header.resizeSection(i, c.width)

    def _refresh_all_items_data(self):
        """Refresh data for all items in the tree view."""

        def refresh_item(item):
            """Recursively refresh item and all its children."""
            if hasattr(item, 'update_colums_text'):
                try:
                    # Re-apply the item's current foreground/background colors
                    # while refreshing. Passing no colors leaves setBackground
                    # untouched, so a newly added column keeps Qt's default
                    # (opaque white) brush while the rest of the row carries the
                    # match-similarity tint, leaving a solid white band until
                    # reload (PICARD-3510). Items that tint expose _item_colors();
                    # the others (clusters, albums) just refresh their text.
                    if hasattr(item, '_item_colors'):
                        color, bgcolor = item._item_colors()
                        item.update_colums_text(color=color, bgcolor=bgcolor)
                    else:
                        item.update_colums_text()
                except (AttributeError, TypeError, ValueError, KeyError, NotImplementedError) as exc:
                    # Log but don't fail the entire refresh operation
                    log.debug("Failed to refresh item %r: %r", type(item).__name__, exc)
            for i in range(item.childCount()):
                refresh_item(item.child(i))

        # Refresh all top-level items
        for i in range(self.topLevelItemCount()):
            refresh_item(self.topLevelItem(i))

    def _on_header_updated(self):
        """Handle global header update events and refresh if applicable."""
        recognized = set(get_recognized_view_columns().values())
        if self.columns not in recognized:
            return
        # Invalidate provider and item sort caches to avoid incompatible keys
        self._invalidate_view_caches()
        self._refresh_header_labels()
        self._refresh_all_items_data()
        # Trigger resort on current column if sorting is enabled
        if self.isSortingEnabled():
            current = self.sortColumn()
            if current >= 0:
                self.sortByColumn(current, self.header().sortIndicatorOrder())

    def _init_header(self):
        # Load any persisted user-defined custom columns before header setup
        from picard.ui.itemviews.custom_columns.storage import load_persisted_columns_once

        load_persisted_columns_once()

        header = ConfigurableColumnsHeader(self.columns, parent=self)
        self.setHeader(header)

        # Set up delegates for delegate columns
        delegate_instances = {}
        for i, column in enumerate(self.columns):
            if isinstance(column, DelegateColumn):
                delegate_class = column.delegate_class
                if delegate_class not in delegate_instances:
                    delegate_instances[delegate_class] = delegate_class(self)
                self.setItemDelegateForColumn(i, delegate_instances[delegate_class])

        self.restore_default_columns()
        self.restore_state()

    def _invalidate_view_caches(self):
        """Clear provider caches and per-item sort keys for this view."""
        # Invalidate provider caches for custom columns in this view
        from picard.ui.itemviews.custom_columns import CustomColumn  # local import to avoid cycles

        for col in self.columns:
            if isinstance(col, CustomColumn):
                col.invalidate_cache()

        # Clear cached sort keys on all items
        def _clear_item_sort_cache(item):
            if hasattr(item, "_sortkeys") and isinstance(item._sortkeys, dict):
                item._sortkeys.clear()
            for i in range(item.childCount()):
                _clear_item_sort_cache(item.child(i))

        for i in range(self.topLevelItemCount()):
            _clear_item_sort_cache(self.topLevelItem(i))

    def supportedDropActions(self):
        return QtCore.Qt.DropAction.CopyAction | QtCore.Qt.DropAction.MoveAction

    def mimeTypes(self):
        """List of MIME types accepted by this view."""
        return ['text/uri-list', 'application/picard.album-list']

    def dragEnterEvent(self, event):
        super().dragEnterEvent(event)
        self._handle_external_drag(event)

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)
        self._handle_external_drag(event)

    def _handle_external_drag(self, event):
        if event.isAccepted() and (not event.source() or event.mimeData().hasUrls()):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()

    def startDrag(self, supportedActions):
        """Start drag, *without* using pixmap."""
        items = self.selectedItems()
        if items:
            drag = QtGui.QDrag(self)
            drag.setMimeData(self.mimeData(items))
            # Render the dragged element as drag representation
            item = self.currentItem()
            rectangle = self.visualItemRect(item)
            pixmap = QtGui.QPixmap(rectangle.width(), rectangle.height())
            self.viewport().render(pixmap, QtCore.QPoint(), QtGui.QRegion(rectangle))
            drag.setPixmap(pixmap)
            drag.exec(QtCore.Qt.DropAction.MoveAction)

    def mimeData(self, items):
        """Return MIME data for specified items."""
        album_ids = []
        files = []
        url = QtCore.QUrl.fromLocalFile
        for item in items:
            obj = item.obj
            if isinstance(obj, Album):
                album_ids.append(obj.id)
            elif obj.iterfiles:
                files.extend([url(f.filename) for f in obj.iterfiles()])
        mimeData = QtCore.QMimeData()
        mimeData.setData('application/picard.album-list', '\n'.join(album_ids).encode())
        if files:
            mimeData.setUrls(files)
        return mimeData

    def scrollTo(self, index, scrolltype=QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible):
        # QTreeView.scrollTo resets the horizontal scroll position to 0.
        # Reimplemented to maintain current horizontal scroll position.
        hscrollbar = self.horizontalScrollBar()
        xpos = hscrollbar.value()
        super().scrollTo(index, scrolltype)
        hscrollbar.setValue(xpos)

    @staticmethod
    def drop_urls(urls, target, move_to_multi_tracks=True):
        files = []
        new_paths = []
        tagger = tagger_instance()
        for url in urls:
            log.debug("Dropped the URL: %r", url.toString(QtCore.QUrl.UrlFormattingOption.RemoveUserInfo))
            if url.scheme() == 'file' or not url.scheme():
                filename = normpath(url.toLocalFile().rstrip('\0'))
                file = tagger.files.get(filename)
                if file:
                    files.append(file)
                else:
                    new_paths.append(filename)
            elif url.scheme() in {'http', 'https'}:
                file_lookup = tagger.get_file_lookup()
                file_lookup.mbid_lookup(url.path(), browser_fallback=False)
        if files:
            tagger.move_files(files, target, move_to_multi_tracks)
        if new_paths:
            tagger.add_paths(new_paths, target=target)

    def dropEvent(self, event):
        if event.proposedAction() == QtCore.Qt.DropAction.IgnoreAction:
            event.acceptProposedAction()
            return
        # Dropping with Alt key pressed forces all dropped files being
        # assigned to the same track.
        if event.modifiers() == QtCore.Qt.KeyboardModifier.AltModifier:
            self._move_to_multi_tracks = False
        QtWidgets.QTreeView.dropEvent(self, event)
        # The parent dropEvent implementation automatically accepts the proposed
        # action. Override this, for external drops we never support move (which
        # can result in file deletion, e.g. on Windows).
        if event.isAccepted() and (not event.source() or event.mimeData().hasUrls()):
            event.setDropAction(QtCore.Qt.DropAction.CopyAction)
            event.accept()
        if event.isAccepted() and event.source() and event.source() is not self:
            self.window.tutorial.show('drag_drop')

    def dropMimeData(self, parent, index, data, action):
        target = None
        if parent:
            if index == parent.childCount():
                item = parent
            else:
                item = parent.child(index)
            if item is not None:
                target = item.obj
        if target is None:
            target = self.default_drop_target
        log.debug("Drop target = %r", target)
        handled = False
        # text/uri-list
        urls = data.urls()
        if urls:
            # Use QTimer.singleShot to run expensive processing outside of the drop handler.
            QtCore.QTimer.singleShot(0, partial(self.drop_urls, urls, target, self._move_to_multi_tracks))
            handled = True
        # application/picard.album-list
        albums = data.data('application/picard.album-list')
        if albums:
            album_ids = bytes(albums).decode().split("\n")
            log.debug("Dropped albums = %r", album_ids)
            files = iter_files_from_objects(self.tagger.load_album(id) for id in album_ids)
            # Use QTimer.singleShot to run expensive processing outside of the drop handler.
            move_files = partial(self.tagger.move_files, list(files), target)
            QtCore.QTimer.singleShot(0, move_files)
            handled = True
        self._move_to_multi_tracks = True  # Reset for next drop
        return handled

    def activate_item(self, index):
        obj = self.itemFromIndex(index).obj
        # Double-clicking albums or clusters should expand them. The album info can be
        # viewed by using the toolbar button.
        if isinstance(obj, (Album, Cluster)):
            return
        action = FileDoubleClickAction(get_config().setting['file_double_click_action'])
        has_files = isinstance(obj, File) or (isinstance(obj, Track) and obj.files)
        if action == FileDoubleClickAction.INTERNAL_PLAYER and has_files and self.window.player:
            self.window.play()
        elif action == FileDoubleClickAction.EXTERNAL_PLAYER and has_files:
            self.window.play_file_external()
        elif obj.can_view_info:
            self.window.view_info()

    def add_cluster(self, cluster, parent_item=None):
        if parent_item is None:
            parent_item = self.clusters
        # Avoid circular import: ui.itemviews.__init__ imports basetreeview
        from picard.ui.itemviews import ClusterItem

        cluster_item = ClusterItem(
            cluster, sortable=not cluster.special, filterable=not cluster.hide_if_empty, parent=parent_item
        )
        if cluster.hide_if_empty and not cluster.files:
            cluster_item.update()
            cluster_item.setHidden(True)
        else:
            cluster_item.add_files(cluster.files)

    def moveCursor(self, action, modifiers):
        if action in {
            QtWidgets.QAbstractItemView.CursorAction.MoveUp,
            QtWidgets.QAbstractItemView.CursorAction.MoveDown,
        }:
            item = self.currentItem()
            if item and not item.isSelected():
                self.setCurrentItem(item)
        return QtWidgets.QTreeWidget.moveCursor(self, action, modifiers)

    @property
    def default_drop_target(self):
        return None

    def setup_filter_box(self):
        self.filter_box = create_filter_for_tree_view(self)
        self.filter_box.filterChanged.connect(self.filter_items)

        self.filter_box.hide()  # Hide the filter box initially

        return self.filter_box

    def filter_items(self, text, filters, status_filters):
        # When text or filters is empty, show all items, unless any status filter is False
        if (not text.strip() or not filters) and status_filters.all_active():
            self._restore_all_items()
            return

        BaseTreeView._filter_tree_items(self.invisibleRootItem(), text, filters, status_filters)

    @staticmethod
    def _filter_tree_items(parent, text, filters, status_filters):
        text = text.lower()
        has_text_filter = bool(text.strip() and filters)
        match_found = False

        for i in range(parent.childCount()):
            child = parent.child(i)
            text_filters_match = False

            if hasattr(child, 'obj'):
                obj = child.obj
                matches_status_filter = BaseTreeView._matches_status_filters(obj, status_filters)
            else:
                matches_status_filter = True

            if matches_status_filter:
                if has_text_filter:
                    text_filters_match = BaseTreeView._match_text_filters(child, text, filters)
                else:
                    text_filters_match = True
                    BaseTreeView._set_item_tooltip(child, '')
                    if child.childCount() > 0:
                        BaseTreeView._restore_tree_items(child)
            else:
                BaseTreeView._set_item_tooltip(child, '')

            # Hide/show based on match
            if child.filterable:
                child.setHidden(not text_filters_match)
            match_found |= text_filters_match

        return match_found

    @staticmethod
    def _match_text_filters(child, text, filters) -> bool:
        if not hasattr(child, 'obj'):
            return False

        obj = child.obj
        matched_filters = set()
        child_match = False
        child_tags = False

        for matcher in [BaseTreeView._matches_file_properties, BaseTreeView._matches_metadata]:
            has_tags, matches = matcher(obj, text, filters)
            child_tags |= has_tags
            if matches:
                child_match = True
                matched_filters = matched_filters.union(matches)

        if child.childCount() > 0:
            # Only the top level Album modified/complete state needs to be
            # checked; children are matched with status filtering disabled.
            child_match |= BaseTreeView._filter_tree_items(child, text, filters, StatusFilters())

        if not child_match and not child_tags:
            child_match = True

        if child_match and child.filterable:
            BaseTreeView._set_item_tooltip(
                item=child,
                text=(
                    _('Matches on: %s') % ', '.join(sorted([ALL_TAGS.display_name(x) for x in matched_filters]))
                    if matched_filters
                    else _('No tags found for selected filters.')
                ),
            )
        return child_match

    @staticmethod
    def _matches_status_filters(obj, status_filters: StatusFilters) -> bool:
        if not isinstance(obj, Album):
            return True

        is_modified = obj.is_modified()
        is_complete = obj.is_complete()
        if not status_filters.modified and is_modified:
            return False
        if not status_filters.unmodified and not is_modified:
            return False
        if not status_filters.complete and is_complete:
            return False
        if not status_filters.incomplete and not is_complete:
            return False
        return True

    @staticmethod
    def _matches_file_properties(obj, text: str, filters: set):
        matches: set[str] = set()
        has_tags = False
        if not filters.intersection(FILE_FILTERS):  # No file filters to check
            return has_tags, matches
        if hasattr(obj, 'iterfiles'):
            has_tags = True
            for file_ in obj.iterfiles():
                if "~filename" in filters and text in file_.base_filename.lower():
                    matches.add('~filename')
                if "~filepath" in filters and text in file_.filename.lower():
                    matches.add('~filepath')

        return has_tags, matches

    @staticmethod
    def _matches_metadata(obj, text: str, filters: set):
        matches: set[str] = set()
        has_tags = False
        test_filters = filters - FILE_FILTERS
        if not test_filters:  # No metadata filters to check
            return has_tags, matches

        if hasattr(obj, 'metadata'):
            for tag, values in obj.metadata.rawitems():
                tag = tag.lower()
                if tag not in test_filters:
                    continue
                has_tags = True
                if isinstance(values, list):
                    for value in values:
                        if text in str(value).lower():
                            matches.add(tag)
                elif text in str(values).lower():
                    matches.add(tag)

        return has_tags, matches

    @staticmethod
    def _set_item_tooltip(item: QtWidgets.QTreeWidgetItem, text: str):
        for i in range(item.columnCount()):
            item.setToolTip(i, text)

    def _restore_all_items(self):
        """Show all items in the tree."""
        BaseTreeView._restore_tree_items(self.invisibleRootItem())

    @staticmethod
    def _restore_tree_items(parent):
        """Recursively show all items."""
        for i in range(parent.childCount()):
            child = parent.child(i)
            if child.filterable:
                child.setHidden(False)
            BaseTreeView._set_item_tooltip(child, '')
            if child.childCount() > 0:
                BaseTreeView._restore_tree_items(child)
