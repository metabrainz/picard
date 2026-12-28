# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2004 Robert Kaye
# Copyright (C) 2006-2009, 2011-2012, 2014 Lukáš Lalinský
# Copyright (C) 2008-2011, 2014, 2018-2026 Philipp Wolfer
# Copyright (C) 2013-2014, 2018-2026 Laurent Monin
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

"""Qt-dependent utility helpers.

These helpers depend on PyQt6 (QtCore/QtNetwork) and are kept separate from
``picard.util`` so that importing ``picard.util`` does not pull in Qt. This
keeps the bulk of the utility helpers usable from Qt-free contexts (e.g. build
tooling or a potential headless/alternative frontend).
"""

import atexit
from collections.abc import (
    Callable,
    Generator,
    Iterable,
    Iterator,
    Mapping,
)
from contextlib import contextmanager
from functools import wraps
from time import monotonic
from typing import (
    Any,
    Literal,
)

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)
from PyQt6.QtNetwork import QNetworkReply

from picard import log
from picard.const import MUSICBRAINZ_SERVERS
from picard.util import load_json


class ReadWriteLockContext:
    """Context manager wrapping a `QReadWriteLock`.

    Multiple threads can obtain a read lock, but only one can obtain a write lock.
    Read and write locks can be explicitly entered with `lock_for_read` and `lock_for_write`:

        lock = ReadWriteLockContext()
        with lock.lock_for_read():
            ...
    """

    def __init__(self):
        self.__lock = QtCore.QReadWriteLock()

    def lock_for_read(self):
        self.__lock.lockForRead()
        return self

    def lock_for_write(self):
        self.__lock.lockForWrite()
        return self

    def unlock(self):
        self.__lock.unlock()

    def __enter__(self):
        pass

    def __exit__(self, type, value, tb):
        self.__lock.unlock()


def process_events_iter(iterable: Iterable, interval: float = 0.1) -> Iterator:
    """
    Creates an iterator over iterable that calls QCoreApplication.processEvents()
    after certain time intervals.

    This must only be used in the main thread.

    Args:
        iterable: iterable object to iterate over
        interval: interval in seconds to call QCoreApplication.processEvents()
    """
    if interval:
        start = monotonic()
    for item in iterable:
        if interval:
            now = monotonic()
            delta = now - start
            if delta > interval:
                start = now
                QtCore.QCoreApplication.processEvents()
        yield item
    QtCore.QCoreApplication.processEvents()


def throttle(interval: float | int) -> Callable:
    """
    Throttle a function so that it will only execute once per ``interval``
    (specified in milliseconds).
    """
    mutex = QtCore.QMutex()

    def decorator(func):
        def later():
            mutex.lock()
            func(*decorator.args, **decorator.kwargs)
            decorator.prev = monotonic()
            decorator.is_ticking = False
            mutex.unlock()

        def throttled_func(*args, **kwargs):
            if decorator.is_ticking:
                mutex.lock()
                decorator.args = args
                decorator.kwargs = kwargs
                mutex.unlock()
                return
            mutex.lock()
            now = monotonic()
            r = interval - (now - decorator.prev) * 1000.0
            if r <= 0:
                func(*args, **kwargs)
                decorator.prev = now
            else:
                decorator.args = args
                decorator.kwargs = kwargs
                QtCore.QTimer.singleShot(int(r), later)
                decorator.is_ticking = True
            mutex.unlock()

        return throttled_func

    decorator.prev = 0
    decorator.is_ticking = False
    return decorator


UrlScheme = Literal['https', 'http']

_DEFAULT_PORTS = {'http': 80, 'https': 443}


def build_qurl(
    host: str,
    port: int = 80,
    path: str | None = None,
    queryargs: Mapping[str, Any] | None = None,
    scheme: UrlScheme | None = None,
) -> QtCore.QUrl:
    """
    Builds and returns a QUrl object from `host`, `port` and `path` and
    automatically enables HTTPS if necessary.

    `scheme` ('http' or 'https') is used as is when given; the port is then
    left out of the URL if it is the default one of the scheme. Without it,
    the scheme is guessed from the port and the host.

    Encoded query arguments can be provided in `queryargs`, a
    dictionary mapping field names to values.
    """
    url = QtCore.QUrl()
    url.setHost(host)

    if scheme is not None:
        if scheme not in _DEFAULT_PORTS:
            raise ValueError(f"Unsupported scheme {scheme!r}")
        url.setScheme(scheme)
        if port != _DEFAULT_PORTS[scheme]:
            url.setPort(port)
    elif port == 443 or host in MUSICBRAINZ_SERVERS:
        url.setScheme('https')
    elif port == 80:
        url.setScheme('http')
    else:
        url.setScheme('http')
        url.setPort(port)

    if path is not None:
        url.setPath(path)
    if queryargs is not None:
        url_query = QtCore.QUrlQuery()
        for k, v in queryargs.items():
            url_query.addQueryItem(k, str(v))
        url.setQuery(url_query)
    return url


def parse_json(reply: QNetworkReply) -> Any:
    """Deserialize the JSON body of a ``QNetworkReply`` to a Python object."""
    return load_json(reply.readAll().data())


def reconnect(
    signal: QtCore.pyqtBoundSignal, newhandler: Callable | None = None, oldhandler: Callable | None = None
) -> None:
    """
    Reconnect an handler to a signal

    It disconnects all previous handlers before connecting new one

    Credits: https://stackoverflow.com/a/21589403
    """
    while True:
        try:
            if oldhandler is not None:
                signal.disconnect(oldhandler)
            else:
                signal.disconnect()
        except TypeError:
            break
    if newhandler is not None:
        signal.connect(newhandler)


@contextmanager
def temporary_disconnect(signal: QtCore.pyqtBoundSignal, *handlers: Callable) -> Generator[None, None, None]:
    """
    Create context to temporarly disconnect one or more signal handlers
    """
    try:
        for handler in handlers:
            signal.disconnect(handler)
        yield
    finally:
        for handler in handlers:
            signal.connect(handler)


def cancel_on_destroyed(
    qobject: QtCore.QObject,
    callback: Callable,
    on_destroyed: Callable | None = None,
) -> Callable:
    """Wrap a callback so it is disarmed when ``qobject`` is destroyed.

    Addresses the root cause of use-after-free in deferred callbacks: instead of
    checking liveness at call time, it connects to the watched QObject's
    ``destroyed`` signal and, once destroyed, permanently turns the returned
    callable into a no-op. Useful for async callbacks bound (e.g. via
    ``functools.partial``) to a widget that may be closed and deleted before
    the callback fires.

    If ``on_destroyed`` is given, it is called (once) when the object is
    destroyed. Use it to release the resource that keeps the deferred callback
    alive — e.g. aborting the pending web-service request — so the captured
    objects are freed immediately instead of only when the request completes.

    The cancellation flag is a plain list cell (not a bound method of the
    watched object), so the connection does not keep the QObject alive.
    ``on_destroyed`` must likewise not hold a strong reference back to it.

    Usage::

        wrapped = cancel_on_destroyed(menu, partial(populate, menu, data),
                                      on_destroyed=request.abort)
        request = async_load(wrapped)
    """
    cancelled = [False]

    def _cancel(*_args):
        if cancelled[0]:
            return
        cancelled[0] = True
        if on_destroyed is not None:
            on_destroyed()

    qobject.destroyed.connect(_cancel)

    @wraps(callback)
    def wrapper(*args, **kwargs):
        if cancelled[0]:
            return None
        return callback(*args, **kwargs)

    return wrapper


# Qt-internal warnings that are benign for Picard and only add noise. These are
# emitted by Qt's C++ layer (via qWarning), not by Picard code, and do not
# indicate a problem we can act on:
#
# - "QIODevice::read (QSslSocket): device not open": emitted when a reply body
#   is read (QNetworkReply.readAll) after its underlying socket has already
#   closed. This happens routinely on HTTP/2 error responses (e.g. a 503 from
#   the MusicBrainz server) where the stream is torn down before we read the
#   (empty) body in WebService._handle_reply. The read simply yields no data;
#   the warning is spurious.
#
# Matched as substrings against the Qt message text. Keep this list tight:
# only add a pattern that is provably Qt-internal and actionless, so real
# diagnostics are never hidden.
_SUPPRESSED_QT_MESSAGE_SUBSTRINGS = ('QIODevice::read (QSslSocket): device not open',)


def _qt_message_handler(mode: 'QtCore.QtMsgType', context: 'QtCore.QMessageLogContext', message: 'str | None') -> None:
    """Route Qt's own log messages into Picard's logging, dropping known noise.

    Installed via :func:`install_qt_message_handler`. Suppresses the benign
    Qt-internal warnings listed in ``_SUPPRESSED_QT_MESSAGE_SUBSTRINGS`` and
    forwards everything else to the matching :mod:`picard.log` level, so Qt
    diagnostics appear in Picard's log instead of bypassing it on stderr.
    """
    text = message or ''
    for needle in _SUPPRESSED_QT_MESSAGE_SUBSTRINGS:
        if needle in text:
            return
    if mode in {QtCore.QtMsgType.QtCriticalMsg, QtCore.QtMsgType.QtFatalMsg}:
        log.error("Qt: %s", text)
    elif mode == QtCore.QtMsgType.QtWarningMsg:
        log.warning("Qt: %s", text)
    elif mode == QtCore.QtMsgType.QtInfoMsg:
        log.info("Qt: %s", text)
    else:  # QtDebugMsg
        log.debug("Qt: %s", text)


def install_qt_message_handler() -> None:
    """Install Picard's Qt message handler (idempotent-friendly).

    Call once at application startup (GUI and headless) so Qt's own messages go
    through Picard's logging and the known-benign Qt warnings are filtered out
    instead of printed raw to stderr.
    """
    QtCore.qInstallMessageHandler(_qt_message_handler)
    # Qt can still log while the process exits, after Python has shut down.
    # Calling the Python handler then hangs or crashes on Windows.
    atexit.register(QtCore.qInstallMessageHandler, None)


def create_qmenu(
    title: str, icon: QtGui.QIcon | None = None, parent: QtWidgets.QWidget | None = None
) -> QtWidgets.QMenu:
    """Convenience method to create a QMenu entry.

    Unlike using the QMenu constructor directly, this function returns a QMenu where
    the MenuRole of the menu action is set to MenuRole.NoRole. Hence it is recommended
    to use this function for all menus created for the main menu bar, as otherwise
    the menu will have the TextHeuristicRole, which can cause role detection issues.
    """
    menu = QtWidgets.QMenu(title, parent=parent)
    if icon:
        menu.setIcon(icon)
    action = menu.menuAction()
    if action:
        action.setMenuRole(QtGui.QAction.MenuRole.NoRole)
    return menu


def create_qaction(text: str, icon: QtGui.QIcon | None = None, parent: QtCore.QObject | None = None) -> QtGui.QAction:
    """Convenience method to create a QAction entry.

    Unlike using the QAction constructor directly, this function returns a QAction
    where the MenuRole is set to MenuRole.NoRole. Hence it is recommended
    to use this function for all menus created for the main menu bar, as otherwise
    the menu will have the TextHeuristicRole, which can cause role detection issues.
    """
    if icon:
        action = QtGui.QAction(icon, text, parent=parent)
    else:
        action = QtGui.QAction(text, parent=parent)
    # Default to no menu role. The default would be TextHeuristicRole, which can cause
    # issues on macOS automatic menu role detection and is also suspected to causing
    # crashes. Instead the expected role must be set explicitly if it matters.
    action.setMenuRole(QtGui.QAction.MenuRole.NoRole)
    return action
