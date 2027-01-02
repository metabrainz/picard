# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2012-2013 Michael Wiencek
# Copyright (C) 2013, 2018-2020, 2023-2026 Laurent Monin
# Copyright (C) 2014, 2017 Sophist-UK
# Copyright (C) 2017 Wieland Hoffmann
# Copyright (C) 2017-2018 Sambhav Kothari
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2019, 2021-2022, 2024 Philipp Wolfer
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
from collections.abc import (
    Callable,
    Iterable,
    Iterator,
)
from functools import partial
import traceback
from typing import (
    TYPE_CHECKING,
    Any,
    TypedDict,
)

from PyQt6.QtNetwork import QNetworkReply

from picard import log
from picard.config import get_config
from picard.i18n import (
    gettext as _,
    pgettext_attributes,
)
from picard.item import MetadataItem
from picard.matching import compare_to_release
from picard.mbjson import (
    countries_from_node,
    label_info_from_node,
    media_formats_from_node,
)
from picard.metadata import Metadata
from picard.services import services
from picard.util import countries_shortlist
from picard.version_fields import (
    DEFAULT_VERSION_COLUMNS,
    VERSION_FIELDS,
)
from picard.webservice import PendingRequest
from picard.workspace import workspace


if TYPE_CHECKING:
    # Only for the annotations: picard.album imports this module.
    from picard.album import Album


VERSIONS_MAX_TRACKS = 10

# Comparison weights for releases returned by browse_releases (inc=media+labels).
# Omits albumartist and releasetype because browse_releases does not request them.
VERSION_COMPARISON_WEIGHTS = {
    'identifiers': {
        'barcode': 28,
        'catno': 22,
    },
    'similarity': {
        'album': 17,
        'date': 4,
        'totalalbumtracks': 5,
    },
    'preferences': {
        'format': 2,
        'releasecountry': 2,
    },
}

_VERSION_METADATA_KEYS = (
    'album',
    'barcode',
    'catalognumber',
    'label',
    'date',
)


def _album_file_metadata(album: 'Album') -> Metadata | None:
    """Build combined original metadata from files attached to ``album``."""
    files = list(album.iterfiles())
    if not files:
        return None
    metadata = Metadata()
    for file in files:
        orig = file.orig_metadata
        for key in _VERSION_METADATA_KEYS:
            if key not in metadata and orig.get(key):
                metadata[key] = orig[key]
    metadata['~totalalbumtracks'] = str(len(files))
    return metadata


def _version_score(file_metadata: Metadata, release_node: dict[str, Any]) -> str:
    """Return formatted match score percentage for a release version."""
    similarity = compare_to_release(file_metadata, release_node, VERSION_COMPARISON_WEIGHTS).similarity
    return f"{round(similarity * 100)}%"


def version_columns(config=None):
    """Return valid configured columns in their display order."""
    if config is None:
        config = get_config()
    configured = config.setting['other_versions_columns']
    return list(dict.fromkeys(key for key in configured if key in VERSION_FIELDS)) or list(DEFAULT_VERSION_COLUMNS)


def version_heading(columns):
    """Return the heading for the configured version columns."""
    return ' / '.join(_(VERSION_FIELDS[key].heading) for key in columns)


def _format_version_names(versions, columns):
    """Return names and the fields displayed in each name."""
    columns = tuple(columns)
    versions = list(versions)
    groups = defaultdict(list)
    for index, version in enumerate(versions):
        # Keep a visible placeholder so values stay aligned with the heading.
        name = ' / '.join(version.get(key, '') or '—' for key in columns)
        groups[name].append((index, version))

    names = [''] * len(versions)
    shown = [set(columns) for _version in versions]
    for name, group in groups.items():
        extra_keys = []
        if len(group) > 1:
            extra_keys = [
                key
                for key in VERSION_FIELDS
                if key not in columns and len({version.get(key, '') for _index, version in group}) > 1
            ]
        for index, version in group:
            suffix = []
            for key in extra_keys:
                if value := version.get(key, ''):
                    suffix.append(value)
                    shown[index].add(key)
            names[index] = ' / '.join([name, *suffix])
    return names, shown


def _version_tooltip(version, shown):
    return '\n'.join(
        "%s: %s" % (_(field.heading), version[key])
        for key, field in VERSION_FIELDS.items()
        if key not in shown and version.get(key, '')
    )


class ReleaseVersion(TypedDict):
    """A release of a release group, as offered among the other versions of an album.

    The parsed fields are texts for display.
    """

    id: str
    tracks: str
    year: str
    country: str
    format: str
    label: str
    catnum: str
    packaging: str
    barcode: str
    disambiguation: str
    totaltracks: int
    countries: list[str]
    formats: list[str]


class NamedReleaseVersion(ReleaseVersion):
    """A parsed release version with its configured display name."""

    name: str
    extra: str


def prepare_releases_for_versions(releases: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for node in releases:
        labels, catnums = label_info_from_node(node['label-info'])

        countries = countries_from_node(node)
        if countries:
            country_label = countries_shortlist(countries)
        else:
            country_label = node.get('country', '') or '??'

        if len(node['media']) > VERSIONS_MAX_TRACKS:
            tracks = "+".join(str(m['track-count']) for m in node['media'][:VERSIONS_MAX_TRACKS]) + '+…'
        else:
            tracks = "+".join(str(m['track-count']) for m in node['media'])
        formats = []
        for medium in node['media']:
            if 'format' in medium:
                formats.append(medium['format'])
        yield {
            'id': node['id'],
            'year': node['date'][:4] if 'date' in node else '????',
            'country': country_label,
            'format': media_formats_from_node(node['media']),
            'label': ', '.join(' '.join(x.split(' ')[:2]) for x in set(labels)),
            'catnum': ', '.join(set(catnums)),
            'tracks': tracks,
            'barcode': node.get('barcode', '') or _('[no barcode]'),
            'packaging': pgettext_attributes('release_packaging', node.get('packaging', '') or '??'),
            'disambiguation': node.get('disambiguation', ''),
            'totaltracks': sum(m['track-count'] for m in node['media']),
            'countries': countries,
            'formats': formats,
        }


class ReleaseGroup(MetadataItem):
    def __init__(self, rg_id: str) -> None:
        super().__init__(rg_id)
        self.loaded = False
        self.versions: list[ReleaseVersion] = []
        self._release_nodes: dict[str, dict[str, Any]] = {}
        self.loaded_albums: set[str] = set()
        self.refcount = 0
        self.versions_count: int | None = None
        # Why the last request for the versions failed, or None.
        self.load_error: str | None = None

    def load_versions(self, callback: Callable[[], Any]) -> PendingRequest:
        kwargs = {'release-group': self.id, 'limit': 100}
        return services().mb_api.browse_releases(partial(self._request_finished, callback), **kwargs)

    def _parse_versions(self, document: dict) -> None:
        """Parse document and return a list of releases"""
        del self.versions[:]
        self._release_nodes.clear()

        try:
            releases = document['releases']
        except (TypeError, KeyError):
            return

        self.versions_count = document.get('release-count', None)

        for node in releases:
            if release_id := node.get('id'):
                self._release_nodes[release_id] = node

        for release in prepare_releases_for_versions(releases):
            self.versions.append(
                {
                    'id': release['id'],
                    'tracks': release['tracks'],
                    'year': release['year'],
                    'country': release['country'],
                    'format': release['format'],
                    'label': release['label'],
                    'catnum': release['catnum'],
                    'packaging': release['packaging'],
                    'barcode': release['barcode'],
                    'disambiguation': release['disambiguation'],
                    'totaltracks': release['totaltracks'],
                    'countries': release['countries'],
                    'formats': release['formats'],
                }
            )

    def _request_finished(
        self,
        callback: Callable[[], Any],
        document: dict,
        http: QNetworkReply,
        error: QNetworkReply.NetworkError | Exception | None,
    ) -> None:
        self.load_error = None
        try:
            if error:
                self.load_error = http.errorString()
                log.error("%r", self.load_error)
            else:
                try:
                    self._parse_versions(document)
                except BaseException:
                    log.error(traceback.format_exc())
        finally:
            self.loaded = True
            callback()

    def remove_album(self, album_id: str) -> None:
        self.loaded_albums.discard(album_id)
        self.refcount -= 1
        if self.refcount == 0:
            del workspace().release_groups[self.id]


# The group of a version in alternative_versions(): 0 when it is like the album
# (or what is preferred), 1 when it is not, for the track count, the countries
# and the formats, in this order.
VersionGroup = tuple[int, int, int]


def alternative_versions(album: 'Album', columns=None) -> list[tuple[VersionGroup, NamedReleaseVersion]]:
    """The versions of the release group of ``album``, in the order to offer them.

    The versions with as many tracks as the album come first, then those of the
    preferred release countries, then those of the preferred release formats
    (``preferred_release_countries`` and ``preferred_release_formats``). The
    versions of a group are ordered by name, then by release ID.

    Returns ``(group, version)`` pairs, where ``version`` is a copy of an item
    of ``album.release_group.versions`` with its display name added. Returns an
    empty list for an album whose release group is not known yet.
    """
    release_group = album.release_group
    if release_group is None:
        return []
    config = get_config()
    album_tracks_count = album.get_num_total_files() or len(album.tracks)
    preferred_countries = set(config.setting['preferred_release_countries'])
    preferred_formats = set(config.setting['preferred_release_formats'])
    ORDER_BEFORE, ORDER_AFTER = 0, 1

    raw_nodes = getattr(release_group, '_release_nodes', None)
    file_metadata = _album_file_metadata(album) if isinstance(raw_nodes, dict) and raw_nodes else None
    versions: list[dict[str, Any]] = []
    for version in release_group.versions:
        if file_metadata is not None and (release_node := raw_nodes.get(version['id'])):
            versions.append({**version, 'score': _version_score(file_metadata, release_node)})
        else:
            versions.append(dict(version))

    alternatives: list[tuple[VersionGroup, dict[str, Any]]] = []
    for version in versions:
        trackmatch = countrymatch = formatmatch = ORDER_BEFORE
        if version['totaltracks'] != album_tracks_count:
            trackmatch = ORDER_AFTER
        if preferred_countries:
            countries = set(version['countries'])
            if not countries or not countries.intersection(preferred_countries):
                countrymatch = ORDER_AFTER
        if preferred_formats:
            formats = set(version['formats'])
            if not formats or not formats.intersection(preferred_formats):
                formatmatch = ORDER_AFTER
        alternatives.append(((trackmatch, countrymatch, formatmatch), version))
    names, shown = _format_version_names(
        versions,
        version_columns(config) if columns is None else columns,
    )
    named_alternatives: list[tuple[VersionGroup, NamedReleaseVersion]] = [
        (group, {**version, 'name': name, 'extra': _version_tooltip(version, fields)})
        for (group, version), name, fields in zip(alternatives, names, shown, strict=True)
    ]
    named_alternatives.sort(key=lambda item: (item[0], item[1]['name'], item[1]['id'], item[1]['extra']))
    return named_alternatives
