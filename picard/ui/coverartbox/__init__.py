# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2007, 2011 Lukáš Lalinský
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2009, 2018-2026 Philipp Wolfer
# Copyright (C) 2011-2013 Michael Wiencek
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2012-2014 Wieland Hoffmann
# Copyright (C) 2013-2014, 2017-2026 Laurent Monin
# Copyright (C) 2014 Francois Ferrand
# Copyright (C) 2015 Sophist-UK
# Copyright (C) 2016 Ville Skyttä
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Paul Roub
# Copyright (C) 2017-2019 Antonio Larrosa
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2021 Louis Sautier
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024 ShubhamBhut
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2026 Bryan Roessler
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


from collections.abc import Sequence
from functools import partial
from html import escape
import os
import re
from typing import NamedTuple

from PyQt6 import (
    QtCore,
    QtGui,
    QtNetwork,
    QtWidgets,
)

from picard import (
    log,
    tagger_instance,
)
from picard.album import Album
from picard.cluster import (
    Cluster,
    TempItemList,
)
from picard.config import get_config
from picard.coverart.image import (
    CoverArtImage,
    CoverArtImageError,
)
from picard.coverart.setters import (
    CoverArtSetter,
    CoverArtSetterMode,
)
from picard.file import File
from picard.i18n import (
    N_,
    gettext as _,
)
from picard.metadata import Metadata
from picard.track import Track
from picard.util import (
    bytes2human,
    imageinfo,
    normpath,
    resolve_fs_path,
)
from picard.util.lrucache import LRUCache

from .coverartthumbnail import CoverArtThumbnail
from .imageurldialog import ImageURLDialog

from picard.ui.util import (
    FileDialog,
    context_menu_global_pos,
    strikethrough_removal_text,
)


HTML_IMG_SRC_REGEX = re.compile(r'<img .*?src="(.*?)"', re.UNICODE)


class _RemoteImageTarget(NamedTuple):
    items: list
    mode: CoverArtSetterMode


class CoverArtBox(QtWidgets.QGroupBox):
    # Settings that affect whether cover art removal is predicted.
    _REMOVAL_SETTINGS = frozenset(
        (
            'remove_images_from_tags',
            'save_images_to_files',
            'save_images_to_tags',
        )
    )

    def __init__(self, parent=None):
        super().__init__("", parent=parent)
        self.layout = QtWidgets.QVBoxLayout()
        self.layout.setSpacing(6)
        self.tagger = tagger_instance()
        # Kills off any borders
        self.setStyleSheet('''QGroupBox{background-color:none;border:1px;}''')
        self.setFlat(True)
        self.item = None
        self._removal_predicted = False
        # Set when update_metadata() is skipped because the box is hidden, so
        # the (potentially expensive) refresh is performed once the box is
        # shown again instead of repeatedly while hidden (e.g. during a batch
        # save with the cover-art panel collapsed).
        self._pending_metadata_update = False
        # Snapshot of the last image known to be exported to an external file,
        # kept so the box can still show it once remove_images_from_tags has
        # cleared it from orig_metadata.images (see update_metadata).
        self._exported_images = None
        self.pixmap_cache = LRUCache(40)
        self.cover_art_label = QtWidgets.QLabel('')
        self.cover_art_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.cover_art_label.setWordWrap(True)
        self.cover_art = CoverArtThumbnail(drops=True, pixmap_cache=self.pixmap_cache, parent=self)
        self.cover_art.image_dropped.connect(self.fetch_remote_image)
        self.cover_art_info_label = QtWidgets.QLabel('')
        self.cover_art_info_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.cover_art_info_label.setWordWrap(True)
        spacerItem = QtWidgets.QSpacerItem(
            40, 20, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Expanding
        )
        self.orig_cover_art_label = QtWidgets.QLabel('')
        self.orig_cover_art = CoverArtThumbnail(drops=False, pixmap_cache=self.pixmap_cache, parent=self)
        self.orig_cover_art_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignHCenter)
        self.orig_cover_art_label.setWordWrap(True)
        self.orig_cover_art_info_label = QtWidgets.QLabel('')
        self.orig_cover_art_info_label.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignHCenter
        )
        self.orig_cover_art_info_label.setWordWrap(True)
        self.show_details_button = QtWidgets.QPushButton(_('Show more details'), self)
        self.show_details_shortcut = QtGui.QShortcut(
            QtGui.QKeySequence(_("Ctrl+Shift+I")), self, self.show_cover_art_info
        )
        self.layout.addWidget(self.cover_art_label)
        self.layout.addWidget(self.cover_art)
        self.layout.addWidget(self.cover_art_info_label)
        self.layout.addWidget(self.orig_cover_art_label)
        self.layout.addWidget(self.orig_cover_art)
        self.layout.addWidget(self.orig_cover_art_info_label)
        self.layout.addWidget(self.show_details_button)
        self.layout.addSpacerItem(spacerItem)
        self.setLayout(self.layout)
        self.orig_cover_art.setHidden(True)
        self.show_details_button.setHidden(True)
        self.show_details_button.clicked.connect(self.show_cover_art_info)
        config = get_config()
        config.setting.setting_changed.connect(self._on_setting_changed)

    def _on_setting_changed(self, name, old_value, new_value):
        if name in self._REMOVAL_SETTINGS:
            self.update_metadata()

    def show_cover_art_info(self):
        self.tagger.window.view_info(default_tab=1, item=self.item)

    def update_display(self, force=False):
        if self.isHidden():
            if not force:
                # If the Cover art box is hidden and selection is updated
                # we should not update the display of child widgets
                return
            else:
                # Coverart box display was toggled.
                # Update the pixmaps and display them
                self.cover_art.show()
                self.orig_cover_art.show()

        # We want to show the 2 coverarts only if they are different
        # and orig_cover_art data is set and not the default cd shadow.
        # When removal is predicted, the original tagged image and the
        # exported copy are shown separately even if they are identical, so
        # the artwork being kept as a file remains visible and unmarked.
        data_missing = self.orig_cover_art.data is None or self.cover_art.data is None
        # __eq__ requires both data to be set, so only compare when present
        same_data = not data_missing and self.cover_art == self.orig_cover_art
        removal_predicted = self._removal_predicted
        # cover_art has no live source of its own anymore (nothing left in
        # metadata or orig_metadata), it's showing the exported snapshot instead.
        showing_exported_only = (
            self.orig_cover_art.data is None and self.cover_art.data is not None and self._exported_images
        )
        if data_missing or (same_data and not removal_predicted):
            self.show_details_button.setVisible(bool(self.item and self.item.can_view_info))
            self.orig_cover_art.setVisible(False)
            self.orig_cover_art_label.setText('')
            self.orig_cover_art_info_label.setVisible(False)
            # No header above cover art when only one
            self.cover_art_label.setText(_('Saved to File') if showing_exported_only else '')
        else:
            # The details dialog only works for a single viewable item; for a
            # multi-object selection (a temporary aggregate) can_view_info is
            # False and the button would do nothing (PICARD-3461).
            self.show_details_button.setVisible(bool(self.item and self.item.can_view_info))
            self.orig_cover_art.setVisible(True)
            # Show headers above when both are visible
            if same_data and removal_predicted:
                self.cover_art_label.setText(_('Saved to File'))
            else:
                self.cover_art_label.setText(_('New Cover Art'))
            self.orig_cover_art_label.setText(_('Original Cover Art'))
            self.orig_cover_art_info_label.setVisible(True)

        # Update labels and tooltips with image details (only first image)
        # Tooltips must always show details regardless of preference
        tooltip_cover_lines = self._first_image_info_lines(self.cover_art.related_images)
        tooltip_orig_lines = self._first_image_info_lines(self.orig_cover_art.related_images)

        cover_marked = self.cover_art.marked_for_removal
        orig_marked = self.orig_cover_art.marked_for_removal
        removal_notice = _("This cover art will be removed from tags when saved")
        if cover_marked:
            tooltip_cover_lines = [removal_notice, *tooltip_cover_lines]
        if orig_marked:
            tooltip_orig_lines = [removal_notice, *tooltip_orig_lines]

        # Labels can be toggled by preference for vertical space
        # Default is False per option definition
        config = get_config()
        show_details = config.setting['show_cover_art_details']
        if show_details:
            cover_text_lines = self._first_image_info_lines(self.cover_art.related_images, respect_preferences=True)
            orig_text_lines = self._first_image_info_lines(self.orig_cover_art.related_images, respect_preferences=True)
        else:
            cover_text_lines = []
            orig_text_lines = []

        self.cover_art_info_label.setText(self._format_info_text(cover_text_lines, marked_for_removal=cover_marked))
        self.orig_cover_art_info_label.setText(self._format_info_text(orig_text_lines, marked_for_removal=orig_marked))
        self.cover_art_info_label.setVisible(bool(cover_text_lines))
        self.orig_cover_art_info_label.setVisible(bool(orig_text_lines) and self.orig_cover_art.isVisible())

        self.cover_art.setToolTip("<br/>".join(tooltip_cover_lines))
        self.orig_cover_art.setToolTip("<br/>".join(tooltip_orig_lines))

    def set_item(self, item):
        if not item.can_show_coverart:
            # The selection cannot show cover art (e.g. an empty cluster list).
            # Clear the box and drop the reference to any previous item, so the
            # details button is hidden and does not act on a stale selection.
            self._release_current_item()
            self.cover_art.set_metadata(None)
            self.orig_cover_art.set_metadata(None)
            self.cover_art.set_marked_for_removal(False)
            self.orig_cover_art.set_marked_for_removal(False)
            self._removal_predicted = False
            self._exported_images = None
            self.update_display()
            return

        if self.item is not item:
            self._exported_images = None
        self._release_current_item()
        self.item = item
        if hasattr(self.item, 'metadata_images_changed'):
            self.item.metadata_images_changed.connect(self.update_metadata)
        self.update_metadata()

    def _release_current_item(self):
        """Disconnect our slot from the current item and free it if it is a
        temporary aggregate, so it can be garbage collected.

        Only the box's own ``metadata_images_changed`` connection is dropped;
        the item keeps any other connections (e.g. a real album/cluster's own
        wiring to its children).
        """
        if self.item and hasattr(self.item, 'metadata_images_changed'):
            self.item.metadata_images_changed.disconnect(self.update_metadata)
        if isinstance(self.item, TempItemList):
            self.item.clear()
        self.item = None

    def update_metadata(self):
        if not self.item:
            return

        # When the cover-art box is not visible (e.g. the metadata view is
        # collapsed), skip the expensive removal prediction and thumbnail
        # refresh; defer it until the box is shown again. This avoids repeated
        # work while hidden, notably during a batch save.
        if not self.isVisible():
            self._pending_metadata_update = True
            return
        self._pending_metadata_update = False

        metadata = self.item.metadata
        orig_metadata = None
        if hasattr(self.item, 'orig_metadata'):
            orig_metadata = self.item.orig_metadata

        if metadata and metadata.images:
            self.cover_art.set_metadata(metadata)
            self._exported_images = None
        elif orig_metadata and orig_metadata.images:
            self.cover_art.set_metadata(orig_metadata)
        elif self._exported_images:
            # remove_images_from_tags already cleared orig_metadata.images, but
            # the image itself was kept as an external file (see ImageList);
            # nothing in the current metadata references it anymore, so fall
            # back to the snapshot taken below before it was cleared.
            self.cover_art.set_metadata(Metadata(images=self._exported_images))
        else:
            self.cover_art.set_metadata(orig_metadata)
        self.orig_cover_art.set_metadata(orig_metadata)

        # Predict whether saving will strip cover art already embedded in tags,
        # using the same rules the format save code applies (see ImageList).
        # Only show the removal indicator for items in the right pane (matched
        # to an album/track). Files still in a cluster (left pane) haven't been
        # matched yet, so the warning would be premature.
        is_unmatched = isinstance(getattr(self.item, 'parent_item', None), Cluster)
        self._removal_predicted = bool(
            not is_unmatched
            and metadata
            and orig_metadata
            and orig_metadata.images
            and not get_config().setting['save_images_to_tags']
            and metadata.images.should_remove_images_from_tags(previous_images=orig_metadata.images)
            and not list(metadata.images.to_be_saved_to_tags(previous_images=orig_metadata.images))
        )
        if self._removal_predicted:
            self.orig_cover_art.set_marked_for_removal(True)
            # The exported copy is shown as its own unmarked panel (see
            # update_display), so only the original needs the overlay.
            self.cover_art.set_marked_for_removal(False)
            # Snapshot what will be exported before the next save clears
            # orig_metadata.images, so it stays visible afterwards.
            self._exported_images = orig_metadata.images.copy()
        else:
            self.cover_art.set_marked_for_removal(False)
            self.orig_cover_art.set_marked_for_removal(False)
        self.update_display()

    @staticmethod
    def _format_info_text(lines: list[str], *, marked_for_removal: bool = False) -> str:
        """Join info lines, styled as struck-through red when marked for removal."""
        if not lines:
            return ""
        if marked_for_removal:
            return strikethrough_removal_text("<br/>".join(escape(line) for line in lines))
        return "\n".join(lines)

    @staticmethod
    def _first_image_info_lines(
        images: Sequence[CoverArtImage] | None,
        *,
        respect_preferences: bool = False,
    ) -> list[str]:
        """Build multi-line info for the first image only.

        Order:
        - type
        - size (decimal and binary)
        - dimensions (W x H)
        - MIME type

        If respect_preferences is True, the visibility of each line is
        controlled by the corresponding settings.
        """
        if not images:
            return []
        image = images[0]

        # Resolve preference flags once when needed
        if respect_preferences:
            config = get_config()
            show_type = config.setting['show_cover_art_details_type']
            show_size = config.setting['show_cover_art_details_filesize']
            show_dims = config.setting['show_cover_art_details_dimensions']
            show_mime = config.setting['show_cover_art_details_mimetype']
        else:
            # Do not respect preferences (i.e. show all lines for tooltip)
            show_type = show_size = show_dims = show_mime = True

        result_lines: list[str] = []

        # Type
        if show_type:
            try:
                type_text = image.types_as_string()
            except (AttributeError, TypeError):
                type_text = '-'
            result_lines.append(type_text)

        # Size
        if show_size:
            try:
                size_dec = bytes2human.decimal(image.datalength)
                size_bin = bytes2human.binary(image.datalength)
                result_lines.append(f"{size_dec} ({size_bin})")
            except (AttributeError, TypeError, ValueError):
                pass

        # Dimensions
        if show_dims and getattr(image, 'width', None) and getattr(image, 'height', None):
            result_lines.append(f"{image.width} x {image.height}")

        # MIME type
        if show_mime:
            mime_part = getattr(image, 'mimetype', '') or ''
            if mime_part:
                result_lines.append(mime_part)

        return result_lines

    def _is_item_active(self, item):
        if isinstance(item, File):
            return item.state != File.State.REMOVED
        if isinstance(item, Album):
            return self.tagger.albums.get(item.id) is item
        if isinstance(item, Track):
            album = item.album
            return album is not None and self.tagger.albums.get(album.id) is album and item in album.tracks
        if isinstance(item, Cluster):
            # Check has_related_album so a garbage-collected album's dead weakref does not fall through to item.special.
            if item.has_related_album:
                album = item.album
                return album is not None and self.tagger.albums.get(album.id) is album
            return item.special or item in self.tagger.clusters
        return True

    def _active_items(self, items):
        return [item for item in items if self._is_item_active(item)]

    def fetch_remote_image(self, url, fallback_data=None):
        if self.item is None:
            return
        # The selection can change during the download, which also empties a TempItemList
        items = list(self.item.items) if isinstance(self.item, TempItemList) else [self.item]
        items = self._active_items(items)
        if not items:
            return
        config = get_config()
        mode = (
            CoverArtSetterMode.REPLACE
            if config.setting['load_image_behavior'] == 'replace'
            else CoverArtSetterMode.APPEND
        )
        if url.scheme() in {'http', 'https'}:
            self.tagger.window.set_statusbar_message(N_('Downloading cover art…'), timeout=5000)
        self._fetch_remote_image(url, _RemoteImageTarget(items, mode), fallback_data=fallback_data)

    def _fetch_remote_image(self, url, target, fallback_data=None):
        if url.scheme() in {'http', 'https'}:
            self.tagger.webservice.download_url(
                url=url,
                handler=partial(self.on_remote_image_fetched, url, target, fallback_data=fallback_data),
                priority=True,
                important=True,
            )
            return

        if url.scheme() == 'file':
            path = resolve_fs_path(normpath(url.toLocalFile().rstrip("\0")))
            if path and os.path.exists(path):
                with open(path, 'rb') as f:
                    data = f.read()
                if self.load_remote_image(url, target, data):
                    return

        if fallback_data:
            self.load_remote_image(url, target, fallback_data)

    def on_remote_image_fetched(self, url, target, data, reply, error, fallback_data=None):
        items = self._active_items(target.items)
        if not items:
            return
        target = _RemoteImageTarget(items, target.mode)

        if error:
            log.error("Failed loading remote image from %s: %s", url, reply.errorString())
            if fallback_data:
                self._load_fallback_data(url, target, fallback_data)
            return

        data = bytes(data)
        mime = reply.header(QtNetwork.QNetworkRequest.KnownHeaders.ContentTypeHeader) or ''
        # Some sites return a mime type with encoding like "image/jpeg; charset=UTF-8"
        mime = mime.split(';')[0]
        url_query = QtCore.QUrlQuery(url.query())
        log.debug('Fetched remote image with MIME-Type %s from %s', mime, url.toString())
        # If mime indicates only binary data we can try to guess the real mime type
        if (
            mime in {'application/octet-stream', 'binary/data'}
            or mime.startswith('image/')
            or imageinfo.supports_mime_type(mime)
        ):
            try:
                self._try_load_remote_image(url, target, data)
                return
            except CoverArtImageError:
                pass
        if url_query.hasQueryItem("imgurl"):
            # This may be a google images result, try to get the URL which is encoded in the query
            url = QtCore.QUrl(url_query.queryItemValue("imgurl", QtCore.QUrl.ComponentFormattingOption.FullyDecoded))
            log.debug('Possible Google images result, trying to fetch imgurl=%s', url.toString())
            self._fetch_remote_image(url, target, fallback_data=fallback_data)
        elif url_query.hasQueryItem("mediaurl"):
            # Bing uses mediaurl
            url = QtCore.QUrl(url_query.queryItemValue("mediaurl", QtCore.QUrl.ComponentFormattingOption.FullyDecoded))
            log.debug('Possible Bing images result, trying to fetch imgurl=%s', url.toString())
            self._fetch_remote_image(url, target, fallback_data=fallback_data)
        else:
            log.warning("Can't load remote image with MIME-Type %s", mime)
            if fallback_data:
                self._load_fallback_data(url, target, fallback_data)

    def _load_fallback_data(self, url, target, data):
        try:
            log.debug("Trying to load image from dropped data")
            self._try_load_remote_image(url, target, data)
            return
        except CoverArtImageError as e:
            log.debug("Unable to identify dropped data format: %s", e)

        # Try getting image out of HTML (e.g. for Google image search detail view)
        try:
            html = data.decode()
        except UnicodeDecodeError as e:
            log.warning("Unable to decode dropped data format: %s", e)
            return

        match_ = re.search(HTML_IMG_SRC_REGEX, html)
        if match_:
            url = QtCore.QUrl(match_.group(1))
            log.debug("Trying URL parsed from HTML: %s", url.toString())
            self._fetch_remote_image(url, target)

    def load_remote_image(self, url, target, data):
        """Load image data into active target items; return True if handled (including when none remain)."""
        try:
            self._try_load_remote_image(url, target, data)
            return True
        except CoverArtImageError as e:
            log.warning("Can't load image: %s", e)
            return False

    def _try_load_remote_image(self, url, target, data):
        items = self._active_items(target.items)
        if not items:
            return None

        coverartimage = CoverArtImage(url=url.toString(), types=['front'], data=data)

        item = items[0] if len(items) == 1 else TempItemList(items=items)
        setter = CoverArtSetter(target.mode, coverartimage, item)
        try:
            setter.set_coverart()
        finally:
            if isinstance(item, TempItemList):
                item.clear()

        return coverartimage

    def _item_directory(self):
        """Directory of the first file of the current item, or '' if there is none."""
        file = next(iter(self.item.iterfiles()), None) if self.item is not None else None
        directory = os.path.dirname(file.filename) if file is not None else ''
        return directory if os.path.isdir(directory) else ''

    def choose_local_file(self):
        # An empty directory makes the dialog fall back to the last used one
        file_chooser = FileDialog(parent=self, directory=self._item_directory(), history_key='cover_art_file')
        file_chooser.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFiles)
        extensions = ['*' + ext for ext in imageinfo.get_supported_extensions()]
        extensions.sort()
        file_chooser.setNameFilters(
            [
                _("All supported image formats") + " (" + " ".join(extensions) + ")",
                _("All files") + " (*)",
            ]
        )
        if file_chooser.exec():
            file_urls = file_chooser.selectedUrls()
            for url in file_urls:
                self.fetch_remote_image(url)

    def choose_image_from_url(self):
        url, ok = ImageURLDialog.display(parent=self)
        if ok:
            self.fetch_remote_image(url)

    def set_load_image_behavior(self, behavior):
        config = get_config()
        config.setting['load_image_behavior'] = behavior

    def keep_original_images(self):
        if not self.item:
            return

        self.item.keep_original_images()
        # Repaint only now, when the images of the parent items are updated as well
        if isinstance(self.item, Album):
            # Repaints all tracks at once, file by file would also repaint the album each time
            self.item.update(update_selection=False)
            files = self.item.unmatched_files.iterfiles()
        else:
            files = self.item.iterfiles()
        for file in files:
            file.update_item(update_selection=False)
        self.cover_art.set_metadata(self.item.metadata)
        self.show()

    def showEvent(self, a0):
        super().showEvent(a0)
        # Perform any refresh that was deferred while the box was hidden.
        if self._pending_metadata_update:
            self.update_metadata()

    def _other_images_changed(self):
        if not self.item:
            return False
        # Both lists must be non-empty: empty orig_metadata.images has nothing
        # to restore, and empty metadata.images does not mark a file changed
        # for images (File.update()) and leaves existing embedded art unchanged
        # on save by default (unless clearing tags without preserving images or
        # removing images to external files).
        return any(
            not file.is_saved()
            and file.metadata.images
            and file.orig_metadata.images
            and file.metadata.images != file.orig_metadata.images
            for file in self.item.iterfiles()
        )

    def contextMenuEvent(self, event):
        menu = QtWidgets.QMenu(self)
        if self.show_details_button.isVisible():
            name = _("Show &more details…")
            show_more_details_action = QtGui.QAction(name, parent=menu)
            show_more_details_action.triggered.connect(self.show_cover_art_info)
            menu.addAction(show_more_details_action)

        # The thumbnails only show the front images, other images can differ as well
        if self.orig_cover_art.isVisible() or self._other_images_changed():
            name = _("Keep original cover art")
            use_orig_value_action = QtGui.QAction(name, parent=menu)
            use_orig_value_action.triggered.connect(self.keep_original_images)
            menu.addAction(use_orig_value_action)

        if self.item and self.item.can_show_coverart:
            name = _("Choose local file…")
            choose_local_file_action = QtGui.QAction(name, parent=menu)
            choose_local_file_action.triggered.connect(self.choose_local_file)
            menu.addAction(choose_local_file_action)
            name = _("Add from URL…")
            choose_image_from_url_action = QtGui.QAction(name, parent=menu)
            choose_image_from_url_action.triggered.connect(self.choose_image_from_url)
            menu.addAction(choose_image_from_url_action)

        if not menu.isEmpty():
            menu.addSeparator()

        load_image_behavior_group = QtGui.QActionGroup(menu)
        action = QtGui.QAction(_("Replace front cover art"), parent=load_image_behavior_group)
        action.setCheckable(True)
        action.triggered.connect(partial(self.set_load_image_behavior, behavior='replace'))
        config = get_config()
        if config.setting['load_image_behavior'] == 'replace':
            action.setChecked(True)
        menu.addAction(action)

        action = QtGui.QAction(_("Append front cover art"), parent=load_image_behavior_group)
        action.setCheckable(True)
        action.triggered.connect(partial(self.set_load_image_behavior, behavior='append'))
        if config.setting['load_image_behavior'] == 'append':
            action.setChecked(True)
        menu.addAction(action)

        menu.exec(context_menu_global_pos(self, event))
        event.accept()
