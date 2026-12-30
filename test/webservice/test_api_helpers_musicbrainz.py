# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2018 Wieland Hoffmann
# Copyright (C) 2018, 2020-2023, 2026 Laurent Monin
# Copyright (C) 2019-2023, 2026 Philipp Wolfer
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


from unittest.mock import MagicMock

from test.picardtestcase import PicardTestCase

from picard.webservice import WebService
from picard.webservice.api_helpers import (
    MBAPIHelper,
    build_lucene_query,
    escape_lucene_query,
)


MB_XML_PREFIX = (
    '<?xml version="1.0" encoding="UTF-8"?><metadata xmlns="http://musicbrainz.org/ns/mmd-2.0#"><recording-list>'
)
MB_XML_SUFFIX = '</recording-list></metadata>'


def mb_xml(inner=''):
    """Build a complete MusicBrainz XML document with recording-list content."""
    return MB_XML_PREFIX + inner + MB_XML_SUFFIX


class MBAPITest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.config = {'server_host': "mb.org", "server_port": 443}
        self.set_config_values(self.config)
        self.ws = MagicMock(auto_spec=WebService)
        self.api = MBAPIHelper(self.ws)

    def _test_ws_function_args(self, ws_function):
        self.assertGreater(ws_function.call_count, 0)
        url = ws_function.call_args[1]['url']
        self.assertTrue(url.toString().startswith("https://mb.org/"))
        self.assertTrue(url.path().startswith("/ws/2/"))

    def assertInPath(self, ws_function, path):
        self.assertIn(path, ws_function.call_args[1]['url'].path())

    def assertNotInPath(self, ws_function, path):
        self.assertNotIn(path, ws_function.call_args[1]['url'].path())

    def assertInQuery(self, ws_function, argname, value=None):
        unencoded_query_args = ws_function.call_args[1]['unencoded_queryargs']
        self.assertIn(argname, unencoded_query_args)
        self.assertEqual(value, unencoded_query_args[argname])

    def _test_inc_args(self, ws_function, arg_list):
        self.assertInQuery(self.ws.get_url, 'inc', self.api._make_inc_arg(arg_list))

    def test_get_release(self):
        inc_args_list = ['test']
        self.api.get_release_by_id("1", None, inc=inc_args_list)
        self._test_ws_function_args(self.ws.get_url)
        self.assertInPath(self.ws.get_url, "/release/1")
        self._test_inc_args(self.ws.get_url, inc_args_list)

    def test_get_track(self):
        inc_args_list = ['test']
        self.api.get_track_by_id("1", None, inc=inc_args_list)
        self._test_ws_function_args(self.ws.get_url)
        self.assertInPath(self.ws.get_url, "/recording/1")
        self._test_inc_args(self.ws.get_url, inc_args_list)

    def test_get_collection(self):
        inc_args_list = ["releases", "artist-credits", "media"]
        self.api.get_collection("1", None)
        self._test_ws_function_args(self.ws.get_url)
        self.assertInPath(self.ws.get_url, "collection")
        self.assertInPath(self.ws.get_url, "1/releases")
        self._test_inc_args(self.ws.get_url, inc_args_list)

    def test_get_collection_list(self):
        self.api.get_collection_list(None)
        self._test_ws_function_args(self.ws.get_url)
        self.assertInPath(self.ws.get_url, "collection")
        self.assertNotInPath(self.ws.get_url, "releases")

    def test_put_collection(self):
        self.api.put_to_collection("1", ["1", "2", "3"], MagicMock())
        self._test_ws_function_args(self.ws.put_url)
        self.assertInPath(self.ws.put_url, "collection/1/releases/1;2;3")

    def test_collection_handler_gets_releases_of_batch(self):
        releases = [str(i) for i in range(500)]
        for method, ws_function in (
            ('put_to_collection', self.ws.put_url),
            ('delete_from_collection', self.ws.delete_url),
        ):
            with self.subTest(method=method):
                handler = MagicMock()
                getattr(self.api, method)("1", releases, handler)
                self.assertEqual(ws_function.call_count, 2)
                for call, expected in zip(ws_function.call_args_list, (releases[:400], releases[400:]), strict=True):
                    call.kwargs['handler']('doc', 'reply', None)
                    handler.assert_called_with(expected, 'doc', 'reply', None)
                ws_function.reset_mock()

    def test_find_methods_forward_retry_handler(self):
        retry_handler = MagicMock()
        handler = MagicMock()
        for method, path in (
            ('find_releases', '/release'),
            ('find_tracks', '/recording'),
            ('find_artists', '/artist'),
        ):
            with self.subTest(method=method):
                getattr(self.api, method)(
                    handler,
                    query='test',
                    search=True,
                    advanced_search=False,
                    limit=25,
                    retry_handler=retry_handler,
                )
                self.assertInPath(self.ws.get_url, path)
                self.assertIs(self.ws.get_url.call_args.kwargs['retry_handler'], retry_handler)
                self.ws.get_url.reset_mock()

    def test_find_non_search_excludes_retry_handler_from_lucene_query(self):
        retry_handler = MagicMock()
        self.api.find_releases(MagicMock(), limit=25, artist='Beatles', retry_handler=retry_handler)
        self.assertIs(self.ws.get_url.call_args.kwargs['retry_handler'], retry_handler)
        query = self.ws.get_url.call_args.kwargs['unencoded_queryargs']['query']
        self.assertNotIn('retry_handler', query)

    def test_delete_collection(self):
        self.api.delete_from_collection("1", ["1", "2", "3", "4"] * 200, MagicMock())
        collection_string = ";".join(["1", "2", "3", "4"] * 100)
        self._test_ws_function_args(self.ws.delete_url)
        self.assertInPath(self.ws.delete_url, "collection/1/releases/" + collection_string)
        self.assertNotInPath(self.ws.delete_url, collection_string + ";" + collection_string)
        self.assertEqual(self.ws.delete_url.call_count, 2)

    def test_xml_ratings_empty(self):
        ratings = dict()
        xmldata = self.api._xml_ratings(ratings)
        self.assertEqual(xmldata, mb_xml())

    def test_xml_ratings_one(self):
        ratings = {("recording", 'a'): 1}
        xmldata = self.api._xml_ratings(ratings)
        self.assertEqual(
            xmldata,
            mb_xml('<recording id="a"><user-rating>20</user-rating></recording>'),
        )

    def test_xml_ratings_multiple(self):
        ratings = {
            ("recording", 'a'): 1,
            ("recording", 'b'): 2,
            ("nonrecording", 'c'): 3,
        }
        xmldata = self.api._xml_ratings(ratings)
        self.assertEqual(
            xmldata,
            mb_xml(
                '<recording id="a"><user-rating>20</user-rating></recording>'
                '<recording id="b"><user-rating>40</user-rating></recording>'
            ),
        )

    def test_xml_ratings_encode(self):
        ratings = {("recording", '<a&"\'>'): 0}
        xmldata = self.api._xml_ratings(ratings)
        self.assertEqual(
            xmldata,
            mb_xml('<recording id="&lt;a&amp;&quot;\'&gt;"><user-rating>0</user-rating></recording>'),
        )

    def test_xml_ratings_raises_value_error(self):
        ratings = {("recording", 'a'): 'foo'}
        self.assertRaises(ValueError, self.api._xml_ratings, ratings)

    def test_xml_isrcs_single(self):
        recordings_isrcs = {'b9991644-7275-44db-bc43-fff6c6b4ce69': ['JPB600601201']}
        xmldata = self.api._xml_isrcs(recordings_isrcs)
        self.assertEqual(
            xmldata,
            mb_xml(
                '<recording id="b9991644-7275-44db-bc43-fff6c6b4ce69">'
                '<isrc-list count="1"><isrc id="JPB600601201" /></isrc-list>'
                '</recording>'
            ),
        )

    def test_xml_isrcs_multiple_recordings(self):
        recordings_isrcs = {
            'aaaa': ['USRC17607839'],
            'bbbb': ['GBAYE0000351', 'FRZ039100014'],
        }
        xmldata = self.api._xml_isrcs(recordings_isrcs)
        self.assertEqual(
            xmldata,
            mb_xml(
                '<recording id="aaaa">'
                '<isrc-list count="1"><isrc id="USRC17607839" /></isrc-list>'
                '</recording>'
                '<recording id="bbbb">'
                '<isrc-list count="2"><isrc id="GBAYE0000351" /><isrc id="FRZ039100014" /></isrc-list>'
                '</recording>'
            ),
        )

    def test_xml_isrcs_empty(self):
        xmldata = self.api._xml_isrcs({})
        self.assertEqual(xmldata, mb_xml())

    def test_xml_isrcs_skips_empty_list(self):
        recordings_isrcs = {'aaaa': [], 'bbbb': ['USRC17607839']}
        xmldata = self.api._xml_isrcs(recordings_isrcs)
        self.assertEqual(
            xmldata,
            mb_xml('<recording id="bbbb"><isrc-list count="1"><isrc id="USRC17607839" /></isrc-list></recording>'),
        )

    def test_collection_request(self):
        releases = tuple("r" + str(i) for i in range(13))
        generator = self.api._collection_request("test", releases, batchsize=5)
        self.assertEqual(next(generator), (releases[:5], '/collection/test/releases/r0;r1;r2;r3;r4'))
        self.assertEqual(next(generator), (releases[5:10], '/collection/test/releases/r5;r6;r7;r8;r9'))
        self.assertEqual(next(generator), (releases[10:], '/collection/test/releases/r10;r11;r12'))
        with self.assertRaises(StopIteration):
            next(generator)

    def test_make_inc_arg(self):
        result = self.api._make_inc_arg(['b', 'a', '', 1, (), 0])
        expected = '1+a+b'
        self.assertEqual(result, expected)


class MBAPISubmissionServerTest(PicardTestCase):
    """Data submission (ISRCs, ratings) must target the submission server.

    Regression test for PICARD-3425: submissions should go to the primary
    MusicBrainz database (the submission server), not the possibly-mirror
    server configured for fetching data.
    """

    def setUp(self):
        super().setUp()
        self.ws = MagicMock(auto_spec=WebService)
        self.api = MBAPIHelper(self.ws)

    def _posted_url(self):
        self.assertGreater(self.ws.post_url.call_count, 0)
        return self.ws.post_url.call_args[1]['url']

    def test_submit_isrcs_uses_submission_server_for_mirror(self):
        # A non-official mirror without opt-in must fall back to the primary server.
        self.set_config_values(
            setting={
                'server_host': 'mirror.example.com',
                'server_port': 8042,
                'use_server_for_submission': False,
            }
        )
        self.api.submit_isrcs({'aaaa': ['USRC17607839']}, None)
        url = self._posted_url()
        self.assertEqual('musicbrainz.org', url.host())
        self.assertTrue(url.path().startswith('/ws/2/recording'))

    def test_submit_ratings_uses_submission_server_for_mirror(self):
        self.set_config_values(
            setting={
                'server_host': 'mirror.example.com',
                'server_port': 8042,
                'use_server_for_submission': False,
            }
        )
        self.api.submit_ratings({('recording', 'a'): 1}, None)
        url = self._posted_url()
        self.assertEqual('musicbrainz.org', url.host())
        self.assertTrue(url.path().startswith('/ws/2/rating'))

    def test_submit_isrcs_uses_official_server(self):
        # An official server is used directly for submission.
        self.set_config_values(
            setting={
                'server_host': 'beta.musicbrainz.org',
                'server_port': 80,
                'use_server_for_submission': False,
            }
        )
        self.api.submit_isrcs({'aaaa': ['USRC17607839']}, None)
        url = self._posted_url()
        self.assertEqual('beta.musicbrainz.org', url.host())

    def test_submit_ratings_uses_unofficial_server_when_opted_in(self):
        # A non-official server is honored when the user opts in.
        self.set_config_values(
            setting={
                'server_host': 'mirror.example.com',
                'server_port': 8042,
                'use_server_for_submission': True,
            }
        )
        self.api.submit_ratings({('recording', 'a'): 1}, None)
        url = self._posted_url()
        self.assertEqual('mirror.example.com', url.host())
        self.assertEqual(8042, url.port())


class LuceneHelpersTest(PicardTestCase):
    def test_escape_lucene_query(self):
        self.assertEqual('', escape_lucene_query(''))
        self.assertEqual(
            '\\+\\-\\&\\|\\!\\(\\)\\{\\}\\[\\]\\^\\"\\~\\*\\?\\:\\\\\\/', escape_lucene_query('+-&|!(){}[]^"~*?:\\/')
        )

    def test_build_lucene_query(self):
        args = {'title': 'test', 'artist': 'foo:bar', 'tnum': '3'}
        query = build_lucene_query(args)
        self.assertEqual('title:(test) artist:(foo\\:bar) tnum:(3)', query)
