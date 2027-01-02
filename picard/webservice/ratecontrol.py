# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2007 Lukáš Lalinský
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2017 Sambhav Kothari
# Copyright (C) 2018, 2020-2021, 2023-2026 Laurent Monin
# Copyright (C) 2019, 2022, 2024, 2026 Philipp Wolfer
# Copyright (C) 2026 Anton Kesy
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
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
import math
import re
import sys
import time
from typing import TypeAlias

from PyQt6.QtNetwork import QNetworkReply

from picard import log
from picard.debug_opts import DebugOpt
from picard.webservice.utils import (
    format_reply_headers,
    get_reply_header,
    hostkey_from_url,
)


# ============================================================================
# Throttling/congestion avoidance
# ============================================================================

# Throttles requests to a given hostkey by assigning a minimum delay between
# requests in milliseconds.
#

# Plugins may assign limits to their associated service(s) like so:
#
# >>> from picard.webservice import ratecontrol
# >>> ratecontrol.set_minimum_delay(('myservice.org', 80), 100)  # 10 requests/second

HostKey: TypeAlias = tuple[str, int]

# Upper bound for a server-requested block. Rate-limit windows of the services
# Picard talks to are seconds long, so a longer wait points to a bad header.
MAX_RATE_LIMIT_DELAY_S = 300
EPOCH_RESET_THRESHOLD = 1_000_000_000
_NONNEG_INT_RE = re.compile(r'^[0-9]+$')
_NONNEG_DECIMAL_RE = re.compile(r'^[0-9]+(\.[0-9]+)?$')

# Minimum delay for the given hostkey (in milliseconds), can be set using
# set_minimum_delay()
REQUEST_DELAY_MINIMUM = defaultdict(lambda: 1000)

# Current delay (adaptive) between requests to a given hostkey.
REQUEST_DELAY: dict[HostKey, int] = defaultdict(lambda: 1000)  # Conservative initial value.

# Determines delay during exponential backoff phase.
REQUEST_DELAY_EXPONENT: dict[HostKey, int] = defaultdict(lambda: 0)

# Unacknowledged request counter.
#
# Bump this when handing a request to QNetworkManager and trim when receiving
# a response.
CONGESTION_UNACK: dict[HostKey, int] = defaultdict(lambda: 0)

# Congestion window size in terms of unacked requests.
#
# We're allowed to send up to `int(this)` many requests at a time.
CONGESTION_WINDOW_SIZE: dict[HostKey, float] = defaultdict(lambda: 1.0)

# Slow start threshold.
#
# After placing this many unacknowledged requests on the wire, switch from
# slow start to congestion avoidance.  (See `_adjust_throttle`.)  Initialized
# upon encountering a temporary error.
CONGESTION_SSTHRESH: dict[HostKey, int] = defaultdict(lambda: 0)

# Storage of last request times per host key
LAST_REQUEST_TIMES: dict[HostKey, float] = defaultdict(lambda: 0)

# Per-host block deadlines (Unix timestamps in seconds); only extended forward
BLOCKED_UNTIL: dict[HostKey, float] = defaultdict(float)


@dataclass
class RateLimitInfo:
    """Parsed HTTP rate-limit header metadata from a network reply."""

    wait_seconds: float | None = None
    # X-RateLimit-Remaining is 0, or a RateLimit policy has a=0
    exhausted: bool = False


def _parse_nonneg_int(value: str) -> int | None:
    """Parse a non-negative ASCII integer string."""
    s = value.strip()
    if not _NONNEG_INT_RE.match(s):
        return None
    try:
        return int(s)
    except ValueError:
        # More digits than sys.get_int_max_str_digits() allows
        return None


def _parse_nonneg_float(value: str) -> float | None:
    """Parse a non-negative decimal string such as ``30`` or ``7.25``."""
    s = value.strip()
    if not _NONNEG_DECIMAL_RE.match(s):
        return None
    parsed = float(s)
    # Too many digits parse as inf
    return parsed if math.isfinite(parsed) else None


def _parse_http_date(value: str) -> float | None:
    """Parse an HTTP-date string into a UTC Unix timestamp."""
    try:
        dt = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, OverflowError, IndexError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _parse_retry_after_value(value: str, ref_ts: float) -> float | None:
    """Parse a Retry-After value: whole seconds or an HTTP-date (RFC 9110 section 10.2.3)."""
    seconds = _parse_nonneg_int(value)
    if seconds is not None:
        return float(min(seconds, MAX_RATE_LIMIT_DELAY_S))
    target_ts = _parse_http_date(value)
    if target_ts is not None:
        return max(0.0, target_ts - ref_ts)
    return None


def _parse_ratelimit_header(value: str) -> tuple[bool, float | None]:
    """Parse an IETF draft-12 RateLimit header value.

    Returns:
        Tuple of ``(ratelimit_exhausted, wait_seconds)``.
    """
    exhausted = False
    window: int | None = None

    for policy in value.split(','):
        policy = policy.strip()
        if not policy:
            continue
        a_val: int | None = None
        w_val: int | None = None
        for part in policy.split(';'):
            part = part.strip()
            if '=' not in part:
                continue
            key, param_val = part.split('=', 1)
            key = key.strip().lower()
            if key == 'a':
                a_val = _parse_nonneg_int(param_val)
            elif key == 'w':
                w_val = _parse_nonneg_int(param_val)
        if a_val == 0:
            exhausted = True
            if w_val is not None and (window is None or w_val > window):
                window = w_val

    wait_seconds = float(min(window, MAX_RATE_LIMIT_DELAY_S)) if window is not None else None
    return (exhausted, wait_seconds)


_RATE_LIMIT_HEADERS = (
    b'Retry-After',
    b'RateLimit',
    b'RateLimit-Policy',
    b'X-RateLimit-Limit',
    b'X-RateLimit-Remaining',
    b'X-RateLimit-Reset',
    b'X-RateLimit-Reset-In',
)


def _log_rate_limit_headers(dbg: log.LoggerFunc, reply: QNetworkReply, info: RateLimitInfo) -> None:
    """Log the rate-limit headers present on ``reply`` and the parsed result.

    ``dbg`` is the logger returned by ``log.debug_if(DebugOpt.RATECONTROL)``.
    """
    headers = format_reply_headers(reply, _RATE_LIMIT_HEADERS)
    if headers:
        dbg(
            'Rate-limit headers from %s: %s -> wait_seconds=%s, exhausted=%s',
            reply.url().host(),
            headers,
            info.wait_seconds,
            info.exhausted,
        )


def parse_rate_limit_headers(reply: QNetworkReply) -> RateLimitInfo:
    """Extract and parse HTTP rate-limit headers from a QNetworkReply."""
    ref_ts = _parse_http_date(get_reply_header(reply, b'Date'))
    if ref_ts is None:
        ref_ts = time.time()

    wait_seconds = _parse_retry_after_value(get_reply_header(reply, b'Retry-After'), ref_ts)
    if wait_seconds is None:
        wait_seconds = _parse_nonneg_float(get_reply_header(reply, b'X-RateLimit-Reset-In'))
    if wait_seconds is None:
        reset_val = _parse_nonneg_float(get_reply_header(reply, b'X-RateLimit-Reset'))
        if reset_val is not None:
            wait_seconds = max(0.0, reset_val - ref_ts) if reset_val >= EPOCH_RESET_THRESHOLD else reset_val
    ratelimit_exhausted, ratelimit_wait = _parse_ratelimit_header(get_reply_header(reply, b'RateLimit'))
    if wait_seconds is None:
        wait_seconds = ratelimit_wait

    if wait_seconds is not None:
        wait_seconds = min(wait_seconds, float(MAX_RATE_LIMIT_DELAY_S))

    remaining = _parse_nonneg_int(get_reply_header(reply, b'X-RateLimit-Remaining'))
    info = RateLimitInfo(wait_seconds=wait_seconds, exhausted=ratelimit_exhausted or remaining == 0)
    if dbg := log.debug_if(DebugOpt.RATECONTROL):
        _log_rate_limit_headers(dbg, reply, info)
    return info


def handle_rate_limit(hostkey: HostKey, info: RateLimitInfo, is_rate_limit_status: bool) -> bool:
    """Block ``hostkey`` for ``info.wait_seconds`` if the reply was rate-limited or the quota is used up.

    A block is only ever extended, never shortened.

    Args:
        hostkey: ``(host, port)`` tuple.
        info: Parsed rate-limit header metadata.
        is_rate_limit_status: Whether the HTTP status code indicates rate limiting (e.g. 429/503).

    Returns:
        ``True`` if ``hostkey`` is blocked for at least 1 ms, ``False`` otherwise.
    """
    if not (is_rate_limit_status or info.exhausted) or info.wait_seconds is None or info.wait_seconds < 0.001:
        return False
    blocked_until = time.time() + info.wait_seconds
    if blocked_until > BLOCKED_UNTIL.get(hostkey, 0.0):
        BLOCKED_UNTIL[hostkey] = blocked_until
        log.debug_if(
            DebugOpt.RATECONTROL,
            '%s: Blocked for %.3fs (until %.3f)',
            hostkey,
            info.wait_seconds,
            blocked_until,
        )
    return True


def get_blocked_delay_ms(hostkey: HostKey) -> int:
    """Return remaining block delay in ms for ``hostkey``, clearing expired deadlines."""
    blocked_until = BLOCKED_UNTIL.get(hostkey, 0.0)
    if not blocked_until:
        return 0
    now = time.time()
    if blocked_until <= now:
        BLOCKED_UNTIL.pop(hostkey, None)
        return 0
    blocked_ms = int(math.ceil((blocked_until - now) * 1000))
    return min(blocked_ms, MAX_RATE_LIMIT_DELAY_S * 1000)


def set_minimum_delay(hostkey: HostKey, delay_ms: int):
    """Set the minimum delay between requests
    hostkey is an unique key, for example (host, port)
    delay_ms is the delay in milliseconds
    """
    REQUEST_DELAY_MINIMUM[hostkey] = int(delay_ms)


def set_minimum_delay_for_url(url: str, delay_ms: int):
    """Set the minimum delay between requests
    url will be converted to an unique key (host, port)
    delay_ms is the delay in milliseconds
    """
    set_minimum_delay(hostkey_from_url(url), delay_ms)


def current_delay(hostkey: HostKey) -> int:
    """Returns the current delay (adaptive) between requests for this hostkey
    hostkey is an unique key, for example (host, port)
    """
    return REQUEST_DELAY[hostkey]


def is_host_throttled(hostkey: HostKey) -> bool:
    """Return ``True`` if ``hostkey`` is rate-limit blocked or in backoff."""
    return get_blocked_delay_ms(hostkey) > 0 or REQUEST_DELAY_EXPONENT[hostkey] > 0


def get_delay_to_next_request(hostkey: HostKey) -> tuple[bool, int]:
    """Calculate delay to next request to hostkey (host, port)
    returns a tuple (wait, delay) where:
        wait is True if a delay is needed
        delay is the delay in milliseconds to next request
    """
    if CONGESTION_UNACK[hostkey] >= int(CONGESTION_WINDOW_SIZE[hostkey]):
        # We've maxed out the number of requests to `hostkey`, so wait
        # until responses begin to come back.  (See `_timer_run_next_task`
        # strobe in `_handle_reply`.)
        return (True, sys.maxsize)

    interval = REQUEST_DELAY[hostkey]
    blocked_ms = get_blocked_delay_ms(hostkey)
    if blocked_ms > 0:
        last_request = LAST_REQUEST_TIMES[hostkey]
        if interval and last_request:
            # The normal interval may end after a short block
            elapsed = (time.time() - last_request) * 1000
            blocked_ms = max(blocked_ms, int(math.ceil(interval - elapsed)))
        log.debug_if(DebugOpt.RATECONTROL, "%s: Host blocked, waiting %d ms", hostkey, blocked_ms)
        return (True, blocked_ms)

    if not interval:
        log.debug_if(DebugOpt.RATECONTROL, "%s: Starting another request without delay", hostkey)
        return (False, 0)
    last_request = LAST_REQUEST_TIMES[hostkey]
    if not last_request:
        log.debug_if(DebugOpt.RATECONTROL, "%s: First request", hostkey)
        _remember_request_time(hostkey)  # set it on first run
        return (False, interval)
    elapsed = (time.time() - last_request) * 1000
    if elapsed >= interval:
        log.debug_if(DebugOpt.RATECONTROL, "%s: Last request was %d ms ago, starting another one", hostkey, elapsed)
        return (False, interval)
    delay = int(math.ceil(interval - elapsed))
    log.debug_if(
        DebugOpt.RATECONTROL,
        "%s: Last request was %d ms ago, waiting %d ms before starting another one",
        hostkey,
        elapsed,
        delay,
    )
    return (True, delay)


def _remember_request_time(hostkey: HostKey):
    if REQUEST_DELAY[hostkey]:
        LAST_REQUEST_TIMES[hostkey] = time.time()


def increment_requests(hostkey: HostKey):
    """Store the request time for this hostkey, and increment counter
    It has to be called on each request
    """
    _remember_request_time(hostkey)
    # Increment the number of unack'd requests on sending a new one
    CONGESTION_UNACK[hostkey] += 1
    log.debug_if(DebugOpt.RATECONTROL, "%s: Incrementing requests to: %d", hostkey, CONGESTION_UNACK[hostkey])


def decrement_requests(hostkey: HostKey):
    """Decrement counter, it has to be called on each reply"""
    assert CONGESTION_UNACK[hostkey] > 0
    CONGESTION_UNACK[hostkey] -= 1
    log.debug_if(DebugOpt.RATECONTROL, "%s: Decrementing requests to: %d", hostkey, CONGESTION_UNACK[hostkey])


def copy_minimal_delay(from_hostkey: HostKey, to_hostkey: HostKey):
    """Copy minimal delay from one hostkey to another
    Useful for redirections
    """
    if from_hostkey in REQUEST_DELAY_MINIMUM and to_hostkey not in REQUEST_DELAY_MINIMUM:
        REQUEST_DELAY_MINIMUM[to_hostkey] = REQUEST_DELAY_MINIMUM[from_hostkey]
        log.debug_if(
            DebugOpt.RATECONTROL,
            "%s: Copy minimun delay from %s, setting it to %dms",
            to_hostkey,
            from_hostkey,
            REQUEST_DELAY_MINIMUM[to_hostkey],
        )


def _reset_congestion_window(hostkey: HostKey):
    # Slow start threshold is ~1/2 of the window size up until we saw
    # trouble.  Shrink the new window size back to 1.
    CONGESTION_SSTHRESH[hostkey] = int(CONGESTION_WINDOW_SIZE[hostkey] / 2.0)
    CONGESTION_WINDOW_SIZE[hostkey] = 1.0


def adjust(hostkey: HostKey, slow_down: bool, rate_limit_blocked: bool = False):
    """Adjust `REQUEST` and `CONGESTION` metrics when a HTTP request completes.

    Args:
            hostkey: `(host, port)`.
            slow_down: `True` if we encountered intermittent server trouble
            and need to slow down.
            rate_limit_blocked: `True` if the server rejected the request and
            its rate-limit headers already blocked the host; resets the
            congestion window without raising the exponential backoff.
    """
    if rate_limit_blocked:
        _reset_congestion_window(hostkey)
    elif slow_down:
        _slow_down(hostkey)
    elif CONGESTION_UNACK[hostkey] <= CONGESTION_WINDOW_SIZE[hostkey]:
        # not in backoff phase anymore
        _out_of_backoff(hostkey)


def _slow_down(hostkey: HostKey):
    # Backoff exponentially until ~30 seconds between requests.
    delay = max(pow(2, REQUEST_DELAY_EXPONENT[hostkey]) * 1000, REQUEST_DELAY_MINIMUM[hostkey])

    REQUEST_DELAY_EXPONENT[hostkey] = min(REQUEST_DELAY_EXPONENT[hostkey] + 1, 5)

    _reset_congestion_window(hostkey)

    log.debug_if(
        DebugOpt.RATECONTROL,
        '%s: slowdown; delay: %dms -> %dms; ssthresh: %d; cws: %.3f',
        hostkey,
        REQUEST_DELAY[hostkey],
        delay,
        CONGESTION_SSTHRESH[hostkey],
        CONGESTION_WINDOW_SIZE[hostkey],
    )

    REQUEST_DELAY[hostkey] = delay


def _out_of_backoff(hostkey: HostKey):
    REQUEST_DELAY_EXPONENT[hostkey] = 0  # Coming out of backoff, so reset.

    # Shrink the delay between requests with each successive reply to
    # converge on maximum throughput.
    delay = max(int(REQUEST_DELAY[hostkey] / 2), REQUEST_DELAY_MINIMUM[hostkey])

    cws = CONGESTION_WINDOW_SIZE[hostkey]
    sst = CONGESTION_SSTHRESH[hostkey]

    if sst and cws >= sst:
        # Analogous to TCP's congestion avoidance phase.  Window growth is linear.
        phase = 'congestion avoidance'
        cws = cws + (1.0 / cws)
    else:
        # Analogous to TCP's slow start phase.  Window growth is exponential.
        phase = 'slow start'
        cws += 1

    if REQUEST_DELAY[hostkey] != delay or CONGESTION_WINDOW_SIZE[hostkey] != cws:
        log.debug_if(
            DebugOpt.RATECONTROL,
            '%s: oobackoff; delay: %dms -> %dms; %s; window size %.3f -> %.3f',
            hostkey,
            REQUEST_DELAY[hostkey],
            delay,
            phase,
            CONGESTION_WINDOW_SIZE[hostkey],
            cws,
        )

        CONGESTION_WINDOW_SIZE[hostkey] = cws
        REQUEST_DELAY[hostkey] = delay
