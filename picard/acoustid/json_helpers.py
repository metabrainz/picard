# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2018-2020, 2023, 2026 Philipp Wolfer
# Copyright (C) 2020 Ray Bouchard
# Copyright (C) 2020-2021, 2025-2026 Laurent Monin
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


from typing import Any


"""
The idea here is to bring the data returned by the AcoustID service into the
same format as the JSON result from the MB web service. Below methods help us
to do that conversion process.
"""


def _make_releases_node(recording: dict[str, Any]) -> list[dict[str, Any]]:
    release_list = []
    for release_group in recording['releasegroups']:
        for release in release_group['releases']:
            release_mb: dict[str, Any] = {}
            release_mb['id'] = release['id']
            release_mb['release-group'] = {}
            release_mb['release-group']['id'] = release_group['id']
            if 'type' in release_group:
                release_mb['release-group']['primary-type'] = release_group['type']
            if 'secondarytypes' in release_group:
                release_mb['release-group']['secondary-types'] = release_group['secondarytypes']
            if 'title' in release:
                release_mb['title'] = release['title']
            else:
                release_mb['title'] = release_group['title']

            if 'country' in release:
                release_mb['country'] = release['country']

            if 'date' in release:
                release_mb['date'] = release['date']

            if 'medium_count' in release:
                release_mb['medium-count'] = release['medium_count']

            if 'track_count' in release:
                release_mb['track-count'] = release['track_count']

            release_mb['media'] = []
            for medium in release['mediums']:
                media_mb: dict[str, Any] = {}
                if 'format' in medium:
                    media_mb['format'] = medium['format']

                if 'track_count' in medium:
                    media_mb['track-count'] = medium['track_count']

                if 'position' in medium:
                    media_mb['position'] = medium['position']

                if 'tracks' in medium:
                    media_mb['track'] = medium['tracks']
                    for track_mb in media_mb['track']:
                        position = track_mb['position']
                        if position is not None:
                            if 'track-offset' not in media_mb:
                                media_mb['track-offset'] = position - 1
                            track_mb['number'] = str(position)

                release_mb['media'].append(media_mb)

            # AcoustId service is returning country/date as attrib of the release, but really, according to MusicBrainz database schema definition,
            # https://musicbrainz.org/doc/MusicBrainz_Database/Schema
            # Its a one-to-many sub attribute in release events.
            # They do return the releaseevents, but seem to be copying the first one on to the release.
            # So if we have releaseevents, then use them to create multiple records, and ignore what is coming on the release
            if release.get('releaseevents'):
                for releaseevent in release['releaseevents']:
                    # Each release event is its own release: without a copy
                    # every entry ends up pointing at the same dict and shows
                    # the country and date of the last event.
                    release_event_mb = dict(release_mb)
                    release_event_mb['country'] = releaseevent.get('country', '')
                    release_event_mb['date'] = releaseevent.get('date', '')
                    release_list.append(release_event_mb)
            else:
                release_list.append(release_mb)

    return release_list


def _make_artist_node(artist: dict[str, Any]) -> dict[str, str]:
    artist_node = {
        'name': artist['name'],
        'sort-name': artist['name'],
        'id': artist['id'],
    }
    return artist_node


def _make_artist_credit_node(artists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    artist_list = []
    for i, artist in enumerate(artists):
        node: dict[str, Any] = {
            'artist': _make_artist_node(artist),
            'name': artist['name'],
        }
        if i > 0:
            node['joinphrase'] = '; '
        artist_list.append(node)
    return artist_list


def parse_recording(recording: dict[str, Any]) -> dict[str, Any] | None:
    if 'id' not in recording:  # we have no metadata for this recording
        return None

    recording_mb: dict[str, Any] = {
        'id': recording['id'],
    }

    if 'title' in recording:
        recording_mb['title'] = recording['title']

    if 'artists' in recording:
        recording_mb['artist-credit'] = _make_artist_credit_node(recording['artists'])

    if 'releasegroups' in recording:
        recording_mb['releases'] = _make_releases_node(recording)

    if 'duration' in recording:
        try:
            recording_mb['length'] = int(recording['duration']) * 1000
        except TypeError:
            pass

    if 'sources' in recording:
        recording_mb['sources'] = recording['sources']

    return recording_mb


def recording_has_metadata(recording: dict[str, Any]) -> bool:
    return 'id' in recording and recording.get('title') is not None
