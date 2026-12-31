# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2021, 2025-2026 Philipp Wolfer
# Copyright (C) 2021-2022, 2025-2026 Laurent Monin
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


from html import escape
import unittest
from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.browser.addrelease import (
    InvalidTokenError,
    NotFoundError,
    SeedingOptions,
    _add_track_data,
    _artist_credit_data,
    _generate_token,
    _get_cluster_data,
    _get_file_as_recording_data,
    _get_file_as_release_data,
    is_available,
    is_enabled,
    jwt,
    serve_form,
    submit_cluster,
    submit_file,
)
from picard.browser.addrelease_page import (
    _HIDDEN_INPUT_TEMPLATE,
    _format_mbid_badge,
    _format_track_length,
)
from picard.metadata import Metadata


ARTIST_ID_A = 'f59c5520-5f46-4d2c-b2c4-822eabf53419'
ARTIST_ID_B = '83d91898-7763-47d7-b03b-b92132375c47'


@unittest.skipIf(jwt is None, "PyJWT not available")
class AddReleaseTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.browser.addrelease')
        self.tagger.browser_integration = MagicMock()

    def test_is_available(self):
        self.assertTrue(is_available())

    def test_is_enabled(self):
        self.tagger.browser_integration.is_running = True
        self.assertTrue(is_enabled())

    def test_is_not_enabled(self):
        self.tagger.browser_integration.is_running = False
        self.assertFalse(is_enabled())

    @patch('picard.browser.addrelease._open_url_with_token')
    def test_submit_cluster(self, mock_open_url):
        cluster = MagicMock()
        submit_cluster(cluster)
        expected = {'cluster': hash(cluster)}
        mock_open_url.assert_called_with(expected)

    @patch('picard.browser.addrelease._open_url_with_token')
    def test_submit_file(self, mock_open_url):
        file = MagicMock()
        file.filename = '/some/file'
        submit_file(file, as_release=True)
        expected = {'file': file.filename, 'as_release': True}
        mock_open_url.assert_called_with(expected)


@unittest.skipIf(jwt is None, "PyJWT not available")
class ServeFormTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.browser.addrelease')
        self.tagger.browser_integration = MagicMock()
        self.tagger.clusters = []
        self.set_config_values(
            {
                'server_host': 'musicbrainz.org',
                'use_server_for_submission': False,
            }
        )

    def test_invalid_jwt(self):
        invalid_token = jwt.encode({'cluster': ''}, 'invalidkey' * 4, algorithm='HS256')
        with self.assertRaises(InvalidTokenError):
            serve_form(invalid_token)

    def test_invalid_payload(self):
        token = _generate_token({})
        with self.assertRaises(InvalidTokenError):
            serve_form(token)

    def test_cluster_not_found(self):
        token = _generate_token({'cluster': 'doesnotexist'})
        with self.assertRaises(NotFoundError):
            serve_form(token)

    def test_cluster(self):
        cluster = MagicMock()
        file1 = MagicMock()
        file1.metadata = Metadata(
            {
                'tracknumber': 'A',
                'discnumber': '2',
                'title': 'Song 2',
                'label': 'The Label',
                'catalognumber': '12345',
                'barcode': '67890',
                'musicbrainz_recordingid': 'abc',
            }
        )
        file1.discnumber = 2
        file1.tracknumber = 1
        file2 = MagicMock()
        file2.discnumber = 1
        file2.tracknumber = 1
        file2.metadata = Metadata(
            {
                'tracknumber': '1',
                'discnumber': '1',
                'title': 'Song 1',
            }
        )
        cluster.files = [file1, file2]
        cluster.metadata = Metadata(
            {
                'album': 'The Album',
                'albumartist': 'The Artist',
            }
        )
        self.tagger.clusters.append(cluster)
        token = _generate_token({'cluster': hash(cluster)})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'name': cluster.metadata['album'],
                'artist_credit.names.0.artist.name': cluster.metadata['albumartist'],
                'mediums.0.track.0.name': file2.metadata['title'],
                'mediums.0.track.0.number': file2.metadata['tracknumber'],
                'mediums.1.track.0.name': file1.metadata['title'],
                'mediums.1.track.0.number': file1.metadata['tracknumber'],
            },
        )

    def test_file_not_found(self):
        token = _generate_token({'file': 'doesnotexist'})
        with self.assertRaises(NotFoundError):
            serve_form(token)

    def test_file(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'artist': 'The Artist',
            }
        )
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'edit-recording.name': file.metadata['title'],
                'edit-recording.artist_credit.names.0.artist.name': file.metadata['artist'],
                'edit-recording.length': '1:42',
            },
        )

    def test_file_as_release(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'artist': 'The Artist',
            }
        )
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename, 'as_release': True})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'name': file.metadata['title'],
                'artist_credit.names.0.name': file.metadata['artist'],
                'artist_credit.names.0.artist.name': file.metadata['artist'],
            },
        )

    def test_cluster_multiple_artists(self):
        cluster = MagicMock()
        file1 = MagicMock()
        file1.discnumber = 1
        file1.tracknumber = 1
        file1.metadata = Metadata(
            {
                'tracknumber': '1',
                'title': 'Song 1',
                'artist': ['Lappy', 'Diana Garnet'],
            }
        )
        cluster.files = [file1]
        cluster.metadata = Metadata(
            {
                'album': 'The Album',
                'albumartist': ['Lappy', 'Diana Garnet', 'Autodidactic Studios'],
            }
        )
        self.tagger.clusters.append(cluster)
        token = _generate_token({'cluster': hash(cluster)})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'artist_credit.names.0.artist.name': 'Lappy',
                'artist_credit.names.0.join_phrase': ', ',
                'artist_credit.names.1.artist.name': 'Diana Garnet',
                'artist_credit.names.1.join_phrase': ' & ',
                'artist_credit.names.2.artist.name': 'Autodidactic Studios',
                'mediums.0.track.0.artist_credit.names.0.name': 'Lappy',
                'mediums.0.track.0.artist_credit.names.0.artist.name': 'Lappy',
                'mediums.0.track.0.artist_credit.names.0.join_phrase': ' & ',
                'mediums.0.track.0.artist_credit.names.1.name': 'Diana Garnet',
                'mediums.0.track.0.artist_credit.names.1.artist.name': 'Diana Garnet',
            },
        )
        self.assertNotIn('artist_credit.names.2.join_phrase', form)
        self.assertNotIn('mediums.0.track.0.artist_credit.names.1.join_phrase', form)

    def test_file_multiple_artists(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'artist': ['Lappy', 'Diana Garnet'],
            }
        )
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'edit-recording.artist_credit.names.0.artist.name': 'Lappy',
                'edit-recording.artist_credit.names.0.join_phrase': ' & ',
                'edit-recording.artist_credit.names.1.artist.name': 'Diana Garnet',
            },
        )
        self.assertNotIn('edit-recording.artist_credit.names.1.join_phrase', form)

    def test_file_as_release_multiple_artists(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'artist': ['Lappy', 'Diana Garnet'],
            }
        )
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename, 'as_release': True})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'artist_credit.names.0.artist.name': 'Lappy',
                'artist_credit.names.0.join_phrase': ' & ',
                'artist_credit.names.1.artist.name': 'Diana Garnet',
            },
        )
        self.assertNotIn('artist_credit.names.1.join_phrase', form)

    def test_file_as_release_prefers_album_artists(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'albumartist': ['Lappy', 'Diana Garnet'],
                'artist': ['Autodidactic Studios', 'Someone Else'],
            }
        )
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename, 'as_release': True})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'artist_credit.names.0.artist.name': 'Lappy',
                'artist_credit.names.1.artist.name': 'Diana Garnet',
            },
        )
        self.assertNotIn('artist_credit.names.2.artist.name', form)

    def test_cluster_artist_ids(self):
        cluster = MagicMock()
        file1 = MagicMock()
        file1.discnumber = 1
        file1.tracknumber = 1
        file1.metadata = Metadata(
            {
                'tracknumber': '1',
                'title': 'Song 1',
                'artist': 'Lappy',
                'musicbrainz_artistid': ARTIST_ID_A,
            }
        )
        cluster.files = [file1]
        cluster.metadata = Metadata(
            {
                'album': 'The Album',
                'albumartist': ['Lappy', 'Diana Garnet'],
                'musicbrainz_albumartistid': [ARTIST_ID_A, ARTIST_ID_B],
            }
        )
        self.tagger.clusters.append(cluster)
        token = _generate_token({'cluster': hash(cluster)})
        form = serve_form(token)
        self._validate_form(
            form,
            expected_fields={
                'artist_credit.names.0.name': 'Lappy',
                'artist_credit.names.0.artist.name': 'Lappy',
                'artist_credit.names.0.mbid': ARTIST_ID_A,
                'artist_credit.names.1.name': 'Diana Garnet',
                'artist_credit.names.1.artist.name': 'Diana Garnet',
                'artist_credit.names.1.mbid': ARTIST_ID_B,
                'mediums.0.track.0.artist_credit.names.0.name': 'Lappy',
                'mediums.0.track.0.artist_credit.names.0.mbid': ARTIST_ID_A,
            },
        )

    def test_file_artist_id(self):
        self.tagger.browser_integration.port = 8000
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'artist': 'The Artist',
                'musicbrainz_artistid': ARTIST_ID_A,
            }
        )
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        form = serve_form(token)
        # The recording form reads the artist MBID from the query string only
        self.assertIn('<form id="mb-submit-form" action="https://musicbrainz.org/recording/create" method="get">', form)
        self._validate_form(
            form,
            expected_fields={
                'artist': ARTIST_ID_A,
                'tport': '8000',
                'edit-recording.name': 'A Song',
                'edit-recording.artist_credit.names.0.name': 'The Artist',
                'edit-recording.artist_credit.names.0.artist.name': 'The Artist',
                'edit-recording.length': '1:42',
            },
        )
        self.assertNotIn('.mbid', form)

    def test_file_multiple_artist_ids(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'A Song',
                'artist': ['Lappy', 'Diana Garnet'],
                'musicbrainz_artistid': [ARTIST_ID_A, ARTIST_ID_B],
            }
        )
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        form = serve_form(token)
        self.assertIn('method="post"', form)
        self.assertNotIn('name="artist"', form)
        self.assertNotIn(ARTIST_ID_A, form)

    def _make_cluster(self, *languages):
        cluster = MagicMock()
        cluster.files = []
        for idx, language in enumerate(languages, start=1):
            file = MagicMock()
            file.discnumber = 1
            file.tracknumber = idx
            file.metadata = Metadata({'tracknumber': str(idx), 'title': f'Song {idx}', 'language': language})
            cluster.files.append(file)
        cluster.metadata = Metadata({'album': 'The Album', 'albumartist': 'The Artist'})
        self.tagger.clusters.append(cluster)
        return cluster

    def _make_file(self, language, length=0):
        file = MagicMock()
        file.filename = '/some/file'
        file.discnumber = 1
        file.tracknumber = 1
        file.metadata = Metadata({'title': 'A Song', 'artist': 'The Artist', 'language': language})
        file.metadata.length = length
        self.tagger.files = {file.filename: file}
        return file

    def test_cluster_language(self):
        cluster = self._make_cluster('eng', 'ENG')
        form = serve_form(_generate_token({'cluster': hash(cluster)}))
        self._validate_form(form, expected_fields={'language': 'eng'})

    def test_cluster_conflicting_languages(self):
        cluster = self._make_cluster('eng', 'jpn')
        form = serve_form(_generate_token({'cluster': hash(cluster)}))
        self.assertNotIn('name="language"', form)

    def test_file_as_release_language(self):
        file = self._make_file('jpn')
        form = serve_form(_generate_token({'file': file.filename, 'as_release': True}))
        self._validate_form(form, expected_fields={'language': 'jpn'})

    def test_file_as_recording_omits_language(self):
        file = self._make_file('eng', length=102000)
        form = serve_form(_generate_token({'file': file.filename}))
        self.assertNotIn('name="language"', form)

    def _validate_form(self, form, expected_fields=None):
        self.assertTrue(form.startswith('<!doctype html>'))
        self.assertIn('id="mb-submit-form"', form)
        if expected_fields:
            for name, value in expected_fields.items():
                self.assertIn(_HIDDEN_INPUT_TEMPLATE.format(name=escape(name), value=escape(value)), form)


class ArtistCreditDataTest(PicardTestCase):
    @subtest_cases(
        "tag,tags,expected",
        {
            'single artist': ('artist', {'artist': 'A'}, {'names.0.name': 'A'}),
            'no artist': ('artist', {}, {'names.0.name': ''}),
            'multi-valued artist': (
                'artist',
                {'artist': ['A', 'B', 'C']},
                {
                    'names.0.name': 'A',
                    'names.0.join_phrase': ', ',
                    'names.1.name': 'B',
                    'names.1.join_phrase': ' & ',
                    'names.2.name': 'C',
                },
            ),
            'strips values and drops empty ones': (
                'artist',
                {'artist': ['A', '', ' B ']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' & ', 'names.1.name': 'B'},
            ),
            'only empty values': ('artist', {'artist': ['', ' ']}, {'names.0.name': ''}),
            'credit matches artists': (
                'artist',
                {'artist': 'A feat. B', 'artists': ['A', 'B']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' feat. ', 'names.1.name': 'B'},
            ),
            'trailing join phrase': (
                'artist',
                {'artist': 'A feat. B & friends', 'artists': ['A', 'B']},
                {
                    'names.0.name': 'A',
                    'names.0.join_phrase': ' feat. ',
                    'names.1.name': 'B',
                    'names.1.join_phrase': ' & friends',
                },
            ),
            'name not found': (
                'artist',
                {'artist': 'A feat. B', 'artists': ['A', 'C']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' & ', 'names.1.name': 'C'},
            ),
            'names out of order': (
                'artist',
                {'artist': 'B feat. A', 'artists': ['A', 'B']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' & ', 'names.1.name': 'B'},
            ),
            'text before first name': (
                'artist',
                {'artist': 'The A feat. B', 'artists': ['A', 'B']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' & ', 'names.1.name': 'B'},
            ),
            'artist and artists both multi-valued': (
                'artist',
                {'artist': ['A', 'B'], 'artists': ['X', 'Y', 'Z']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' & ', 'names.1.name': 'B'},
            ),
            'artist ids match names': (
                'artist',
                {'artist': ['A', 'B'], 'musicbrainz_artistid': [ARTIST_ID_A, ARTIST_ID_B]},
                {
                    'names.0.name': 'A',
                    'names.0.mbid': ARTIST_ID_A,
                    'names.0.join_phrase': ' & ',
                    'names.1.name': 'B',
                    'names.1.mbid': ARTIST_ID_B,
                },
            ),
            'artist ids match split credit': (
                'artist',
                {'artist': 'A feat. B', 'artists': ['A', 'B'], 'musicbrainz_artistid': [ARTIST_ID_A, ARTIST_ID_B]},
                {
                    'names.0.name': 'A',
                    'names.0.mbid': ARTIST_ID_A,
                    'names.0.join_phrase': ' feat. ',
                    'names.1.name': 'B',
                    'names.1.mbid': ARTIST_ID_B,
                },
            ),
            'album artist ids': (
                'albumartist',
                {'albumartist': 'A', 'musicbrainz_albumartistid': ARTIST_ID_A, 'musicbrainz_artistid': ARTIST_ID_B},
                {'names.0.name': 'A', 'names.0.mbid': ARTIST_ID_A},
            ),
            'fewer artist ids than names': (
                'artist',
                {'artist': ['A', 'B'], 'musicbrainz_artistid': ARTIST_ID_A},
                {'names.0.name': 'A', 'names.0.join_phrase': ' & ', 'names.1.name': 'B'},
            ),
            'invalid artist id': (
                'artist',
                {'artist': 'A', 'musicbrainz_artistid': 'not-an-mbid'},
                {'names.0.name': 'A'},
            ),
            'artist id without name': (
                'artist',
                {'musicbrainz_artistid': ARTIST_ID_A},
                {'names.0.name': ''},
            ),
            'album artist credit matches album artists': (
                'albumartist',
                {'albumartist': 'A x B', 'albumartists': ['A', 'B'], 'artists': ['X', 'Y']},
                {'names.0.name': 'A', 'names.0.join_phrase': ' x ', 'names.1.name': 'B'},
            ),
        },
    )
    def test_artist_credit_data(self, tag, tags, expected):
        # Each name is seeded as the credited name and as the artist name to search for
        artist_names = {k.replace('.name', '.artist.name'): v for k, v in expected.items() if k.endswith('.name')}
        self.assertEqual(
            _artist_credit_data('ac', Metadata(tags), tag),
            {f'ac.{k}': v for k, v in {**expected, **artist_names}.items()},
        )


class LanguageDataTest(PicardTestCase):
    @subtest_cases(
        "file_tags,expected",
        {
            'single valid language': ([{'language': 'eng'}], 'eng'),
            'normalizes case and whitespace': ([{'language': ' ENG '}], 'eng'),
            'no linguistic content code ignored': ([{'language': 'zxx'}], None),
            'instrumental track ignored': ([{'language': 'eng'}, {'language': 'zxx'}], 'eng'),
            'multiple languages code': ([{'language': 'mul'}], 'mul'),
            'undetermined code ignored': ([{'language': 'und'}], None),
            'undetermined ignored alongside valid language': ([{'language': 'eng'}, {'language': 'und'}], 'eng'),
            'same language across files': ([{'language': 'eng'}, {'language': 'ENG'}], 'eng'),
            'missing language on one file': ([{'language': 'eng'}, {}], 'eng'),
            'conflicting languages across files': ([{'language': 'eng'}, {'language': 'jpn'}], None),
            'conflicting multi-valued language': ([{'language': ['eng', 'fra']}], None),
            'identical multi-valued language': ([{'language': ['eng', ' ENG ']}], 'eng'),
            'invalid language name ignored': ([{'language': 'English'}], None),
            'two-letter code ignored': ([{'language': 'en'}], None),
            'bibliographic code ignored': ([{'language': 'ger'}], None),
            'id3v2.3 multi-value ignored': ([{'language': 'eng/jpn'}], None),
            'empty and whitespace ignored': ([{'language': ['', ' ']}], None),
            'valid language ignores invalid on another file': ([{'language': 'eng'}, {'language': 'invalid'}], 'eng'),
            'prefers releaselanguage over language': ([{'~releaselanguage': 'jpn', 'language': 'eng'}], 'jpn'),
            'falls back to language if releaselanguage invalid': (
                [{'~releaselanguage': 'invalid', 'language': 'fra'}],
                'fra',
            ),
            'no language tags': ([{}], None),
        },
    )
    def test_add_track_data_language(self, file_tags, expected):
        files = []
        for idx, tags in enumerate(file_tags, start=1):
            file = MagicMock()
            file.discnumber = 1
            file.tracknumber = idx
            file.metadata = Metadata({'tracknumber': str(idx), 'title': f'Song {idx}', **tags})
            files.append(file)
        data = {}
        _add_track_data(data, files)
        self.assertEqual(data.get('language'), expected)


class SeedingOptionsTest(PicardTestCase):
    def test_from_query_args_empty_returns_defaults(self):
        self.assertEqual(SeedingOptions.from_query_args(None), SeedingOptions())
        self.assertEqual(SeedingOptions.from_query_args({}), SeedingOptions())

    def test_from_query_args_valid_values(self):
        options = SeedingOptions.from_query_args(
            {
                'split_artists': ['0'],
                'join_mode': ['custom'],
                'join_phrase': [' & '],
                'artist_tag': ['artists'],
                'date_tag': ['date'],
            }
        )
        self.assertEqual(
            options,
            SeedingOptions(
                split_artists=False,
                join_phrase=' & ',
                artist_tag='artists',
                date_tag='date',
            ),
        )

    def test_from_query_args_hidden_plus_checkbox_uses_last_value(self):
        options = SeedingOptions.from_query_args(
            {
                'split_artists': ['0', '1'],
            }
        )
        self.assertTrue(options.split_artists)

    def test_from_query_args_empty_join_phrase_preserved_in_custom_mode(self):
        options = SeedingOptions.from_query_args({'join_mode': ['custom'], 'join_phrase': ['']})
        self.assertEqual(options.join_phrase, '')

    def test_from_query_args_join_phrase_ignored_without_custom_mode(self):
        self.assertIsNone(SeedingOptions.from_query_args({'join_phrase': [' / ']}).join_phrase)
        self.assertIsNone(SeedingOptions.from_query_args({'join_mode': ['credit'], 'join_phrase': [' / ']}).join_phrase)

    def test_from_query_args_invalid_values_fall_back_to_defaults(self):
        options = SeedingOptions.from_query_args(
            {
                'split_artists': ['maybe'],
                'join_mode': ['invalid'],
                'artist_tag': ['unknown'],
                'date_tag': ['invalid'],
            }
        )
        self.assertEqual(options, SeedingOptions())

    def test_to_dict_and_from_dict_roundtrip_and_fallback(self):
        options = SeedingOptions(split_artists=False, join_phrase=' / ', artist_tag='artists', date_tag='date')
        self.assertEqual(SeedingOptions.from_dict(options.to_dict()), options)
        self.assertEqual(SeedingOptions.from_dict(None), SeedingOptions())
        self.assertEqual(
            SeedingOptions.from_dict({'split_artists': 'bad', 'join_phrase': 123, 'artist_tag': 'x', 'date_tag': 'y'}),
            SeedingOptions(),
        )


class SeedingDataOptionsTest(PicardTestCase):
    def _make_file(self, metadata_dict, discnumber=1, tracknumber=1, length=120000):
        file = MagicMock()
        file.discnumber = discnumber
        file.tracknumber = tracknumber
        file.metadata = Metadata(metadata_dict)
        file.metadata.length = length
        return file

    def test_disable_split_artists(self):
        metadata = Metadata(
            {
                'artist': 'Alice feat. Bob',
                'artists': ['Alice', 'Bob'],
                'musicbrainz_artistid': [ARTIST_ID_A, ARTIST_ID_B],
            }
        )
        data = _artist_credit_data('ac', metadata, 'artist', options=SeedingOptions(split_artists=False))
        self.assertEqual(
            data,
            {
                'ac.names.0.name': 'Alice feat. Bob',
                'ac.names.0.artist.name': 'Alice feat. Bob',
            },
        )

    def test_disable_split_artists_multi_valued_tag_joins_with_phrase(self):
        metadata = Metadata({'artist': ['Alice', 'Bob']})
        data = _artist_credit_data(
            'ac',
            metadata,
            'artist',
            options=SeedingOptions(split_artists=False, join_phrase=' & '),
        )
        self.assertEqual(
            data,
            {
                'ac.names.0.name': 'Alice & Bob',
                'ac.names.0.artist.name': 'Alice & Bob',
            },
        )

    def test_override_join_phrase(self):
        metadata = Metadata({'artist': 'Alice feat. Bob', 'artists': ['Alice', 'Bob', 'Carol']})
        data = _artist_credit_data('ac', metadata, 'artist', options=SeedingOptions(join_phrase=' / '))
        self.assertEqual(data['ac.names.0.name'], 'Alice')
        self.assertEqual(data['ac.names.0.join_phrase'], ' / ')
        self.assertEqual(data['ac.names.1.name'], 'Bob')
        self.assertEqual(data['ac.names.1.join_phrase'], ' / ')
        self.assertEqual(data['ac.names.2.name'], 'Carol')
        self.assertNotIn('ac.names.2.join_phrase', data)

    def test_override_empty_join_phrase(self):
        metadata = Metadata({'artist': ['Alice', 'Bob']})
        data = _artist_credit_data('ac', metadata, 'artist', options=SeedingOptions(join_phrase=''))
        self.assertEqual(data['ac.names.0.name'], 'Alice')
        self.assertEqual(data['ac.names.1.name'], 'Bob')
        self.assertNotIn('ac.names.0.join_phrase', data)

    def test_artist_tag_explicit_selection(self):
        metadata = Metadata({'artist': 'Single Artist', 'artists': ['Multi 1', 'Multi 2']})

        data_artist = _artist_credit_data('ac', metadata, 'artist', options=SeedingOptions(artist_tag='artist'))
        self.assertEqual(data_artist['ac.names.0.name'], 'Single Artist')
        self.assertNotIn('ac.names.1.name', data_artist)

        data_artists = _artist_credit_data('ac', metadata, 'artist', options=SeedingOptions(artist_tag='artists'))
        self.assertEqual(data_artists['ac.names.0.name'], 'Multi 1')
        self.assertEqual(data_artists['ac.names.0.join_phrase'], ' & ')
        self.assertEqual(data_artists['ac.names.1.name'], 'Multi 2')

    def test_artist_tag_artists_falls_back_when_plural_missing(self):
        file1 = self._make_file(
            {
                'title': 'Song 1',
                'artist': 'Alice feat. Bob',
                'artists': ['Alice', 'Bob'],
            },
            tracknumber=1,
        )
        file2 = self._make_file(
            {
                'title': 'Song 2',
                'artist': 'Solo Artist',
            },
            tracknumber=2,
        )
        cluster = MagicMock()
        cluster.files = [file1, file2]
        # Cluster.metadata has albumartist but no albumartists
        cluster.metadata = Metadata({'album': 'The Album', 'albumartist': 'Album Artist'})

        data = _get_cluster_data(cluster, options=SeedingOptions(artist_tag='artists'))
        self.assertEqual(data['artist_credit.names.0.name'], 'Album Artist')
        self.assertEqual(data['artist_credit.names.0.artist.name'], 'Album Artist')
        self.assertEqual(data['mediums.0.track.0.artist_credit.names.0.name'], 'Alice')
        self.assertEqual(data['mediums.0.track.0.artist_credit.names.0.join_phrase'], ' feat. ')
        self.assertEqual(data['mediums.0.track.0.artist_credit.names.1.name'], 'Bob')
        self.assertEqual(data['mediums.0.track.1.artist_credit.names.0.name'], 'Solo Artist')
        self.assertEqual(data['mediums.0.track.1.artist_credit.names.0.artist.name'], 'Solo Artist')

    def test_artist_tag_artists_preserves_credit_join_phrases(self):
        metadata = Metadata({'artist': 'A feat. B', 'artists': ['A', 'B']})
        data = _artist_credit_data('ac', metadata, 'artist', options=SeedingOptions(artist_tag='artists'))
        self.assertEqual(data['ac.names.0.name'], 'A')
        self.assertEqual(data['ac.names.0.join_phrase'], ' feat. ')
        self.assertEqual(data['ac.names.1.name'], 'B')

        data_override = _artist_credit_data(
            'ac',
            metadata,
            'artist',
            options=SeedingOptions(artist_tag='artists', join_phrase=' / '),
        )
        self.assertEqual(data_override['ac.names.0.join_phrase'], ' / ')

    def test_date_tag_selection(self):
        file1 = self._make_file(
            {
                'title': 'Song',
                'releasedate': '2024-05-10',
                'date': '2020-01-02',
                'releasecountry': 'GB',
            }
        )
        cluster = MagicMock()
        cluster.files = [file1]
        cluster.metadata = Metadata({'album': 'Album', 'albumartist': 'Artist'})

        data_auto = _get_cluster_data(cluster, options=SeedingOptions(date_tag='auto'))
        self.assertEqual(data_auto['events.0.date.year'], '2024')
        self.assertEqual(data_auto['events.0.date.month'], '5')
        self.assertEqual(data_auto['events.0.date.day'], '10')

        data_date = _get_cluster_data(cluster, options=SeedingOptions(date_tag='date'))
        self.assertEqual(data_date['events.0.date.year'], '2020')
        self.assertEqual(data_date['events.0.date.month'], '1')
        self.assertEqual(data_date['events.0.date.day'], '2')

        file_no_releasedate = self._make_file({'title': 'Song', 'date': '2020-01-02'})
        cluster.files = [file_no_releasedate]
        data_releasedate_only = _get_cluster_data(cluster, options=SeedingOptions(date_tag='releasedate'))
        self.assertNotIn('events.0.date.year', data_releasedate_only)

    def test_file_as_release_and_recording_options(self):
        file = self._make_file(
            {
                'title': 'Single Track',
                'artist': 'Artist A feat. Artist B',
                'artists': ['Artist A', 'Artist B'],
                'musicbrainz_artistid': ARTIST_ID_A,
            },
            length=102000,
        )
        options = SeedingOptions(split_artists=False)

        release_data = _get_file_as_release_data(file, options=options)
        self.assertEqual(release_data['artist_credit.names.0.name'], 'Artist A feat. Artist B')
        self.assertNotIn('artist_credit.names.1.name', release_data)
        self.assertEqual(release_data['artist_credit.names.0.mbid'], ARTIST_ID_A)

        recording_data = _get_file_as_recording_data(file, options=options)
        self.assertEqual(recording_data['edit-recording.artist_credit.names.0.name'], 'Artist A feat. Artist B')
        self.assertEqual(recording_data['artist'], ARTIST_ID_A)
        self.assertEqual(recording_data['edit-recording.length'], '1:42')


def _badge(mbid):
    return (
        f'<a class="linked-badge" href="https://musicbrainz.org/artist/{mbid}" title="{mbid}" '
        'aria-label="MBID: open artist page" target="_blank" rel="noopener noreferrer">MBID</a>'
    )


class ReviewPageFormattingTest(PicardTestCase):
    def test_track_length_display_matches_musicbrainz(self):
        for length, expected in {
            '194159': ('3:14', '3:14.159'),
            '194500': ('3:15', '3:14.500'),  # halves round up, unlike round()
            '192500': ('3:13', '3:12.500'),
            '194000': ('3:14', ''),
            '999': ('999 ms', ''),
            '3723400': ('1:02:03', '1:02:03.400'),
            '0': ('', ''),
            '': ('', ''),
        }.items():
            with self.subTest(length=length):
                self.assertEqual(_format_track_length(length), expected)

    def test_mbid_badge_is_unlinked_when_mbid_is_invalid(self):
        self.assertEqual(
            _format_mbid_badge('not-"a"-uuid'),
            '<span class="linked-badge" title="not-&quot;a&quot;-uuid">MBID</span>',
        )


@unittest.skipIf(jwt is None, "PyJWT not available")
class ReviewPageTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.browser.addrelease')
        self.tagger.browser_integration = MagicMock()
        self.tagger.browser_integration.port = 8000
        self.tagger.clusters = []
        self.tagger.files = {}
        self.set_config_values(
            {
                'server_host': 'musicbrainz.org',
                'use_server_for_submission': False,
            }
        )

    def _make_cluster(self):
        cluster = MagicMock()
        file1 = MagicMock()
        file1.discnumber = 1
        file1.tracknumber = 1
        file1.metadata = Metadata(
            {
                'tracknumber': '1',
                'title': 'Track One',
                'artist': 'Alice feat. Bob',
                'artists': ['Alice', 'Bob'],
                'releasedate': '2024-05-10',
                'date': '2020-01-02',
                'releasecountry': 'GB',
                'language': 'eng',
                'barcode': '1234567890123',
                'label': 'Acme Records',
                'catalognumber': 'ACME-01',
                'media': 'CD',
                'discsubtitle': 'Main Disc',
            }
        )
        file1.metadata.length = 185000
        cluster.files = [file1]
        cluster.metadata = Metadata({'album': 'My Album', 'albumartist': 'Album Artist'})
        self.tagger.clusters.append(cluster)
        return cluster

    def test_release_review_page_renders_options_and_preview(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        html = serve_form(token)

        self.assertNotIn('document.forms[0].submit()', html)
        self.assertIn('<form id="seeding-options-form" action="/add" method="get" autocomplete="off">', html)
        self.assertIn(f'<input type="hidden" name="token" value="{escape(token)}">', html)
        self.assertIn(
            f'href="/add?token={escape(token)}&amp;split_artists=1&amp;artist_tag=auto&amp;join_mode=credit&amp;date_tag=auto"',
            html,
        )
        self.assertIn('id="split_artists" name="split_artists" value="1" checked', html)
        self.assertIn('<option value="credit" selected>', html)
        self.assertIn('id="join_phrase" name="join_phrase" value=""', html)
        # The hint is only shown when JavaScript is unavailable
        self.assertIn(
            '<noscript><span id="join_phrase_hint" class="hint">Used only when Custom is selected.</span></noscript>',
            html,
        )
        # The phrase input is greyed out by script, never disabled server-side
        self.assertIn("joinInput.disabled = joinMode.value !== 'custom'", html)
        self.assertNotIn('name="join_phrase" value="" disabled', html)
        self.assertIn(
            '<button type="submit" id="submit_btn" form="mb-submit-form" class="submit-btn" autocomplete="off">', html
        )
        self.assertLess(html.index('class="panel"'), html.index('id="seeding-options-form"'))
        # The submit button sits between the preview and the options form
        self.assertLess(html.index('class="submit-btn"'), html.index('id="seeding-options-form"'))
        self.assertGreater(html.index('class="submit-btn"'), html.index('</section>'))
        self.assertIn('Open release editor on MusicBrainz', html)
        self.assertIn('id="date_tag"', html)
        self.assertIn('My Album', html)
        self.assertIn('2024-05-10 (GB)', html)
        self.assertIn('Acme Records (ACME-01)', html)
        self.assertIn('1234567890123', html)
        self.assertIn('Medium 1 — CD · Main Disc', html)
        self.assertIn('<span class="artist-chip">Alice</span>', html)
        self.assertIn('<span class="join-phrase"> feat. </span>', html)
        self.assertIn('<span class="artist-chip">Bob</span>', html)
        self.assertIn('<td class="len">3:05</td>', html)
        self.assertIn('<th class="len">Length</th>', html)

    def test_release_review_page_reflects_custom_options(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        options = SeedingOptions(
            split_artists=False,
            artist_tag='artist',
            join_phrase=' / ',
            date_tag='date',
        )
        html = serve_form(token, options=options)

        self.assertNotIn('id="split_artists" name="split_artists" value="1" checked', html)
        self.assertIn('<option value="artist" selected>', html)
        self.assertIn('<option value="date" selected>', html)
        self.assertIn('<option value="custom" selected>', html)
        self.assertIn('id="join_phrase" name="join_phrase" value=" / "', html)
        self.assertIn('2020-01-02 (GB)', html)
        self.assertIn('<span class="artist-chip">Alice feat. Bob</span>', html)

    def test_empty_join_phrase_selects_custom_mode(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        html = serve_form(token, options=SeedingOptions(join_phrase=''))

        self.assertIn('<option value="custom" selected>', html)
        self.assertNotIn('name="join_phrase" value="" disabled', html)
        self.assertNotIn('<span class="join-phrase">', html)

    def test_recording_review_page_omits_date_tag_control(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata({'title': 'Solo Song', 'artist': 'The Artist'})
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        html = serve_form(token)

        self.assertNotIn('id="date_tag"', html)
        self.assertIn('Solo Song', html)
        self.assertIn('<span class="artist-chip">The Artist</span>', html)
        self.assertIn('1:42', html)

    def test_review_page_submits_directly_to_musicbrainz(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        html = serve_form(token)

        self.assertIn(
            '<form id="mb-submit-form" action="https://musicbrainz.org/release/add?tport=8000" method="post">', html
        )
        self.assertIn('<input type="hidden" name="name" value="My Album">', html)
        self.assertNotIn('name="submit"', html)

    def test_options_are_persisted_when_previewing(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        serve_form(token, options=SeedingOptions(date_tag='date'))
        self.assertIn('<option value="date" selected>', serve_form(token))

    def test_review_page_cannot_submit_options_that_are_not_previewed(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        html = serve_form(token)

        # The submission is built from the options of the last rendering: any change
        # disables the submit button, and a changed join phrase reloads the page
        self.assertIn("optionsForm.addEventListener('input', markDirty)", html)
        self.assertIn("optionsForm.addEventListener('change', markDirty)", html)
        self.assertIn("joinInput.addEventListener('change', function () {", html)
        self.assertIn('submitBtn.disabled = true', html)
        self.assertIn('<span id="dirty_hint" class="hint" hidden>', html)
        self.assertIn('Options changed. Update the preview before submitting.', html)
        # Without JavaScript the user is told to update the preview, and the
        # browser must not restore a stale state of the controls
        self.assertIn(
            '<noscript><span class="hint">After changing the options, click Update preview before submitting.</span></noscript>',
            html,
        )
        self.assertNotIn(
            '<button type="submit" id="submit_btn" form="mb-submit-form" class="submit-btn" disabled', html
        )

    def test_review_page_does_not_send_a_referrer(self):
        # The page URL contains the token, which must not be sent to MusicBrainz
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        html = serve_form(token)
        self.assertIn('<meta name="referrer" content="no-referrer">', html)

    def test_release_review_page_renders_multiple_media(self):
        cluster = self._make_cluster()
        file2 = MagicMock()
        file2.discnumber = 2
        file2.tracknumber = 1
        file2.metadata = Metadata(
            {'tracknumber': '1', 'title': 'Second Disc Track', 'artist': 'Carol', 'media': 'Vinyl'}
        )
        file2.metadata.length = 60000
        cluster.files.append(file2)
        token = _generate_token({'cluster': hash(cluster)})
        html = serve_form(token)

        self.assertIn('Medium 1 — CD · Main Disc', html)
        self.assertIn('Medium 2 — Vinyl', html)
        self.assertEqual(html.count('<table class="tracks">'), 2)
        self.assertLess(html.index('Track One'), html.index('Second Disc Track'))
        self.assertIn('<input type="hidden" name="mediums.1.track.0.name" value="Second Disc Track">', html)

    def test_submit_form_matches_options(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})
        options = SeedingOptions(split_artists=False, artist_tag='artist', join_phrase=' / ', date_tag='date')
        html = serve_form(token, options=options)

        self.assertIn(
            '<form id="mb-submit-form" action="https://musicbrainz.org/release/add?tport=8000" method="post">', html
        )
        self.assertIn(
            _HIDDEN_INPUT_TEMPLATE.format(
                name='mediums.0.track.0.artist_credit.names.0.name',
                value='Alice feat. Bob',
            ),
            html,
        )
        self.assertIn(_HIDDEN_INPUT_TEMPLATE.format(name='events.0.date.year', value='2020'), html)

    def test_options_persist_separately_for_release_and_recording(self):
        cluster = self._make_cluster()
        release_token = _generate_token({'cluster': hash(cluster)})
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata({'title': 'Solo Song', 'artist': 'Alice feat. Bob', 'artists': ['Alice', 'Bob']})
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        recording_token = _generate_token({'file': file.filename})

        release_opts = SeedingOptions(split_artists=False, artist_tag='artists', join_phrase=' / ', date_tag='date')
        recording_opts = SeedingOptions(split_artists=True, artist_tag='artist', join_phrase=' & ')

        serve_form(release_token, options=release_opts)
        next_release_html = serve_form(release_token)
        self.assertNotIn('id="split_artists" name="split_artists" value="1" checked', next_release_html)
        self.assertIn('<option value="artists" selected>', next_release_html)
        self.assertIn('<option value="custom" selected>', next_release_html)
        self.assertIn('value=" / "', next_release_html)
        self.assertIn('<option value="date" selected>', next_release_html)

        serve_form(recording_token, options=recording_opts)
        next_recording_html = serve_form(recording_token)
        self.assertIn('id="split_artists" name="split_artists" value="1" checked', next_recording_html)
        self.assertIn('<option value="artist" selected>', next_recording_html)
        self.assertIn('value=" &amp; "', next_recording_html)

        # Release stored options remain unaffected by recording submission
        still_release_html = serve_form(release_token)
        self.assertNotIn('id="split_artists" name="split_artists" value="1" checked', still_release_html)
        self.assertIn('<option value="date" selected>', still_release_html)

    def test_review_page_uses_locale_bcp47_for_html_lang(self):
        cluster = self._make_cluster()
        token = _generate_token({'cluster': hash(cluster)})

        with patch('picard.browser.auth_responses.get_locale_bcp47', return_value='fr-FR'):
            self.assertIn('<html lang="fr-FR">', serve_form(token))

        with patch('picard.browser.auth_responses.get_locale_bcp47', return_value=''):
            self.assertIn('<html lang="en">', serve_form(token))

    def test_review_page_escapes_html_in_metadata_and_join_phrase(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': '<script>alert(1)</script>',
                'artist': ['A<b>', 'C&D'],
            }
        )
        file.metadata.length = 60000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        html = serve_form(token, options=SeedingOptions(join_phrase='<b>&</b>'))

        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertIn('&lt;b&gt;&amp;&lt;/b&gt;', html)
        self.assertIn('<span class="artist-chip">A&lt;b&gt;</span>', html)
        self.assertIn('<span class="join-phrase">&lt;b&gt;&amp;&lt;/b&gt;</span>', html)

    def test_release_review_page_shows_mbid_badges_only_when_linked(self):
        cluster = self._make_cluster()
        cluster.files[0].metadata['musicbrainz_artistid'] = [ARTIST_ID_A, ARTIST_ID_B]
        token = _generate_token({'cluster': hash(cluster)})

        split_html = serve_form(token, options=SeedingOptions(split_artists=True))
        self.assertIn(_badge(ARTIST_ID_A), split_html)
        self.assertIn(_badge(ARTIST_ID_B), split_html)

        unsplit_html = serve_form(token, options=SeedingOptions(split_artists=False))
        self.assertNotIn('class="linked-badge"', unsplit_html)

    def test_recording_review_page_shows_single_artist_mbid_badge(self):
        file = MagicMock()
        file.filename = '/some/file'
        file.metadata = Metadata(
            {
                'title': 'Solo Song',
                'artist': 'The Artist',
                'musicbrainz_artistid': ARTIST_ID_A,
            }
        )
        file.metadata.length = 102000
        self.tagger.files = {file.filename: file}
        token = _generate_token({'file': file.filename})
        html = serve_form(token)

        self.assertIn(_badge(ARTIST_ID_A), html)
