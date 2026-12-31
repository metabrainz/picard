# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2004 Robert Kaye
# Copyright (C) 2006-2007, 2011 Lukáš Lalinský
# Copyright (C) 2008 Gary van der Merwe
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2010, 2014-2015, 2018-2026 Philipp Wolfer
# Copyright (C) 2011 Chad Wilson
# Copyright (C) 2011 Wieland Hoffmann
# Copyright (C) 2011-2013 Michael Wiencek
# Copyright (C) 2014, 2017 Sophist-UK
# Copyright (C) 2014-2015, 2018-2026 Laurent Monin
# Copyright (C) 2016 Mark Trolley
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2016 Suhas
# Copyright (C) 2017 Antonio Larrosa
# Copyright (C) 2017-2018 Sambhav Kothari
# Copyright (C) 2018 Calvin Walton
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2019 Joel Lintunen
# Copyright (C) 2020, 2022 Adam James
# Copyright (C) 2021 Gabriel Ferreira
# Copyright (C) 2021 Petit Minion
# Copyright (C) 2024 Arnab Chakraborty
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024 Rakim Middya
# Copyright (C) 2026 Bryan Roessler
# Copyright (C) 2026 pranavsource1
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
from collections.abc import Callable
from operator import attrgetter
import re
import traceback
from typing import TYPE_CHECKING
import weakref

from picard import (
    log,
    tagger_instance,
)
from picard.config import get_config
from picard.const import (
    DATA_TRACK_TITLE,
    SILENCE_TRACK_TITLE,
    VARIOUS_ARTISTS_ID,
)
from picard.file import (
    run_file_post_addition_to_track_processors,
    run_file_post_removal_from_track_processors,
)
from picard.i18n import gettext as _
from picard.item import (
    FileListItem,
    MetadataItem,
)
from picard.mbjson import recording_to_metadata
from picard.metadata import (
    Metadata,
    MultiMetadataProxy,
    run_track_metadata_processors,
)
from picard.script import (
    ScriptError,
    ScriptParser,
    iter_active_tagging_scripts,
)
from picard.services import services
from picard.util import (
    pattern_as_regex,
    titlecase,
)
from picard.util.imagelist import ImageList
from picard.util.textencoding import asciipunct
from picard.view_sync import view_sync


if TYPE_CHECKING:
    from picard.album import Album


class TagGenreFilter:
    def __init__(self, filters):
        self.errors = {}
        self.match_regexes = defaultdict(list)
        for lineno, line in enumerate(filters.splitlines()):
            line = line.strip()
            if line and line[0] in {'+', '-'}:
                _list = line[0]
                remain = line[1:].strip()
                if not remain:
                    continue
                try:
                    regex_search = pattern_as_regex(remain, allow_wildcards=True, flags=re.IGNORECASE)
                    self.match_regexes[_list].append(regex_search)
                except re.error as e:
                    log.error("Failed to compile regex /%s/: %s", remain, e)
                    self.errors[lineno] = str(e)

    def skip(self, tag):
        if not self.match_regexes:
            return False
        for regex in self.match_regexes['+']:
            if regex.search(tag):
                return False
        for regex in self.match_regexes['-']:
            if regex.search(tag):
                return True
        return False

    def filter(self, counter: Counter, minusage=0) -> Counter:
        result: Counter = Counter()
        for name, count in counter.items():
            if not self.skip(name):
                result[name] = count
        if not result:
            return result
        topcount = result.most_common(1)[0][1]
        for name, count in counter.items():
            percent = 100 * count // topcount
            if percent < minusage:
                del result[name]
        return result

    def format_errors(self):
        fmt = _("Error line %(lineno)d: %(error)s")
        for lineno, error in self.errors.items():
            yield fmt % {'lineno': lineno + 1, 'error': error}


class TrackArtist(MetadataItem):
    def __init__(self, ta_id):
        super().__init__(ta_id)


class Track(FileListItem):
    def __init__(self, track_id, album: 'Album | None' = None):
        super().__init__(track_id)
        self.album = album
        self.scripted_metadata = Metadata()
        self._track_artists: list = []
        self._orig_images = None
        self._iter_children_items_metadata_ignore_attrs = {'orig_metadata'}

    @property
    def album(self) -> 'Album | None':
        if self._album is None:
            return None
        return self._album()

    @album.setter
    def album(self, value: 'Album | None'):
        self._album = weakref.ref(value) if value is not None else None

    @property
    def num_linked_files(self):
        return len(self.files)

    def __repr__(self):
        return '<Track %s %r>' % (self.id, self.metadata["title"])

    def add_file(self, file, new_album=True):
        track_will_expand = False
        if file not in self.files:
            track_will_expand = self.num_linked_files == 1
            if not self.files:  # The track uses original metadata from the file only
                self._orig_images = self.orig_metadata.images
                self.orig_metadata.images = ImageList()
            self.files.append(file)
        self.update_file_metadata(file)
        self.add_metadata_images_from_children([file])
        if self.album:
            self.album.add_file(self, file, new_album=new_album)
        file.metadata_images_changed.connect(self.update_metadata_images)
        run_file_post_addition_to_track_processors(self, file)
        if track_will_expand:
            # Files get expanded, ensure the existing item renders correctly
            self.files[0].update_item()

    def update_file_metadata(self, file):
        if file not in self.files:
            return
        # Run the scripts for the file to allow usage of
        # file specific metadata and variables
        config = get_config()
        if config.setting['clear_existing_tags']:
            metadata = Metadata(self.orig_metadata)
            metadata_proxy = MultiMetadataProxy(metadata, file.metadata)
            self.run_scripts(metadata_proxy)
        else:
            metadata = Metadata(file.metadata)
            metadata.update(self.orig_metadata)
            self.run_scripts(metadata)
        # Apply changes to the track's metadata done manually after the scripts ran
        meta_diff = self.metadata.diff(self.scripted_metadata)
        metadata.update(meta_diff)
        # Images are not affected by scripting, always use the tracks current images.
        # Per-file "never replace" filters are applied later, at tag-save time
        # (see ImageList.to_be_saved_to_tags), so external file saving is unaffected.
        metadata.images = self.metadata.images
        file.copy_metadata(metadata)
        file.update(signal=False)
        self.update()

    def remove_file(self, file, new_album=True):
        if file not in self.files:
            return
        self.files.remove(file)
        file.metadata_images_changed.disconnect(self.update_metadata_images)
        file.copy_metadata(file.orig_metadata, preserve_deleted=False)
        if self.album:
            self.album.remove_file(self, file, new_album=new_album)
        self.remove_metadata_images_from_children([file])
        if not self.files and self.album:
            self.orig_metadata.images = self.album.orig_metadata.images.copy()
            self.metadata.images = self.album.metadata.images.copy()
        elif not self.files and self._orig_images:
            self.orig_metadata.images = self._orig_images
            self.metadata.images = self._orig_images.copy()
        run_file_post_removal_from_track_processors(self, file)
        self.update()
        if self.ui_item and self.ui_item.isSelected():
            view_sync().refresh_metadata_box()

    @staticmethod
    def run_scripts(metadata):
        for script in iter_active_tagging_scripts():
            parser = ScriptParser()
            try:
                parser.eval(script.content, metadata)
            except ScriptError:
                log.exception("Failed to run tagger script %s on track", script.name)

    def is_linked(self):
        return self.num_linked_files > 0

    @property
    def can_save(self):
        """Return if this object can be saved."""
        return any(file.can_save for file in self.files)

    @property
    def can_remove(self):
        """Return if this object can be removed."""
        return any(file.can_remove for file in self.files)

    @property
    def can_edit_tags(self):
        """Return if this object supports tag editing."""
        return True

    @property
    def can_view_info(self):
        return self.num_linked_files == 1 or bool(self.metadata.images)

    @property
    def can_link_fingerprint(self):
        """Return True if this item can provide a recording ID for linking to AcoustID."""
        return True

    def column(self, column: str) -> str:
        if column == 'title':
            m = self.metadata
            prefix = "%s-" % m['discnumber'] if m['discnumber'] and m['totaldiscs'] != "1" else ""
            return "%s%s  %s" % (prefix, m['tracknumber'].zfill(2), m['title'])

        value = super().column(column)
        if not value:
            if self.num_linked_files == 1:
                return self.files[0].column(column)
            if self.num_linked_files > 1:
                return self._aggregate_children_column(column, self.files)
        return value

    def columns_values(self, columns) -> dict[str, str]:
        result: dict[str, str] = {}
        empty_cols: list[str] = []
        for col in columns:
            if col == 'title':
                result[col] = self.column(col)
            else:
                value = super().column(col)
                if value:
                    result[col] = value
                elif self.num_linked_files > 0:
                    empty_cols.append(col)
                else:
                    result[col] = ''
        if empty_cols:
            if self.num_linked_files == 1:
                result.update(self.files[0].columns_values(empty_cols))
            else:
                result.update(self._aggregate_children_columns(empty_cols, self.files))
        return result

    def _collect_column_values(self, column: str, values: set[str]) -> bool:
        if column == 'title':
            return super()._collect_column_values(column, values)
        value = super().column(column)
        if value:
            values.add(value)
            return False
        if self.num_linked_files == 0:
            return True
        has_empty = False
        for file in self.files:
            if file._collect_column_values(column, values):
                has_empty = True
        return has_empty

    def _collect_columns_values(
        self,
        columns: list[str],
        values_by_col: dict[str, set[str]],
        has_empty_by_col: dict[str, bool],
    ) -> None:
        empty_cols: list[str] = []
        for col in columns:
            if col == 'title':
                value = self.column(col)
            else:
                value = super().column(col)
            if value:
                values_by_col[col].add(value)
            elif self.num_linked_files > 0:
                empty_cols.append(col)
            else:
                has_empty_by_col[col] = True
        if empty_cols:
            for file in self.files:
                file._collect_columns_values(empty_cols, values_by_col, has_empty_by_col)

    def is_video(self):
        return self.metadata['~video'] == '1'

    def is_pregap(self):
        return self.metadata['~pregap'] == '1'

    def is_data(self):
        return self.metadata['~datatrack'] == '1'

    def is_silence(self):
        return self.metadata['~silence'] == '1'

    def is_complete(self):
        return self.ignored_for_completeness() or self.num_linked_files == 1

    def ignored_for_completeness(self):
        config = get_config()
        if self.is_video() and config.setting['completeness_ignore_videos']:
            return True
        if self.is_pregap() and config.setting['completeness_ignore_pregap']:
            return True
        if self.is_data() and config.setting['completeness_ignore_data']:
            return True
        if self.is_silence() and config.setting['completeness_ignore_silence']:
            return True
        return False

    def append_track_artist(self, ta_id):
        """Append artist id to the list of track artists
        and return an TrackArtist instance"""
        track_artist = TrackArtist(ta_id)
        self._track_artists.append(track_artist)
        return track_artist

    def _customize_metadata(self):
        config = get_config()
        tm = self.metadata

        # Custom VA name
        if tm['musicbrainz_artistid'] == VARIOUS_ARTISTS_ID:
            tm['artistsort'] = tm['artist'] = config.setting['va_name']

        if tm['title'] == DATA_TRACK_TITLE:
            tm['~datatrack'] = '1'

        if tm['title'] == SILENCE_TRACK_TITLE:
            tm['~silence'] = '1'

        if config.setting['use_genres']:
            self._convert_folksonomy_tags_to_genre()
            self._add_folksonomy_tags_variable()
            self._add_genres_variable()

        # Convert Unicode punctuation
        if config.setting['convert_punctuation']:
            tm.apply_func(asciipunct)

    @staticmethod
    def _genres_to_metadata(genres, limit=None, minusage=0, filters='', join_with=None):
        if limit is not None and limit < 1:
            return []

        # Ignore tags with zero or lower score
        genres = +genres
        if not genres:
            return []

        # Filter by name and usage
        genres_filter = TagGenreFilter(filters)
        genres = genres_filter.filter(genres, minusage=minusage)

        # Find most common genres
        most_common_genres = sorted(genres.items(), key=lambda x: (-x[1], x[0]))[:limit]
        genres_list = [titlecase(name) for name, _count in most_common_genres]
        genres_list.sort()

        # And generate the genre metadata tag
        if join_with:
            return [join_with.join(genres_list)]
        else:
            return genres_list

    def _convert_folksonomy_tags_to_genre(self):
        config = get_config()
        if config.setting['folksonomy_tags']:
            genres = self._merged_folksonomy_tags
        else:
            genres = self._merged_genres
        self.metadata['genre'] = self._genres_to_metadata(
            genres,
            limit=config.setting['max_genres'],
            minusage=config.setting['min_genre_usage'],
            filters=config.setting['genres_filter'],
            join_with=config.setting['join_genres'],
        )

    @property
    def _merged_folksonomy_tags(self):
        return self._merge_folksonomy_tags('folksonomy_tags')

    @property
    def _merged_genres(self):
        return self._merge_folksonomy_tags('genres')

    def _merge_folksonomy_tags(self, name):
        """Merge folksonomy_tags or genres from track, album, release group and artists."""
        getter = attrgetter(name)
        genres = getter(self)
        if self.album:
            genres += getter(self.album)
            if self.album.release_group:
                genres += getter(self.album.release_group)
        if not genres:
            config = get_config()
            if config.setting['artists_genres']:
                # For compilations use each track's artists to look up genres
                if self.metadata['musicbrainz_albumartistid'] == VARIOUS_ARTISTS_ID:
                    for artist in self._track_artists:
                        genres += getter(artist)
                elif self.album:
                    for artist in self.album.get_album_artists():
                        genres += getter(artist)
        return genres

    def _add_folksonomy_tags_variable(self):
        tags = self._merged_folksonomy_tags - self._merged_genres
        self.metadata['~folksonomy_tags'] = sorted(tags)

    def _add_genres_variable(self):
        genres = self._merged_genres
        self.metadata['~genres'] = sorted(genres)


class NonAlbumTrack(Track):
    def __init__(self, nat_id):
        tagger = tagger_instance()
        super().__init__(nat_id, tagger.nats)
        self.callback = None
        self.loaded = False
        self.status = None

    @property
    def can_refresh(self):
        return True

    def column(self, column):
        if column == "title":
            if self.status is not None:
                return self.status
            else:
                return self.metadata['title']
        return super().column(column)

    def load(self, priority=False, refresh=False):
        self.genres.clear()
        self.status = _("[loading recording information]")
        self.clear_errors()
        self.loaded = False
        if self.album:
            self.metadata.copy(self.album.metadata, copy_images=False)
            self._refresh_item_and_album()
        config = get_config()
        require_authentication = False
        inc = {
            'aliases',
            'artist-credits',
            'artists',
        }
        if config.setting['track_ars']:
            inc |= {
                'artist-rels',
                'recording-rels',
                'label-rels',
                'series-rels',
                'url-rels',
                'work-level-rels',
                'work-rels',
            }
        require_authentication = self.set_genre_inc_params(inc, config) or require_authentication
        if config.setting['enable_ratings']:
            require_authentication = True
            inc |= {'user-ratings'}
        services().mb_api.get_track_by_id(
            self.id,
            self._recording_request_finished,
            inc=inc,
            mblogin=require_authentication,
            priority=priority,
            refresh=refresh,
        )

    @property
    def can_remove(self):
        return True

    def _recording_request_finished(self, recording, http, error):
        if error:
            self._set_error(http.errorString())
            return
        try:
            self._parse_recording(recording)
            for file in self.files:
                self.update_file_metadata(file)
        except Exception:
            self._set_error(traceback.format_exc())

    def _set_error(self, error):
        self.error_append(error)
        self.status = _("[could not load recording %s]") % self.id
        self._refresh_item_and_album()

    def _parse_recording(self, recording):
        m = self.metadata
        recording_to_metadata(recording, m, self)
        self._customize_metadata()
        run_track_metadata_processors(self, m, recording)
        self.orig_metadata.copy(m)
        self.run_scripts(m)
        self.loaded = True
        self.status = None
        if self.callback:
            self.callback()
            self.callback = None
        self._refresh_item_and_album()

    def _refresh_item_and_album(self):
        """Refresh this track's item and the album row after a metadata change.

        Deliberately uses update_tracks=False so the whole NAT album's track
        list is not re-rendered on every recording. Loading many standalone
        recordings calls this once per recording; a full update_tracks refresh
        each time was O(N^2) and froze the UI (PICARD-2530). New track items are
        still inserted via load_nat()'s nats.update(update_tracks=True).
        """
        if self.album:
            self.update()
            self.album.update(update_tracks=False)

    def _customize_metadata(self):
        super()._customize_metadata()
        if self.album:
            self.metadata['album'] = self.album.metadata['album']
        if self.metadata['~recording_firstreleasedate']:
            self.metadata['originaldate'] = self.metadata['~recording_firstreleasedate']
            self.metadata['originalyear'] = self.metadata['originaldate'][:4]

    def run_when_loaded(self, func: Callable):
        if self.loaded:
            func()
        else:
            self.callback = func
