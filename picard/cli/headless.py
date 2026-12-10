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

"""Headless application object for running the tagging core without a GUI.

The GUI ``Tagger`` is a ``QApplication`` that both provides the long-lived
services and dispatches background-thread callbacks (via its ``event()``
override handling ``ProxyToMainEvent``). The headless ``picard-cli`` runs on a
bare ``QCoreApplication`` that has neither, so the tagging pipeline's
thread-pool callbacks would never be delivered and service lookups would fail.

``HeadlessTagger`` is a small ``QCoreApplication`` subclass that provides the
subset of the ``Tagger`` surface the file load/save pipeline needs:

- the long-lived services (``webservice``, ``mb_api``, ``format_registry``,
  ``acoustid_manager``, ``isrc_submit_manager``, ``acoustid_client``),
- the thread pools (``thread_pool``, ``priority_thread_pool``,
  ``save_thread_pool``),
- the save/stop state the ``File`` save path needs: ``stopping`` on the app
  object, and the working set (``files``) and its save-batch bookkeeping on
  the owned :class:`~picard.workspace.Workspace` (reached via ``workspace()``),
- delivery of ``ProxyToMainEvent`` so thread-pool callbacks run on the main
  thread.

It installs itself as the services provider (see :mod:`picard.services`) so
core code reaching services via ``services()`` transparently uses it.

This object intentionally holds no GUI, no session/registry orchestration and
no album/cluster state beyond ``files`` — it is scoped to the file tag
read/write pipeline. Richer headless workflows (album loading, matching) are
driven on top of it by the command engine rather than baked into this object.
"""

import time

from PyQt6 import QtCore

from picard import (
    PICARD_APP_NAME,
    PICARD_ORG_NAME,
    log,
    set_tagger_provider,
)
from picard.config import (
    get_config,
    setup_config,
)
from picard.config_upgrade import run_config_upgrades
from picard.const import USER_PLUGIN_DIR
from picard.extension_points.event_hooks import register_file_post_save_processor
from picard.external_services.oauth_provider import OAuthProvider
from picard.formats import DEFAULT_FORMATS
from picard.formats.registry import FormatRegistry
from picard.options import init_options
from picard.plugin3.validator import Interface
from picard.services import set_services_provider
from picard.util import thread
from picard.util.qt import install_qt_message_handler
from picard.workspace import (
    Workspace,
    WorkspaceHost,
    set_workspace_provider,
)


# The plugin system needs a git backend, which is optional (as in picard/tagger.py)
HAS_PLUGIN3 = False
try:
    from picard.git.factory import has_git_backend

    HAS_PLUGIN3 = has_git_backend()
except ImportError:
    pass

if HAS_PLUGIN3:
    from picard.plugin3.manager import PluginManager


class HeadlessTagger(WorkspaceHost, QtCore.QCoreApplication):
    """A minimal, GUI-less application object for the tagging core."""

    # Signals the tagging core emits on the application object. The GUI Tagger
    # declares the same signals; headless has no listeners by default, but the
    # signals must exist for File state transitions / load completion to emit.
    tagger_stats_changed = QtCore.pyqtSignal()
    file_loaded = QtCore.pyqtSignal(object)

    # The interface plugins are loaded for (see picard.plugin3.interfaces)
    interface = Interface.HEADLESS

    def __init__(self, argv, config_file=None):
        super().__init__(argv)
        self.stopping = False
        self.exit_cleanup = []

        # Route Qt's own log messages through Picard's logging and drop the
        # known-benign Qt-internal warnings (e.g. the spurious QSslSocket
        # "device not open" read warning emitted on HTTP/2 error replies), as
        # the GUI Tagger does.
        install_qt_message_handler()

        # The working set (file/album/cluster registries + batch-save
        # bookkeeping) lives on a Workspace, as in the GUI Tagger. Own one and
        # install it as the process-wide provider so core code reaching the
        # working set via workspace() — and the registry/bookkeeping fields the
        # File save path reads via tagger_instance() — all see this instance.
        self._workspace = Workspace()
        set_workspace_provider(self._workspace)

        # Services are created lazily (see the properties below) so a command
        # that needs none (e.g. profiles) pays for none, and one that needs only
        # the web service (e.g. plugins) does not spin up the format registry or
        # the AcoustID client. Backing fields start unset.
        self._webservice = None
        self._mb_api = None
        self._format_registry = None
        self._acoustid_api = None
        self._acoustid_client = None
        self._acoustid_manager = None
        self._isrc_submit_manager = None

        # The plugin manager, created by get_plugin_manager(), and whether the
        # plugins were loaded by load_plugins()
        self._plugin_manager = None
        self._plugins_loaded = False

        # Config must be set up before any service (WebService reads config).
        # Mirror minimal_init(): set app/org name (used for the versioned
        # config file path), register options, load config, migrate
        # non-interactively (headless must not block on an upgrade dialog).
        self.setApplicationName(PICARD_APP_NAME)
        self.setOrganizationName(PICARD_ORG_NAME)
        init_options()
        setup_config(app=self, filename=config_file)
        run_config_upgrades(get_config(), interactive=False)

        self._init_threads()

        # Honour "remove complete albums after saving", as the GUI Tagger does.
        # Headless the removal goes straight to the workspace (no view sink).
        register_file_post_save_processor(self._workspace.remove_album_if_complete)

        # Make this object discoverable to core code that reaches the running
        # application via tagger_instance() (e.g. File state bookkeeping), and
        # as the services provider for services().
        set_services_provider(self)
        set_tagger_provider(self)

    # --- services (lazy) ----------------------------------------------------
    #
    # Each service is built on first access and cached. services() delegates by
    # attribute name, so these lazy properties are transparent to core code.
    # Cleanup for a service is registered when (and only when) it is created.

    @property
    def webservice(self):
        if self._webservice is None:
            from picard.webservice import WebService

            self._webservice = WebService()
            self.register_cleanup(self._webservice.stop)
            # Queued: the request that needs a login is still being handled when
            # this is signalled.
            self._webservice.authorization_required.connect(
                self._on_authorization_required, QtCore.Qt.ConnectionType.QueuedConnection
            )
        return self._webservice

    def _on_authorization_required(self, provider: OAuthProvider) -> None:
        """A request needs a login on ``provider``: go on without it.

        The GUI asks the user to log in, and the requests wait for the answer.
        Headless nobody is asked, so it is as when the user declines: the
        requests for data are made again without the user's data (personal
        ratings, collections, ...), the others fail. Otherwise they would wait
        for ever.
        """
        log.warning("Login on %s required (or no longer valid): going on without the user's data", provider.name)
        self.webservice.discard_authorized_requests(provider)

    @property
    def mb_api(self):
        if self._mb_api is None:
            from picard.webservice.api_helpers import MBAPIHelper

            self._mb_api = MBAPIHelper(self.webservice)
        return self._mb_api

    @property
    def format_registry(self):
        if self._format_registry is None:
            self._format_registry = FormatRegistry(self)
            for file_format in DEFAULT_FORMATS:
                self._format_registry.register(file_format)
        return self._format_registry

    @property
    def _acoustid_api_helper(self):
        if self._acoustid_api is None:
            from picard.webservice.api_helpers import AcoustIdAPIHelper

            self._acoustid_api = AcoustIdAPIHelper(self.webservice)
        return self._acoustid_api

    @property
    def acoustid_client(self):
        if self._acoustid_client is None:
            from picard.acoustid import AcoustIDClient

            client = AcoustIDClient(self._acoustid_api_helper)
            client.init()
            self.register_cleanup(client.done)
            self._acoustid_client = client
        return self._acoustid_client

    @property
    def acoustid_manager(self):
        if self._acoustid_manager is None:
            from picard.acoustid.manager import AcoustIDManager

            self._acoustid_manager = AcoustIDManager(self._acoustid_api_helper)
        return self._acoustid_manager

    @property
    def isrc_submit_manager(self):
        if self._isrc_submit_manager is None:
            from picard.isrcsubmit import ISRCSubmitManager

            self._isrc_submit_manager = ISRCSubmitManager(self.mb_api)
        return self._isrc_submit_manager

    # --- threads ------------------------------------------------------------

    # --- plugins --------------------------------------------------------------
    #
    # Plugins are not loaded by the constructor: a command that does not need
    # them (e.g. managing the plugins) must not run their code, a broken plugin
    # could prevent removing it. The entry points running engine sessions call
    # load_plugins().

    def get_plugin_manager(self):
        """The plugin manager, created (and the installed plugins found, not loaded) on first use.

        None if the plugin system is not available (it needs a git backend).
        """
        if self._plugin_manager is None:
            if not HAS_PLUGIN3:
                log.warning('Plugins are not available: no git backend')
                return None
            manager = PluginManager(self)
            manager.add_directory(USER_PLUGIN_DIR, primary=True)
            self._plugin_manager = manager
        return self._plugin_manager

    def load_plugins(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Load the enabled plugins supporting the headless interface, once.

        Returns the plugins that were not loaded, for the frontend to report:
        the blacklisted ones (disabled) and the ones failing to load, as lists
        of (plugin ID, reason). Both are empty when called again.
        """
        if self._plugins_loaded:
            return [], []
        self._plugins_loaded = True
        manager = self.get_plugin_manager()
        if manager is None:
            return [], []
        blacklisted = manager.init_plugins()
        return blacklisted, list(manager._init_failed_plugins)

    def _init_threads(self):
        self.thread_pool = QtCore.QThreadPool(self)
        self.register_cleanup(self.thread_pool.waitForDone)
        self.thread_pool.setMaxThreadCount(max(2, QtCore.QThread.idealThreadCount()))

        self.priority_thread_pool = QtCore.QThreadPool(self)
        self.register_cleanup(self.priority_thread_pool.waitForDone)
        self.priority_thread_pool.setMaxThreadCount(1)

        # Separate single-threaded pool for file saving, matching the GUI
        # Tagger (avoids races in File._save_and_rename).
        self.save_thread_pool = QtCore.QThreadPool(self)
        self.register_cleanup(self.save_thread_pool.waitForDone)
        self.save_thread_pool.setMaxThreadCount(1)

    # --- event delivery -----------------------------------------------------

    def event(self, a0: 'QtCore.QEvent | None') -> bool:
        # Background tasks post their completion callback as a ProxyToMainEvent
        # (see picard.util.thread.to_main). Run it on the main thread. Unlike
        # the GUI, there is no UI-responsiveness concern, so run it directly.
        if isinstance(a0, thread.ProxyToMainEvent):
            a0.run()
            return True
        return super().event(a0)

    # --- event loop driver --------------------------------------------------

    def _has_pending_work(self) -> bool:
        """True while background work is still in flight.

        Covers the work the tag load/save and scan pipelines produce: active
        thread-pool tasks, pending web requests, AcoustID fingerprint
        computation (fpcalc) in flight, and the batches (applying a clustering,
        dispatching file loads) that still wait for the event loop to run their
        next step. The AcoustID network lookup that follows fingerprinting is
        itself a pending web request, so it is already covered.

        Reads the web service and AcoustID client via their backing fields so
        that merely draining the event loop never forces either (lazy) service
        to be created. The requests are counted as they are now, not as the
        status bar shows them: a request queued by an event handled while
        waiting would not be in that count yet.
        """
        pending_requests = self._webservice.pending_requests_count() if self._webservice is not None else 0
        fingerprinting = self._acoustid_client is not None and self._acoustid_client.is_fingerprinting
        return bool(
            self.thread_pool.activeThreadCount()
            or self.priority_thread_pool.activeThreadCount()
            or self.save_thread_pool.activeThreadCount()
            or pending_requests
            or fingerprinting
            or thread.pending_batches()
        )

    def run_until_idle(self, timeout: float | None = None, interval: float = 0.02) -> bool:
        """Pump the Qt event loop until all background work has drained.

        File load/save and web requests run on background threads (or the Qt
        network stack) and deliver their results as events on the main thread
        (ProxyToMainEvent / queued signals). Headless code must therefore pump
        the event loop for that work to progress and complete.

        Args:
            timeout: Maximum seconds to wait, or None to wait indefinitely.
            interval: Max seconds each processEvents() call may block waiting
                for new events.

        Returns:
            True if work drained, False if the timeout elapsed first.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        interval_ms = max(1, int(interval * 1000))
        while True:
            # Dispatch any already-queued events (callbacks, signals), waiting
            # briefly for more so we don't busy-spin while threads run.
            self.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, interval_ms)
            if not self._has_pending_work():
                # Drain any final queued callbacks produced by the last task.
                self.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents)
                return True
            if deadline is not None and time.monotonic() >= deadline:
                return False

    # --- lifecycle ----------------------------------------------------------

    def register_cleanup(self, func):
        self.exit_cleanup.append(func)

    def run_cleanup(self):
        for f in reversed(self.exit_cleanup):
            try:
                f()
            except Exception:
                log.error("Headless cleanup step failed", exc_info=True)
        self.exit_cleanup = []
        # Clear the providers we installed so a later app/test starts clean.
        set_services_provider(None)
        set_tagger_provider(None)
        set_workspace_provider(None)
