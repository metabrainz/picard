# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2004 Robert Kaye
# Copyright (C) 2006-2008, 2011 Lukáš Lalinský
# Copyright (C) 2008 Hendrik van Antwerpen
# Copyright (C) 2008 Will
# Copyright (C) 2010-2011, 2014, 2018-2026 Philipp Wolfer
# Copyright (C) 2011-2013 Michael Wiencek
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2012 Wieland Hoffmann
# Copyright (C) 2013-2015, 2018-2021, 2023-2026 Laurent Monin
# Copyright (C) 2014, 2017 Sophist-UK
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Antonio Larrosa
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2020 Gabriel Ferreira
# Copyright (C) 2020 Ray Bouchard
# Copyright (C) 2021 Petit Minion
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2025 Bob Swift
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
    defaultdict,
)
from collections.abc import (
    Iterable,
    Iterator,
)
from functools import partial
from operator import attrgetter
import re
from typing import TYPE_CHECKING
import weakref

from picard import log
from picard.config import get_config
from picard.const.actions import MainAction
from picard.debug_opts import DebugOpt
from picard.file import File
from picard.i18n import (
    N_,
    gettext as _,
)
from picard.item import (
    FileListItem,
    Item,
    ListOfMetadataItems,
    MetadataItem,
)
from picard.matching import (
    SimMatchRelease,
    _format_sim_breakdown,
    compare_to_release,
    find_best_match_with_margin,
)
from picard.notification import notifier
from picard.services import services
from picard.track import Track
from picard.util import (
    album_artist_from_path,
    format_time,
    iter_files_from_objects,
)
from picard.workspace import workspace


if TYPE_CHECKING:
    from picard.album import Album

# Weights for different elements when comparing a cluster to a release.
# Organized in 3 tiers:
#   Tier 1 (identifiers): high weights — exact matches dominate the score
#   Tier 2 (similarity): moderate weights — fuzzy matching core
#   Tier 3 (preferences): low weights — tie-breaking discriminators
CLUSTER_COMPARISON_WEIGHTS = {
    'identifiers': {
        'barcode': 28,
        'catno': 22,
    },
    'similarity': {
        'album': 17,
        'albumartist': 6,
        'date': 4,
        'totalalbumtracks': 5,
    },
    'preferences': {
        'format': 2,
        'releasecountry': 2,
        'releasetype': 10,
    },
}


class FileList(FileListItem):
    def __init__(self, files=None):
        super().__init__(files=files)
        if self.files and self.can_show_coverart:
            for file in self.files:
                file.metadata_images_changed.connect(self.update_metadata_images)
            self.update_metadata_images_from_children()

    def clear(self):
        """Remove all files and disconnect signals."""
        for file in self.files:
            file.metadata_images_changed.disconnect(self.update_metadata_images)
        self.files = ListOfMetadataItems()

    @property
    def can_show_coverart(self) -> bool:
        return True


class Cluster(FileList):
    def __init__(self, name: str, artist="", special=False, related_album: 'Album | None' = None, hide_if_empty=False):
        super().__init__()
        self.metadata['album'] = name
        self.metadata['albumartist'] = artist
        self.metadata['totaltracks'] = 0
        self.special = special
        self.hide_if_empty = hide_if_empty
        self.album = related_album
        self._lookup_task = None

    def clear(self):
        super().clear()
        self._clear_lookup_task()

    @property
    def album(self) -> 'Album | None':
        if self._album is None:
            return None
        return self._album()

    @album.setter
    def album(self, value: 'Album | None'):
        self._album = weakref.ref(value) if value is not None else None

    @property
    def has_related_album(self) -> bool:
        """True if a related album was set, even if it has been garbage collected."""
        return self._album is not None

    def __repr__(self):
        if self.album:
            return '<Cluster %s %r>' % (
                self.album.id,
                self.album.metadata['album'] + '/' + self.metadata['album'],
            )
        return '<Cluster %r>' % self.metadata['album']

    def __len__(self):
        return len(self.files)

    def __bool__(self):
        # Ensure even a cluster without files (len() == 0) is considered truthy
        return True

    def _update_related_album(self, added_files=None, removed_files=None):
        if self.album:
            if added_files:
                self.album.add_metadata_images_from_children(added_files)
            if removed_files:
                self.album.remove_metadata_images_from_children(removed_files)
            self.album.update()

    def add_files(self, files: Iterable[File], new_album=True):
        added_files = set(files) - set(self.files)
        if not added_files:
            return
        for file in added_files:
            file._move(self)
            file.update(signal=False)
            if self.can_show_coverart:
                file.metadata_images_changed.connect(self.update_metadata_images)
        added_files = sorted(added_files, key=attrgetter('discnumber', 'tracknumber', 'base_filename'))
        self.files.extend(added_files)
        self.update(signal=False)
        if self.can_show_coverart:
            self.add_metadata_images_from_children(added_files)
        if self.ui_item:
            with DebugOpt.TIMINGS.timing("Cluster.add_files: %d items to tree", len(added_files)):
                self.ui_item.add_files(added_files)
        if new_album:
            self._update_related_album(added_files=added_files)

    def add_file(self, file: File, new_album=True):
        self.add_files([file], new_album=new_album)

    def remove_file(self, file: File, new_album=True):
        notifier().set_processing(True)
        try:
            self.files.remove(file)
        except ValueError as e:
            log.debug("File %r already removed from cluster %r: %s", file, self, e)
            notifier().set_processing(False)
            return
        self.update(signal=False)
        if self.ui_item:
            self.ui_item.remove_file(file)
        if self.can_show_coverart:
            file.metadata_images_changed.disconnect(self.update_metadata_images)
            self.remove_metadata_images_from_children([file])
        if new_album:
            self._update_related_album(removed_files=[file])
        notifier().set_processing(False)
        if not self.special and self.get_num_files() == 0:
            workspace().remove_cluster(self)

    def update(self, signal=True):
        self.metadata['~totalalbumtracks'] = self.metadata['totaltracks'] = len(self.files)
        if not self.special:
            self._aggregate_metadata()
        if signal and self.ui_item:
            self.ui_item.update()

    _AGGREGATE_TAGS = ('barcode', 'catalognumber', 'date', 'label')
    _MULTI_VALUED_TAGS = ('catalognumber', 'label')

    def _aggregate_metadata(self):
        """Populate cluster metadata with album-level tags from files.

        Called on cluster update to provide barcode, catalognumber, date,
        and label for the search query and release scoring.

        A tag is set on the cluster only when:
          1. More than half the files carry a non-empty value for it.
          2. All those values agree.

        For single-valued tags (barcode, date), agreement means all
        raw strings are identical.

        For multi-valued tags (catalognumber, label), agreement is
        based on the intersection of values across files. For example,
        if 5 files have "L1; L2" and 5 have "L1", the common value
        "L1" is used. If the intersection is empty, the tag is not set.

        Tags that don't meet the conditions are removed from cluster
        metadata, ensuring stale values from a previous aggregation
        are not reused.
        """
        result = self._compute_aggregate_tags()
        for tag in self._AGGREGATE_TAGS:
            if tag in result:
                self.metadata[tag] = result[tag]
            elif tag in self.metadata:
                del self.metadata[tag]

    def _compute_aggregate_tags(self) -> dict[str, str | list[str]]:
        """Compute aggregated tag values from files.

        Returns a dict of tag -> value for tags that meet the
        consensus criteria.
        """
        result = {}
        threshold = len(self.files) / 2
        if not threshold:
            return result

        # Single pass over files: collect non-empty values for all tags
        tag_values: defaultdict[str, list[list[str]]] = defaultdict(list)
        for f in self.files:
            for tag in self._AGGREGATE_TAGS:
                values = f.metadata.getall(tag)
                if values:
                    tag_values[tag].append(values)

        for tag, all_values in tag_values.items():
            if not all_values or len(all_values) <= threshold:
                continue
            if tag in self._MULTI_VALUED_TAGS:
                # Find the intersection of values across all files
                sets = [set(v) for v in all_values]
                common = sets[0].intersection(*sets[1:])
                if common:
                    result[tag] = sorted(common)
            else:
                # For single-valued tags, use the value if all agree
                unique = set(v[0] for v in all_values)
                if len(unique) == 1:
                    result[tag] = all_values[0][0]
        return result

    def _most_frequent_values(self, tags: Iterable[str]) -> dict[str, str]:
        """Return the most frequent individual value for each given tag.

        Single pass over all files. Only returns a value for a tag if it
        meets the quorum (more than half the files).
        """
        threshold = len(self.files) / 2
        counts: dict[str, Counter[str]] = {tag: Counter() for tag in tags}
        for f in self.files:
            for tag in tags:
                values = f.metadata.getall(tag)
                if values:
                    for part in set(values):
                        counts[tag][part] += 1
        result = {}
        for tag, counter in counts.items():
            if counter:
                value, count = counter.most_common(1)[0]
                if count > threshold:
                    result[tag] = value
        return result

    def get_num_files(self):
        return len(self.files)

    @property
    def can_save(self):
        """Return if this object can be saved."""
        return bool(self.files)

    @property
    def can_remove(self):
        """Return if this object can be removed."""
        return not self.special

    @property
    def can_edit_tags(self) -> bool:
        """Return if this object supports tag editing."""
        return True

    @property
    def can_analyze(self) -> bool:
        """Return if this object can be fingerprinted."""
        return any(_file.can_analyze for _file in self.files)

    @property
    def can_autotag(self) -> bool:
        return True

    @property
    def can_refresh(self) -> bool:
        return False

    @property
    def can_browser_lookup(self) -> bool:
        return not self.special

    @property
    def can_view_info(self) -> bool:
        return bool(self.files)

    @property
    def can_submit(self) -> bool:
        return not self.special and bool(self.files)

    @property
    def is_album_like(self) -> bool:
        return True

    @property
    def title_text(self) -> str:
        """Cluster title as displayed, without the file counter."""
        return self.metadata['album']

    def column(self, column: str) -> str:
        if column == 'title':
            return '%s (%d)' % (self.title_text, len(self.files))
        elif self.special and column in {'~length', 'album', 'covercount'}:
            return ''
        elif column == '~length':
            return format_time(self.files.length)
        elif column == 'artist':
            return self.metadata['albumartist']
        elif column == 'tracknumber':
            return self.metadata['totaltracks']
        elif column == 'discnumber':
            return self.metadata['totaldiscs']
        else:
            value = super().column(column)
            if not value and not self.special:
                return self._aggregate_children_column(column, self.files)
            return value

    def columns_values(self, columns) -> dict[str, str]:
        cols = list(columns)
        direct_cols = {'title', '~length', 'artist', 'tracknumber', 'discnumber'}
        meta_vals = self.metadata.get_many(cols)
        result: dict[str, str] = {}
        empty_cols: list[str] = []
        for col in cols:
            if col in direct_cols or (self.special and col in {'album', 'covercount'}):
                result[col] = self.column(col)
            elif col == 'covercount':
                result[col] = MetadataItem.column(self, col)
            elif col == 'coverdimensions':
                if val := MetadataItem.column(self, col):
                    result[col] = val
                elif self.special:
                    result[col] = ''
                else:
                    empty_cols.append(col)
            elif val := meta_vals.get(col, ''):
                result[col] = val
            elif self.special:
                result[col] = ''
            else:
                empty_cols.append(col)
        if empty_cols:
            clear_existing_tags = get_config().setting['clear_existing_tags']
            result.update(
                self._aggregate_children_columns(
                    empty_cols,
                    self.files.data,
                    child_sig_fn=lambda f: (
                        id(f),
                        f.metadata._version,
                        f.metadata.images._version,
                        f.orig_metadata._version,
                        f.orig_metadata.images._version,
                    ),
                    outer_context=clear_existing_tags,
                )
            )
        return result

    def _lookup_finished(self, document, http, error):
        self._lookup_task = None

        try:
            releases = document['releases']
        except (KeyError, TypeError):
            releases = None

        def statusbar(message):
            notifier().status_message(
                message,
                {'album': self.metadata['album']},
                timeout=3000,
            )

        best_match_release = None
        match_reason = None
        if releases:
            config = get_config()
            best_match_release, match_reason = self._match_to_release(
                releases,
                min_similarity=config.setting['match_min_similarity'],
                min_margin=config.setting['match_min_margin'],
            )

        if best_match_release:
            if match_reason == 'ambiguous':
                statusbar(N_("Best match for cluster %(album)s is ambiguous"))
            else:
                statusbar(N_("Cluster %(album)s identified!"))
            workspace().move_files_to_album(self.files, best_match_release['id'])
        else:
            statusbar(N_("No matching releases for cluster %(album)s"))

    def rank_release_candidates(self, releases, min_similarity=0, min_margin=0):
        """Score and rank release candidates for this cluster.

        Returns ``(ranked, best)`` where ``ranked`` is the full list of
        :class:`~picard.matching.SimMatchRelease` sorted by descending
        similarity, and ``best`` is the
        :class:`~picard.matching.MatchResult` from
        :func:`find_best_match_with_margin` (its ``reason`` is ``None`` when
        confident, ``'ambiguous'`` when the margin is too small but a match is
        still chosen, or ``'below_floor'`` when nothing passes the floor —
        ``best.result`` is then the no-match sentinel).

        Shared by the auto-apply path (:meth:`_match_to_release`) and the
        headless lookup command, which also needs the non-winning candidates.
        """
        all_matches = [compare_to_release(self.metadata, release, CLUSTER_COMPARISON_WEIGHTS) for release in releases]
        all_matches.sort(key=lambda m: m.similarity, reverse=True)

        if dbg := log.debug_if(DebugOpt.MATCHING):
            dbg(
                "match_to_release: cluster=%r, %d candidates, min_sim=%.3f, min_margin=%.3f",
                self.metadata.get('album', '?'),
                len(all_matches),
                min_similarity,
                min_margin,
            )
            dbg(
                "  cluster meta: album=%r albumartist=%r date=%r totaltracks=%r barcode=%r catno=%r",
                self.metadata.get('album', ''),
                self.metadata.get('albumartist', ''),
                self.metadata.get('date', ''),
                self.metadata.get('~totalalbumtracks') or self.metadata.get('totaltracks', ''),
                self.metadata.get('barcode', ''),
                self.metadata.get('catalognumber', ''),
            )
            prefs = get_config().setting
            dbg(
                "  prefs: countries=%s formats=%s types=%s discouraged=%s",
                prefs['preferred_release_countries'],
                prefs['preferred_release_formats'],
                prefs['preferred_release_types'],
                prefs['discouraged_release_types'],
            )
            for i, m in enumerate(all_matches[:5]):
                title = '?'
                mbid = '?'
                if m.release:
                    title = m.release.get('title', '?')
                    mbid = m.release.get('id', '?')
                dbg("  #%d %s  %r (%s)", i + 1, _format_sim_breakdown(m), title, mbid)

        no_match = SimMatchRelease(similarity=-1, release=None)
        best_match = find_best_match_with_margin(
            iter(all_matches), no_match, min_similarity=min_similarity, min_margin=min_margin
        )
        return all_matches, best_match

    def _match_to_release(self, releases, min_similarity=0, min_margin=0):
        """Match cluster to best release candidate.

        Returns:
            (release_dict, None) on success,
            (None, reason) on rejection.
        """
        _ranked, best_match = self.rank_release_candidates(
            releases, min_similarity=min_similarity, min_margin=min_margin
        )

        if best_match.result.release is None:
            log.debug_if(
                DebugOpt.MATCHING,
                "  REJECTED (%s): best=%.4f",
                best_match.reason,
                best_match.similarity,
            )
            return None, best_match.reason
        if best_match.reason == 'ambiguous':
            log.debug_if(
                DebugOpt.MATCHING,
                "  AMBIGUOUS: best=%.4f",
                best_match.similarity,
            )
        return best_match.result.release, best_match.reason

    def lookup_metadata(self, callback=None):
        """Try to identify the cluster using the existing metadata.

        ``callback`` overrides the default auto-apply handler
        (:meth:`_lookup_finished`); it receives the usual
        ``(document, http, error)``. The headless lookup command passes its own
        callback to capture the ranked candidates.
        """
        if self._lookup_task:
            return
        notifier().status_message(
            N_("Looking up the metadata for cluster %(album)s…"),
            {'album': self.metadata['album']},
        )
        config = get_config()
        freq = self._most_frequent_values(('catalognumber', 'label'))
        on_reply = self._lookup_finished if callback is None else partial(self._lookup_replied, callback)
        self._lookup_task = services().mb_api.find_releases(
            on_reply,
            artist=self.metadata['albumartist'],
            release=self.metadata['album'],
            tracks=str(len(self.files)),
            barcode=self.metadata.get('barcode', ''),
            catno=freq.get('catalognumber', ''),
            date=self.metadata.get('date', ''),
            label=freq.get('label', ''),
            limit=config.setting['query_limit'],
        )

    def _lookup_replied(self, callback, document, http, error):
        """Pass the reply of the lookup to ``callback``, instead of applying the best match."""
        # _lookup_finished normally releases the pending-lookup guard; do it here
        # too, otherwise the next lookup of this cluster would return early
        # without sending a request.
        self._lookup_task = None
        callback(document, http, error)

    def _clear_lookup_task(self):
        if self._lookup_task:
            services().webservice.abort_task(self._lookup_task)
            self._lookup_task = None

    @staticmethod
    def cluster(files: Iterable[File]):
        """Group the provided files into clusters, based on album tag in metadata.

        Args:
            files: List of File objects.

        Yields:
            FileCluster objects
        """
        cluster_list: dict[str, FileCluster] = defaultdict(FileCluster)
        for file in files:
            # If the file is attached to a track we should use the original
            # metadata for clustering. This is often used by users when moving
            # mismatched files back from the right pane to the left.
            if isinstance(file.parent_item, Track):
                metadata = file.orig_metadata
            else:
                metadata = file.metadata
            artist = metadata['albumartist'] or metadata['artist']
            album = metadata['album']

            # Improve clustering from directory structure if no existing tags
            # Only used for grouping and to provide cluster title / artist - not added to file tags.
            album, artist = album_artist_from_path(file.filename, album, artist)

            token = tokenize(album)
            if token:
                cluster_list[token].add(album, artist, file)

        yield from cluster_list.values()


class TempItemList(MetadataItem):
    """A temporary, display-only aggregate over an arbitrary set of items
    (files, tracks and/or albums).

    Used by the cover-art box for a multi-object selection: its cover-art
    images are aggregated from all selected items (not only their files), so an
    album that carries cover art but has no linked files still contributes its
    image (PICARD-3461). File operations (e.g. dropping cover art) still act on
    the underlying files via ``iterfiles()``.

    ``clear()`` must be called when the instance becomes unused so its signal
    connections are dropped and it can be garbage collected.
    """

    def __init__(self, obj_id=None, items: Iterable[MetadataItem] | None = None):
        super().__init__(obj_id)
        self.items = ListOfMetadataItems(items or [])
        self.update_children_metadata_attrs = {'metadata', 'orig_metadata'}
        if self.items and self.can_show_coverart:
            for item in self.items:
                item.metadata_images_changed.connect(self.update_metadata_images)
            self.update_metadata_images_from_children()

    @property
    def can_show_coverart(self) -> bool:
        return True

    def update(self, signal=True):
        # Display-only aggregate; nothing to update in the tree.
        pass

    def iterfiles(self, save=False) -> Iterator[File]:
        yield from iter_files_from_objects(self.items, save=save)

    def children_metadata_items(self):
        yield from self.items

    def clear(self):
        """Remove all items and disconnect signals."""
        for item in self.items:
            item.metadata_images_changed.disconnect(self.update_metadata_images)
        self.items = ListOfMetadataItems()


class UnclusteredFiles(Cluster):
    """Special cluster for 'Unmatched Files' which have not been clustered."""

    def __init__(self):
        super().__init__(_("Unclustered Files"), special=True)

    def add_files(self, files, new_album=True):
        super().add_files(files, new_album=new_album)
        notifier().enable_action(MainAction.CLUSTER, self.files)

    def remove_file(self, file, new_album=True):
        super().remove_file(file, new_album=new_album)
        notifier().enable_action(MainAction.CLUSTER, self.files)

    def lookup_metadata(self, callback=None):
        # Unclustered files autotag instead of doing an MB release lookup, so the
        # base ``callback`` (used by the headless lookup command) does not apply.
        workspace().autotag(self.files)

    @property
    def can_edit_tags(self):
        return False

    @property
    def can_autotag(self):
        return bool(self.files)

    @property
    def can_view_info(self):
        return False

    @property
    def can_remove(self):
        return bool(self.files)

    @property
    def can_show_coverart(self):
        return False


class ClusterList(list, Item):
    """A list of clusters."""

    def __init__(self, name=None):
        if not name:
            self._name = _('Clusters')
        else:
            self._name = name
        super().__init__()

    def __hash__(self):
        return id(self)

    def __bool__(self):
        # An existing Item object should not be considered False, even if it
        # is based on a list.
        return True

    def column(self, column: str) -> str:
        if column == 'title':
            return '%s (%d)' % (self._name, len(self))
        else:
            return ''

    def iterfiles(self, save=False) -> Iterator[File]:
        for cluster in self:
            yield from cluster.iterfiles(save)

    @property
    def can_save(self):
        return len(self) > 0

    @property
    def can_analyze(self):
        return any(cluster.can_analyze for cluster in self)

    @property
    def can_autotag(self):
        return len(self) > 0

    @property
    def can_browser_lookup(self):
        return False

    def lookup_metadata(self):
        for cluster in self:
            cluster.lookup_metadata()


class FileCluster:
    def __init__(self):
        self._files = []
        self._artist_counts = Counter()
        self._artists = defaultdict(Counter)
        self._titles = Counter()

    def add(self, album, artist, file):
        self._files.append(file)
        # A blank artist tokenizes to '' and gives no hint either.
        token = tokenize(artist) if artist else ''
        if token:
            self._artist_counts[token] += 1
            self._artists[token][artist] += 1
        self._titles[album] += 1

    @property
    def files(self):
        yield from (file for file in self._files if file.state != File.State.REMOVED)

    @property
    def artist(self):
        # Files without an artist give no hint; the artist stays empty if none has one.
        if not self._artist_counts:
            return ''
        tokenized_artist = self._artist_counts.most_common(1)[0][0]
        candidates = self._artists[tokenized_artist]
        return candidates.most_common(1)[0][0]

    @property
    def title(self):
        # Find the most common title
        return self._titles.most_common(1)[0][0]


_re_non_alphanum = re.compile(r'\W', re.UNICODE)
_re_spaces = re.compile(r'\s', re.UNICODE)


def tokenize(word):
    word = word.lower()
    token = _re_non_alphanum.sub('', word)
    return token if token else _re_spaces.sub('', word)
