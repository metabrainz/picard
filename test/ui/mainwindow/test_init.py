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

"""Action help must not overwrite Picard's status messages."""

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

from picard.ui.enums import MainAction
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
    assert button.toolTip() == 'Lookup selected items in MusicBrainz'
    bar = window.statusBar()
    previous = bar.currentMessage()

    Cluster('Amorica')._lookup_finished({'releases': []}, None, 0)
    # Hovering while the result is queued must leave the previous status intact.
    send_tip(window, 'Lookup')
    assert bar.currentMessage() == previous
    show_message, message, timeout = to_main.call_args.args
    assert message == 'No matching releases for cluster Amorica'
    assert timeout == 0
    show_message(message, timeout)
    assert bar.currentMessage() == message

    changes = QtTest.QSignalSpy(bar.messageChanged)
    QtCore.QCoreApplication.sendEvent(button, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    send_tip(window, '')
    send_tip(window, 'Scan')
    assert bar.currentMessage() == message
    assert len(changes) == 0


def test_action_descriptions_are_available_as_tooltips(window):
    add_files = actions._create_add_files_action(window)
    assert add_files.toolTip() == 'Add files to the tagger'
    assert not add_files.statusTip()

    scan = actions._create_analyze_action(window)
    assert 'even if they have no metadata' in scan.toolTip()
    fingerprints = actions._create_generate_fingerprints_action(window)
    assert 'without doing a lookup' in fingerprints.toolTip()

    lookup = actions._create_lookup_isrc_action(window)
    window.action_map = {MainAction.LOOKUP_ISRC: lookup}
    menu = window.create_lookup_by_menu(window)
    assert menu.toolTipsVisible()
    assert menu.actions()[0].toolTip() == 'Lookup selected item by ISRC'


def test_status_tips_are_suppressed_only_in_picards_main_window(window):
    action = QtGui.QAction(window)
    action.setStatusTip('Plugin help')
    bar = window.statusBar()
    bar.showMessage('Result')
    action.showStatusText(window)
    assert bar.currentMessage() == 'Result'

    other = QtWidgets.QMainWindow(window)
    other_bar = other.statusBar()
    assert other_bar is not None
    action.showStatusText(other)
    assert other_bar.currentMessage() == 'Plugin help'


def test_new_result_and_explicit_clear_take_priority(window, monkeypatch):
    monkeypatch.setattr('picard.ui.mainwindow.thread.to_main', lambda callback, *args: callback(*args))
    bar = window.statusBar()
    window.set_statusbar_message('First')
    assert bar.currentMessage() == 'First'
    window.set_statusbar_message('Second')
    send_tip(window, '')
    assert bar.currentMessage() == 'Second'

    window.set_statusbar_message('')
    send_tip(window, 'Scan')
    assert bar.currentMessage() == ''


def test_identical_tip_does_not_cancel_explicit_timeout(window):
    bar = window.statusBar()
    bar.showMessage('Result', 100)
    changes = QtTest.QSignalSpy(bar.messageChanged)
    send_tip(window, 'Result')
    assert bar.currentMessage() == 'Result'
    assert changes.wait(2000)
    assert changes[0] == ['']
    send_tip(window, 'Scan')
    assert bar.currentMessage() == ''


def test_untimed_plugin_replaces_identical_timed_message(window):
    bar = window.statusBar()
    bar.showMessage('Result', 50)
    bar.showMessage('Result')
    send_tip(window, 'Scan')
    assert not QtTest.QSignalSpy(bar.messageChanged).wait(150)
    assert bar.currentMessage() == 'Result'


def test_qt_slot_calls_with_and_without_timeout(window):
    bar = window.statusBar()
    QtCore.QMetaObject.invokeMethod(bar, 'showMessage', QtCore.Q_ARG(str, 'Timed'), QtCore.Q_ARG(int, 3000))
    send_tip(window, '')
    assert bar.currentMessage() == 'Timed'

    QtCore.QMetaObject.invokeMethod(bar, 'showMessage', QtCore.Q_ARG(str, 'Untimed'))
    send_tip(window, 'Scan')
    assert bar.currentMessage() == 'Untimed'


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
    assert bar.currentMessage() == 'Progress'


@pytest.mark.parametrize('replace', [True, False])
def test_status_tip_does_not_create_or_overwrite_a_status_bar(window, replace):
    replacement = QtWidgets.QStatusBar(window) if replace else None
    window.setStatusBar(replacement)
    if replacement is not None:
        replacement.showMessage('Replacement')
    bars = window.findChildren(QtWidgets.QStatusBar)

    send_tip(window, 'Scan')
    assert window.findChildren(QtWidgets.QStatusBar) == bars
    if replacement is not None:
        assert replacement.currentMessage() == 'Replacement'
