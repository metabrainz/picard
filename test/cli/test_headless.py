# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Laurent Monin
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

"""Tests for the headless application object.

HeadlessTagger is a QCoreApplication subclass, and only one Qt application may
exist per process. The shared test suite already runs under a QApplication
(pytest-qt / the qapp fixture), so HeadlessTagger cannot be instantiated in
the same process. These tests therefore exercise it in a fresh subprocess.
"""

import os
import subprocess
import sys
from unittest.mock import (
    Mock,
    patch,
)

from test.picardtestcase import PicardTestCase
from test.plugins3.helpers import skip_if_no_git_backend

from picard.cli.headless import HeadlessTagger


# Program run in a clean subprocess: build a HeadlessTagger and assert the
# services are wired, the services provider is installed, ProxyToMainEvent is
# dispatched, and cleanup runs. Prints OK lines the parent test checks for.
_SUBPROCESS_PROGRAM = """
import sys
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.services import services
from picard.util import thread
from picard.workspace import workspace

app = HeadlessTagger(sys.argv, config_file=None)

# All services are present and identical to the view resolved via services().
for name in (
    'format_registry', 'mb_api', 'webservice',
    'acoustid_client', 'acoustid_manager', 'isrc_submit_manager',
):
    assert getattr(services(), name) is getattr(app, name), name
print('SERVICES_OK')

# The default formats are registered.
assert services().format_registry.supported_extensions(), 'no formats registered'
print('FORMATS_OK')

# ProxyToMainEvent (how thread-pool callbacks return to the main thread) runs.
hits = []
app.event(thread.ProxyToMainEvent(lambda: hits.append(1)))
assert hits == [1], hits
print('EVENT_OK')

# Save bookkeeping surface exists and flush is a no-op with no dirty parents.
assert app.stopping is False
assert app.files == {}
assert workspace()._saving_files_count == 0
workspace().flush_saving_image_parents()
print('BOOKKEEPING_OK')

app.run_cleanup()
print('CLEANUP_OK')
"""


_LAZY_PROGRAM = """
import sys
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger

app = HeadlessTagger(sys.argv, config_file=None)

# Nothing is built at construction time.
assert app._webservice is None
assert app._mb_api is None
assert app._format_registry is None
assert app._acoustid_client is None
assert app._acoustid_manager is None
assert app._isrc_submit_manager is None
print('LAZY_UNBUILT_OK')

# Touching the format registry must NOT build the web service / acoustid.
app.format_registry
assert app._format_registry is not None
assert app._webservice is None, 'format_registry must not build the web service'
assert app._acoustid_client is None
print('LAZY_ISOLATED_OK')

# Draining the (idle) event loop must not build the web service either.
app.run_until_idle(timeout=5)
assert app._webservice is None, 'run_until_idle must not build the web service'
print('LAZY_IDLE_OK')

# mb_api pulls in the web service; caching returns the same instances.
assert app.mb_api is app.mb_api
assert app._webservice is not None
print('LAZY_BUILD_OK')

app.run_cleanup()
"""


_DRIVER_PROGRAM = """
import sys
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.util import thread

app = HeadlessTagger(sys.argv, config_file=None)

# Schedule a background task whose completion callback runs on the main thread
# via ProxyToMainEvent. run_until_idle() must pump the event loop so the task
# runs, drains, and the callback fires.
state = {'ran': False, 'result': None}

def work():
    return 21 * 2

def done(result=None, error=None):
    state['ran'] = True
    state['result'] = result

thread.run_task(work, done, thread_pool=app.thread_pool)

drained = app.run_until_idle(timeout=30)
assert drained, 'run_until_idle timed out'
assert state['ran'], 'completion callback did not run'
assert state['result'] == 42, state['result']
print('DRIVER_OK')

# With no work queued, run_until_idle returns promptly.
assert app.run_until_idle(timeout=5) is True
print('IDLE_OK')

app.run_cleanup()
"""


_BATCHES_PROGRAM = """
import sys
import time
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.util import thread

app = HeadlessTagger(sys.argv, config_file=sys.argv[1])

# A chain of batches that does not fit in its first batch continues from a
# timer on the main thread. run_until_idle() must wait for all of it, and for
# the completion callback, although no thread or web request is pending.
processed = []
completed = []

def work(item):
    time.sleep(0.03)
    processed.append(item)

thread.process_in_batches(list(range(10)), work, 'test', on_complete=lambda: completed.append(True))
assert len(processed) < 10, 'the first batch was expected to leave work for the event loop'
assert thread.pending_batches() == 1

assert app.run_until_idle(timeout=30)
assert processed == list(range(10)), processed
assert completed == [True]
assert thread.pending_batches() == 0
print('BATCHES_OK')

app.run_cleanup()
"""


_QUEUED_WHILE_WAITING_PROGRAM = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import sys
import threading
import time
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.util import thread

app = HeadlessTagger(sys.argv, config_file=sys.argv[1])


class SlowHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(0.5)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{}')

    def log_message(self, *args):
        pass


server = HTTPServer(('127.0.0.1', 0), SlowHandler)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = QtCore.QUrl(f'http://127.0.0.1:{server.server_address[1]}/')
# Build the web service now: what is measured is the wait, not its creation.
webservice = app.webservice
answered = []

def request():
    webservice.get_url(url=url, handler=lambda document, reply, error: answered.append(error))

# A request queued by an event handled while waiting (as a callback, or the
# redirect of a login, does) is waited for, although nothing else was pending.
# The count of pending requests of the web service is refreshed by a timer, for
# the status bar: while it runs (here for longer than the request takes), a
# request queued meanwhile is not counted yet.
webservice._timer_count_pending_requests.start(5000)
thread.to_main(request)
assert app.run_until_idle(timeout=30)
assert answered == [None], answered
print('QUEUED_WHILE_WAITING_OK')

server.shutdown()
app.run_cleanup()
"""


_POST_SAVE_PROGRAM = """
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.config import get_config
from picard.file import run_file_post_save_processors
from picard.workspace import workspace

# Isolated config so the test neither reads nor persists shared settings.
config_dir = tempfile.TemporaryDirectory()
app = HeadlessTagger(sys.argv, config_file=str(Path(config_dir.name) / 'picard.ini'))

album = SimpleNamespace(
    id='rel-1',
    is_complete=lambda: True,
    get_num_unsaved_files=lambda: 0,
)
file = SimpleNamespace(parent_item=SimpleNamespace(album=album))
wks = workspace()
wks.albums['rel-1'] = album
removed = []
wks.remove = removed.append

# Setting off (the default): a complete, fully saved album is kept.
run_file_post_save_processors(file)
assert removed == [], removed
print('KEPT_OK')

# Setting on: the post-save processor removes it straight from the workspace.
get_config().setting['remove_complete_albums_after_save'] = True
run_file_post_save_processors(file)
assert removed == [[album]], removed
print('REMOVED_OK')

app.run_cleanup()
config_dir.cleanup()
"""


_QT_MESSAGE_PROGRAM = """
import sys
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger

app = HeadlessTagger(sys.argv, config_file=None)

# A known-benign Qt-internal warning is dropped, any other one is kept.
QtCore.qWarning('QIODevice::read (QSslSocket): device not open')
QtCore.qWarning('some other Qt warning')

app.run_cleanup()
"""


_AUTHORIZATION_PROGRAM = """
import sys
from unittest.mock import MagicMock
from PyQt6 import QtCore
from PyQt6.QtNetwork import QNetworkReply

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.external_services.metabrainz import METABRAINZ_PROVIDER

app = HeadlessTagger(sys.argv, config_file=sys.argv[1])
ws = app.webservice

# As the web service does on a 401: the request waits for a login, and the
# need for one is signalled. Headless nobody can log in then, so the request
# must not wait for ever. A POST is not retried without the user's data: its
# handler gets the error (a GET would be retried, which needs the network).
handled = []
request = MagicMock()
request.method = 'POST'
request.handler = lambda data, reply, error: handled.append(error)
ws._awaiting_authorization = {METABRAINZ_PROVIDER.name: [request]}
ws._authorization_pending = {METABRAINZ_PROVIDER.name}
ws.authorization_required.emit(METABRAINZ_PROVIDER)

app.run_until_idle(timeout=10)
assert handled == [QNetworkReply.NetworkError.AuthenticationRequiredError], handled
assert ws._awaiting_authorization == {}, ws._awaiting_authorization
assert not ws._authorization_pending
app.run_cleanup()
print('AUTHORIZATION_OK')
"""


# The plugins directory is the one of PICARD_PLUGIN_DIR, set by the test, and the
# configuration file is given as the only argument.
_PLUGINS_PROGRAM = """
import os
import sys
from pathlib import Path
from PyQt6 import QtCore

QtCore.QCoreApplication.setApplicationName('MusicBrainz-Picard-headless-test')
QtCore.QCoreApplication.setOrganizationName('MusicBrainz-headless-test')

from picard.cli.headless import HeadlessTagger
from picard.config import get_config
from picard.plugin3.validator import generate_uuid

plugins_dir = Path(os.environ['PICARD_PLUGIN_DIR'])
markers = plugins_dir.parent / 'markers'
markers.mkdir()


def make_plugin(name, interfaces):
    uuid = generate_uuid()
    path = plugins_dir / name
    path.mkdir(parents=True)
    lines = [f'uuid = "{uuid}"', f'name = "{name}"', 'description = "Test"', 'api = ["3.0"]']
    if interfaces is not None:
        lines.append(f'interfaces = {interfaces!r}')
    (path / 'MANIFEST.toml').write_text('\\n'.join(lines))
    # What the plugin saw as the interface is written to a marker file
    (path / '__init__.py').write_text(
        f"def enable(api):\\n    open({str(markers / name)!r}, 'a').write(api.interface + '\\\\n')\\n"
    )
    return uuid


uuids = [
    make_plugin('gui-only', None),
    make_plugin('both', ['qt-gui', 'headless']),
    make_plugin('headless-only', ['headless']),
    make_plugin('not-enabled', ['headless']),
]

app = HeadlessTagger(sys.argv, config_file=sys.argv[1])
get_config().setting['plugins3_enabled_plugins'] = uuids[:3]

# Nothing is done until asked for
assert app._plugin_manager is None
print('PLUGINS_LAZY_OK')

manager = app.get_plugin_manager()
assert manager is app.get_plugin_manager()
assert manager.interface == 'headless', manager.interface
assert sorted(p.plugin_id for p in manager.plugins) == ['both', 'gui-only', 'headless-only', 'not-enabled']
assert list(markers.iterdir()) == [], 'discovering plugins must not load them'
print('PLUGINS_DISCOVERED_OK')

app.load_plugins()
loaded = sorted(f.name for f in markers.iterdir())
assert loaded == ['both', 'headless-only'], loaded
assert (markers / 'both').read_text() == 'headless\\n'
print('PLUGINS_LOADED_OK')

# Loading is done once
app.load_plugins()
assert (markers / 'both').read_text() == 'headless\\n'
print('PLUGINS_ONCE_OK')

# A skipped plugin stays listed and enabled
assert 'gui-only' in [p.plugin_id for p in manager.plugins]
assert uuids[0] in manager._enabled_plugins
app.run_cleanup()
print('PLUGINS_DONE_OK')
"""


class HeadlessTaggerSubprocessTest(PicardTestCase):
    def test_qt_messages_go_through_the_message_handler(self):
        result = subprocess.run(
            [sys.executable, '-c', _QT_MESSAGE_PROGRAM],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        output = result.stdout + result.stderr
        self.assertNotIn('device not open', output)
        self.assertIn('some other Qt warning', output)

    def test_remove_complete_albums_after_save_works_headless(self):
        result = subprocess.run(
            [sys.executable, '-c', _POST_SAVE_PROGRAM],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        for marker in ('KEPT_OK', 'REMOVED_OK'):
            self.assertIn(marker, result.stdout)

    def test_headless_tagger_boots_and_wires_services(self):
        result = subprocess.run(
            [sys.executable, '-c', _SUBPROCESS_PROGRAM],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        for marker in ('SERVICES_OK', 'FORMATS_OK', 'EVENT_OK', 'BOOKKEEPING_OK', 'CLEANUP_OK'):
            self.assertIn(marker, result.stdout)

    def test_run_until_idle_drives_background_task_to_completion(self):
        result = subprocess.run(
            [sys.executable, '-c', _DRIVER_PROGRAM],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        for marker in ('DRIVER_OK', 'IDLE_OK'):
            self.assertIn(marker, result.stdout)

    def test_run_until_idle_waits_for_the_batches_still_to_run(self):
        # A temporary configuration file: the program must not use the user's.
        config_file = self.mktmpdir() + '/Picard.ini'
        result = subprocess.run(
            [sys.executable, '-c', _BATCHES_PROGRAM, config_file],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn('BATCHES_OK', result.stdout)

    def test_run_until_idle_waits_for_a_request_queued_while_waiting(self):
        config_file = self.mktmpdir() + '/Picard.ini'
        result = subprocess.run(
            [sys.executable, '-c', _QUEUED_WHILE_WAITING_PROGRAM, config_file],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn('QUEUED_WHILE_WAITING_OK', result.stdout)

    def test_requests_waiting_for_a_login_do_not_wait_for_ever(self):
        config_file = self.mktmpdir() + '/Picard.ini'
        result = subprocess.run(
            [sys.executable, '-c', _AUTHORIZATION_PROGRAM, config_file],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn('AUTHORIZATION_OK', result.stdout)

    def test_services_are_built_lazily(self):
        result = subprocess.run(
            [sys.executable, '-c', _LAZY_PROGRAM],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        for marker in ('LAZY_UNBUILT_OK', 'LAZY_ISOLATED_OK', 'LAZY_IDLE_OK', 'LAZY_BUILD_OK'):
            self.assertIn(marker, result.stdout)

    def test_plugins_are_loaded_for_the_headless_interface_only_when_asked(self):
        # The plugin system needs a git backend (optional): without one there is
        # no plugin to load, see HeadlessTaggerPluginsWithoutBackendTest
        skip_if_no_git_backend()
        plugins_dir = self.mktmpdir() + '/plugins'
        config_file = self.mktmpdir() + '/Picard.ini'
        result = subprocess.run(
            [sys.executable, '-c', _PLUGINS_PROGRAM, config_file],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=120,
            env={**os.environ, 'PICARD_PLUGIN_DIR': plugins_dir},
        )
        self.assertEqual(
            0,
            result.returncode,
            msg=f"subprocess failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        for marker in (
            'PLUGINS_LAZY_OK',
            'PLUGINS_DISCOVERED_OK',
            'PLUGINS_LOADED_OK',
            'PLUGINS_ONCE_OK',
            'PLUGINS_DONE_OK',
        ):
            self.assertIn(marker, result.stdout)


class HeadlessTaggerPluginsWithoutBackendTest(PicardTestCase):
    """Without a git backend there is no plugin system: nothing to load, and no failure.

    HeadlessTagger cannot be instantiated here (see above), so the methods are called on a stand-in.
    """

    def test_no_plugin_manager(self):
        app = Mock(_plugin_manager=None)
        with patch('picard.cli.headless.HAS_PLUGIN3', False):
            self.assertIsNone(HeadlessTagger.get_plugin_manager(app))

    def test_load_plugins_without_plugin_manager(self):
        app = Mock(_plugins_loaded=False, get_plugin_manager=Mock(return_value=None))
        self.assertEqual(HeadlessTagger.load_plugins(app), ([], []))
        app.get_plugin_manager.assert_called_once_with()


class HeadlessTaggerLoadPluginsReportTest(PicardTestCase):
    """load_plugins() gives the plugins that were not loaded because blacklisted or failing."""

    def _app(self):
        manager = Mock(_init_failed_plugins=[('failing', 'boom')])
        manager.init_plugins.return_value = [('blacklisted', 'malware')]
        return Mock(_plugins_loaded=False, get_plugin_manager=Mock(return_value=manager))

    def test_report(self):
        app = self._app()
        self.assertEqual(HeadlessTagger.load_plugins(app), ([('blacklisted', 'malware')], [('failing', 'boom')]))

    def test_loaded_once(self):
        app = self._app()
        HeadlessTagger.load_plugins(app)
        self.assertEqual(HeadlessTagger.load_plugins(app), ([], []))
        app.get_plugin_manager.return_value.init_plugins.assert_called_once_with()
