# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 yamantaka-singh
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
import sys
from types import SimpleNamespace
from unittest.mock import (
    MagicMock,
    patch,
)

from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import (
    QNetworkReply,
    QNetworkRequest,
)

from test.picardtestcase import (
    PicardTestCase,
)

from picard.webservice import (
    TEMP_ERRORS_RETRIES,
    WebService,
    ratecontrol,
)


BASE_URL = 'https://musicbrainz.test/ws/2/'

QT_ERRORS = {
    200: QNetworkReply.NetworkError.NoError,
    503: QNetworkReply.NetworkError.ServiceUnavailableError,
}

# Give every per-host table in ratecontrol a fresh, empty state for each test.
RATECONTROL_TABLES = (
    'REQUEST_DELAY_MINIMUM',
    'REQUEST_DELAY',
    'REQUEST_DELAY_EXPONENT',
    'CONGESTION_UNACK',
    'CONGESTION_WINDOW_SIZE',
    'CONGESTION_SSTHRESH',
    'LAST_REQUEST_TIMES',
)

MAX_DRIVE_STEPS = 200


class WebServiceRetrySchedulingTest(PicardTestCase):
    """PICARD-3618: a request retried on 503 must not hold up other queued requests.

    Uses the real request queue and ratecontrol with a fake clock. Only the
    transport is faked: each sent request gets an immediate reply whose HTTP
    status depends on the URL.
    """

    def setUp(self):
        super().setUp()
        self._start_patch(patch('picard.webservice.appdirs.cache_folder', return_value=self.mktmpdir()))
        for name in RATECONTROL_TABLES:
            self._start_patch(patch.object(ratecontrol, name, defaultdict(getattr(ratecontrol, name).default_factory)))
        self.now = 1000.0
        self._start_patch(patch.object(ratecontrol, 'time', SimpleNamespace(time=lambda: self.now)))
        self.set_config_values(
            {
                'use_proxy': False,
                'server_host': 'musicbrainz.test',
                'network_transfer_timeout_seconds': 30,
                'network_cache_size_bytes': 100 * 1000 * 1000,
            }
        )
        self.ws = WebService()
        # QTimers can't run here; _drive() plays the role of the timer.
        self.ws._timer_run_next_task = MagicMock()
        self.ws._timer_count_pending_requests = MagicMock()
        self.ws._request_methods = dict.fromkeys(('GET', 'POST', 'PUT', 'DELETE'), self._send)
        self.status_by_name = {}
        self.sent = []
        self.handled = []
        self._in_flight = []

    def _start_patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def _send(self, request, data=None):
        url = request.url().toString()
        name = url.removeprefix(BASE_URL)
        status = self.status_by_name.get(name, 200)
        self.sent.append(name)
        reply = MagicMock()
        reply.error.return_value = QT_ERRORS[status]
        reply.errorString.return_value = 'Error transferring %s - server replied: %d' % (url, status)
        reply.attribute.side_effect = lambda attr: {
            QNetworkRequest.Attribute.HttpStatusCodeAttribute: status,
        }.get(attr)
        reply.request.return_value.url.return_value = QUrl(url)
        reply.readAll.return_value.data.return_value = b''
        self._in_flight.append(reply)
        return reply

    def _get(self, name, **kwargs):
        def handler(document, reply, error):
            self.handled.append(name)

        self.ws.get_url(url=BASE_URL + name, handler=handler, parse_response_type=None, **kwargs)

    def _search(self, name):
        # Same flags as MBAPIHelper._find(), used by File.lookup_metadata().
        self._get(name, priority=True, important=True)

    def _drive(self):
        """Run the queue as the timer would, until nothing is left to do."""
        for _ in range(MAX_DRIVE_STEPS):
            delay = self.ws._queue.run_ready_tasks()
            if self._in_flight:
                replies, self._in_flight = self._in_flight, []
                for reply in replies:
                    self.ws._process_reply(reply)
                continue
            if delay == sys.maxsize:
                return
            self.now += delay / 1000.0
        self.fail("queue did not drain")

    def test_failing_request_is_retried_then_handed_to_its_handler(self):
        self.status_by_name['search-new'] = 503
        self._search('search-new')

        self._drive()

        self.assertEqual(self.sent, ['search-new'] * (TEMP_ERRORS_RETRIES + 1))
        self.assertEqual(self.handled, ['search-new'])

    def test_requests_queued_behind_a_503_retry_are_not_starved(self):
        # The first search gets 503 on every attempt, as in the ticket; the
        # other two were queued for the same host while it was in flight.
        self.status_by_name['search-new'] = 503
        self._search('search-new')
        self.ws._queue.run_ready_tasks()
        self.assertEqual(self.sent, ['search-new'])
        self._search('search-b')
        self._search('search-c')

        self._drive()

        attempts_before_b = self.sent[: self.sent.index('search-b')].count('search-new')
        # The retry goes behind search-b and search-c, so at most one more
        # search-new attempt can go out before search-b.
        self.assertLessEqual(attempts_before_b, 2, self.sent)
        self.assertEqual(sorted(self.handled), ['search-b', 'search-c', 'search-new'])

    def test_normal_priority_requests_queued_behind_a_503_retry_are_not_starved(self):
        # Same as above, but with normal-priority requests such as album loads.
        self.status_by_name['album-new'] = 503
        self._get('album-new')
        self.ws._queue.run_ready_tasks()
        self.assertEqual(self.sent, ['album-new'])
        self._get('album-b')
        self._get('album-c')

        self._drive()

        attempts_before_b = self.sent[: self.sent.index('album-b')].count('album-new')
        self.assertLessEqual(attempts_before_b, 2, self.sent)
        self.assertEqual(sorted(self.handled), ['album-b', 'album-c', 'album-new'])
