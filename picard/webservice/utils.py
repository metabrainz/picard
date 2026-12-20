# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2007 Lukáš Lalinský
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2018-2022, 2026 Philipp Wolfer
# Copyright (C) 2018-2023, 2025-2026 Laurent Monin
# Copyright (C) 2021 Tche333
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


"""
Asynchronous web service utilities.
"""

from collections.abc import (
    Iterable,
    Iterator,
)
import re
from typing import TYPE_CHECKING

from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import QNetworkReply


if TYPE_CHECKING:
    from picard.webservice.ratecontrol import HostKey


def port_from_qurl(qurl) -> int:
    """Returns QUrl port or default ports (443 for https, 80 for http)"""
    if qurl.scheme() == 'https':
        return qurl.port(443)
    return qurl.port(80)


def hostkey_from_url(url: str | QUrl) -> 'HostKey':
    """Returns (host, port) from passed url (as string or QUrl)"""
    if not isinstance(url, QUrl):
        url = QUrl(url)
    return (url.host(), port_from_qurl(url))


def host_port_to_url(host: str, port: int, path: str | None = None, scheme: str | None = None) -> QUrl:
    """Convert host & port (with optional path and scheme) to a QUrl"""
    url = QUrl()
    if scheme is None:
        if port == 443:
            scheme = 'https'
        else:
            scheme = 'http'
    url.setScheme(scheme)

    if (scheme == 'https' and port != 443) or (scheme == 'http' and port != 80):
        url.setPort(port)

    url.setHost(host)

    if path is not None:
        url.setPath(path)

    return url


_UNSAFE_LOG_CHARS_RE = re.compile(r'[^\x20-\x7e]')
# Maximum length of a server-provided string written to the logs
MAX_LOGGED_STRING_LENGTH = 1000
# Maximum length of a logged header value, must not exceed MAX_LOGGED_STRING_LENGTH
MAX_LOGGED_HEADER_LENGTH = MAX_LOGGED_STRING_LENGTH // 5

# Common headers whose value must never reach the logs (lowercase)
SENSITIVE_HEADERS = frozenset(
    {
        b'authorization',
        b'proxy-authorization',
        b'cookie',
        b'set-cookie',
        b'x-api-key',
        b'x-auth-token',
        b'x-csrf-token',
    }
)


def sanitize_for_log(value: str, max_length: int = MAX_LOGGED_STRING_LENGTH) -> str:
    """Make a server-provided string safe to log.

    Non-printable and non-ASCII characters (including CR and LF) are replaced
    with ``?`` and the result is truncated to ``max_length`` characters.
    """
    suffix = ''
    if len(value) > max_length:
        # Truncate first so the regex never scans an oversized value
        value = value[:max_length]
        suffix = '...'
    return _UNSAFE_LOG_CHARS_RE.sub('?', value) + suffix


def get_reply_header(reply: QNetworkReply, name: bytes) -> str:
    """Return the value of header ``name``, or an empty string if it is missing.

    Qt matches ``name`` case-insensitively and joins repeated headers with ``, ``.
    """
    return bytes(reply.rawHeader(name)).decode('latin-1').strip()


def _iter_reply_headers(reply: QNetworkReply, names: Iterable[bytes] | None) -> Iterator[tuple[bytes, str]]:
    """Yield ``(name, value)`` for the non-blank headers of ``reply``, see `format_reply_headers`."""
    if names is None:
        pairs = ((bytes(name), bytes(value).decode('latin-1').strip()) for name, value in reply.rawHeaderPairs())
    else:
        pairs = ((name, get_reply_header(reply, name)) for name in names)
    return ((name, value) for name, value in pairs if value)


def format_reply_headers(
    reply: QNetworkReply,
    names: Iterable[bytes] | None = None,
    max_value_length: int = MAX_LOGGED_HEADER_LENGTH,
) -> str:
    """Return reply headers as a log-safe ``Name: value, ...`` string.

    Args:
        reply: The network reply.
        names: Headers to include, in this order. Headers absent from the
            reply are skipped. If ``None``, all headers of the reply are included.
        max_value_length: Maximum length of each logged header value.

    Values are sanitized with `sanitize_for_log`. The value of headers listed
    in `SENSITIVE_HEADERS` is replaced with ``<redacted>``.
    """
    return ', '.join(
        '{}: {}'.format(
            sanitize_for_log(name.decode('latin-1')),
            '<redacted>' if name.lower() in SENSITIVE_HEADERS else sanitize_for_log(value, max_value_length),
        )
        for name, value in _iter_reply_headers(reply, names)
    )
