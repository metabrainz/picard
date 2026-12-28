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
    _form_input_template,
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
        self.assertIn('<form action="https://musicbrainz.org/recording/create" method="get">', form)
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
        self.assertIn('<script>document.forms[0].submit()</script>', form)
        if expected_fields:
            for name, value in expected_fields.items():
                self.assertIn(_form_input_template.format(name=escape(name), value=escape(value)), form)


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

    def test_from_query_args_empty_join_phrase_preserved(self):
        options = SeedingOptions.from_query_args({'join_phrase': ['']})
        self.assertEqual(options.join_phrase, '')

    def test_from_query_args_invalid_values_fall_back_to_defaults(self):
        options = SeedingOptions.from_query_args(
            {
                'split_artists': ['maybe'],
                'artist_tag': ['unknown'],
                'date_tag': ['invalid'],
            }
        )
        self.assertEqual(options, SeedingOptions())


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
