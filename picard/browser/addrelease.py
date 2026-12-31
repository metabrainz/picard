# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2021-2023, 2025-2026 Philipp Wolfer
# Copyright (C) 2021-2026 Laurent Monin
# Copyright (C) 2022 Bob Swift
# Copyright (C) 2022 jesus2099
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


from collections.abc import Mapping
from dataclasses import dataclass
from operator import attrgetter
import re
from secrets import token_bytes
from types import ModuleType
from typing import (
    Any,
    Literal,
    TypeVar,
)

from picard import (
    log,
    tagger_instance,
)
from picard.browser.addrelease_page import render_review_page
from picard.config import get_config
from picard.const import BROWSER_INTEGRATION_LOCALHOST
from picard.const.language_names import LANGUAGE_NAMES
from picard.i18n import gettext as _
from picard.metadata import Metadata
from picard.util import (
    format_time,
    mbid_validate,
)
from picard.util.mbserver import build_submission_url
from picard.util.webbrowser2 import open


jwt: ModuleType | None = None
try:
    import jwt  # type: ignore[unresolved-import,no-redef]
    import jwt.exceptions  # type: ignore[unresolved-import,no-redef]
except ImportError:
    log.debug("PyJWT not available, addrelease functionality disabled")

__key = token_bytes()  # Generating a new secret on each startup
__algorithm = 'HS256'

ArtistTagChoice = Literal['auto', 'artists', 'artist']
DateTagChoice = Literal['auto', 'releasedate', 'date']
JoinModeChoice = Literal['credit', 'custom']

ARTIST_TAG_CHOICES: tuple[ArtistTagChoice, ...] = ('auto', 'artists', 'artist')
DATE_TAG_CHOICES: tuple[DateTagChoice, ...] = ('auto', 'releasedate', 'date')
JOIN_MODE_CHOICES: tuple[JoinModeChoice, ...] = ('credit', 'custom')
SEEDING_OPTION_QUERY_KEYS = ('split_artists', 'join_mode', 'join_phrase', 'artist_tag', 'date_tag')

_ChoiceT = TypeVar('_ChoiceT', bound=str)


class InvalidTokenError(Exception):
    pass


class NotFoundError(Exception):
    pass


def _parse_bool_arg(args: Mapping[str, list[str]], key: str, default: bool) -> bool:
    values = args.get(key)
    if not values:
        return default
    val = values[-1].strip().lower()
    if val in {'1', 'true', 'yes', 'on'}:
        return True
    if val in {'0', 'false', 'no', 'off'}:
        return False
    return default


def _parse_choice_arg(
    args: Mapping[str, list[str]],
    key: str,
    choices: tuple[_ChoiceT, ...],
    default: _ChoiceT,
) -> _ChoiceT:
    values = args.get(key)
    if not values:
        return default
    val = values[-1]
    for choice in choices:
        if val == choice:
            return choice
    return default


def _coerce_choice(value: Any, choices: tuple[_ChoiceT, ...], default: _ChoiceT) -> _ChoiceT:
    if isinstance(value, str):
        for choice in choices:
            if value == choice:
                return choice
    return default


@dataclass(frozen=True)
class SeedingOptions:
    """User-configurable choices controlling how metadata is seeded to MusicBrainz."""

    split_artists: bool = True
    join_phrase: str | None = None
    artist_tag: ArtistTagChoice = 'auto'
    date_tag: DateTagChoice = 'auto'

    @classmethod
    def from_query_args(cls, args: Mapping[str, list[str]] | None) -> 'SeedingOptions':
        """Build SeedingOptions from parsed URL query arguments, ignoring invalid values."""
        if not args:
            return cls()

        defaults = cls()

        join_mode = _parse_choice_arg(args, 'join_mode', JOIN_MODE_CHOICES, 'credit')
        join_phrase: str | None = defaults.join_phrase
        if join_mode == 'custom':
            join_phrase = args['join_phrase'][-1] if args.get('join_phrase') else ''

        return cls(
            split_artists=_parse_bool_arg(args, 'split_artists', defaults.split_artists),
            join_phrase=join_phrase,
            artist_tag=_parse_choice_arg(args, 'artist_tag', ARTIST_TAG_CHOICES, defaults.artist_tag),
            date_tag=_parse_choice_arg(args, 'date_tag', DATE_TAG_CHOICES, defaults.date_tag),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize options for storage in Picard's persistent config."""
        return {
            'split_artists': self.split_artists,
            'join_phrase': self.join_phrase,
            'artist_tag': self.artist_tag,
            'date_tag': self.date_tag,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> 'SeedingOptions':
        """Deserialize options from persistent config, falling back to defaults."""
        if not isinstance(data, Mapping):
            return cls()

        defaults = cls()
        raw_split = data.get('split_artists', defaults.split_artists)
        split_artists = raw_split if isinstance(raw_split, bool) else defaults.split_artists
        raw_join = data.get('join_phrase', defaults.join_phrase)
        join_phrase = raw_join if (raw_join is None or isinstance(raw_join, str)) else defaults.join_phrase

        return cls(
            split_artists=split_artists,
            join_phrase=join_phrase,
            artist_tag=_coerce_choice(data.get('artist_tag'), ARTIST_TAG_CHOICES, defaults.artist_tag),
            date_tag=_coerce_choice(data.get('date_tag'), DATE_TAG_CHOICES, defaults.date_tag),
        )


DEFAULT_SEEDING_OPTIONS = SeedingOptions()


def _options_config_key(is_release: bool) -> str:
    return 'addrelease_release_options' if is_release else 'addrelease_recording_options'


def _load_saved_options(is_release: bool) -> SeedingOptions:
    config = get_config()
    return SeedingOptions.from_dict(config.persist[_options_config_key(is_release)])


def _save_options(options: SeedingOptions, is_release: bool) -> None:
    config = get_config()
    config.persist[_options_config_key(is_release)] = options.to_dict()


def is_available():
    return jwt is not None


def is_enabled():
    tagger = tagger_instance()
    return tagger.browser_integration.is_running


def submit_cluster(cluster):
    _open_url_with_token({'cluster': hash(cluster)})


def submit_file(file, as_release=False):
    _open_url_with_token({'file': file.filename, 'as_release': as_release})


def serve_form(token, options: SeedingOptions | None = None):
    assert jwt, "jwt is not available"
    try:
        payload = jwt.decode(token, __key, algorithms=__algorithm)
        log.debug("received JWT token %r", payload)
        tagger = tagger_instance()
        tport = tagger.browser_integration.port
        if 'cluster' in payload:
            cluster = _find_cluster(tagger, payload['cluster'])
            if not cluster:
                raise NotFoundError("Cluster not found")
            resolved = _load_saved_options(True) if options is None else options
            if options is not None:
                _save_options(resolved, True)
            return _get_cluster_form(cluster, tport, token=token, options=resolved)
        elif 'file' in payload:
            file = _find_file(tagger, payload['file'])
            if not file:
                raise NotFoundError("File not found")
            if payload.get('as_release', False):
                resolved = _load_saved_options(True) if options is None else options
                if options is not None:
                    _save_options(resolved, True)
                return _get_file_as_release_form(file, tport, token=token, options=resolved)
            else:
                resolved = _load_saved_options(False) if options is None else options
                if options is not None:
                    _save_options(resolved, False)
                return _get_file_as_recording_form(file, tport, token=token, options=resolved)
        else:
            raise InvalidTokenError
    except jwt.exceptions.InvalidTokenError as e:
        raise InvalidTokenError from e


def _generate_token(payload):
    assert jwt, "jwt is not available"
    token = jwt.encode(payload, __key, algorithm=__algorithm)
    if isinstance(token, bytes):  # For compatibility with PyJWT 1.x
        token = token.decode()
    return token


def _open_url_with_token(payload):
    token = _generate_token(payload)
    browser_integration = tagger_instance().browser_integration
    url = f'http://{BROWSER_INTEGRATION_LOCALHOST}:{browser_integration.port}/add?token={token}'
    open(url)


def _find_cluster(tagger, cluster_hash):
    for cluster in tagger.clusters:
        if hash(cluster) == cluster_hash:
            return cluster
    return None


def _find_file(tagger, path):
    return tagger.files.get(path, None)


def _get_cluster_form(
    cluster,
    tport,
    token: str = '',
    options: SeedingOptions = DEFAULT_SEEDING_OPTIONS,
):
    return _get_form(
        _("Add cluster as release"),
        '/release/add',
        _get_cluster_data(cluster, options=options),
        {'tport': tport},
        token=token,
        options=options,
        is_release=True,
    )


def _get_file_as_release_form(
    file,
    tport,
    token: str = '',
    options: SeedingOptions = DEFAULT_SEEDING_OPTIONS,
):
    return _get_form(
        _("Add file as release"),
        '/release/add',
        _get_file_as_release_data(file, options=options),
        {'tport': tport},
        token=token,
        options=options,
        is_release=True,
    )


def _get_file_as_recording_form(
    file,
    tport,
    token: str = '',
    options: SeedingOptions = DEFAULT_SEEDING_OPTIONS,
):
    data = _get_file_as_recording_data(file, options=options)
    return _get_form(
        _("Add file as recording"),
        '/recording/create',
        data,
        {'tport': tport},
        # The artist MBID is only read from the query string (MBS-14038)
        method='get' if 'artist' in data else 'post',
        token=token,
        options=options,
        is_release=False,
    )


def _get_cluster_data(cluster, options: SeedingOptions = DEFAULT_SEEDING_OPTIONS):
    # See https://musicbrainz.org/doc/Development/Release_Editor_Seeding
    metadata = cluster.metadata
    data = {
        'name': metadata['album'],
        **_artist_credit_data('artist_credit', metadata, 'albumartist', options=options),
    }

    _add_track_data(data, cluster.files, options=options)
    return data


def _get_file_as_release_data(file, options: SeedingOptions = DEFAULT_SEEDING_OPTIONS):
    # See https://musicbrainz.org/doc/Development/Release_Editor_Seeding
    metadata = file.metadata
    if options.artist_tag == 'artists':
        artist_tag = (
            'albumartist'
            if _clean_values(metadata.getall('albumartists')) or _clean_values(metadata.getall('albumartist'))
            else 'artist'
        )
    else:
        artist_tag = 'albumartist' if _clean_values(metadata.getall('albumartist')) else 'artist'
    data = {
        'name': metadata['album'] or metadata['title'],
        **_artist_credit_data('artist_credit', metadata, artist_tag, options=options),
    }

    _add_track_data(data, [file], options=options)
    return data


def _get_file_as_recording_data(file, options: SeedingOptions = DEFAULT_SEEDING_OPTIONS):
    metadata = file.metadata
    artist_credit = _artist_credit_data('edit-recording.artist_credit', metadata, 'artist', options=options)
    # The recording form has no MBID field in its artist credit (MBS-14038),
    # only the 'artist' parameter, which links a single artist
    mbids = [artist_credit.pop(name) for name in list(artist_credit) if name.endswith('.mbid')]
    data = {
        'edit-recording.name': metadata['title'],
        **artist_credit,
        'edit-recording.length': format_time(file.metadata.length),
    }
    if len(mbids) == 1:
        data['artist'] = mbids[0]
    return data


def _artist_credit_data(
    prefix: str,
    metadata: Metadata,
    tag: str,
    options: SeedingOptions = DEFAULT_SEEDING_OPTIONS,
) -> dict[str, str]:
    """Returns seeding fields for an artist credit with one name per artist.

    `tag` is 'artist' or 'albumartist'. By default (`SeedingOptions()`), if
    `tag` holds a single credit like "A feat. B" and the plural tag
    ('artists' / 'albumartists') lists the names, the join phrases are taken
    from the credit. Otherwise the names are joined as "A, B & C". No name at
    all seeds a single empty name. Artist MBIDs are added when there is one for
    each name, see `_artist_mbids()`. `options` can disable splitting, force
    reading the singular or plural tag, or override the join phrase.
    """
    credits = _clean_values(metadata.getall(tag))
    plural = _clean_values(metadata.getall(tag + 's'))

    join_phrases: list[str] | None = None
    if options.artist_tag == 'artist':
        names = credits or ['']
    elif options.artist_tag == 'artists':
        names = plural or credits or ['']
    elif len(credits) == 1 and len(plural) > 1:
        names = plural
    else:
        names = credits or ['']

    if not options.split_artists:
        if options.artist_tag == 'auto' and len(credits) == 1:
            names = [credits[0]]
        elif len(names) > 1:
            sep = options.join_phrase if options.join_phrase is not None else ', '
            names = [sep.join(names)]
        join_phrases = ['']
    elif options.join_phrase is not None:
        join_phrases = [options.join_phrase] * (len(names) - 1) + ['']
    else:
        if options.artist_tag != 'artist' and len(credits) == 1 and len(plural) > 1:
            join_phrases = _split_credit(credits[0], names)
        if join_phrases is None:
            join_phrases = [', '] * (len(names) - 2) + [' & ', ''] if len(names) > 1 else ['']

    mbids = _artist_mbids(metadata, tag, names)
    data = {}
    for i, (name, join_phrase) in enumerate(zip(names, join_phrases, strict=True)):
        # Without 'name' the credit falls back to the artist's current name
        # once the artist is linked; 'artist.name' prefills the artist search
        data[f'{prefix}.names.{i}.name'] = name
        data[f'{prefix}.names.{i}.artist.name'] = name
        if mbids:
            data[f'{prefix}.names.{i}.mbid'] = mbids[i]
        if join_phrase:
            data[f'{prefix}.names.{i}.join_phrase'] = join_phrase
    return data


def _artist_mbids(metadata: Metadata, tag: str, names: list[str]) -> list[str]:
    """Returns the artist MBIDs for `names` from 'musicbrainz_artistid' or
    'musicbrainz_albumartistid', or an empty list unless there is exactly one
    valid MBID per name. MBIDs are paired with names by position, assuming
    the ID tag lists the artists in the same order as `names`."""
    mbids = _clean_values(metadata.getall(f'musicbrainz_{tag}id'))
    if names != [''] and len(mbids) == len(names) and all(mbid_validate(mbid) for mbid in mbids):
        return mbids
    return []


def _split_credit(credit: str, names: list[str]) -> list[str] | None:
    """Returns the join phrase after each name in credit, or None if the
    names do not appear in credit in order, starting at its beginning."""
    if not credit.startswith(names[0]):
        return None
    position = len(names[0])
    join_phrases = []
    for name in names[1:]:
        index = credit.find(name, position)
        if index < 0:
            return None
        join_phrases.append(credit[position:index])
        position = index + len(name)
    join_phrases.append(credit[position:])
    return join_phrases


def _clean_values(values: list[str]) -> list[str]:
    return [value.strip() for value in values if value.strip()]


def _valid_languages(values: list[str]) -> set[str]:
    """Returns normalized ISO 639-3 language codes recognized by MusicBrainz."""
    return {code for value in values if (code := value.strip().lower()) in LANGUAGE_NAMES}


def _parse_release_date(metadata: Metadata, date_tag: DateTagChoice) -> 'PartialDate | None':
    if date_tag == 'releasedate':
        return PartialDate.parse(metadata['releasedate'])
    if date_tag == 'date':
        return PartialDate.parse(metadata['date'])
    return PartialDate.parse(metadata['releasedate']) or PartialDate.parse(metadata['date'])


def _add_track_data(data, files, options: SeedingOptions = DEFAULT_SEEDING_OPTIONS):
    def mkey(disc, track, name):
        return 'mediums.%i.track.%i.%s' % (disc, track, name)

    labels = set()
    release_dates = set()
    languages = set()
    barcode = None

    disc_counter = 0
    track_counter = 0
    last_discnumber = None
    for f in sorted(files, key=attrgetter('discnumber', 'tracknumber')):
        m = f.metadata
        discnumber = f.discnumber
        if last_discnumber is not None and discnumber != last_discnumber:
            disc_counter += 1
            track_counter = 0
        last_discnumber = discnumber
        if m['label'] or m['catalognumber']:
            labels.add((m['label'], m['catalognumber']))
        if m['barcode']:
            barcode = m['barcode']
        if m['discsubtitle'] and not data.get(f'mediums.{disc_counter}.name'):
            data[f'mediums.{disc_counter}.name'] = m['discsubtitle']
        if m['media'] and not data.get(f'mediums.{disc_counter}.format'):
            data[f'mediums.{disc_counter}.format'] = m['media']
        if date := _parse_release_date(m, options.date_tag):
            release_dates.add((date, m['releasecountry']))
        # ~releaselanguage is a hidden (unsaved) variable, so this only applies
        # to files still matched to an album in memory.
        if release_languages := _valid_languages(m.getall('~releaselanguage')):
            languages.update(release_languages)
        # In Picard `language` is the work (lyrics) language rather than the
        # release title language, but they usually match (see PICARD-2244).
        elif track_languages := _valid_languages(m.getall('language')):
            languages.update(track_languages)
        data[mkey(disc_counter, track_counter, 'name')] = m['title']
        data.update(
            _artist_credit_data(mkey(disc_counter, track_counter, 'artist_credit'), m, 'artist', options=options)
        )
        data[mkey(disc_counter, track_counter, 'number')] = m['tracknumber'] or str(track_counter + 1)
        data[mkey(disc_counter, track_counter, 'length')] = str(m.length)
        if m['musicbrainz_recordingid']:
            data[mkey(disc_counter, track_counter, 'recording')] = m['musicbrainz_recordingid']
        track_counter += 1

    for i, label in enumerate(labels):
        (label, catalog_number) = label
        data['labels.%i.name' % i] = label
        data['labels.%i.catalog_number' % i] = catalog_number

    if barcode:
        data['barcode'] = barcode

    # Only use the date if it is not ambiguous
    if len(release_dates) == 1:
        date, country = release_dates.pop()
        if date.year:
            data['events.0.date.year'] = str(date.year)
            if date.month:
                data['events.0.date.month'] = str(date.month)
                if date.day:
                    data['events.0.date.day'] = str(date.day)
        if country:
            data['events.0.country'] = country

    # Drop 'zxx' (no linguistic content) and 'und' (undetermined): the release
    # language is for titles, not lyrics, and 'und' conveys no useful info.
    # Only seed the language if it is not ambiguous.
    languages -= {'zxx', 'und'}
    if len(languages) == 1:
        data['language'] = next(iter(languages))


def _get_form(
    title,
    action,
    form_data,
    query_args=None,
    method='post',
    token: str = '',
    options: SeedingOptions = DEFAULT_SEEDING_OPTIONS,
    is_release: bool = True,
):
    if method == 'get' and query_args:
        # A GET form replaces the query string of its action with the form data
        form_data = {**{name: str(value) for name, value in query_args.items()}, **form_data}
        query_args = None
    return render_review_page(
        title=title,
        form_data=form_data,
        token=token,
        options=options,
        is_release=is_release,
        submit_action=build_submission_url(action, query_args),
        submit_method=method,
    )


@dataclass(frozen=True)
class PartialDate:
    year: int | None
    month: int | None
    day: int | None

    _re_partial_date = re.compile(r'(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?')

    @classmethod
    def parse(cls, date) -> 'PartialDate | None':
        """Parses a partial date in the form YYYY-mm-dd, where both mm and dd are optional.

        E.g. 2026-01-05, 2026-01 and 2026 are all valid partial dates.

        Returns a PartialDate or None, if the input has an invalid format.
        """
        if match := cls._re_partial_date.match(date):
            parts = map(lambda n: int(n) if n else None, match.groups())
            return cls(*parts)
        else:
            return None
