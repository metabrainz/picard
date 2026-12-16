# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2017-2018 Wieland Hoffmann
# Copyright (C) 2018, 2020-2026 Laurent Monin
# Copyright (C) 2019-2026 Philipp Wolfer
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


from PyQt6.QtCore import QUrl

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)
from test.webservice.helpers import make_header_reply

from picard.webservice.utils import (
    MAX_LOGGED_HEADER_LENGTH,
    MAX_LOGGED_STRING_LENGTH,
    SENSITIVE_HEADERS,
    format_reply_headers,
    get_reply_header,
    host_port_to_url,
    hostkey_from_url,
    port_from_qurl,
    sanitize_for_log,
)


class WebServiceUtilsTest(PicardTestCase):
    def test_port_from_qurl_http(self):
        self.assertEqual(port_from_qurl(QUrl('http://example.org')), 80)

    def test_port_from_qurl_http_other(self):
        self.assertEqual(port_from_qurl(QUrl('http://example.org:666')), 666)

    def test_port_from_qurl_https(self):
        self.assertEqual(port_from_qurl(QUrl('https://example.org')), 443)

    def test_port_from_qurl_https_other(self):
        self.assertEqual(port_from_qurl(QUrl('https://example.org:666')), 666)

    def test_port_from_qurl_exception(self):
        with self.assertRaises(AttributeError):
            port_from_qurl('xxx')

    def test_hostkey_from_qurl_http(self):
        self.assertEqual(hostkey_from_url(QUrl('http://example.org')), ('example.org', 80))

    def test_hostkey_from_url_https_other(self):
        self.assertEqual(hostkey_from_url('https://example.org:666'), ('example.org', 666))

    def test_host_port_to_url_http_80(self):
        self.assertEqual(
            host_port_to_url('example.org', 80).toString(),
            'http://example.org',
        )

    def test_host_port_to_url_https_443(self):
        self.assertEqual(
            host_port_to_url('example.org', 443).toString(),
            'https://example.org',
        )

    def test_host_port_to_url_https_scheme_80(self):
        self.assertEqual(
            host_port_to_url('example.org', 80, scheme='https').toString(),
            'https://example.org:80',
        )

    def test_host_port_to_url_http_666_with_path(self):
        self.assertEqual(
            host_port_to_url('example.org', 666, path='/abc').toString(),
            'http://example.org:666/abc',
        )


class SanitizeForLogTest(PicardTestCase):
    def test_replaces_control_and_non_ascii_chars(self):
        self.assertEqual('12??E: forged ?', sanitize_for_log('12\r\nE: forged \u00e9'))

    def test_truncates(self):
        result = sanitize_for_log('a' * (MAX_LOGGED_STRING_LENGTH + 50))
        self.assertEqual('a' * MAX_LOGGED_STRING_LENGTH + '...', result)


class GetReplyHeaderTest(PicardTestCase):
    @subtest_cases(
        'headers,name,expected',
        {
            'plain value': ([(b'Retry-After', b'5')], b'Retry-After', '5'),
            'whitespace stripped': ([(b'Retry-After', b' \t5 ')], b'Retry-After', '5'),
            'missing header': ([(b'Retry-After', b'5')], b'X-Missing', ''),
            'name case-insensitive': ([(b'retry-after', b'5')], b'Retry-After', '5'),
            'repeated headers joined': ([(b'Vary', b'Origin'), (b'Vary', b'Accept')], b'Vary', 'Origin, Accept'),
            'non-ASCII decoded as latin-1': ([(b'X-Name', b'caf\xe9 \xff')], b'X-Name', 'caf\u00e9 \u00ff'),
        },
    )
    def test_get_reply_header(self, headers, name, expected):
        self.assertEqual(expected, get_reply_header(make_header_reply(headers), name))


class FormatReplyHeadersTest(PicardTestCase):
    @subtest_cases(
        'headers,kwargs,expected',
        {
            'named headers skip missing': (
                [(b'Retry-After', b'5'), (b'X-Other', b'1')],
                {'names': [b'Retry-After', b'X-Missing']},
                'Retry-After: 5',
            ),
            'all headers': (
                [(b'Retry-After', b'5'), (b'X-Other', b'1')],
                {},
                'Retry-After: 5, X-Other: 1',
            ),
            'sensitive headers redacted': (
                [(b'Set-Cookie', b'secret=1'), (b'authorization', b'Bearer x'), (b'Vary', b'Origin')],
                {},
                'Set-Cookie: <redacted>, authorization: <redacted>, Vary: Origin',
            ),
            'sensitive named header redacted': (
                [(b'Authorization', b'Bearer x')],
                {'names': [b'Authorization']},
                'Authorization: <redacted>',
            ),
            'blank values skipped': (
                [(b'X-Blank', b'  '), (b'Vary', b'Origin')],
                {},
                'Vary: Origin',
            ),
            'values sanitized': (
                [(b'X-Evil', b'1\r\nE: forged')],
                {},
                'X-Evil: 1??E: forged',
            ),
            'value truncated to default header length': (
                [(b'X-Long', b'a' * (MAX_LOGGED_HEADER_LENGTH + 50))],
                {},
                'X-Long: ' + 'a' * MAX_LOGGED_HEADER_LENGTH + '...',
            ),
            'value truncated to max_value_length': (
                [(b'X-Long', b'abcdef')],
                {'max_value_length': 3},
                'X-Long: abc...',
            ),
        },
    )
    def test_format_reply_headers(self, headers, kwargs, expected):
        self.assertEqual(expected, format_reply_headers(make_header_reply(headers), **kwargs))

    def test_common_sensitive_headers_redacted(self):
        reply = make_header_reply([(name, b'secret') for name in sorted(SENSITIVE_HEADERS)])
        self.assertNotIn('secret', format_reply_headers(reply))

    def test_header_length_not_above_string_length(self):
        self.assertLessEqual(MAX_LOGGED_HEADER_LENGTH, MAX_LOGGED_STRING_LENGTH)
