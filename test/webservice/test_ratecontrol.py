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


from collections import defaultdict
from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)
from test.webservice.helpers import make_header_reply

from picard.webservice import ratecontrol


def _parse_at(reply: MagicMock, now: float) -> ratecontrol.RateLimitInfo:
    """Parse ``reply`` headers with the clock set to ``now``."""
    with patch.object(ratecontrol, 'time') as fake_time:
        fake_time.time.return_value = now
        return ratecontrol.parse_rate_limit_headers(reply)


class RateControlTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        ratecontrol.REQUEST_DELAY_MINIMUM = defaultdict(lambda: 1000)
        ratecontrol.REQUEST_DELAY = defaultdict(lambda: 1000)
        ratecontrol.REQUEST_DELAY_EXPONENT = defaultdict(lambda: 0)
        ratecontrol.CONGESTION_UNACK = defaultdict(lambda: 0)
        ratecontrol.CONGESTION_WINDOW_SIZE = defaultdict(lambda: 1.0)
        ratecontrol.CONGESTION_SSTHRESH = defaultdict(lambda: 0)
        ratecontrol.LAST_REQUEST_TIMES = defaultdict(lambda: 0)
        ratecontrol.BLOCKED_UNTIL = defaultdict(float)

    def test_set_minimum_delay(self):
        hostkey = ('example.com', 80)
        ratecontrol.set_minimum_delay(hostkey, 200)
        self.assertEqual(200, ratecontrol.REQUEST_DELAY_MINIMUM[hostkey])

    def test_set_minimum_delay_with_float(self):
        hostkey = ('example.com', 80)
        ratecontrol.set_minimum_delay(hostkey, 33.8)
        self.assertEqual(33, ratecontrol.REQUEST_DELAY_MINIMUM[hostkey])

    def test_set_minimum_delay_for_url(self):
        hostkey = ('example.com', 443)
        ratecontrol.set_minimum_delay_for_url('https://example.com', 300)
        self.assertEqual(300, ratecontrol.REQUEST_DELAY_MINIMUM[hostkey])

    def test_parse_headers_unrelated(self):
        reply = make_header_reply([(b'Content-Type', b'application/json'), (b'X-Custom', b'\xe9')])
        self.assertEqual(ratecontrol.RateLimitInfo(), ratecontrol.parse_rate_limit_headers(reply))

    def test_parse_headers_remaining_zero_is_exhausted(self):
        reply = make_header_reply(
            [
                (b'Retry-After', b'12'),
                (b'X-RateLimit-Limit', b'100'),
                (b'X-RateLimit-Remaining', b'0'),
            ]
        )
        info = ratecontrol.parse_rate_limit_headers(reply)
        self.assertEqual(ratecontrol.RateLimitInfo(wait_seconds=12.0, exhausted=True), info)

    def test_parse_logs_sanitized_headers_with_debug_opt(self):
        reply = make_header_reply(
            [
                (b'Retry-After', b'12\r\nE: forged'),
                (b'X-RateLimit-Remaining', b'0'),
            ]
        )
        reply.url.return_value.host.return_value = 'example.org'
        self.addCleanup(setattr, ratecontrol.DebugOpt.RATECONTROL, 'enabled', ratecontrol.DebugOpt.RATECONTROL.enabled)
        ratecontrol.DebugOpt.RATECONTROL.enabled = True
        with patch.object(ratecontrol.log.main_logger, 'debug') as debug:
            ratecontrol.parse_rate_limit_headers(reply)
        message = debug.call_args.args[0] % debug.call_args.args[1:]
        self.assertIn('[ratecontrol] Rate-limit headers from example.org', message)
        self.assertIn('Retry-After: 12??E: forged', message)
        self.assertIn('X-RateLimit-Remaining: 0', message)
        self.assertIn('exhausted=True', message)
        self.assertNotIn('\n', message)

    def test_parse_does_not_log_without_debug_opt(self):
        reply = make_header_reply([(b'Retry-After', b'12')])
        with patch.object(ratecontrol.log.main_logger, 'debug') as debug:
            ratecontrol.parse_rate_limit_headers(reply)
        debug.assert_not_called()

    @subtest_cases(
        'headers,expected_wait',
        {
            'retry-after integer': ([(b'Retry-After', b'15')], 15.0),
            'retry-after decimal rejected': ([(b'Retry-After', b'2.5')], None),
            'retry-after exponent rejected': ([(b'Retry-After', b'1e3')], None),
            'x-ratelimit-reset-in exponent rejected': ([(b'X-RateLimit-Reset-In', b'1e3')], None),
            'retry-after zero': ([(b'Retry-After', b'0')], 0.0),
            'retry-after http-date with Date': (
                [
                    (b'Date', b'Wed, 21 Oct 2015 07:28:00 GMT'),
                    (b'Retry-After', b'Wed, 21 Oct 2015 07:28:45 GMT'),
                ],
                45.0,
            ),
            'retry-after past http-date': (
                [
                    (b'Date', b'Wed, 21 Oct 2015 07:28:30 GMT'),
                    (b'Retry-After', b'Wed, 21 Oct 2015 07:28:00 GMT'),
                ],
                0.0,
            ),
            'retry-after http-date without Date uses now': (
                [(b'Retry-After', b'Wed, 21 Oct 2015 07:28:20 GMT')],
                1445412500.0 - 1445412480.0,
            ),
            'retry-after http-date with invalid Date falls back to now': (
                [
                    (b'Date', b'not-a-date'),
                    (b'Retry-After', b'Wed, 21 Oct 2015 07:28:25 GMT'),
                ],
                25.0,
            ),
            'x-ratelimit-reset-in': ([(b'X-RateLimit-Reset-In', b'7.25')], 7.25),
            'x-ratelimit-reset relative': ([(b'X-RateLimit-Reset', b'30')], 30.0),
            'x-ratelimit-reset just below epoch threshold': (
                [(b'X-RateLimit-Reset', str(ratecontrol.EPOCH_RESET_THRESHOLD - 1).encode('ascii'))],
                float(ratecontrol.MAX_RATE_LIMIT_DELAY_S),
            ),
            'x-ratelimit-reset at epoch threshold': (
                [(b'X-RateLimit-Reset', str(ratecontrol.EPOCH_RESET_THRESHOLD).encode('ascii'))],
                0.0,
            ),
            'x-ratelimit-reset epoch with now': (
                [(b'X-RateLimit-Reset', b'1445412510')],
                30.0,
            ),
            'x-ratelimit-reset epoch with Date': (
                [
                    (b'Date', b'Wed, 21 Oct 2015 07:28:00 GMT'),
                    (b'X-RateLimit-Reset', b'1445412500'),
                ],
                20.0,
            ),
            'x-ratelimit-reset past epoch': (
                [(b'X-RateLimit-Reset', b'1445412400')],
                0.0,
            ),
            'retry-after naive http-date assumed UTC': (
                [(b'Retry-After', b'Wed, 21 Oct 2015 07:28:10')],
                10.0,
            ),
            'clamp overflow': ([(b'Retry-After', b'99999')], float(ratecontrol.MAX_RATE_LIMIT_DELAY_S)),
        },
    )
    def test_parse_wait_seconds(self, headers, expected_wait):
        # 2015-10-21 07:28:00 UTC == 1445412480.0
        reply = make_header_reply(headers)
        info = _parse_at(reply, 1445412480.0)
        self.assertEqual(expected_wait, info.wait_seconds)

    def test_parse_wait_seconds_precedence(self):
        # Retry-After > X-RateLimit-Reset-In > X-RateLimit-Reset > RateLimit
        all_headers = [
            (b'Retry-After', b'10'),
            (b'X-RateLimit-Reset-In', b'20'),
            (b'X-RateLimit-Reset', b'30'),
            (b'RateLimit', b'"default";a=0;w=50'),
        ]
        info = _parse_at(make_header_reply(all_headers), 1000.0)
        self.assertEqual(10.0, info.wait_seconds)
        self.assertTrue(info.exhausted)

        info = _parse_at(make_header_reply(all_headers[1:]), 1000.0)
        self.assertEqual(20.0, info.wait_seconds)

        info = _parse_at(make_header_reply(all_headers[2:]), 1000.0)
        self.assertEqual(30.0, info.wait_seconds)

        info = _parse_at(make_header_reply(all_headers[3:]), 1000.0)
        self.assertEqual(50.0, info.wait_seconds)

    def test_parse_precedence_falls_through_on_malformed(self):
        reply = make_header_reply(
            [
                (b'Retry-After', b'not-valid'),
                (b'X-RateLimit-Reset-In', b'12'),
            ]
        )
        info = _parse_at(reply, 1000.0)
        self.assertEqual(12.0, info.wait_seconds)

    def test_parse_ratelimit_draft12(self):
        # Multiple policies: only exhausted policies (a=0) contribute to max w
        reply = make_header_reply(
            [
                (b'RateLimit', b'"burst";a=0;w=5, "sustained";a=10;w=120'),
                (b'RateLimit', b'"daily";a=0;w=45'),
            ]
        )
        info = ratecontrol.parse_rate_limit_headers(reply)
        self.assertTrue(info.exhausted)
        self.assertEqual(45.0, info.wait_seconds)

        # Exhausted policy without w
        reply_no_w = make_header_reply([(b'RateLimit', b'"default";a=0')])
        info_no_w = ratecontrol.parse_rate_limit_headers(reply_no_w)
        self.assertTrue(info_no_w.exhausted)
        self.assertIsNone(info_no_w.wait_seconds)

        # Non-exhausted policy
        reply_ok = make_header_reply([(b'RateLimit', b'"default";a=3;w=60')])
        info_ok = ratecontrol.parse_rate_limit_headers(reply_ok)
        self.assertFalse(info_ok.exhausted)
        self.assertIsNone(info_ok.wait_seconds)

        # Invalid negative a/w rejected, zero w preserved, overflow w clamped
        reply_zero_w = make_header_reply([(b'RateLimit', b'"default";a=0;w=0')])
        info_zero_w = ratecontrol.parse_rate_limit_headers(reply_zero_w)
        self.assertTrue(info_zero_w.exhausted)
        self.assertEqual(0.0, info_zero_w.wait_seconds)

        reply_bad_aw = make_header_reply([(b'RateLimit', b'"default";a=-1;w=-5')])
        info_bad_aw = ratecontrol.parse_rate_limit_headers(reply_bad_aw)
        self.assertEqual(ratecontrol.RateLimitInfo(), info_bad_aw)

        reply_big_w = make_header_reply([(b'RateLimit', b'"default";a=0;w=99999')])
        info_big_w = ratecontrol.parse_rate_limit_headers(reply_big_w)
        self.assertEqual(float(ratecontrol.MAX_RATE_LIMIT_DELAY_S), info_big_w.wait_seconds)

    @subtest_cases(
        'bad_value',
        [
            b'-1',
            b'-0.5',
            b'-0',
            b'nan',
            b'NaN',
            b'inf',
            b'-inf',
            b'1e309',
            b'True',
            b'False',
            b'garbage',
            b'',
            b'1_0',
        ],
    )
    def test_parse_rejects_malformed_wait_values(self, bad_value):
        for header_name in (b'Retry-After', b'X-RateLimit-Reset-In', b'X-RateLimit-Reset'):
            reply = make_header_reply([(header_name, bad_value)])
            info = _parse_at(reply, 1000.0)
            self.assertEqual(ratecontrol.RateLimitInfo(), info)

    @subtest_cases(
        'bad_int',
        [b'-1', b'1.5', b'1.0', b'True', b'False', b'abc', b'', b'1_0', b'9' * 5000],
    )
    def test_parse_rejects_malformed_remaining(self, bad_int):
        reply = make_header_reply(
            [
                (b'X-RateLimit-Limit', bad_int),
                (b'X-RateLimit-Remaining', bad_int),
            ]
        )
        info = ratecontrol.parse_rate_limit_headers(reply)
        self.assertEqual(ratecontrol.RateLimitInfo(), info)

    def test_unconsumed_ratelimit_limit_does_not_block(self):
        hostkey = ('musicbrainz.org', 443)
        reply_limit_only = make_header_reply([(b'X-RateLimit-Limit', b'1200')])
        info_limit_only = ratecontrol.parse_rate_limit_headers(reply_limit_only)
        self.assertEqual(ratecontrol.RateLimitInfo(), info_limit_only)
        self.assertFalse(ratecontrol.handle_rate_limit(hostkey, info_limit_only, is_rate_limit_status=True))
        self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

        reply = make_header_reply([(b'X-RateLimit-Limit', b'1200'), (b'X-RateLimit-Remaining', b'853')])
        info = ratecontrol.parse_rate_limit_headers(reply)
        self.assertEqual(ratecontrol.RateLimitInfo(), info)
        self.assertFalse(ratecontrol.handle_rate_limit(hostkey, info, is_rate_limit_status=True))
        self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

    def test_parse_huge_ratelimit_integers(self):
        # 400-digit w exceeds float range (>308 digits) and must clamp without OverflowError
        reply_400_w = make_header_reply([(b'RateLimit', b'"default";a=0;w=' + b'9' * 400)])
        info_400_w = ratecontrol.parse_rate_limit_headers(reply_400_w)
        self.assertTrue(info_400_w.exhausted)
        self.assertEqual(float(ratecontrol.MAX_RATE_LIMIT_DELAY_S), info_400_w.wait_seconds)

        # >4300-digit values exceed Python's int_max_str_digits and must be ignored without ValueError
        huge = b'9' * 5000
        reply_5000_w = make_header_reply([(b'RateLimit', b'"default";a=0;w=' + huge)])
        info_5000_w = ratecontrol.parse_rate_limit_headers(reply_5000_w)
        self.assertTrue(info_5000_w.exhausted)
        self.assertIsNone(info_5000_w.wait_seconds)

        reply_5000_aw = make_header_reply([(b'RateLimit', b'"default";a=' + huge + b';w=' + huge)])
        info_5000_aw = ratecontrol.parse_rate_limit_headers(reply_5000_aw)
        self.assertEqual(ratecontrol.RateLimitInfo(), info_5000_aw)

    def test_handle_rate_limit_only_extends_block(self):
        hostkey = ('musicbrainz.org', 443)

        def block(seconds):
            info = ratecontrol.RateLimitInfo(wait_seconds=seconds)
            return ratecontrol.handle_rate_limit(hostkey, info, is_rate_limit_status=True)

        with patch.object(ratecontrol, 'time') as fake_time:
            fake_time.time.return_value = 1000.0
            self.assertTrue(block(10.0))
            self.assertEqual(1010.0, ratecontrol.BLOCKED_UNTIL[hostkey])

            # Shorter block must not shrink existing block
            self.assertTrue(block(4.0))
            self.assertEqual(1010.0, ratecontrol.BLOCKED_UNTIL[hostkey])

            # Longer block extends it
            self.assertTrue(block(25.0))
            self.assertEqual(1025.0, ratecontrol.BLOCKED_UNTIL[hostkey])

    def test_handle_rate_limit(self):
        hostkey = ('musicbrainz.org', 443)
        with patch.object(ratecontrol, 'time') as fake_time:
            fake_time.time.return_value = 2000.0

            # 200 OK with remaining > 0 and wait_seconds > 0 -> do not block
            info_ok = ratecontrol.RateLimitInfo(wait_seconds=30.0)
            self.assertFalse(ratecontrol.handle_rate_limit(hostkey, info_ok, is_rate_limit_status=False))
            self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

            # 429/503 without positive wait_seconds -> do not block
            info_zero = ratecontrol.RateLimitInfo(wait_seconds=0.0, exhausted=True)
            self.assertFalse(ratecontrol.handle_rate_limit(hostkey, info_zero, is_rate_limit_status=True))
            self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

            # Sub-millisecond wait_seconds (1e-10) -> do not block
            info_tiny = ratecontrol.RateLimitInfo(wait_seconds=1e-10, exhausted=True)
            self.assertFalse(ratecontrol.handle_rate_limit(hostkey, info_tiny, is_rate_limit_status=True))
            self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

            # 429/503 with positive wait_seconds -> block
            info_status = ratecontrol.RateLimitInfo(wait_seconds=5.0)
            self.assertTrue(ratecontrol.handle_rate_limit(hostkey, info_status, is_rate_limit_status=True))
            self.assertEqual(2005.0, ratecontrol.BLOCKED_UNTIL[hostkey])

            # Proactive block when the quota is used up
            info_exh = ratecontrol.RateLimitInfo(wait_seconds=12.0, exhausted=True)
            self.assertTrue(ratecontrol.handle_rate_limit(hostkey, info_exh, is_rate_limit_status=False))
            self.assertEqual(2012.0, ratecontrol.BLOCKED_UNTIL[hostkey])

    def test_get_delay_to_next_request_honors_blocked_until(self):
        hostkey = ('archive.org', 443)
        ratecontrol.REQUEST_DELAY[hostkey] = 0

        with patch.object(ratecontrol, 'time') as fake_time:
            fake_time.time.return_value = 1000.0
            ratecontrol.BLOCKED_UNTIL[hostkey] = 1003.5

            # Blocked even when REQUEST_DELAY == 0 and LAST_REQUEST_TIMES == 0
            self.assertEqual((True, 3500), ratecontrol.get_delay_to_next_request(hostkey))
            self.assertEqual(0, ratecontrol.LAST_REQUEST_TIMES[hostkey])

            # Non-zero REQUEST_DELAY with no LAST_REQUEST_TIMES does not set LAST_REQUEST_TIMES while blocked
            ratecontrol.REQUEST_DELAY[hostkey] = 1000
            self.assertEqual((True, 3500), ratecontrol.get_delay_to_next_request(hostkey))
            self.assertEqual(0, ratecontrol.LAST_REQUEST_TIMES[hostkey])

            # With LAST_REQUEST_TIMES set and interval delay > blocked_ms, honors max(blocked_ms, interval_delay)
            ratecontrol.LAST_REQUEST_TIMES[hostkey] = 999.8  # 200ms elapsed -> 800ms remaining
            ratecontrol.BLOCKED_UNTIL[hostkey] = 1000.3  # 300ms block remaining
            self.assertEqual((True, 800), ratecontrol.get_delay_to_next_request(hostkey))

            # Clamps blocked_ms if BLOCKED_UNTIL was set far ahead
            ratecontrol.LAST_REQUEST_TIMES[hostkey] = 0
            ratecontrol.BLOCKED_UNTIL[hostkey] = 1000.0 + ratecontrol.MAX_RATE_LIMIT_DELAY_S + 500.0
            self.assertEqual(
                (True, ratecontrol.MAX_RATE_LIMIT_DELAY_S * 1000), ratecontrol.get_delay_to_next_request(hostkey)
            )

            # Once expired (<= now), entry is cleared
            fake_time.time.return_value = ratecontrol.BLOCKED_UNTIL[hostkey]
            self.assertEqual((False, 1000), ratecontrol.get_delay_to_next_request(hostkey))
            self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

            ratecontrol.BLOCKED_UNTIL[hostkey] = 5000.0
            fake_time.time.return_value = 5001.0
            ratecontrol.REQUEST_DELAY[hostkey] = 0
            self.assertEqual((False, 0), ratecontrol.get_delay_to_next_request(hostkey))
            self.assertNotIn(hostkey, ratecontrol.BLOCKED_UNTIL)

    def test_adjust_rate_limit_blocked(self):
        hostkey = ('musicbrainz.org', 443)
        ratecontrol.REQUEST_DELAY[hostkey] = 1000
        ratecontrol.REQUEST_DELAY_EXPONENT[hostkey] = 1
        ratecontrol.CONGESTION_WINDOW_SIZE[hostkey] = 6.0
        ratecontrol.CONGESTION_SSTHRESH[hostkey] = 0

        # rate_limit_blocked=True resets cws and halves ssthresh without escalating exponent/delay
        ratecontrol.adjust(hostkey, True, rate_limit_blocked=True)
        self.assertEqual(1.0, ratecontrol.CONGESTION_WINDOW_SIZE[hostkey])
        self.assertEqual(3, ratecontrol.CONGESTION_SSTHRESH[hostkey])
        self.assertEqual(1, ratecontrol.REQUEST_DELAY_EXPONENT[hostkey])
        self.assertEqual(1000, ratecontrol.REQUEST_DELAY[hostkey])

        # Fallback slow_down=True with rate_limit_blocked=False still escalates backoff
        ratecontrol.CONGESTION_WINDOW_SIZE[hostkey] = 4.0
        ratecontrol.adjust(hostkey, True, rate_limit_blocked=False)
        self.assertEqual(1.0, ratecontrol.CONGESTION_WINDOW_SIZE[hostkey])
        self.assertEqual(2, ratecontrol.CONGESTION_SSTHRESH[hostkey])
        self.assertEqual(2, ratecontrol.REQUEST_DELAY_EXPONENT[hostkey])
        self.assertEqual(2000, ratecontrol.REQUEST_DELAY[hostkey])
