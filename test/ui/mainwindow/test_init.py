# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 The MusicBrainz Team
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

"""Status tips must not replace or cancel timed status bar messages."""

from unittest.mock import Mock

from PyQt6 import (
    QtCore,
    QtGui,
    QtTest,
    QtWidgets,
)

from picard.cluster import Cluster
from picard.notification import Notifier

import pytest

from picard.ui.mainwindow import (
    MainWindow,
    actions,
)


class StatusWindow(MainWindow):
    """Use Picard's status bar without starting the rest of the application."""

    def __init__(self):
        QtWidgets.QMainWindow.__init__(self)
        self.tagger = Mock()
        self.status_indicators = []
        self._update_statusbar_stats = Mock()
        self._create_statusbar()


@pytest.fixture()
def window(qapp, monkeypatch):
    monkeypatch.setattr('picard.ui.mainwindow.workspace_events', Mock())
    window = StatusWindow()
    yield window
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(window, QtCore.QEvent.Type.DeferredDelete)


def send_tip(window, tip):
    QtCore.QCoreApplication.sendEvent(window, QtGui.QStatusTipEvent(tip))


def test_leaving_lookup_preserves_no_match_result(window, monkeypatch):
    notifier = Notifier()
    notifier.set_sink(window)
    monkeypatch.setattr('picard.cluster.notifier', lambda: notifier)
    to_main = Mock()
    monkeypatch.setattr('picard.ui.mainwindow.thread.to_main', to_main)
    action = actions._create_autotag_action(window)
    action.setEnabled(True)
    button = QtWidgets.QToolButton(window)
    button.setDefaultAction(action)
    assert button.toolTip()
    bar = window.statusBar()

    Cluster('Amorica')._lookup_finished({'releases': []}, None, 0)
    # The queued result must not inhibit normal tips before it is delivered.
    action.showStatusText(window)
    assert bar.currentMessage() == action.statusTip()
    show_message, message, timeout = to_main.call_args.args
    assert 'Amorica' in message
    assert timeout == 3000
    show_message(message, timeout)
    assert bar.currentMessage() == message

    changes = QtTest.QSignalSpy(bar.messageChanged)
    QtCore.QCoreApplication.sendEvent(button, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    send_tip(window, 'Scan')
    assert bar.currentMessage() == message
    assert len(changes) == 0


def test_repeated_identical_tips_do_not_restart_or_cancel_expiry(window):
    bar = window.statusBar()
    hover = QtCore.QTimer(window)
    hover.timeout.connect(lambda: send_tip(window, 'Result'))
    tips = QtTest.QSignalSpy(hover.timeout)
    bar.showMessage('Result', 120)
    changes = QtTest.QSignalSpy(bar.messageChanged)
    bar.messageChanged.connect(hover.stop)
    hover.start(10)

    assert changes.wait(2000)
    assert len(tips) > 0
    assert len(changes) == 1
    assert changes[0] == ['']
    assert bar.currentMessage() == ''
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'
    send_tip(window, '')
    assert bar.currentMessage() == ''


def test_new_result_and_explicit_clear_take_priority(window, monkeypatch):
    monkeypatch.setattr('picard.ui.mainwindow.thread.to_main', lambda callback, *args: callback(*args))
    bar = window.statusBar()
    window.set_statusbar_message('First', timeout=3000)
    assert bar.currentMessage() == 'First'
    window.set_statusbar_message('Second', timeout=3000)
    send_tip(window, '')
    assert bar.currentMessage() == 'Second'

    window.set_statusbar_message('')
    assert bar.currentMessage() == ''
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_same_text_with_new_timeout(window):
    bar = window.statusBar()
    bar.showMessage('Result')
    bar.showMessage('Result', msecs=3000)
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Result'

    bar.showMessage('Result')
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_untimed_plugin_replaces_identical_picard_message(window, monkeypatch):
    monkeypatch.setattr('picard.ui.mainwindow.thread.to_main', lambda callback, *args: callback(*args))
    bar = window.statusBar()
    window.set_statusbar_message('Result', timeout=3000)
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Result'
    bar.showMessage('Result')
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_explicit_clear_allows_tips_again(window):
    bar = window.statusBar()
    bar.showMessage('Result', 3000)
    with QtCore.QSignalBlocker(bar):
        bar.clearMessage()
    assert bar.currentMessage() == ''
    send_tip(window, 'Lookup')
    assert bar.currentMessage() == 'Lookup'
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_qt_slot_calls_with_and_without_timeout(window):
    bar = window.statusBar()
    QtCore.QMetaObject.invokeMethod(bar, 'showMessage', QtCore.Q_ARG(str, 'Timed'), QtCore.Q_ARG(int, 3000))
    send_tip(window, '')
    assert bar.currentMessage() == 'Timed'

    QtCore.QMetaObject.invokeMethod(bar, 'showMessage', QtCore.Q_ARG(str, 'Untimed'))
    assert bar.currentMessage() == 'Untimed'
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_synchronous_replacement_takes_priority(window):
    bar = window.statusBar()

    def replace_message(message):
        if message == 'Timed':
            bar.showMessage('Untimed')

    bar.messageChanged.connect(replace_message)
    bar.showMessage('Timed', 3000)
    assert bar.currentMessage() == 'Untimed'
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


@pytest.mark.parametrize(
    ('text_type', 'timeout_type'),
    [(str, int), (object, int), (object, object), ('QVariant', int), ('QVariant', 'QVariant')],
)
def test_plugin_signals_keep_their_timeout(window, text_type, timeout_type):
    class Sender(QtCore.QObject):
        message = QtCore.pyqtSignal(text_type)
        timed_message = QtCore.pyqtSignal(text_type, timeout_type)

    sender = Sender()
    bar = window.statusBar()
    sender.message.connect(bar.showMessage)
    sender.timed_message.connect(bar.showMessage)

    sender.timed_message.emit('Result', 100)
    send_tip(window, '')
    assert bar.currentMessage() == 'Result'
    assert QtTest.QSignalSpy(bar.messageChanged).wait(2000)
    assert bar.currentMessage() == ''

    sender.message.emit('Progress')
    assert bar.currentMessage() == 'Progress'
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_extra_signal_argument_is_not_a_timeout(window):
    class Plugin(QtCore.QObject):
        status = QtCore.pyqtSignal(str, bool)

    sender = Plugin()
    bar = window.statusBar()
    sender.status.connect(bar.showMessage)
    sender.status.emit('Result', True)
    assert bar.currentMessage() == 'Result'
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'


def test_plugin_timer_does_not_block_status_tips(window):
    bar = window.statusBar()
    timer = QtCore.QTimer(bar)
    timer.start(5000)
    bar.showMessage('Progress')
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Scan'

    bar.showMessage('Result', 3000)
    send_tip(window, '')
    assert bar.currentMessage() == 'Result'


@pytest.mark.parametrize('replace', [True, False])
def test_removed_status_bar_does_not_filter_tips_or_create_a_new_bar(window, replace):
    window.statusBar().showMessage('Old result', 3000)
    replacement = QtWidgets.QStatusBar(window) if replace else None
    window.setStatusBar(replacement)
    bars = window.findChildren(QtWidgets.QStatusBar)

    # Qt defers deletion of the original bar until the next event loop turn.
    send_tip(window, 'Scan')
    assert window.findChildren(QtWidgets.QStatusBar) == bars
    if replacement is not None:
        assert replacement.currentMessage() == 'Scan'
