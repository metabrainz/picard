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


from collections import defaultdict
import sys
from types import SimpleNamespace
from unittest.mock import (
    MagicMock,
    patch,
)

from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import (
    QNetworkProxy,
    QNetworkReply,
    QNetworkRequest,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)
from test.webservice.helpers import fake_raw_header

from picard import config
from picard.webservice import (
    TEMP_ERRORS_RETRIES,
    PendingRequest,
    RequestPriorityQueue,
    UnknownResponseParserError,
    WebService,
    WSRequest,
    ratecontrol,
)


BASE_URL = 'https://musicbrainz.test/ws/2/'

QT_ERRORS = {
    # Not an HTTP status: stands for a reply the user aborted
    0: QNetworkReply.NetworkError.OperationCanceledError,
    200: QNetworkReply.NetworkError.NoError,
    404: QNetworkReply.NetworkError.ContentNotFoundError,
    429: QNetworkReply.NetworkError.UnknownContentError,
    503: QNetworkReply.NetworkError.ServiceUnavailableError,
}

RATECONTROL_TABLES = (
    'REQUEST_DELAY_MINIMUM',
    'REQUEST_DELAY',
    'REQUEST_DELAY_EXPONENT',
    'CONGESTION_UNACK',
    'CONGESTION_WINDOW_SIZE',
    'CONGESTION_SSTHRESH',
    'LAST_REQUEST_TIMES',
    'BLOCKED_UNTIL',
)

MAX_DRIVE_STEPS = 200


PROXY_SETTINGS = {
    "use_proxy": True,
    "proxy_type": 'http',
    "proxy_server_host": '127.0.0.1',
    "proxy_server_port": 3128,
    "proxy_username": 'user',
    "proxy_password": 'password',
    "network_transfer_timeout_seconds": 30,
    "network_cache_size_bytes": 100 * 1000 * 1000,
}


def dummy_handler(*args, **kwargs):
    """Dummy handler method for tests"""


class WebServiceTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        # Isolate the network cache folder to a temporary directory to avoid
        # modifying the user's actual network cache during WebService initialization
        self.tmpdir = self.mktmpdir()
        self.patcher = patch('picard.webservice.appdirs.cache_folder', return_value=self.tmpdir)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.set_config_values(
            {
                'use_proxy': False,
                'server_host': '',
                'network_transfer_timeout_seconds': 30,
                'network_cache_size_bytes': 100 * 1000 * 1000,
            }
        )
        self.ws = WebService()

    @patch.object(WebService, 'add_request')
    def test_webservice_url_method_calls(self, mock_add_request):
        url = "http://abc.xyz"
        handler = dummy_handler
        data = None

        def get_wsreq(mock_add_request):
            return mock_add_request.call_args[0][0]

        self.ws.get_url(url=url, handler=handler)
        self.assertEqual(1, mock_add_request.call_count)
        self.assertEqual('abc.xyz', get_wsreq(mock_add_request).host)
        self.assertEqual(80, get_wsreq(mock_add_request).port)
        self.assertIn("GET", get_wsreq(mock_add_request).method)
        self.ws.post_url(url=url, data=data, handler=handler)
        self.assertIn("POST", get_wsreq(mock_add_request).method)
        self.ws.put_url(url=url, data=data, handler=handler)
        self.assertIn("PUT", get_wsreq(mock_add_request).method)
        self.ws.delete_url(url=url, handler=handler)
        self.assertIn("DELETE", get_wsreq(mock_add_request).method)
        self.ws.download_url(url=url, handler=handler)
        self.assertIn("GET", get_wsreq(mock_add_request).method)
        self.assertEqual(5, mock_add_request.call_count)

    def test_clear_cache(self):
        from PyQt6 import QtNetwork

        class MockDiskCache(QtNetwork.QNetworkDiskCache):
            def __init__(self):
                super().__init__()
                self._size = 1234

            def cacheSize(self):
                return self._size

            def clear(self):
                self._size = 0

        mock_cache = MockDiskCache()
        self.ws.manager.setCache(mock_cache)

        self.assertEqual(self.ws.get_cache_size(), 1234)
        self.ws.clear_cache()
        self.assertEqual(self.ws.get_cache_size(), 0)


class WebServiceTaskTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(
            {
                'use_proxy': False,
                'network_transfer_timeout_seconds': 30,
                'network_cache_size_bytes': 100 * 1000 * 1000,
            }
        )
        self.ws = WebService()
        self.queue = self.ws._queue = MagicMock()

        # Patching the QTimers since they can only be started in a QThread
        self.ws._timer_run_next_task = MagicMock()
        self.ws._timer_run_next_task.remainingTime.return_value = 0
        self.ws._timer_count_pending_requests = MagicMock()

    def test_add_task(self):
        request = WSRequest(
            method='GET',
            url='http://abc.xyz',
            handler=dummy_handler,
        )
        func = 1
        task = self.ws.add_task(func, request)
        self.assertEqual(request.get_host_key(), task.hostkey)
        self.assertEqual(func, task.func)
        self.assertEqual(0, task.priority)
        self.ws._queue.add_task.assert_called_with(task, False)
        request.important = True
        task = self.ws.add_task(func, request)
        self.ws._queue.add_task.assert_called_with(task, True)

    def test_add_task_calls_timers(self):
        mock_timer1 = self.ws._timer_run_next_task
        mock_timer2 = self.ws._timer_count_pending_requests
        request = WSRequest(
            method='GET',
            url='http://abc.xyz',
            handler=dummy_handler,
        )
        self.ws.add_task(0, request)
        mock_timer1.start.assert_not_called()
        mock_timer2.start.assert_not_called()

        # Test if timer start was called in case it was inactive
        mock_timer1.isActive.return_value = False
        mock_timer2.isActive.return_value = False
        self.ws.add_task(0, request)
        mock_timer1.start.assert_called_with(0)
        mock_timer2.start.assert_called_with(0)

    def test_add_task_restarts_timer_when_running_with_remaining_time(self):
        mock_timer1 = self.ws._timer_run_next_task
        request = WSRequest(
            method='GET',
            url='http://abc.xyz',
            handler=dummy_handler,
        )
        mock_timer1.isActive.return_value = True
        mock_timer1.remainingTime.return_value = 0
        self.ws.add_task(0, request)
        mock_timer1.start.assert_not_called()

        mock_timer1.remainingTime.return_value = 300_000
        self.ws.add_task(0, request)
        mock_timer1.start.assert_called_with(0)

    def test_add_request_restarts_timer_when_running_with_remaining_time(self):
        mock_timer1 = self.ws._timer_run_next_task
        request = WSRequest(
            method='GET',
            url='http://abc.xyz',
            handler=dummy_handler,
        )
        mock_timer1.isActive.return_value = True
        mock_timer1.remainingTime.return_value = 0
        self.ws.add_request(request)
        mock_timer1.start.assert_not_called()

        mock_timer1.remainingTime.return_value = 300_000
        self.ws.add_request(request)
        mock_timer1.start.assert_called_with(0)

    def test_remove_task(self):
        task = PendingRequest(('example.com', 80), dummy_handler, priority=0)
        self.ws._remove_task(task)
        self.ws._queue.remove_task.assert_called_with(task)

    def test_remove_task_calls_timers(self):
        mock_timer = self.ws._timer_count_pending_requests
        task = PendingRequest(('example.com', 80), dummy_handler, priority=0)
        self.ws._remove_task(task)
        mock_timer.start.assert_not_called()
        mock_timer.isActive.return_value = False
        self.ws._remove_task(task)
        mock_timer.start.assert_called_with(0)

    def test_abort_task_marks_aborted(self):
        task = PendingRequest(('example.com', 80), dummy_handler, priority=0)
        self.assertFalse(task.aborted)
        self.ws.abort_task(task)
        self.assertTrue(task.aborted)

    def test_abort_task_aborts_active_reply(self):
        task = PendingRequest(('example.com', 80), dummy_handler, priority=0)
        mock_reply = MagicMock()
        self.ws._task_to_reply[task] = mock_reply

        self.ws.abort_task(task)

        mock_reply.abort.assert_called_once()
        self.assertNotIn(task, self.ws._task_to_reply)

    def test_abort_task_handles_deleted_reply(self):
        task = PendingRequest(('example.com', 80), dummy_handler, priority=0)
        mock_reply = MagicMock()
        mock_reply.abort.side_effect = RuntimeError("Reply deleted")
        self.ws._task_to_reply[task] = mock_reply

        # Should not raise exception
        self.ws.abort_task(task)
        self.assertTrue(task.aborted)

    def test_abort_task_removes_from_queue(self):
        task = PendingRequest(('example.com', 80), dummy_handler, priority=0)
        self.ws.abort_task(task)
        self.ws._queue.remove_task.assert_called_with(task)

    def test_run_next_task(self):
        mock_timer = self.ws._timer_run_next_task
        self.ws._queue.run_ready_tasks.return_value = sys.maxsize
        self.ws._run_next_task()
        self.ws._queue.run_ready_tasks.assert_called()
        mock_timer.start.assert_not_called()

    def test_run_next_task_starts_next(self):
        mock_timer = self.ws._timer_run_next_task
        delay = 42
        self.ws._queue.run_ready_tasks.return_value = delay
        self.ws._run_next_task()
        self.ws._queue.run_ready_tasks.assert_called()
        mock_timer.start.assert_called_with(42)


class WebserviceRequestTest(PicardTestCase):
    def test_from_request(self):
        request = WSRequest(
            method='GET',
            url='https://example.com',
            handler=dummy_handler,
            priority=True,
        )
        func = 1
        task = PendingRequest.from_request(request, func)
        self.assertEqual(request.get_host_key(), task.hostkey)
        self.assertEqual(func, task.func)
        self.assertEqual(1, task.priority)
        self.assertFalse(task.aborted)


class RequestPriorityQueueTest(PicardTestCase):
    def test_add_task(self):
        queue = RequestPriorityQueue()
        key = ("abc.xyz", 80)

        task1 = PendingRequest(key, dummy_handler, priority=0)
        queue.add_task(task1)
        task2 = PendingRequest(key, dummy_handler, priority=1)
        queue.add_task(task2)
        task3 = PendingRequest(key, dummy_handler, priority=0)
        queue.add_task(task3, important=True)
        task4 = PendingRequest(key, dummy_handler, priority=1)
        queue.add_task(task4, important=True)

        # Test if 2 requests were added in each queue
        self.assertEqual(len(queue._queues[0][key]), 2)
        self.assertEqual(len(queue._queues[1][key]), 2)

        # Test if important request was added ahead in the queue
        self.assertEqual(queue._queues[0][key][0], task3.func)
        self.assertEqual(queue._queues[0][key][1], task1.func)
        self.assertEqual(queue._queues[1][key][0], task4.func)
        self.assertEqual(queue._queues[1][key][1], task2.func)

    def test_remove_task(self):
        queue = RequestPriorityQueue()
        key = ("abc.xyz", 80)

        # Add a task and check for its existence
        task = PendingRequest(key, dummy_handler, priority=0)
        task = queue.add_task(task)
        self.assertIn(key, queue._queues[0])
        self.assertEqual(len(queue._queues[0][key]), 1)

        # Remove the task and check
        queue.remove_task(task)
        self.assertIn(key, queue._queues[0])
        self.assertEqual(len(queue._queues[0][key]), 0)

        # Try to remove a non existing task and check for errors
        non_existing_task = PendingRequest(("foo", 1), None, 0)
        queue.remove_task(non_existing_task)

    def test_run_task(self):
        with patch('picard.webservice.ratecontrol') as mock_ratecontrol:
            delay_func = mock_ratecontrol.get_delay_to_next_request = MagicMock()

            queue = RequestPriorityQueue()
            key = ("abc.xyz", 80)

            # Patching the get delay function to delay the 2nd task on queue to the next call
            delay_func.side_effect = [(False, 0), (True, 0), (False, 0), (False, 0), (False, 0), (False, 0)]
            func1 = MagicMock()
            task1 = PendingRequest(key, func1, priority=0)
            queue.add_task(task1)
            func2 = MagicMock()
            task2 = PendingRequest(key, func2, priority=1)
            queue.add_task(task2)
            task3 = PendingRequest(key, func1, priority=0)
            queue.add_task(task3)
            task4 = PendingRequest(key, func1, priority=0)
            queue.add_task(task4)

            # Ensure no tasks are run before run_next_task is called
            self.assertEqual(func1.call_count, 0)
            queue.run_ready_tasks()

            # Ensure priority task is run first
            self.assertEqual(func2.call_count, 1)
            self.assertEqual(func1.call_count, 0)
            self.assertIn(key, queue._queues[1])

            # Ensure that the calls are run as expected
            queue.run_ready_tasks()
            self.assertEqual(func1.call_count, 1)

            # Checking if the cleanup occurred on the prio queue
            self.assertNotIn(key, queue._queues[1])

            # Check the call counts on proper execution of tasks
            queue.run_ready_tasks()
            self.assertEqual(func1.call_count, 2)
            queue.run_ready_tasks()
            self.assertEqual(func1.call_count, 3)

            # Ensure that the clean up happened on the normal queue
            queue.run_ready_tasks()
            self.assertEqual(func1.call_count, 3)
            self.assertNotIn(key, queue._queues[0])

    def test_count(self):
        queue = RequestPriorityQueue()
        key = ("abc.xyz", 80)

        self.assertEqual(0, queue.count())
        task1 = PendingRequest(key, dummy_handler, priority=0)
        queue.add_task(task1)
        self.assertEqual(1, queue.count())
        task2 = PendingRequest(key, dummy_handler, priority=1)
        queue.add_task(task2)
        self.assertEqual(2, queue.count())
        task3 = PendingRequest(key, dummy_handler, priority=0)
        queue.add_task(task3, important=True)
        self.assertEqual(3, queue.count())
        task4 = PendingRequest(key, dummy_handler, priority=1)
        queue.add_task(task4, important=True)
        self.assertEqual(4, queue.count())
        queue.remove_task(task1)
        self.assertEqual(3, queue.count())
        queue.remove_task(task2)
        self.assertEqual(2, queue.count())
        queue.remove_task(task3)
        self.assertEqual(1, queue.count())
        queue.remove_task(task4)
        self.assertEqual(0, queue.count())


class WebServiceProxyTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.set_config_values(PROXY_SETTINGS)

    def test_proxy_setup(self):
        proxy_types = [
            ('http', QNetworkProxy.ProxyType.HttpProxy),
            ('socks', QNetworkProxy.ProxyType.Socks5Proxy),
        ]
        for proxy_type, expected_qt_type in proxy_types:
            config.setting['proxy_type'] = proxy_type
            ws = WebService()
            proxy = ws.manager.proxy()
            self.assertEqual(proxy.type(), expected_qt_type)
            self.assertEqual(proxy.user(), PROXY_SETTINGS['proxy_username'])
            self.assertEqual(proxy.password(), PROXY_SETTINGS['proxy_password'])
            self.assertEqual(proxy.hostName(), PROXY_SETTINGS['proxy_server_host'])
            self.assertEqual(proxy.port(), PROXY_SETTINGS['proxy_server_port'])


class ParserHookTest(PicardTestCase):
    def test_parser_hook(self):
        WebService.add_parser('A', 'mime', 'parser')

        self.assertIn('A', WebService.PARSERS)
        self.assertEqual(WebService.PARSERS['A'].mimetype, 'mime')
        self.assertEqual(WebService.PARSERS['A'].mimetype, WebService.get_response_mimetype('A'))
        self.assertEqual(WebService.PARSERS['A'].parser, 'parser')
        self.assertEqual(WebService.PARSERS['A'].parser, WebService.get_response_parser('A'))

        with self.assertRaises(UnknownResponseParserError):
            WebService.get_response_parser('B')
        with self.assertRaises(UnknownResponseParserError):
            WebService.get_response_mimetype('B')


class WSRequestTest(PicardTestCase):
    def test_init_minimal(self):
        request = WSRequest(url='https://example.org/path', method='GET', handler=dummy_handler)
        self.assertEqual(request.host, 'example.org')
        self.assertEqual(request.port, 443)
        self.assertEqual(request.path, '/path')
        self.assertEqual(request.handler, dummy_handler)
        self.assertEqual(request.method, 'GET')
        self.assertEqual(request.get_host_key(), ('example.org', 443))
        self.assertIsNone(request.parse_response_type)
        self.assertIsNone(request.data)
        self.assertIsNone(request.cacheloadcontrol)
        self.assertIsNone(request.request_mimetype)
        self.assertFalse(request.mblogin)
        self.assertFalse(request.refresh)
        self.assertFalse(request.has_priority)
        self.assertFalse(request.important)
        self.assertFalse(request.has_auth)

    def test_init_minimal_extra(self):
        request = WSRequest(
            url='https://example.org/path',
            method='GET',
            handler=dummy_handler,
            priority=True,
            important=True,
            refresh=True,
        )
        self.assertTrue(request.has_priority)
        self.assertTrue(request.important)
        self.assertTrue(request.refresh)

    def test_init_minimal_qurl(self):
        url = 'https://example.org/path?q=1'
        request = WSRequest(url=QUrl(url), method='GET', handler=dummy_handler)
        self.assertEqual(request.url().toString(), url)

    def test_init_port_80(self):
        request = WSRequest(url='http://example.org/path', method='GET', handler=dummy_handler)
        self.assertEqual(request.port, 80)

    def test_init_port_other(self):
        request = WSRequest(url='http://example.org:666/path', method='GET', handler=dummy_handler)
        self.assertEqual(request.port, 666)

    def test_missing_url(self):
        with self.assertRaises(AssertionError):
            WSRequest(method='GET', handler=dummy_handler)

    def test_missing_method(self):
        with self.assertRaises(AssertionError):
            WSRequest(url='http://x', handler=dummy_handler)

    def test_missing_handler(self):
        with self.assertRaises(AssertionError):
            WSRequest(url='http://x', method='GET')

    def test_invalid_method(self):
        with self.assertRaises(AssertionError):
            WSRequest(url='http://x', method='XXX', handler=dummy_handler)

    def test_set_cacheloadcontrol(self):
        request = WSRequest(
            url='http://example.org/path',
            method='GET',
            handler=dummy_handler,
            cacheloadcontrol=QNetworkRequest.CacheLoadControl.AlwaysNetwork,
        )
        self.assertEqual(request.cacheloadcontrol, QNetworkRequest.CacheLoadControl.AlwaysNetwork)

    def test_set_parse_response_type(self):
        WebService.add_parser('A', 'mime', 'parser')
        request = WSRequest(
            url='http://example.org/path',
            method='GET',
            handler=dummy_handler,
            parse_response_type='A',
        )
        self.assertEqual(request.response_mimetype, 'mime')
        self.assertEqual(request.response_parser, 'parser')

    def test_set_invalid_parse_response_type(self):
        WebService.add_parser('A', 'mime', 'parser')
        request = WSRequest(
            url='http://example.org/path',
            method='GET',
            handler=dummy_handler,
            parse_response_type='invalid',
        )
        self.assertEqual(request.response_mimetype, None)
        self.assertEqual(request.response_parser, None)

    def test_set_mblogin_access_token(self):
        request = WSRequest(
            url='http://example.org/path',
            method='POST',
            handler=dummy_handler,
        )
        # setter
        request.mblogin = 'test'
        # getter
        self.assertEqual(request.mblogin, 'test')

        # auth needs a token too
        self.assertFalse(request.has_auth)

        # setter
        request.access_token = 'token'  # nosec
        # getter
        self.assertEqual(request.access_token, 'token')

        # auth is now possible
        self.assertTrue(request.has_auth)

    def test_set_data(self):
        request = WSRequest(
            url='http://example.org/path',
            method='POST',
            handler=dummy_handler,
            data='data',
        )
        self.assertEqual(request.data, 'data')

    def test_set_retries_reached(self):
        request = WSRequest(
            url='http://example.org/path',
            method='GET',
            handler=dummy_handler,
        )
        for i in range(0, TEMP_ERRORS_RETRIES):
            self.assertEqual(request.mark_for_retry(), i + 1)

        self.assertTrue(request.max_retries_reached())

    def test_set_retries_not_reached(self):
        request = WSRequest(
            url='http://example.org/path',
            method='GET',
            handler=dummy_handler,
        )
        self.assertTrue(TEMP_ERRORS_RETRIES > 1)
        self.assertEqual(request.mark_for_retry(), 1)
        self.assertFalse(request.max_retries_reached())

    def test_rate_limit_retries_do_not_count(self):
        request = WSRequest(
            url='http://example.org/path',
            method='GET',
            handler=dummy_handler,
        )
        for _unused in range(TEMP_ERRORS_RETRIES + 1):
            self.assertEqual(request.mark_for_retry(count_retry=False), 0)
        self.assertFalse(request.max_retries_reached())

    def test_queryargs(self):
        request = WSRequest(
            url='http://example.org/path?a=1',
            method='GET',
            handler=dummy_handler,
            queryargs={'a': 2, 'b': 'x%20x', 'c': '1+2', 'd': '&', 'e': '?'},
        )
        expected = 'http://example.org/path?a=1&a=2&b=x x&c=1+2&d=%26&e=?'
        self.assertEqual(request.url().toString(), expected)

    def test_unencoded_queryargs(self):
        request = WSRequest(
            url='http://example.org/path?a=1',
            method='GET',
            handler=dummy_handler,
            unencoded_queryargs={'a': 2, 'b': 'x%20x', 'c': '1+2', 'd': '&', 'e': '?'},
        )
        expected = 'http://example.org/path?a=1&a=2&b=x%2520x&c=1%2B2&d=%26&e=%3F'
        self.assertEqual(request.url().toString(), expected)

    def test_mixed_queryargs(self):
        request = WSRequest(
            url='http://example.org/path?a=1',
            method='GET',
            handler=dummy_handler,
            queryargs={'a': '2&', 'b': '1&', 'c': '&'},
            unencoded_queryargs={'a': '1&', 'b': '2&', 'd': '&'},
        )
        expected = 'http://example.org/path?a=1&a=1%26&b=2%26&c=%26&d=%26'
        self.assertEqual(request.url().toString(), expected)


class WebServiceRateLimitTest(PicardTestCase):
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
        self.ws._timer_run_next_task = MagicMock()
        self.ws._timer_run_next_task.remainingTime.return_value = 0
        self.ws._timer_count_pending_requests = MagicMock()
        self.ws._request_methods = dict.fromkeys(('GET', 'POST', 'PUT', 'DELETE'), self._send)
        self.hostkey = ('musicbrainz.test', 443)
        self.responses = defaultdict(list)
        self.sent = []
        self.sent_times = []
        self.handled = []
        self._in_flight = []

    def _start_patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def _send(self, request, data=None):
        url = request.url().toString()
        name = url.removeprefix(BASE_URL).removeprefix('https://coverartarchive.test/')
        if self.responses[name]:
            status, headers, from_cache = self.responses[name].pop(0)
        else:
            status, headers, from_cache = (200, (), False)
        self.sent.append(name)
        self.sent_times.append((name, self.now))
        reply = MagicMock()
        reply.error.return_value = QT_ERRORS[status]
        reply.errorString.return_value = 'Error transferring %s - server replied: %d' % (url, status)
        reply.attribute.side_effect = lambda attr: {
            QNetworkRequest.Attribute.HttpStatusCodeAttribute: status,
            QNetworkRequest.Attribute.SourceIsFromCacheAttribute: from_cache,
        }.get(attr)
        reply.rawHeader.side_effect = fake_raw_header(headers)
        reply.request.return_value.url.return_value = QUrl(url)
        reply.readAll.return_value.data.return_value = b''
        self._in_flight.append(reply)
        return reply

    def _get(self, name, **kwargs):
        self.ws.get_url(url=BASE_URL + name, handler=self._handler(name), parse_response_type=None, **kwargs)

    def _handler(self, name):
        def handler(document, reply, error):
            self.handled.append((name, error))

        return handler

    def _drive(self):
        """Run the queue as the timer would, until nothing is left to do."""
        for _unused in range(MAX_DRIVE_STEPS):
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

    def test_429_retry_after_pauses_host_without_escalating_exponent(self):
        self.responses['a'] = [(429, [(b'Retry-After', b'5')], False)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent, ['a', 'a', 'b'])
        self.assertEqual(self.sent_times, [('a', 1000.0), ('a', 1005.0), ('b', 1006.0)])
        self.assertEqual(ratecontrol.REQUEST_DELAY_EXPONENT[self.hostkey], 0)
        self.assertEqual(self.handled, [('a', None), ('b', None)])

    def test_503_reset_in_pauses_host_without_escalating_exponent(self):
        self.responses['a'] = [(503, [(b'X-RateLimit-Reset-In', b'4')], False)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('a', 1004.0), ('b', 1005.0)])
        self.assertEqual(ratecontrol.REQUEST_DELAY_EXPONENT[self.hostkey], 0)
        self.assertEqual(self.handled, [('a', None), ('b', None)])

    def test_200_exhausted_remaining_proactively_pauses_before_next_request(self):
        ratecontrol.CONGESTION_WINDOW_SIZE[self.hostkey] = 4.0
        self.responses['a'] = [(200, [(b'X-RateLimit-Remaining', b'0'), (b'X-RateLimit-Reset-In', b'3')], False)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('b', 1003.0)])
        self.assertEqual(self.handled, [('a', None), ('b', None)])
        # The request was accepted, so the congestion window is not reset
        self.assertGreaterEqual(ratecontrol.CONGESTION_WINDOW_SIZE[self.hostkey], 4.0)
        self.assertEqual(ratecontrol.CONGESTION_SSTHRESH[self.hostkey], 0)

    def test_cached_200_with_rate_limit_headers_does_not_block_host(self):
        self.responses['a'] = [(200, [(b'X-RateLimit-Remaining', b'0'), (b'X-RateLimit-Reset-In', b'10')], True)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('b', 1001.0)])
        self.assertNotIn(self.hostkey, ratecontrol.BLOCKED_UNTIL)

    def test_rate_limit_retries_are_not_capped(self):
        rate_limited_replies = 25
        self.responses['a'] = [(429, [(b'Retry-After', b'2')], False)] * rate_limited_replies
        self._get('a')

        self._drive()

        self.assertEqual(len(self.sent), rate_limited_replies + 1)
        self.assertEqual(self.handled, [('a', None)])
        self.assertEqual(ratecontrol.REQUEST_DELAY_EXPONENT[self.hostkey], 0)

    @subtest_cases(
        'status,headers,zero_delay_host',
        {
            'headerless 429': (429, (), False),
            '503 with quota left': (503, [(b'X-RateLimit-Limit', b'1200'), (b'X-RateLimit-Remaining', b'853')], False),
            '503 with Retry-After: 0': (503, [(b'Retry-After', b'0')], False),
            'headerless 503 on a zero-delay host': (503, (), True),
        },
    )
    def test_retries_without_a_wait_time_cap_at_temp_errors_retries(self, status, headers, zero_delay_host):
        # subtest_cases runs every case in this one test, so start each from a clean state
        for name in RATECONTROL_TABLES:
            getattr(ratecontrol, name).clear()
        self.sent.clear()
        self.handled.clear()
        if zero_delay_host:
            ratecontrol.set_minimum_delay(self.hostkey, 0)
            ratecontrol.REQUEST_DELAY[self.hostkey] = 0
        self.responses['a'] = [(status, headers, False)] * (TEMP_ERRORS_RETRIES + 1)
        self._get('a')

        self._drive()

        self.assertEqual(len(self.sent), TEMP_ERRORS_RETRIES + 1)
        self.assertEqual(self.handled, [('a', QT_ERRORS[status])])
        # Backoff spread the retries out beyond the host's minimum interval,
        # even for a host with no minimum delay
        elapsed = self.sent_times[-1][1] - self.sent_times[0][1]
        self.assertGreater(elapsed, TEMP_ERRORS_RETRIES * ratecontrol.REQUEST_DELAY_MINIMUM[self.hostkey] / 1000)

    def test_retried_put_with_rate_limit_headers_runs_before_queued_delete(self):
        self.responses['collection-add'] = [(503, [(b'Retry-After', b'1')], False)]
        self.ws.put_url(url=BASE_URL + 'collection-add', handler=self._handler('collection-add'))
        self.ws._queue.run_ready_tasks()
        self.assertEqual(self.sent, ['collection-add'])
        self.ws.delete_url(url=BASE_URL + 'collection-remove', handler=self._handler('collection-remove'))

        self._drive()

        self.assertEqual(self.sent, ['collection-add', 'collection-add', 'collection-remove'])
        self.assertEqual(self.handled, [('collection-add', None), ('collection-remove', None)])

    def test_404_exhausted_remaining_proactively_pauses_before_next_request(self):
        ratecontrol.CONGESTION_WINDOW_SIZE[self.hostkey] = 4.0
        self.responses['a'] = [(404, [(b'X-RateLimit-Remaining', b'0'), (b'X-RateLimit-Reset-In', b'3')], False)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('b', 1003.0)])
        self.assertEqual(self.handled, [('a', QT_ERRORS[404]), ('b', None)])
        self.assertGreaterEqual(ratecontrol.CONGESTION_WINDOW_SIZE[self.hostkey], 4.0)
        self.assertEqual(ratecontrol.CONGESTION_SSTHRESH[self.hostkey], 0)

    def test_blocked_host_does_not_delay_other_host_added_via_add_request(self):
        class FakeTimer:
            def __init__(self):
                self._active = False
                self._remaining = -1

            def isActive(self):
                return self._active

            def remainingTime(self):
                return self._remaining

            def start(self, msec):
                self._active = True
                self._remaining = msec

            def fire(self):
                self._active = False
                self._remaining = -1

        timer = FakeTimer()
        self.ws._timer_run_next_task = timer
        self.responses['mb-req'] = [(429, [(b'Retry-After', b'300')], False)]

        self._get('mb-req')
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.remainingTime(), 0)

        # Fire timer: sends mb-req and handles 429, leaving timer active for 300s block
        timer.fire()
        self.ws._run_next_task()
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()
        timer.fire()
        self.ws._run_next_task()
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.remainingTime(), 300_000)

        # Adding a request for another host must restart the timer at 0ms immediately
        self.ws.get_url(
            url='https://coverartarchive.test/caa-req',
            handler=self._handler('caa-req'),
            parse_response_type=None,
        )
        self.assertTrue(timer.isActive())
        self.assertEqual(timer.remainingTime(), 0)

        timer.fire()
        self.ws._run_next_task()
        self.assertEqual(self.sent_times, [('mb-req', 1000.0), ('caa-req', 1000.0)])
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()

        # Reply set timer to 0ms; firing it leaves only the blocked host (300s)
        timer.fire()
        self.ws._run_next_task()
        self.assertEqual(timer.remainingTime(), 300_000)

        # Advancing 300s completes the blocked MusicBrainz retry
        self.now += timer.remainingTime() / 1000.0
        timer.fire()
        self.ws._run_next_task()
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()
        self.assertEqual(self.sent_times, [('mb-req', 1000.0), ('caa-req', 1000.0), ('mb-req', 1300.0)])
        self.assertEqual(self.handled, [('caa-req', None), ('mb-req', None)])

    def test_retry_after_http_date_uses_server_date(self):
        # The local clock (1000.0) is far from the server's Date; only the difference counts
        headers = [
            (b'Date', b'Wed, 21 Oct 2015 07:28:00 GMT'),
            (b'Retry-After', b'Wed, 21 Oct 2015 07:28:06 GMT'),
        ]
        self.responses['a'] = [(503, headers, False)]
        self._get('a')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('a', 1006.0)])
        self.assertEqual(self.handled, [('a', None)])

    def test_ratelimit_header_exhausted_pauses_for_window(self):
        self.responses['a'] = [(200, [(b'RateLimit', b'"default";a=0;w=4')], False)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('b', 1004.0)])

    def test_retry_after_wins_over_ratelimit_window(self):
        headers = [(b'Retry-After', b'2'), (b'RateLimit', b'"default";a=0;w=30')]
        self.responses['a'] = [(429, headers, False)]
        self._get('a')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('a', 1002.0)])

    def test_headerless_retries_still_capped_after_rate_limit_retries(self):
        rate_limited = [(429, [(b'Retry-After', b'1')], False)] * 3
        headerless = [(503, (), False)] * (TEMP_ERRORS_RETRIES + 1)
        self.responses['a'] = rate_limited + headerless
        self._get('a')

        self._drive()

        # The 3 rate-limited attempts do not use up any of the TEMP_ERRORS_RETRIES
        self.assertEqual(len(self.sent), 3 + TEMP_ERRORS_RETRIES + 1)
        self.assertEqual(self.handled, [('a', QT_ERRORS[503])])

    def test_canceled_reply_headers_do_not_block_host(self):
        self.responses['a'] = [(0, [(b'X-RateLimit-Remaining', b'0'), (b'X-RateLimit-Reset-In', b'10')], False)]
        self._get('a')
        self._get('b')

        self._drive()

        self.assertEqual(self.sent_times, [('a', 1000.0), ('b', 1001.0)])
        self.assertNotIn(self.hostkey, ratecontrol.BLOCKED_UNTIL)

    def test_aborting_a_request_waiting_for_a_retry_stops_it(self):
        self.responses['a'] = [(429, [(b'Retry-After', b'5')], False)]
        task = self.ws.get_url(url=BASE_URL + 'a', handler=self._handler('a'), parse_response_type=None)
        self.ws._queue.run_ready_tasks()
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()
        self.assertEqual(self.ws._queue.count(), 1)

        self.ws.abort_task(task)
        self._drive()

        self.assertEqual(self.sent, ['a'])
        self.assertEqual(self.handled, [])
        self.assertEqual(self.ws._queue.count(), 0)

    def test_retry_handler_notified_with_retry_after_delay(self):
        self.responses['a'] = [(503, [(b'Retry-After', b'5')], False)]
        retry_delays = []
        self._get('a', retry_handler=retry_delays.append)

        self._drive()

        self.assertEqual(retry_delays, [5000])
        self.assertEqual(self.handled, [('a', None)])

    def test_retry_handler_notified_with_backoff_delays_until_exhausted(self):
        self.responses['a'] = [(503, (), False)] * (TEMP_ERRORS_RETRIES + 1)
        retry_delays = []
        self._get('a', retry_handler=retry_delays.append)

        self._drive()

        # Called once per queued retry, not on the final failure passed to handler
        self.assertEqual(len(retry_delays), TEMP_ERRORS_RETRIES)
        self.assertEqual(retry_delays, [1000, 2000, 4000, 8000, 16000])
        self.assertEqual(self.handled, [('a', QT_ERRORS[503])])

    def test_retry_handler_not_called_on_success_or_non_retried_error(self):
        self.responses['ok'] = [(200, (), False)]
        self.responses['missing'] = [(404, (), False)]
        retry_delays = []
        self._get('ok', retry_handler=retry_delays.append)
        self._get('missing', retry_handler=retry_delays.append)

        self._drive()

        self.assertEqual(retry_delays, [])
        self.assertEqual(self.handled, [('ok', None), ('missing', QT_ERRORS[404])])

    def test_retry_handler_slow_503_with_no_wait_reports_zero_delay(self):
        self.responses['a'] = [(503, (), False)]
        retry_delays = []
        self._get('a', retry_handler=retry_delays.append)

        # Send request at t=1000, but 503 reply arrives 5s later (past backoff interval)
        self.ws._queue.run_ready_tasks()
        self.now += 5.0
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()

        self.assertEqual(retry_delays, [0])

    def test_retry_handler_notified_when_queued_on_already_blocked_host(self):
        self.responses['collection'] = [(503, [(b'Retry-After', b'5')], False)]
        self._get('collection')
        self.ws._queue.run_ready_tasks()
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()

        # Start a search 1s into the 5s block
        self.now += 1.0
        retry_delays = []
        self._get('search', retry_handler=retry_delays.append)

        self.assertEqual(retry_delays, [4000])

    def test_retry_handler_notified_when_re_searched_during_block(self):
        self.responses['search1'] = [(503, [(b'Retry-After', b'5')], False)]
        first_delays = []
        first_task = self.ws.get_url(
            url=BASE_URL + 'search1',
            handler=self._handler('search1'),
            retry_handler=first_delays.append,
            parse_response_type=None,
        )
        self.ws._queue.run_ready_tasks()
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()
        self.assertEqual(first_delays, [5000])

        # User re-runs search 2.2s later while host is still blocked
        self.now += 2.2
        self.ws.abort_task(first_task)
        second_delays = []
        self._get('search2', retry_handler=second_delays.append)

        self.assertEqual(second_delays, [2800])

    def test_retry_handler_not_called_during_normal_rate_limit_interval(self):
        self.responses['a'] = [(200, (), False)]
        self._get('a')
        self.ws._queue.run_ready_tasks()
        for reply in self._in_flight:
            self.ws._process_reply(reply)
        self._in_flight.clear()

        retry_delays = []
        self._get('b', retry_handler=retry_delays.append)

        self.assertEqual(retry_delays, [])
