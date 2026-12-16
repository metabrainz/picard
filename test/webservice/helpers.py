# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024 Philipp Wolfer
# Copyright (C) 2025 Laurent Monin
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


"""Shared helpers for the web service tests."""

from collections import defaultdict
from collections.abc import (
    Callable,
    Sequence,
)
from unittest.mock import MagicMock

from PyQt6.QtCore import QByteArray


def fake_raw_header(headers: Sequence[tuple[bytes, bytes]]) -> Callable[[bytes], QByteArray]:
    """Return a stand-in for ``QNetworkReply.rawHeader()`` serving ``headers``.

    Like Qt, it matches names case-insensitively and joins repeated headers with ``, ``.
    """
    values: dict[bytes, list[bytes]] = defaultdict(list)
    for name, value in headers:
        values[name.lower()].append(value)
    return lambda name: QByteArray(b', '.join(values.get(bytes(name).lower(), [])))


def make_header_reply(headers: Sequence[tuple[bytes, bytes]]) -> MagicMock:
    """Return a mock ``QNetworkReply`` exposing ``headers`` through ``rawHeader()`` and ``rawHeaderPairs()``."""
    reply = MagicMock()
    reply.rawHeader.side_effect = fake_raw_header(headers)
    reply.rawHeaderPairs.return_value = list(headers)
    return reply
