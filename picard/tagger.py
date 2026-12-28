# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2004 Robert Kaye
# Copyright (C) 2006-2009, 2011-2014, 2017 Lukáš Lalinský
# Copyright (C) 2008 Gary van der Merwe
# Copyright (C) 2008 amckinle
# Copyright (C) 2008-2010, 2014-2015, 2018-2026 Philipp Wolfer
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2010 Andrew Barnert
# Copyright (C) 2011-2014 Michael Wiencek
# Copyright (C) 2011-2014, 2017-2019 Wieland Hoffmann
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2013 Calvin Walton
# Copyright (C) 2013 Ionuț Ciocîrlan
# Copyright (C) 2013 brainz34
# Copyright (C) 2013-2014, 2017 Sophist-UK
# Copyright (C) 2013-2015, 2017-2026 Laurent Monin
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2016 Simon Legner
# Copyright (C) 2016 Suhas
# Copyright (C) 2016-2018 Sambhav Kothari
# Copyright (C) 2017-2018 Vishal Choudhary
# Copyright (C) 2018 virusMac
# Copyright (C) 2018, 2022-2023, 2025-2026 Bob Swift
# Copyright (C) 2019 Joel Lintunen
# Copyright (C) 2020 Julius Michaelis
# Copyright (C) 2020-2021 Gabriel Ferreira
# Copyright (C) 2022 Kamil
# Copyright (C) 2022 skelly37
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2026 leo60228
# Copyright (C) 2026 metaisfacil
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


import argparse
from collections import namedtuple
import contextlib
from functools import partial
from hashlib import blake2b
from io import StringIO
import logging
import os
from pathlib import Path
import platform
import shutil
import signal
import sys
import threading
import time
from typing import ClassVar
from urllib.parse import urlparse
from uuid import uuid4

import yaml

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard import (
    PICARD_APP_ID,
    PICARD_APP_NAME,
    PICARD_FANCY_VERSION_STR,
    PICARD_ORG_NAME,
    acoustid,
    log,
    mblogin,
    oauth_redirect,
)
from picard.acoustid.manager import AcoustIDManager
from picard.album import (
    Album,
)
from picard.audit import setup_audit
from picard.browser.filelookup import FileLookup
from picard.browser.server import BrowserIntegration
from picard.cli import get_subcommands_help
from picard.cluster import (
    Cluster,
)
from picard.collection import load_user_collections
from picard.config import (
    get_config,
    setup_config,
)
from picard.config_upgrade import run_config_upgrades
from picard.const import (
    BROWSER_INTEGRATION_LOCALHOST,
    USER_DIR,
)
from picard.const.appdirs import (
    plugin_folder,
    sessions_folder,
)
from picard.const.sys import (
    IS_HAIKU,
    IS_MACOS,
    IS_WIN,
)
from picard.debug_opts import DebugOpt
from picard.disc import (
    ConflictingDiscTags,
    Disc,
    DiscTagsError,
    NoDiscTags,
    toc_string_from_tags,
)
from picard.disc.presentation import set_disc_presentation_sink
from picard.extension_points.event_hooks import register_file_post_save_processor
from picard.external_services.metabrainz import metabrainz_oauth_manager
from picard.file import File
from picard.formats import DEFAULT_FORMATS
from picard.formats.registry import FormatRegistry
from picard.i18n import (
    N_,
    get_default_localedir,
    gettext as _,
    setup_i18n,
)
from picard.i18n.qt import Translators
from picard.isrcsubmit import ISRCSubmitManager
from picard.options import init_options
from picard.plugin3.validator import Interface


try:
    from picard.git.factory import has_git_backend

    if has_git_backend():
        from picard.plugin3.manager import PluginManager

        HAS_PLUGIN3 = True
    else:
        HAS_PLUGIN3 = False
        PluginCLI = None
        PluginManager = None
except ImportError:
    HAS_PLUGIN3 = False
    PluginCLI = None
    PluginManager = None

from picard.notification import (
    notifier,
    set_notifier_sink,
)
from picard.remotecommands import RemoteCommands
from picard.script import iter_unknown_script_functions
from picard.session.constants import SessionConstants
from picard.session.session_loader import SessionOperationCancelled
from picard.session.session_manager import (
    load_session_from_path,
    save_session_to_path,
    save_session_to_path_async,
)
from picard.track import (
    Track,
)
from picard.util import (
    check_io_encoding,
    cli,
    periodictouch,
    pipe,
    system_supports_long_paths,
    thread,
    unset_env_vars,
    versions,
    webbrowser2,
)
from picard.util.cdrom import get_configured_lookup_device
from picard.util.checkupdate import UpdateCheckManager
from picard.util.datahash import DataHash
from picard.util.qt import (
    install_qt_message_handler,
)
from picard.util.readthedocs import ReadTheDocs
from picard.view_presentation import set_view_presentation_sink
from picard.view_sync import set_view_sync_sink
from picard.view_updates import (
    set_view_updates_sink,
)
from picard.webservice import WebService
from picard.webservice.api_helpers import (
    AcoustIdAPIHelper,
    MBAPIHelper,
)
from picard.workspace import (
    Workspace,
    WorkspaceHost,
    set_workspace_provider,
)
from picard.workspace_events import (
    workspace_events,
)

import picard.resources  # noqa: F401 # pylint: disable=unused-import

from picard.ui import (
    FONT_FAMILY_MONOSPACE,
    theme,
)
from picard.ui.mainwindow import MainWindow
from picard.ui.searchdialog.album import AlbumSearchDialog
from picard.ui.searchdialog.artist import ArtistSearchDialog
from picard.ui.searchdialog.track import TrackSearchDialog
from picard.ui.util import (
    FileDialog,
    busy_cursor_start,
    busy_cursor_stop,
    show_session_not_found_dialog,
)


# A "fix" for https://bugs.python.org/issue1438480
def _patched_shutil_copystat(src, dst, *, follow_symlinks=True):
    try:
        _orig_shutil_copystat(src, dst, follow_symlinks=follow_symlinks)
    except OSError:
        pass


_orig_shutil_copystat = shutil.copystat
shutil.copystat = _patched_shutil_copystat


class Tagger(WorkspaceHost, QtWidgets.QApplication):
    tagger_stats_changed = QtCore.pyqtSignal()
    listen_port_changed = QtCore.pyqtSignal(int)
    cluster_added = QtCore.pyqtSignal(Cluster)
    cluster_removed = QtCore.pyqtSignal(Cluster)
    album_added = QtCore.pyqtSignal(Album)
    album_removed = QtCore.pyqtSignal(Album)
    file_loaded = QtCore.pyqtSignal(File)
    _qt_translators_updated = QtCore.pyqtSignal()

    # The interface plugins are loaded for (see picard.plugin3.interfaces)
    interface = Interface.QT_GUI

    __instance: 'Tagger'

    def __init__(self, cmdline_args, localedir, autoupdate, pipe_handler=None):
        self._bootstrap()
        # On macOS the LANG environment variable set to a full country locale causes UI issues
        # if set when QApplication is being initialized, see PICARD-2509 and PICARD-3411.
        # As on macOS we read the locale using system libraries later on, unset LANG here.
        with unset_env_vars(*(('LANG',) if IS_MACOS else ())):
            super().__init__(sys.argv)
        self.__class__.__instance = self
        self._setup_app_icon()
        self._init_properties_from_args_or_env(cmdline_args)
        init_options()
        setup_config(app=self, filename=self._config_file)
        config = get_config()

        self.autoupdate_enabled = autoupdate

        self._init_logging(config)
        self._init_threads()
        self._init_pipe_server(pipe_handler)
        self._init_remote_commands()
        self._init_signal_handling()

        self._log_startup(config)

        theme.setup(self)
        check_io_encoding()

        # Must be before config upgrade because upgrade dialogs need to be translated.
        self._init_gettext(config, localedir)

        run_config_upgrades(config)

        self._qt_translators = Translators(self)

        self._init_workspace_events()
        self._init_webservice()
        self._init_readthedocs()
        self._init_format_registry()
        self._init_fingerprinting()
        self._init_plugins()
        self._init_browser_integration()
        self._init_entities()

        self._init_ui(config)

        register_file_post_save_processor(self._workspace.remove_album_if_complete)

    def _bootstrap(self):
        """Bootstraping"""
        # Initialize these variables early as they are needed for a clean
        # shutdown.
        self.exit_cleanup = []
        self.stopping = False
        self._unknown_script_errors = set()

    def _setup_app_icon(self):
        icon = QtGui.QIcon()
        if IS_MACOS:
            sizes = (16, 32, 128, 256, 512)
            icon_name = 'macos_icon'
        else:
            sizes = (16, 24, 32, 48, 128, 256, 512)
            icon_name = PICARD_APP_ID
        for size in sizes:
            icon.addFile(
                f":/images/{size}x{size}/{icon_name}.png",
                QtCore.QSize(size, size),
            )
        self.setWindowIcon(icon)

    def _init_properties_from_args_or_env(self, cmdline_args):
        """Initialize properties from command line arguments or environment"""
        self._audit = cmdline_args.audit
        self._config_file = cmdline_args.config_file
        self._debug_opts = cmdline_args.debug_opts
        self._debug = cmdline_args.debug or 'PICARD_DEBUG' in os.environ
        self._no_player = cmdline_args.no_player
        self._no_plugins = cmdline_args.no_plugins
        self._no_restore = cmdline_args.no_restore
        self._to_load = cmdline_args.processable

    def _init_logging(self, config):
        """Initialize logging & audit"""
        # Enabling any debug option implies debug-level logging, otherwise its
        # log.debug() output would be silently discarded at the default
        # verbosity. This mirrors the CLI behaviour (see picard/cli/_bootstrap.py).
        if self._debug_opts:
            DebugOpt.from_string(self._debug_opts)
        debug = self._debug or DebugOpt.any_enabled()
        log.set_verbosity(logging.DEBUG if debug else config.setting['log_verbosity'])

        # Route Qt's own log messages through Picard's logging as soon as the
        # log is configured, so Qt diagnostics emitted during the rest of
        # startup are captured. Also drops the known-benign Qt-internal
        # warnings (e.g. the spurious QSslSocket "device not open" read warning
        # on HTTP/2 error replies).
        install_qt_message_handler()

        setup_audit(self._audit)

    def _init_threads(self):
        """Initialize threads"""
        # Main thread pool used for most background tasks
        self.thread_pool = QtCore.QThreadPool(self)
        self.register_cleanup(self.thread_pool.waitForDone)
        # One thread is needed for command processing.
        # At least one thread is required to run other Picard background tasks.
        self.thread_pool.setMaxThreadCount(max(2, QtCore.QThread.idealThreadCount()))

        # Provide a separate thread pool for operations that should not be
        # delayed by longer background processing tasks, e.g. because the user
        # expects instant feedback instead of waiting for a long list of
        # operations to finish.
        self.priority_thread_pool = QtCore.QThreadPool(self)
        self.register_cleanup(self.priority_thread_pool.waitForDone)
        self.priority_thread_pool.setMaxThreadCount(1)

        # Use a separate thread pool for file saving, with a thread count of 1,
        # to avoid race conditions in File._save_and_rename.
        self.save_thread_pool = QtCore.QThreadPool(self)
        self.register_cleanup(self.save_thread_pool.waitForDone)
        self.save_thread_pool.setMaxThreadCount(1)

    def _init_pipe_server(self, pipe_handler):
        """Setup pipe handler for managing single app instance and commands."""
        self.pipe_handler = pipe_handler

        if self.pipe_handler:
            # If the pipe file gets removed, nothing can wake up the thread reading from it.
            # Use a daemon thread instead of the thread pool, so it can't block the exit.
            pipe_thread = threading.Thread(
                target=thread.Runnable(self.pipe_server, self._pipe_server_finished).run,
                name='pipe-server',
                daemon=True,
            )
            timeout = self.pipe_handler.TIMEOUT_SECS_WRITE

            def join_pipe_thread():
                pipe_thread.join(timeout)
                if pipe_thread.is_alive():
                    log.debug(
                        "pipe server did not stop within %ss, probably because the pipe file was removed", timeout
                    )

            # Cleanup is done in reverse order: after stop() the thread normally finishes at once,
            # the time limit is for the removed pipe file. It is the one stop() uses for writing.
            self.register_cleanup(join_pipe_thread)
            self.register_cleanup(self.pipe_handler.stop)
            self._command_thread_running = False
            self.pipe_handler.pipe_running = True
            pipe_thread.start()

    def _init_signal_handling(self):
        """Set up signal handling"""
        if IS_WIN:
            return

        # It's not possible to call all available functions from signal
        # handlers, therefore we need to set up a QSocketNotifier to listen
        # on a socket. Sending data through a socket can be done in a
        # signal handler, so we use the socket to notify the application of
        # the signal.
        # This code is adopted from
        # https://doc.qt.io/qt-6/unix-signals.html

        # To not make the socket module a requirement for the Windows
        # installer, import it here and not globally
        import socket

        self.signalfd = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM, 0)

        self.signalnotifier = QtCore.QSocketNotifier(self.signalfd[1].fileno(), QtCore.QSocketNotifier.Type.Read, self)
        self.signalnotifier.activated.connect(self.sighandler)

        signal.signal(signal.SIGHUP, self.signal)
        signal.signal(signal.SIGINT, self.signal)
        signal.signal(signal.SIGTERM, self.signal)

    def _log_startup(self, config):
        """Log interesting infos at startup"""
        log.debug("Starting Picard from %r", os.path.abspath(__file__))
        log.debug(
            "Platform: %s %s %s", platform.platform(), platform.python_implementation(), platform.python_version()
        )
        log.debug("Versions: %s", versions.as_string())
        log.debug("Configuration file path: %r", config.fileName())

        log.debug("User directory: %r", os.path.abspath(USER_DIR))
        log.debug("System long path support: %r", system_supports_long_paths())

        # log interesting environment variables
        log.debug("Qt Env.: %s", " ".join("%s=%r" % (k, v) for k, v in os.environ.items() if k.startswith('QT_')))
        desktop_env_vars = (
            'XDG_CURRENT_DESKTOP',
            'XDG_SESSION_DESKTOP',
            'XDG_SESSION_TYPE',
            'DESKTOP_SESSION',
            'KDE_FULL_SESSION',
        )
        log.debug(
            "Desktop Env.: %s",
            " ".join("%s=%r" % (k, os.environ[k]) for k in desktop_env_vars if k in os.environ),
        )

    def _init_gettext(self, config, localedir):
        """Initialize gettext"""
        if not localedir:
            localedir = get_default_localedir()
        setup_i18n(localedir, config.setting['ui_language'], log.debug)

    def _init_webservice(self):
        """Initialize web service/API"""
        self.webservice = WebService()
        self.register_cleanup(self.webservice.stop)
        self.webservice.pending_requests_changed.connect(workspace_events().tagger_stats_changed)
        self.mb_api = MBAPIHelper(self.webservice)
        load_user_collections()

    def _init_format_registry(self):
        """Initialize the file formats registry and register default formats"""
        self.format_registry = FormatRegistry(self)
        for format in DEFAULT_FORMATS:
            self.format_registry.register(format)

    def _init_fingerprinting(self):
        """Initialize fingerprinting"""
        acoustid_api = AcoustIdAPIHelper(self.webservice)
        self.acoustid_client = acoustid.AcoustIDClient(acoustid_api)
        self.acoustid_client.init()
        self.register_cleanup(self.acoustid_client.done)
        self.acoustid_manager = AcoustIDManager(acoustid_api)
        self.isrc_submit_manager = ISRCSubmitManager(self.mb_api)

    def _init_plugins(self):
        """Initialize and load plugins"""
        if HAS_PLUGIN3 and not self._no_plugins:
            self._pluginmanager3 = PluginManager(self)
            self._pluginmanager3.plugin_state_changed.connect(self._on_plugin_status_changed)
            self._pluginmanager3.add_directory(plugin_folder(), primary=True)
        else:
            self._pluginmanager3 = None
            log.warning('Plugin3 system not available (git backend not available)')

    def get_plugin_manager(self):
        """Get the plugin manager instance.

        Returns:
            PluginManager or None: The plugin manager instance if available, None otherwise.
        """
        return getattr(self, '_pluginmanager3', None)

    def get_plugins_available(self) -> tuple[bool, str]:
        """Returns whether the plugin system is available.

        Returns a tuple, where the first element is a boolean indicating the
        availability and the second element is a string with a reason if the
        plugin system is unavailable.
        """
        if not HAS_PLUGIN3:
            return False, _('Git backend not available')
        elif self._no_plugins:
            return False, _('Disabled by command line parameter')
        return True, ""

    def _on_plugin_status_changed(self):
        self.format_registry.rebuild_extension_map()

    def _init_browser_integration(self):
        """Initialize browser integration"""
        self.browser_integration = BrowserIntegration()
        self.register_cleanup(self.browser_integration.stop)
        self.browser_integration.listen_port_changed.connect(self.on_listen_port_changed)
        # Receives the redirect of a login when the browser integration does not run.
        self._mb_login_receiver = oauth_redirect.LoginRedirectReceiver()
        self.register_cleanup(self._mb_login_receiver.stop)

    def _init_readthedocs(self):
        """Initialize the ReadTheDocs information"""
        ReadTheDocs.initialize(self.webservice)

    def _init_entities(self):
        """Initialize tagger objects/entities"""
        # The entity registries and batch-save/restore bookkeeping now live on
        # a Workspace. Tagger subclasses WorkspaceHost, which exposes each field
        # as a delegating property, so existing self.tagger.<field> access is
        # unchanged. The Workspace is also installed as the process-wide
        # workspace provider so core code reaching the working set via
        # workspace() sees the same object. See picard.workspace.
        self._workspace = Workspace()
        set_workspace_provider(self._workspace)

    def _init_workspace_events(self):
        """Forward the shared WorkspaceEvents signals onto Tagger's own signals.

        The working-set-changed signals (album_added/removed,
        cluster_added/removed, file_loaded, tagger_stats_changed) live on the
        process-wide WorkspaceEvents facade; core emitters and GUI connectors
        use workspace_events() directly.

        Tagger keeps declaring the same signals and re-emits each facade signal
        on its own, as a BACKWARD-COMPATIBILITY surface: plugins reach the
        application object via PluginApi.tagger and may connect to
        ``tagger.album_added`` / ``tagger.file_loaded`` etc. Forwarding
        facade -> Tagger keeps those connections working even though nothing
        emits on the Tagger signals directly anymore. (Headless has no Tagger,
        so this forwarding simply does not exist there.)
        """
        events = workspace_events()
        # Re-emit facade signals on the matching Tagger signal for plugin
        # backward compatibility (see docstring).
        #
        # The facade signals carry ``object`` (PyQt_PyObject) to stay free of
        # core-entity imports, while the Tagger signals are typed
        # (Album/Cluster/File, i.e. QObject*). A direct signal -> signal
        # connect is rejected by Qt as "Incompatible sender/receiver arguments"
        # because those C++ signatures differ, so we forward through Python
        # slots that re-emit on the typed Tagger signal instead.
        events.album_added.connect(lambda obj: self.album_added.emit(obj))
        events.album_removed.connect(lambda obj: self.album_removed.emit(obj))
        events.cluster_added.connect(lambda obj: self.cluster_added.emit(obj))
        events.cluster_removed.connect(lambda obj: self.cluster_removed.emit(obj))
        events.file_loaded.connect(lambda obj: self.file_loaded.emit(obj))
        events.tagger_stats_changed.connect(self.tagger_stats_changed)

    def _init_ui(self, config):
        """Initialize User Interface / Main Window"""
        self.enable_menu_icons(config.setting['show_menu_icons'])
        self.window = MainWindow(disable_player=self._no_player)
        # Route core status/progress/action notifications to the main window.
        # In headless mode no sink is installed and the facade only logs.
        set_notifier_sink(self.window)
        # Route core view-update suspensions (e.g. batch file moves) to the
        # main window. In headless mode no sink is installed and they no-op.
        set_view_updates_sink(self.window)
        # Route core view-refresh requests (metadata box / cover-art box after
        # load/edit) to the main window. In headless mode they no-op.
        set_view_sync_sink(self.window)
        # Route core presentation actions (bring the window to front for an
        # externally triggered load) to this application object. In headless
        # mode no sink is installed and they no-op.
        set_view_presentation_sink(self)
        # Route CD/disc lookup result presentation (the release picker dialog +
        # the lookup busy cursor) to the main window. In headless mode no sink
        # is installed and the single unambiguous match is auto-loaded.
        set_disc_presentation_sink(self.window)

        # On macOS temporary files get deleted after 3 days not being accessed.
        # Touch these files regularly to keep them alive if Picard
        # is left running for a long time.
        if IS_MACOS:
            periodictouch.enable_timer()

        # Load release version information
        if self.autoupdate_enabled:
            self.updatecheckmanager = UpdateCheckManager(self)

    @property
    def is_wayland(self):
        return self.platformName() == 'wayland'

    def pipe_server(self):
        IGNORED = {pipe.Pipe.MESSAGE_TO_IGNORE, pipe.Pipe.NO_RESPONSE_MESSAGE}
        while self.pipe_handler.pipe_running:
            messages = [x for x in self.pipe_handler.read_from_pipe() if x not in IGNORED]
            # The read can return after exit if the pipe file was removed, drop such late messages
            if messages and self.pipe_handler.pipe_running:
                log.debug("pipe messages: %r", messages)
                self.load_to_picard(messages)

    def _pipe_server_finished(self, result=None, error=None):
        if error:
            log.error("pipe server failed: %r", error)
        else:
            log.debug("pipe server stopped")

    def start_process_commands(self):
        if not self._command_thread_running:
            self._command_thread_running = True
            thread.run_task(self.run_commands, self._run_commands_finished)

    def run_commands(self):
        while not self.stopping:
            if not RemoteCommands.command_queue.empty() and not RemoteCommands.get_running():
                (cmd, arg) = RemoteCommands.command_queue.get()
                if cmd in self.commands:
                    arg = arg.strip()
                    log.info("Executing command: %s %r", cmd, arg)
                    if cmd == 'QUIT':
                        thread.to_main(self.commands[cmd], arg)
                    else:
                        RemoteCommands.set_running(True)
                        original_priority_thread_count = self.priority_thread_pool.activeThreadCount()
                        original_main_thread_count = self.thread_pool.activeThreadCount()
                        original_save_thread_count = self.save_thread_pool.activeThreadCount()
                        thread.to_main_with_blocking(self.commands[cmd], arg)

                        # Continue to show the task as running until all of the following
                        # conditions are met:
                        #
                        #   - main thread pool active tasks count is less than or equal to the
                        #     count at the start of task execution
                        #
                        #   - priority thread pool active tasks count is less than or equal to
                        #     the count at the start of task execution
                        #
                        #   - save thread pool active tasks count is less than or equal to the
                        #     count at the start of task execution
                        #
                        #   - there are no pending webservice requests
                        #
                        #   - there are no acoustid fingerprinting tasks running

                        while True:
                            time.sleep(0.1)
                            if (
                                self.priority_thread_pool.activeThreadCount() > original_priority_thread_count
                                or self.thread_pool.activeThreadCount() > original_main_thread_count
                                or self.save_thread_pool.activeThreadCount() > original_save_thread_count
                                or self.webservice.num_pending_web_requests
                                or self.acoustid_client.is_fingerprinting
                            ):
                                continue
                            break

                        log.info("Completed command: %s %r", cmd, arg)
                        RemoteCommands.set_running(False)

                else:
                    log.error("Unknown command: %r", cmd)
                RemoteCommands.command_queue.task_done()
            elif RemoteCommands.command_queue.empty():
                # All commands finished, stop processing
                self._command_thread_running = False
                break
            time.sleep(0.01)

    def _run_commands_finished(self, result=None, error=None):
        if error:
            log.error("command executor failed: %r", error)
        else:
            log.debug("command executor stopped")

    def load_to_picard(self, items):
        commands = []
        for item in items:
            parts = str(item).split(maxsplit=1)
            commands.append((parts[0], parts[1:] or ['']))
        RemoteCommands.parse_commands_to_queue(commands)
        self.start_process_commands()

    def _init_remote_commands(self):
        self.commands = RemoteCommands.commands()

    def enable_menu_icons(self, enabled):
        self.setAttribute(QtCore.Qt.ApplicationAttribute.AA_DontShowIconsInMenus, not enabled)

    def register_cleanup(self, func):
        self.exit_cleanup.append(func)

    def run_cleanup(self):
        for f in reversed(self.exit_cleanup):
            f()

    def on_listen_port_changed(self, port):
        self.listen_port_changed.emit(port)

    def mb_login(self, callback, parent=None):
        # The login itself is in picard.mblogin; here the browser is opened. Its
        # redirect is received by the browser integration if it runs, else by a
        # receiver listening only for the time of the login: MusicBrainz no
        # longer accepts the out-of-band flow, where a code was shown to copy.
        if self.browser_integration and self.browser_integration.is_running:
            redirect_uri = f'http://{BROWSER_INTEGRATION_LOCALHOST}:{self.browser_integration.port}/auth'
        else:
            receiver = self._mb_login_receiver
            redirect_uri = receiver.redirect_uri if receiver.start() else None
            if redirect_uri is None:
                callback(False, _("No free port to receive the authorization from the browser"))
                return
        authorization_url = mblogin.start_login(callback, redirect_uri)
        webbrowser2.open(authorization_url)

    def mb_logout(self, callback):
        mblogin.logout(callback)

    def quit(self):
        self.exit()
        super().quit()

    def exit(self):
        if self.stopping:
            return
        self.stopping = True

        # Best-effort crash/exit backup if enabled
        # Only attempt if tagger is fully initialized
        if hasattr(self, 'unclustered_files'):
            config = get_config()
            with contextlib.suppress(OSError, PermissionError, FileNotFoundError, ValueError, OverflowError):
                if config.setting['session_backup_on_crash']:
                    path = Path(sessions_folder()) / ("autosave" + SessionConstants.SESSION_FILE_EXTENSION)
                    save_session_to_path(self, path)

        log.debug("Picard stopping")
        with DebugOpt.TIMINGS.timing("run_cleanup"):
            self.run_cleanup()
        with DebugOpt.TIMINGS.timing("DataHash.remove_all_files"):
            DataHash.remove_all_files()
        QtCore.QCoreApplication.processEvents()
        if sys.stdout:
            sys.stdout.flush()
        if sys.stderr:
            sys.stderr.flush()

    def warn_about_unknown_script_functions(self, config=None, *, settings_applied=False):
        errors = list(iter_unknown_script_functions(config))
        current_errors = set(errors)
        new_errors = current_errors - self._unknown_script_errors
        self._unknown_script_errors = current_errors
        if not new_errors:
            return

        message = QtWidgets.QMessageBox(self.window)
        message.setWindowTitle(_("Unknown Script Functions"))
        message.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        message.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        if settings_applied:
            description = _(
                "The current settings have been applied, but some active scripts use unavailable functions. "
                "These scripts may not work until they are corrected or a required plugin is enabled."
            )
        else:
            description = _(
                "Some active scripts use unavailable functions. "
                "These scripts may not work until they are corrected or a required plugin is enabled."
            )
        message.setText(description)
        message.setInformativeText(
            '\n'.join(
                _("%(script)s: %(function)s") % {'script': name, 'function': function}
                for _page, name, function in errors
            )
        )
        message.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Close)
        message.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Close)
        message.setEscapeButton(QtWidgets.QMessageBox.StandardButton.Close)

        page_titles = {
            'scripting': _("Scripting"),
            'filerenaming': _("File Naming"),
            'cover': _("Cover Art"),
        }
        buttons = {'plugins': message.addButton(_("Plugins"), QtWidgets.QMessageBox.ButtonRole.ActionRole)}
        for page in dict.fromkeys(page for page, _name, _function in errors):
            buttons[page] = message.addButton(page_titles[page], QtWidgets.QMessageBox.ButtonRole.ActionRole)

        message.exec()
        for page, button in buttons.items():
            if message.clickedButton() == button:
                self.window.show_options(page)
                break

    def acknowledge_unknown_script_functions(self, errors):
        """Do not repeat warnings for script errors explicitly accepted by the user."""
        self._unknown_script_errors.update(errors)

    def load_session_from_path(self, path):
        load_session_from_path(self, path)
        # Sessions restore rename/move settings and can activate a naming script.
        self.warn_about_unknown_script_functions()

    def _run_init(self):
        config = get_config()
        # Load last session if configured
        if config.setting['session_load_last_on_startup']:
            last_path = config.persist['last_session_path']
            if last_path:
                try:
                    self.load_session_from_path(last_path)
                except FileNotFoundError:
                    show_session_not_found_dialog(self.window, last_path)
                except (OSError, PermissionError, yaml.YAMLError, KeyError, ValueError) as e:
                    # Surface startup load errors to user similar to interactive load
                    log.debug(f"Error loading session from {last_path}: {e}")
                    QtWidgets.QMessageBox.critical(
                        self.window,
                        _("Failed to load session"),
                        _('Could not load session from "%(path)s":\n\n%(error)s')
                        % {"path": str(last_path), "error": str(e)},
                    )

        if self._to_load:
            self.load_to_picard(self._to_load)
        del self._to_load

    def _autosave_done(self, result=None, error=None) -> None:
        self._session_autosave_in_progress = False
        if error is not None:
            if isinstance(error, SessionOperationCancelled):
                log.debug("Autosave skipped: %s", error)
            else:
                log.warning("Autosave failed: %s", error)

    def _autosave_session(self) -> None:
        if getattr(self, '_session_autosave_in_progress', False) or self.stopping:
            return
        if getattr(self.window, '_session_op_in_progress', False):
            return
        if getattr(self._workspace, 'restoring_session', False):
            return
        if getattr(self._workspace, 'pending_files_count', 0):
            return

        config = get_config()
        path = config.persist['session_autosave_path'] or None
        if not path:
            path = config.persist['last_session_path'] or None
        if not path:
            path = str(Path(sessions_folder()) / ("autosave" + SessionConstants.SESSION_FILE_EXTENSION))
            config.persist['session_autosave_path'] = path

        self._session_autosave_in_progress = True
        try:
            # Best effort autosave; keep GUI thread responsive
            save_session_to_path_async(self, path, on_complete=self._autosave_done)
        except Exception as e:
            self._session_autosave_in_progress = False
            log.debug("Autosave snapshot failed: %s", e)

    def run(self):
        # Setup autosave if configured
        self._session_autosave_in_progress = False
        config = get_config()
        interval_min = int(config.setting['session_autosave_interval_min'])
        if interval_min > 0:
            self._session_autosave_timer = QtCore.QTimer(self)
            self._session_autosave_timer.setInterval(max(1, interval_min) * 60 * 1000)
            self._session_autosave_timer.timeout.connect(self._autosave_session)
            self._session_autosave_timer.start()

        self.update_browser_integration()
        self.window.show()

        blacklisted_plugins = []
        plugin_manager = self.get_plugin_manager()
        if plugin_manager:
            blacklisted_plugins = plugin_manager.init_plugins()

        # Show warning if any plugins were blacklisted
        if blacklisted_plugins:
            plugin_list = '\n'.join(f'• {name}: {reason}' for name, reason in blacklisted_plugins)
            message = _(
                'The following plugins have been blacklisted and disabled:\n\n'
                '{plugin_list}\n\n'
                'These plugins may contain security vulnerabilities or malicious code. '
                'They have been automatically disabled for your protection.'
            ).format(plugin_list=plugin_list)
            QtWidgets.QMessageBox.warning(self.window, _('Blacklisted Plugins Detected'), message)

        # Show warning if any plugins failed to initialize
        if plugin_manager and plugin_manager._init_failed_plugins:
            plugin_list = '\n'.join(f'• {pid}: {err}' for pid, err in plugin_manager._init_failed_plugins)
            QtWidgets.QMessageBox.warning(
                self.window,
                _('Plugin Initialization Failed'),
                _('The following plugins failed to load and have been disabled:\n\n{plugin_list}').format(
                    plugin_list=plugin_list
                ),
            )

        self.warn_about_unknown_script_functions(config)
        QtCore.QTimer.singleShot(0, self._run_init)
        self._qt_translators_updated.emit()
        res = self.exec()
        self.exit()
        return res

    def update_browser_integration(self):
        config = get_config()
        if config.setting['browser_integration']:
            self.browser_integration.start()
        else:
            self.browser_integration.stop()

    _BATCH_TIME_BUDGET = 0.050  # 50ms per batch (~20 yields/sec)
    _callback_queue: ClassVar[list] = []
    _callback_timer_running: bool = False

    def event(self, event):
        if isinstance(event, thread.ProxyToMainEvent):
            self._callback_queue.append(event)
            if not self._callback_timer_running:
                self._callback_timer_running = True
                QtCore.QTimer.singleShot(0, self._process_callback_batch)
        elif event.type() == QtCore.QEvent.Type.FileOpen:
            file = event.file()
            self.add_paths([file])
            if IS_HAIKU:
                self.bring_tagger_front()
            # We should just return True here, except that seems to
            # cause the event's sender to get a -9874 error, so
            # apparently there's some magic inside QFileOpenEvent...
            return 1
        return super().event(event)

    def _process_callback_batch(self) -> None:
        """Process queued callbacks until the time budget is exhausted, then yield."""
        deadline = time.perf_counter() + self._BATCH_TIME_BUDGET
        count = 0
        while self._callback_queue and time.perf_counter() < deadline:
            self._callback_queue.pop(0).run()
            count += 1
        log.debug_if(DebugOpt.TIMINGS, "Callback batch: %d items, %d queued", count, len(self._callback_queue))
        if self._callback_queue:
            QtCore.QTimer.singleShot(0, self._process_callback_batch)
        else:
            self._callback_timer_running = False

    def get_file_lookup(self):
        """Return a FileLookup object."""
        config = get_config()
        return FileLookup(
            self, config.setting['server_host'], config.setting['server_port'], self.browser_integration.port
        )

    def search(self, text, search_type, adv=False, mbid_matched_callback=None, force_browser=False):
        """Search on the MusicBrainz website."""
        search_types = {
            'track': {'entity': 'recording', 'dialog': TrackSearchDialog},
            'album': {'entity': 'release', 'dialog': AlbumSearchDialog},
            'artist': {'entity': 'artist', 'dialog': ArtistSearchDialog},
        }
        if search_type not in search_types:
            return
        search = search_types[search_type]
        lookup = self.get_file_lookup()
        config = get_config()
        if config.setting["builtin_search"] and not force_browser:
            # mbid_lookup dispatches an async load only when the text is a
            # known MBID/URL (it returns True in that case). Flash only then;
            # the fallback below opens a modal dialog, which is its own
            # immediate feedback and needs no cursor flash.
            if lookup.mbid_lookup(text, search['entity'], mbid_matched_callback=mbid_matched_callback):
                notifier().flash_busy()
            else:
                dialog = search['dialog'](self.window)
                dialog.search(text)
                dialog.exec()
        else:
            # Opens the browser / dispatches an entity search asynchronously.
            notifier().flash_busy()
            lookup.search_entity(
                search['entity'], text, adv, mbid_matched_callback=mbid_matched_callback, force_browser=force_browser
            )

    def collection_lookup(self):
        """Lookup the users collections on the MusicBrainz website."""
        lookup = self.get_file_lookup()
        # Result appears asynchronously; acknowledge the action immediately.
        notifier().flash_busy()
        lookup.collection_lookup(metabrainz_oauth_manager().username)

    def browser_lookup(self, item):
        """Lookup the object's metadata on the MusicBrainz website."""
        lookup = self.get_file_lookup()
        # Result appears asynchronously (browser opens / network lookup);
        # acknowledge the action immediately.
        notifier().flash_busy()
        # Only lookup via MB IDs if matched to a Track or Album;
        # otherwise ignore and search by metadata details
        is_track = isinstance(item, Track)
        is_album = isinstance(item, Album)
        if is_track or is_album:
            itemid = item.id
            if is_track:
                lookup.recording_lookup(itemid)
            elif is_album:
                lookup.album_lookup(itemid)
        else:
            lookup.tag_lookup_item(item)

    def _disc_read_failed(self, error):
        busy_cursor_stop()
        QtWidgets.QMessageBox.critical(self.window, _("CD Lookup Error"), _("Error while reading CD:\n\n%s") % error)

    def lookup_cd(self, device=None):
        """Reads CD from the selected drive and tries to lookup the DiscID on MusicBrainz."""
        if not device:
            # None relies on python-discid auto detection
            device = get_configured_lookup_device()

        self.run_lookup_cd(device)

    def run_lookup_cd(self, device):
        disc = Disc()
        busy_cursor_start()
        disc.read_and_lookup(partial(disc.read, device), on_error=self._disc_read_failed)

    def lookup_discid_from_logfile(self):
        file_chooser = FileDialog(parent=self.window, history_key='cd_log_file')
        file_chooser.setFileMode(QtWidgets.QFileDialog.FileMode.ExistingFile)
        file_chooser.setNameFilters(
            [
                _("All supported log files") + " (*.log *.txt *.toc)",
                _("EAC / XLD / Whipper / fre:ac log files") + " (*.log)",
                _("dBpoweramp log files") + " (*.txt)",
                _("SCSI TOC file") + " (*.toc)",
                _("All files") + " (*)",
            ]
        )
        if file_chooser.exec():
            filepath = Path(file_chooser.selectedFiles()[0])
            self.run_lookup_discid_from_logfile(filepath)

    def run_lookup_discid_from_logfile(self, filepath):
        disc = Disc()
        busy_cursor_start()
        disc.read_and_lookup(partial(disc.read_log, filepath), on_error=self._disc_read_failed)

    def lookup_discid_from_tags(self, files):
        """Perform a CD lookup using table of contents from tags (iTunes CDDB 1)."""
        try:
            toc_string = toc_string_from_tags(files)
        except (NoDiscTags, ConflictingDiscTags) as e:
            msg = str(e)
            self.window.set_statusbar_message(msg)
            QtWidgets.QMessageBox.warning(self.window, _('Lookup Error'), msg)
            return
        except DiscTagsError as e:
            self.window.set_statusbar_message(str(e))
            return

        self.window.set_statusbar_message(N_('Looking up disc from tags…'))
        busy_cursor_start()

        # Skip dialog if exactly one match, and match files to album
        disc = Disc()
        disc.lookup_by_toc(toc_string, skip_dialog=True, files_to_match=list(files))

    # =======================================================================
    #  Clusters
    # =======================================================================

    # Clustering (sync cluster_files + async cluster + the apply/finish steps)
    # lives on the Workspace; Tagger inherits the cluster() delegator from
    # WorkspaceHost. It is kept as a delegator because api.tagger.cluster(objs)
    # is documented plugin API.

    # =======================================================================
    #  Utils
    # =======================================================================

    def bring_tagger_front(self):
        self.window.setWindowState(
            self.window.windowState() & ~QtCore.Qt.WindowState.WindowMinimized | QtCore.Qt.WindowState.WindowActive
        )
        self.window.raise_()
        self.window.activateWindow()

    def remove_with_selection(self, objects):
        """Remove ``objects`` keeping the tree view's selection consistent.

        Sink method for :mod:`picard.view_presentation`: the main panel suspends
        its own selection-change handling around the removal and then fixes up
        the current selection.
        """
        self.window.panel.remove(objects)

    @staticmethod
    def instance() -> 'Tagger':
        return Tagger.__instance

    def signal(self, signum, frame):
        log.debug("signal %i received", signum)
        # Send a notification about a received signal from the signal handler
        # to Qt.
        self.signalfd[0].sendall(b"a")

    def sighandler(self):
        self.signalnotifier.setEnabled(False)
        self.quit()
        self.signalnotifier.setEnabled(True)


class CmdlineArgsParser(argparse.ArgumentParser):
    def exit(self, status=0, message=None):
        if is_windowed_app():
            if message:
                show_standalone_messagebox(message)
            super().exit(status)
        else:
            super().exit(status, message)

    def error(self, message):
        if is_windowed_app():
            if message:
                show_standalone_messagebox(message)
            super().exit(2)
        else:
            super().error(message)

    def print_help(self, file=None):
        if is_windowed_app() and file is None:
            file = StringIO()
            super().print_help(file=file)
            file.seek(0)
            show_standalone_messagebox(file.read())
        else:
            return super().print_help(file)


def is_windowed_app():
    # Return True if this is a Windows windowed application without attached console
    return IS_WIN and not sys.stdout


def show_standalone_messagebox(message, informative_text=None):
    app = QtCore.QCoreApplication.instance()
    if not app:
        app = QtWidgets.QApplication(sys.argv)
    msgbox = QtWidgets.QMessageBox()
    msgbox.setIcon(QtWidgets.QMessageBox.Icon.Information)
    msgbox.setWindowTitle(f"{PICARD_ORG_NAME} {PICARD_APP_NAME}")
    msgbox.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    font = msgbox.font()
    font.setFamily(FONT_FAMILY_MONOSPACE)
    msgbox.setFont(font)
    msgbox.setText(message)
    if informative_text:
        msgbox.setInformativeText(informative_text)
    msgbox.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Ok)
    msgbox.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Ok)
    msgbox.exec()
    app.quit()


def print_message_and_exit(message, informative_text=None, status=0):
    if is_windowed_app():
        show_standalone_messagebox(message, informative_text)
        sys.exit(status)
    else:
        cli.print_message_and_exit(message, informative_text, status)


def print_help_for_commands():
    maxwidth = 300 if is_windowed_app() else 80
    message, informative_text = RemoteCommands.help(maxwidth)
    print_message_and_exit(message, informative_text)


def process_cmdline_args():
    epilog = (
        "If one of the filenames begins with a hyphen, use -- to separate the\n"
        "options from the filenames.\n"
        "If a new instance will not be spawned files/directories will be passed\n"
        "to the existing instance\n"
        "\n"
        "-e takes all following arguments until the next option, so put -- before\n"
        "files/directories that come after it, or load them with -e load:\n"
        "  picard -e cluster -e lookup clustered -- /path/to/music\n"
        "  picard -e load /path/to/music -e cluster -e lookup clustered\n"
        "Use absolute paths with -e load: unlike files after --, relative paths are\n"
        "passed as is to the running instance\n"
        "\n" + get_subcommands_help()
    )

    parser = CmdlineArgsParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=epilog,
    )
    # Qt default arguments. Parse them so Picard does not interpret the
    # arguments as file names to load.
    parser.add_argument('-style', nargs=1, help=argparse.SUPPRESS)
    parser.add_argument('-stylesheet', nargs=1, help=argparse.SUPPRESS)
    # Same for default X arguments
    parser.add_argument('-display', nargs=1, help=argparse.SUPPRESS)

    # Picard specific arguments
    parser.add_argument(
        '-a',
        '--audit',
        action='store',
        default=None,
        help="audit events passed as a comma-separated list, prefixes supported, "
        "use all to match any (see https://docs.python.org/3/library/audit_events.html#audit-events)",
    )
    parser.add_argument('-c', '--config-file', action='store', default=None, help="location of the configuration file")
    parser.add_argument('-d', '--debug', action='store_true', help="enable debug-level logging")
    parser.add_argument(
        '-e',
        '--exec',
        nargs='+',
        action='append',
        help="send command (arguments can be entered after space) to a running instance "
        "(use `-e help` for a list of the available commands; see below for combining "
        "it with files)",
        metavar='COMMAND',
    )
    parser.add_argument('-M', '--no-player', action='store_true', help="disable built-in media player")
    parser.add_argument('-N', '--no-restore', action='store_true', help="do not restore positions and/or sizes")
    parser.add_argument('-P', '--no-plugins', action='store_true', help="do not load any plugins")
    parser.add_argument('--no-crash-dialog', action='store_true', help="disable the crash dialog")
    parser.add_argument(
        '--debug-opts',
        action='store',
        default=None,
        nargs='?',
        const='',
        metavar='OPTIONS',
        help="comma-separated list of debug options. Use --debug-opts without value to list available options",
    )
    parser.add_argument(
        '-s', '--stand-alone-instance', action='store_true', help="force Picard to create a new, stand-alone instance"
    )
    parser.add_argument('-v', '--version', action='store_true', help="display version information and exit")
    parser.add_argument('-V', '--long-version', action='store_true', help="display long version information and exit")
    parser.add_argument('FILE_OR_URL', nargs='*', help="the file(s), URL(s) and MBID(s) to load")

    args = parser.parse_args()
    args.remote_commands_help = False

    # Handle debug-opts help request
    if args.debug_opts is not None and not args.debug_opts.strip():
        DebugOpt.print_help_and_exit()

    args.processable = []
    for path in args.FILE_OR_URL:
        if not urlparse(path).netloc:
            try:
                path = os.path.abspath(path)
            except FileNotFoundError:
                # os.path.abspath raises if path is relative and cwd doesn't
                # exist anymore. Just pass the path as it is and leave
                # the error handling to Picard's file loading.
                pass
        args.processable.append(f"LOAD {path}")

    if args.exec:
        for e in args.exec:
            args.remote_commands_help = args.remote_commands_help or 'HELP' in {x.upper().strip() for x in e}
            remote_command_args = e[1:] or ['']
            for arg in remote_command_args:
                args.processable.append(f"{e[0]} {arg}")

    return args


PipeStatus = namedtuple('PipeStatus', ('handler', 'is_remote'))


def setup_pipe_handler(cmdline_args):
    """Setup pipe handler, identify if the app is running as standalone or remote instance"""
    # any of the flags that change Picard's workflow significantly should trigger creation of a new instance
    if cmdline_args.stand_alone_instance:
        identifier = uuid4().hex
    else:
        if cmdline_args.config_file:
            identifier = blake2b(cmdline_args.config_file.encode('utf-8'), digest_size=16).hexdigest()
        else:
            identifier = 'main'
        if cmdline_args.no_plugins:
            identifier += '_NP'

    try:
        pipe_handler = pipe.Pipe(
            app_name=PICARD_APP_NAME,
            app_version=PICARD_FANCY_VERSION_STR,
            identifier=identifier,
            args=cmdline_args.processable,
        )
        is_remote = not pipe_handler.is_pipe_owner
    except pipe.PipeErrorNoPermission as err:
        log.error(err)
        pipe_handler = None
        is_remote = False

    return PipeStatus(handler=pipe_handler, is_remote=is_remote)


def setup_application():
    """Setup QApplication"""
    # Some libs (ie. Phonon) require those to be set
    QtWidgets.QApplication.setApplicationName(PICARD_APP_NAME)
    QtWidgets.QApplication.setOrganizationName(PICARD_ORG_NAME)
    QtWidgets.QApplication.setDesktopFileName(PICARD_APP_ID)

    # HighDpiScaleFactorRoundingPolicy is available since Qt 5.14. This is
    # required to support fractional scaling on Windows properly.
    # It causes issues without scaling on Linux, see https://tickets.metabrainz.org/browse/PICARD-1948
    if IS_WIN:
        QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )

    # Enable mnemonics on all platforms, even macOS
    QtGui.qt_set_sequence_auto_mnemonic(True)


def setup_dbus():
    """Setup DBus if available"""
    try:
        from PyQt6.QtDBus import QDBusConnection

        dbus = QDBusConnection.sessionBus()
        dbus.registerService(PICARD_APP_ID)
    except ImportError:
        pass


def main(localedir=None, autoupdate=True):
    """Main entry point to the program"""
    log.enable_default_handlers()
    setup_application()
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    cmdline_args = process_cmdline_args()

    if cmdline_args.long_version:
        print_message_and_exit(versions.as_string())
    if cmdline_args.version:
        print_message_and_exit(f"{PICARD_ORG_NAME} {PICARD_APP_NAME} {PICARD_FANCY_VERSION_STR}")
    if cmdline_args.remote_commands_help:
        print_help_for_commands()
    if cmdline_args.processable:
        log.info("Sending messages to main instance: %r", cmdline_args.processable)

    pipe_status = setup_pipe_handler(cmdline_args)

    # pipe has sent its args to existing one, doesn't need to start
    if pipe_status.is_remote:
        log.debug("No need for spawning a new instance, exiting...")
        sys.exit(0)

    setup_dbus()

    # GUI mode - full Tagger initialization
    tagger = Tagger(cmdline_args, localedir, autoupdate, pipe_handler=pipe_status.handler)

    tagger.startTimer(1000)
    exit_code = tagger.run()

    if tagger.pipe_handler.unexpected_removal:
        os._exit(exit_code)

    sys.exit(exit_code)
