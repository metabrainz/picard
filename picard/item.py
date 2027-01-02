# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2007 Lukáš Lalinský
# Copyright (C) 2010, 2018, 2020-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2011-2012 Michael Wiencek
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2013, 2020-2021, 2023-2026 Laurent Monin
# Copyright (C) 2014 Sophist-UK
# Copyright (C) 2021 Gabriel Ferreira
# Copyright (C) 2021 Petit Minion
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024 Rakim Middya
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


from collections import (
    Counter,
    UserList,
)
from collections.abc import Iterable
import inspect
from typing import TYPE_CHECKING
import weakref

from PyQt6 import QtCore

from picard import (
    log,
    tagger_instance,
)
from picard.config import get_config
from picard.i18n import ngettext
from picard.metadata import Metadata
from picard.util import IgnoreUpdatesContext
from picard.util.imagelist import ImageList


if TYPE_CHECKING:
    from picard import Tagger

    from picard.ui.itemviews import TreeItem


class Item:
    def __init__(self):
        self._ui_item = None

    @property
    def ui_item(self) -> 'TreeItem | None':
        if self._ui_item is None:
            return None
        return self._ui_item()

    @ui_item.setter
    def ui_item(self, value: 'TreeItem | None'):
        self._ui_item = weakref.ref(value) if value is not None else None

    def column(self, column: str) -> str:
        """Subclasses should return a display value for the specified column."""
        return ''

    def columns_values(self, columns: Iterable[str]) -> dict[str, str]:
        """Return display values for multiple columns."""
        return {col: self.column(col) for col in columns}

    @property
    def can_save(self) -> bool:
        """Return if this object can be saved."""
        return False

    @property
    def can_remove(self) -> bool:
        """Return if this object can be removed."""
        return False

    @property
    def can_edit_tags(self) -> bool:
        """Return if this object supports tag editing."""
        return False

    @property
    def can_analyze(self) -> bool:
        """Return if this object can be fingerprinted."""
        return False

    @property
    def can_autotag(self) -> bool:
        """Return if this object can be autotagged."""
        return False

    @property
    def can_refresh(self) -> bool:
        """Return if this object can be refreshed."""
        return False

    @property
    def can_view_info(self) -> bool:
        return False

    @property
    def can_submit(self) -> bool:
        """Return True if this object can be submitted to MusicBrainz.org."""
        return False

    @property
    def can_show_coverart(self) -> bool:
        """Return if this object supports cover art."""
        return self.can_edit_tags

    @property
    def can_browser_lookup(self) -> bool:
        return True

    @property
    def is_album_like(self) -> bool:
        return False

    @property
    def can_link_fingerprint(self) -> bool:
        """Return True if this item can provide a recording ID for linking to AcoustID."""
        return False

    def load(self, priority=False, refresh=False):
        pass

    def lookup_metadata(self):
        """Look up metadata for this item from MusicBrainz.

        Taggable subtypes (File, Track, Album, Cluster) override this; the base
        is a no-op so callers can treat any Item guarded by ``can_autotag``
        uniformly.
        """
        pass

    @property
    def errors(self) -> list[str]:
        if not hasattr(self, '_errors'):
            self._errors: list[str] = []
        return self._errors

    def error_append(self, msg: str):
        log.error("%r: %s", self, msg)
        self.errors.append(msg)

    def clear_errors(self):
        self._errors = []

    def update(self, signal: bool = True):
        """
        Update the UI item if it exists and signal is True.

        Subclasses should implement this method to perform any necessary updates
        when the UI needs to be refreshed.
        """
        if signal and self.ui_item:
            self.ui_item.update()


class ImageListState:
    def __init__(self):
        self.images = {}
        self.has_common_images = True
        self.first_obj = True

    def process_images(self, src_obj_metadata):
        src_dict = src_obj_metadata.images.hash_dict()
        prev_len = len(self.images)
        self.images.update(src_dict)
        if len(self.images) != prev_len:
            if not self.first_obj:
                self.has_common_images = False
        if self.first_obj:
            self.first_obj = False


class MetadataItem(QtCore.QObject, Item):
    metadata_images_changed = QtCore.pyqtSignal()

    def __init__(self, obj_id=None):
        super().__init__()
        self.id = obj_id
        self.metadata: Metadata = Metadata()
        self.orig_metadata: Metadata = Metadata()
        self.update_children_metadata_attrs = {}
        self._iter_children_items_metadata_ignore_attrs = {}
        self._children_column_cache = None
        self.suspend_metadata_images_update = IgnoreUpdatesContext(on_exit=self.update_metadata_images)
        self._genres = Counter()
        self._folksonomy_tags = Counter()

    @property
    def tagger(self) -> 'Tagger':
        return tagger_instance()

    @tagger.setter
    def tagger(self, value: 'Tagger'):
        # We used to set tagger property in subclasses, but that's not needed anymore
        assert value == tagger_instance()
        stack = inspect.stack()
        f = stack[1]
        log.warning("MetadataItem.tagger property set at %s:%d in %s", f.filename, f.lineno, f.function)

    @staticmethod
    def _format_aggregated_values(values: set[str], has_empty: bool) -> str:
        """Format aggregated child column values according to agreement."""
        count = len(values)
        if count == 0:
            return ''
        if count == 1:
            return '' if has_empty else next(iter(values))
        return ngettext("%i value", "%i values", count) % count

    def _collect_column_values(
        self,
        column: str,
        values: set[str],
    ) -> bool:
        """Collect raw display values for ``column`` into ``values``.

        Returns True if any underlying item had an empty value.
        """
        value = self.column(column)
        if value:
            values.add(value)
            return False
        return True

    def _collect_columns_values(
        self,
        columns: list[str],
        values_by_col: dict[str, set[str]],
        has_empty_by_col: dict[str, bool],
    ) -> None:
        """Collect raw display values for multiple columns into ``values_by_col``."""
        child_values = self.columns_values(columns)
        for col in columns:
            value = child_values[col]
            if value:
                values_by_col[col].add(value)
            else:
                has_empty_by_col[col] = True

    def _aggregate_children_column(
        self,
        column: str,
        children: Iterable['MetadataItem'],
    ) -> str:
        """Aggregate column display values from direct child items."""
        values: set[str] = set()
        has_empty = False
        for child in children:
            if child._collect_column_values(column, values):
                has_empty = True
        return self._format_aggregated_values(values, has_empty)

    def _aggregate_children_columns(
        self,
        columns: Iterable[str],
        children: Iterable['MetadataItem'],
        child_sig_fn=None,
        outer_context=None,
    ) -> dict[str, str]:
        """Aggregate multiple column display values in a single pass over children."""
        cols = list(columns)
        if not cols:
            return {}
        child_list = list(children)
        if child_sig_fn is None:
            if not child_list:
                return {col: '' for col in cols}
            values_by_col: dict[str, set[str]] = {col: set() for col in cols}
            has_empty_by_col: dict[str, bool] = {col: False for col in cols}
            for child in child_list:
                child._collect_columns_values(cols, values_by_col, has_empty_by_col)
            return {col: self._format_aggregated_values(values_by_col[col], has_empty_by_col[col]) for col in cols}

        outer_key = (tuple(cols), outer_context)
        child_sigs = [child_sig_fn(child) for child in child_list]
        prev_entries = None
        if self._children_column_cache is not None:
            cached_outer, cached_sigs, cached_entries, cached_values = self._children_column_cache
            if cached_outer == outer_key:
                if cached_sigs == child_sigs:
                    return cached_values
                prev_entries = cached_entries

        if not child_list:
            result = {col: '' for col in cols}
            self._children_column_cache = (outer_key, child_sigs, {}, result)
            return result

        num_cols = len(cols)
        values_by_idx: list[set[str]] = [set() for _ in range(num_cols)]
        has_empty_by_idx: list[bool] = [False] * num_cols
        new_entries: dict[int, tuple] = {}

        for child, csig in zip(child_list, child_sigs, strict=True):
            cid = id(child)
            entry = prev_entries.get(cid) if prev_entries is not None else None
            if entry is not None and entry[0] == csig:
                per_col_vals, per_col_empties = entry[1]
            else:
                c_vals: dict[str, set[str]] = {col: set() for col in cols}
                c_empties: dict[str, bool] = {col: False for col in cols}
                child._collect_columns_values(cols, c_vals, c_empties)
                per_col_vals = tuple(
                    next(iter(s)) if len(s) == 1 else (frozenset(s) if s else None)
                    for s in (c_vals[col] for col in cols)
                )
                per_col_empties = tuple(c_empties[col] for col in cols)
            new_entries[cid] = (csig, (per_col_vals, per_col_empties))
            for idx in range(num_cols):
                val = per_col_vals[idx]
                if val is not None:
                    if type(val) is str:
                        values_by_idx[idx].add(val)
                    else:
                        values_by_idx[idx].update(val)
                if per_col_empties[idx]:
                    has_empty_by_idx[idx] = True

        result = {
            cols[idx]: self._format_aggregated_values(values_by_idx[idx], has_empty_by_idx[idx])
            for idx in range(num_cols)
        }
        self._children_column_cache = (outer_key, child_sigs, new_entries, result)
        return result

    def column(self, column: str) -> str:
        """By default handle column info from metadata and special cover art columns.

        Subclasses should override this for more specific column handling.
        """
        if column == 'covercount':
            return self.cover_art_description()
        elif column == 'coverdimensions':
            return self.cover_art_dimensions()
        return self.metadata[column]

    @property
    def tracknumber(self):
        """The track number as an int."""
        return self._track_or_disc_number('tracknumber')

    @property
    def discnumber(self):
        """The disc number as an int."""
        return self._track_or_disc_number('discnumber')

    def _track_or_disc_number(self, field):
        """Extract tracknumber or discnumber as int, defaults to 0."""
        try:
            value = self.metadata.get(field, '0') or '0'
            return int(value.split('/')[0])
        except ValueError:
            return 0

    def update_metadata_images(self):
        if not self.suspend_metadata_images_update and self.can_show_coverart:
            if self.update_metadata_images_from_children():
                self.metadata_images_changed.emit()

    def keep_original_images(self):
        with self.suspend_metadata_images_update:
            for child in list(self.children_metadata_items()):
                if child.can_show_coverart:
                    child.keep_original_images()

    def children_metadata_items(self) -> Iterable['MetadataItem']:
        """Yield MetadataItems that are children of the current object"""
        return []

    def iter_children_items_metadata(self, metadata_attr):
        for s in self.children_metadata_items():
            if metadata_attr in s._iter_children_items_metadata_ignore_attrs:
                continue
            yield getattr(s, metadata_attr)

    @staticmethod
    def get_sources_metadata_images(sources_metadata):
        images = set()
        for s in sources_metadata:
            images = images.union(s.images)
        return images

    def remove_metadata_images_from_children(self, removed_sources):
        """Remove the images in the metadata of `removed_sources` from the metadata.

        Args:
            removed_sources: List of child objects (`Track` or `File`) which's metadata images should be removed from
        """
        changed = False

        for metadata_attr in self.update_children_metadata_attrs:
            removed_images = self.get_sources_metadata_images(getattr(s, metadata_attr) for s in removed_sources)
            sources_metadata = list(self.iter_children_items_metadata(metadata_attr))
            metadata = getattr(self, metadata_attr)
            changed |= metadata.remove_images(sources_metadata, removed_images)

        return changed

    def add_metadata_images_from_children(self, added_sources):
        """Add the images in the metadata of `added_sources` to the metadata.

        Args:
            added_sources: List of child objects (`Track` or `File`) which's metadata images should be added to current object
        """
        changed = False

        for metadata_attr in self.update_children_metadata_attrs:
            added_images = self.get_sources_metadata_images(getattr(s, metadata_attr) for s in added_sources)
            metadata = getattr(self, metadata_attr)
            changed |= metadata.add_images(added_images)

        return changed

    def update_metadata_images_from_children(self):
        """Update the metadata images of the current object based on its children.

        Based on the type of the current object, this will update `self.metadata.images` to
        represent the metadata images of all children (`Track` or `File` objects).

        This method will iterate over all children and completely rebuild
        `self.metadata.images`. Whenever possible the more specific functions
        `add_metadata_images_from_children` or `remove_metadata_images_from_children` should be used.

        Returns:
            bool: True, if images where changed, False otherwise
        """
        changed = False

        for metadata_attr in self.update_children_metadata_attrs:
            state = ImageListState()
            for src_obj_metadata in self.iter_children_items_metadata(metadata_attr):
                state.process_images(src_obj_metadata)

            updated_images = ImageList(state.images.values())
            metadata = getattr(self, metadata_attr)
            changed |= set(updated_images.hash_dict()) != set(metadata.images.hash_dict())
            metadata.images = updated_images
            metadata.has_common_images = state.has_common_images

        return changed

    @property
    def _images(self):
        return self.metadata.images

    def cover_art_description(self):
        """Return the number of cover art images for display in the UI

        Returns:
            A string with the cover art image count, or empty string if not applicable
        """
        if not self.can_show_coverart:
            return ''

        return str(len(self._images))

    def cover_art_description_detailed(self):
        """Return  a detailed text about the images and whether they are the same across
           all tracks for images in `images` for display in the UI

        Returns:
            A string explaining the cover art image count.
        """
        if not self.can_show_coverart:
            return ''

        number_of_images = len(self._images)
        if getattr(self, 'has_common_images', True):
            return ngettext("%i image", "%i images", number_of_images) % number_of_images
        else:
            return (
                ngettext("%i image not in all tracks", "%i different images among tracks", number_of_images)
                % number_of_images
            )

    def cover_art_dimensions(self) -> str:
        if not self.can_show_coverart:
            return ''

        front_image = self.metadata.images.get_front_image()
        if front_image:
            return front_image.dimensions_as_string()
        return ''

    @property
    def genres(self) -> Counter[str]:
        return self._genres

    def add_genre(self, name: str, count: int):
        if name:
            self._genres[name] += count

    @property
    def folksonomy_tags(self) -> Counter[str]:
        return self._folksonomy_tags

    def add_folksonomy_tag(self, name: str, count: int):
        if name:
            self._folksonomy_tags[name] += count

    @staticmethod
    def set_genre_inc_params(inc, config=None):
        require_authentication = False
        config = config or get_config()
        if config.setting['use_genres']:
            if config.setting['only_my_genres']:
                require_authentication = True
                inc |= {'user-tags', 'user-genres'}
            else:
                inc |= {'tags', 'genres'}
        return require_authentication


class ListOfMetadataItems(UserList[MetadataItem]):
    """
    UserList with length attribute equals to the sum of items metadata lengths.
    """

    def __init__(self, initlist=None):
        self._dirty = True
        super().__init__(initlist)

    def __setitem__(self, i, item):
        self._dirty = True
        super().__setitem__(i, item)

    def __delitem__(self, i):
        self._dirty = True
        super().__delitem__(i)

    def __copy__(self):
        self._dirty = True
        return super().__copy__()

    def append(self, item):
        self._dirty = True
        super().append(item)

    def insert(self, i, item):
        self._dirty = True
        super().insert(i, item)

    def pop(self, i=-1):
        self._dirty = True
        return super().pop(i)

    def remove(self, item):
        self._dirty = True
        super().remove(item)

    def clear(self):
        self._dirty = True
        super().clear()

    def extend(self, other):
        self._dirty = True
        super().extend(other)

    def __iadd__(self, other):  # For += operator
        self._dirty = True
        super().__iadd__(other)
        return self  # In-place operations should return self

    def __imul__(self, other):  # For *= operator
        self._dirty = True
        super().__imul__(other)
        return self  # In-place operations should return self

    @property
    def length(self):
        if self._dirty:
            self._length = sum(item.metadata.length for item in self.data)
            self._dirty = False
        return self._length


class FileListItem(MetadataItem):
    def __init__(self, obj_id=None, files=None):
        super().__init__(obj_id)
        self.files = ListOfMetadataItems(files or [])
        self.update_children_metadata_attrs = {'metadata', 'orig_metadata'}

    def iterfiles(self, save=False):
        yield from self.files

    def children_metadata_items(self):
        yield from self.files
