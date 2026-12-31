# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2008, 2011-2012, 2014 Lukáš Lalinský
# Copyright (C) 2007 Nikolai Prokoschenko
# Copyright (C) 2008 Gary van der Merwe
# Copyright (C) 2008 Robert Kaye
# Copyright (C) 2008 Will
# Copyright (C) 2008-2010, 2015, 2018-2026 Philipp Wolfer
# Copyright (C) 2009 Carlin Mangar
# Copyright (C) 2009 David Hilton
# Copyright (C) 2011-2012 Chad Wilson
# Copyright (C) 2011-2013, 2015-2017 Wieland Hoffmann
# Copyright (C) 2011-2014 Michael Wiencek
# Copyright (C) 2013-2014, 2017 Sophist-UK
# Copyright (C) 2013-2026 Laurent Monin
# Copyright (C) 2015 Ohm Patel
# Copyright (C) 2015 samithaj
# Copyright (C) 2016 Rahul Raturi
# Copyright (C) 2016 Simon Legner
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Antonio Larrosa
# Copyright (C) 2017 Frederik “Freso” S. Olesen
# Copyright (C) 2018 Kartik Ohri
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2018 virusMac
# Copyright (C) 2018, 2021-2023, 2025-2026 Bob Swift
# Copyright (C) 2019 Timur Enikeev
# Copyright (C) 2020-2021 Gabriel Ferreira
# Copyright (C) 2021 Petit Minion
# Copyright (C) 2025 João Sousa
# Copyright (C) 2025 Khoa Nguyen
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


from collections import namedtuple
from contextlib import suppress
from copy import deepcopy
import datetime
from functools import partial
import os.path
from pathlib import Path

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
    sip,
)

from picard import (
    log,
    tagger_instance,
)
from picard.album import Album
from picard.browser import addrelease
from picard.cluster import (
    Cluster,
    TempItemList,
)
from picard.collection import load_user_collections
from picard.config import (
    SettingConfigSection,
    active_quick_menu_entries,
    get_config,
    get_quick_menu_item,
    get_quick_menu_value,
    set_quick_menu_value,
)
from picard.const import (
    PLUGINS_BACKGROUND_CHECK_DELAY,
    PROGRAM_UPDATE_LEVELS,
)
from picard.const.appdirs import sessions_folder
from picard.const.sys import (
    IS_MACOS,
    IS_WIN,
)
from picard.debug_opts import DebugOpt
from picard.extension_points.item_actions import add_action_to_menu
from picard.extension_points.plugin_tools_menu import (
    ext_point_plugin_tools_items,
    is_plugin_action_id,
    plugin_action_toolbar_id,
    signaler,
)
from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.oauth_provider import OAuthProvider
from picard.file import File
from picard.i18n import (
    N_,
    gettext as _,
    ngettext,
)
from picard.item import (
    Item,
    MetadataItem,
)
from picard.plugin3.manager.update_checker import PluginUpdateChecker
from picard.script import (
    get_file_naming_script_presets,
    iter_unknown_script_functions,
)
from picard.session.constants import SessionConstants
from picard.session.session_loader import SessionOperationCancelled
from picard.session.session_manager import (
    load_session_from_path_async,
    save_session_to_path_async,
)
from picard.track import Track
from picard.util import (
    IgnoreUpdatesContext,
    icontheme,
    iter_files_from_objects,
    iter_unique,
    resolve_fs_path,
    restore_method,
    sanitize_filename,
    thread,
    webbrowser2,
)
from picard.util.cdrom import (
    DISCID_NO_ISRC_MESSAGE,
    DISCID_NOT_LOADED_MESSAGE,
    discid,
    get_cdrom_drives,
    has_isrc_support,
)
from picard.util.isrc import valid_isrc
from picard.util.qt import (
    create_qmenu,
    reconnect,
    throttle,
)
from picard.util.readthedocs import ReadTheDocs
from picard.webservice.api_helpers import escape_lucene_query
from picard.workspace_events import workspace_events

from picard.ui import (
    PicardDialog,
    PreserveGeometry,
    modal_options,
)
from picard.ui.aboutdialog import AboutDialog
from picard.ui.coverartbox import CoverArtBox
from picard.ui.dialogs.sessionprogress import SessionProgressDialog
from picard.ui.enums import MainAction
from picard.ui.filebrowser import FileBrowser
from picard.ui.filter import Filter
from picard.ui.infodialog import (
    AlbumInfoDialog,
    ClusterInfoDialog,
    FileInfoDialog,
    TrackInfoDialog,
)
from picard.ui.infostatus import InfoStatus
from picard.ui.isrcsubmitdialog import ISRCSubmitDialog
from picard.ui.itemviews import (
    BaseTreeView,
    MainPanel,
)
from picard.ui.logview import (
    HistoryView,
    LogView,
)
from picard.ui.mainwindow.actions import (
    create_actions,
    show_remove_shortcut_while_open,
)
from picard.ui.metadatabox import MetadataBox
from picard.ui.newuserdialog import NewUserDialog
from picard.ui.options.dialog import OptionsDialog
from picard.ui.passworddialog import (
    PasswordDialog,
    ProxyDialog,
)
from picard.ui.player import NowPlayingService
from picard.ui.quitconfirmationdialog import QuitConfirmationDialog
from picard.ui.savewarningdialog import SaveWarningDialog
from picard.ui.scripteditor import ScriptEditorDialog
from picard.ui.scripteditor.examples import ScriptEditorExamples
from picard.ui.searchdialog.album import AlbumSearchDialog
from picard.ui.searchdialog.track import TrackSearchDialog
from picard.ui.setupwizard import SetupWizard
from picard.ui.statusindicator import (
    DesktopStatusIndicator,
    ProgressStatus,
)
from picard.ui.tagsfromfilenames import TagsFromFileNamesDialog
from picard.ui.theme import theme
from picard.ui.tutorial import TutorialManager
from picard.ui.util import (
    FileDialog,
    busy_cursor_stop,
    find_starting_directory,
    flash_busy_cursor,
    is_keyboard_context_menu_event,
    menu_builder,
    open_local_path,
    plugin_icon,
    show_session_not_found_dialog,
)
from picard.ui.widgets.checkboxmenuitem import create_checkable_menu_item


def _add_dialog_directories() -> tuple[str, str]:
    """Return the `directory` and `default_directory` of the Add Files and Add Folder dialogs.

    A fixed starting directory, if enabled, wins over the remembered directory.
    Otherwise the remembered directory is used, or the home directory.
    """
    starting_directory = find_starting_directory()
    fixed = get_config().setting['starting_directory']
    return (starting_directory if fixed else ''), starting_directory


SuspendWhileLoadingFuncs = namedtuple('SuspendWhileLoadingFuncs', ('on_enter', 'on_exit'))


# Toggleable search options shown in the search button's context menu.
_SEARCH_OPTIONS = {
    'use_adv_search_syntax': N_("&Advanced search"),
    'builtin_search': N_("&Builtin search"),
}


class SearchButton(QtWidgets.QToolButton):
    """Search toolbar button with a context menu to toggle search options.

    Handling ``contextMenuEvent`` gives access to the event, so keyboard
    requests drop the menu below the button while mouse requests use the click
    position.
    """

    def contextMenuEvent(self, event):
        config = get_config()
        menu = QtWidgets.QMenu(self)

        def toggle_opt(opt, checked):
            config.setting[opt] = checked

        for opt, label in _SEARCH_OPTIONS.items():
            action = QtGui.QAction(_(label), menu)
            action.setCheckable(True)
            action.setChecked(config.setting[opt])
            action.triggered.connect(partial(toggle_opt, opt))
            menu.addAction(action)

        if is_keyboard_context_menu_event(event):
            global_pos = self.mapToGlobal(self.rect().bottomLeft())
        else:
            global_pos = event.globalPos()
        menu.exec(global_pos)
        event.accept()


class _StatusBar(QtWidgets.QStatusBar):
    """Keep status tips from interrupting timed messages."""

    def __init__(self, window: QtWidgets.QMainWindow):
        super().__init__(window)
        window.installEventFilter(self)

    def _has_timed_message(self) -> bool:
        if not self.currentMessage():
            return False
        # Qt 6 keeps the showMessage timeout on a direct child timer. Checking
        # it here preserves Qt's native slots and ignores Python plugin timers.
        timers = self.findChildren(QtCore.QTimer, options=QtCore.Qt.FindChildOption.FindDirectChildrenOnly)
        return any(not sip.ispycreated(timer) and timer.isActive() for timer in timers)

    def eventFilter(self, watched, event):
        # A removed bar can await deletion. Calling statusBar() to check
        # whether this bar is still installed would create a replacement.
        if (
            event.type() == QtCore.QEvent.Type.StatusTip
            and self._has_timed_message()
            and watched.layout().indexOf(self) >= 0
        ):
            event.accept()
            return True
        return super().eventFilter(watched, event)


class MainWindow(QtWidgets.QMainWindow, PreserveGeometry):
    defaultsize = QtCore.QSize(780, 560)
    selection_updated = QtCore.pyqtSignal(object)
    ready_for_display = QtCore.pyqtSignal()

    def __init__(self, parent=None, disable_player=False):
        super().__init__(parent=parent)
        self.action_map = {}
        self.__shown = False
        self._menus_created = False
        self.tagger = tagger_instance()
        self._is_wayland = self.tagger.is_wayland
        self.selected_objects = []
        self._session_op_in_progress = False
        self.ignore_selection_changes = IgnoreUpdatesContext(on_exit=self._selection_changes_resumed)

        self._suspend_while_loading_funcs = []
        self._suspend_while_loading_depth = 0
        self.suspend_while_loading = IgnoreUpdatesContext(
            on_first_enter=self.suspend_while_loading_enter,
            on_last_exit=self.suspend_while_loading_exit,
        )
        self.register_suspend_while_loading(
            on_enter=partial(self.set_sorting, sorting=False),
            on_exit=partial(self.set_sorting, sorting=True),
        )
        self.register_suspend_while_loading(
            on_enter=partial(self.set_filters, processing=False),
            on_exit=partial(self.set_filters, processing=True),
        )

        self.toolbar = None
        # Maps toolbar ids to the action instances of the Plugin Tools menu.
        self._plugin_actions = {}
        # Maps each toolbar-layout entry to its action, for both built-in and
        # plugin actions, so set_tab_order() can resolve it without re-deriving.
        self._toolbar_actions = {}
        self.player = None
        self.plugin_updates_button = None
        self.status_indicators = []
        if DesktopStatusIndicator:
            self.ready_for_display.connect(self._setup_desktop_status_indicator)
        if not disable_player:
            self._setup_player()

        self.script_editor_dialog = None

        # Check once if moving files to trash is supported by Qt.
        # QFile.supportsMoveToTrash is only supported in Qt 6.9 or later.
        self._supports_move_to_trash = (
            not hasattr(QtCore.QFile, 'supportsMoveToTrash') or QtCore.QFile.supportsMoveToTrash()
        )

        self._check_and_repair_naming_scripts()
        self._check_and_repair_profiles()

        self.tutorial = TutorialManager(self)

        self.setupUi()

        webservice = self.tagger.webservice
        webservice_manager = webservice.manager
        webservice_manager.authenticationRequired.connect(self._show_password_dialog)
        webservice_manager.proxyAuthenticationRequired.connect(self._show_proxy_dialog)
        webservice.authorization_required.connect(self._show_authorization_dialog)

    def register_suspend_while_loading(self, on_enter=None, on_exit=None):
        funcs = SuspendWhileLoadingFuncs(on_enter=on_enter, on_exit=on_exit)
        self._suspend_while_loading_funcs.append(funcs)

    def suspend_while_loading_enter(self):
        first_enter = self._suspend_while_loading_depth == 0
        # Increment before running callbacks so a raising on_enter does not leave
        # depth at 0 and turn the paired exit() into a no-op.
        self._suspend_while_loading_depth += 1
        if first_enter:
            for func in self._suspend_while_loading_funcs:
                if func.on_enter:
                    func.on_enter()

    def suspend_while_loading_exit(self):
        if self._suspend_while_loading_depth == 0:
            log.warning("suspend_while_loading_exit() called with depth already 0")
            return
        self._suspend_while_loading_depth -= 1
        if self._suspend_while_loading_depth == 0:
            for func in self._suspend_while_loading_funcs:
                if func.on_exit:
                    func.on_exit()

    def setupUi(self):
        self.setWindowTitle(_("MusicBrainz Picard"))

        self.show_close_window = IS_MACOS

        self._create_actions()
        self._create_statusbar()
        self._create_toolbar()
        self._create_menus()

        if IS_MACOS:
            self.setUnifiedTitleAndToolBarOnMac(True)

        main_layout = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        main_layout.setObjectName('main_window_bottom_splitter')
        main_layout.setChildrenCollapsible(False)
        main_layout.setContentsMargins(0, 0, 0, 0)

        self.panel = MainPanel(self, main_layout)
        self.panel.setObjectName('main_panel_splitter')
        self.file_browser = FileBrowser(parent=self.panel)
        if not self.action_is_checked(MainAction.SHOW_FILE_BROWSER):
            self.file_browser.hide()
        self.panel.insertWidget(0, self.file_browser)

        self.log_dialog = LogView()
        self.history_dialog = HistoryView()

        self.metadata_box = MetadataBox(parent=self)
        self.cover_art_box = CoverArtBox(parent=self)
        metadata_view_layout = QtWidgets.QHBoxLayout()
        metadata_view_layout.setContentsMargins(0, 0, 0, 0)
        metadata_view_layout.setSpacing(0)
        metadata_view_layout.addWidget(self.metadata_box, 1)
        metadata_view_layout.addWidget(self.cover_art_box, 0)
        self.metadata_view = QtWidgets.QWidget()
        self.metadata_view.setLayout(metadata_view_layout)

        self.show_metadata_view()
        self.show_cover_art()
        self.show_filter_bars()

        main_layout.addWidget(self.panel)
        main_layout.addWidget(self.metadata_view)
        self.setCentralWidget(main_layout)

        # accessibility
        self.set_tab_order()

        get_config().setting.setting_changed.connect(self.handle_settings_changed)
        get_config().profiles.setting_changed.connect(self.handle_profiles_changed)

        self.plugin_manager = self.tagger.get_plugin_manager()
        if self.plugin_manager:
            signaler.plugin_tools_updated.connect(self._make_plugin_tools_menu)
            self.plugin_manager.plugin_state_changed.connect(self._make_plugin_tools_menu)
            self.plugin_manager.plugin_state_changed.connect(self._on_plugin_state_changed)
            # The toolbar shows the action instances of the menu, so rebuild it after
            # the menu. Both signals are needed: plugin_state_changed is not emitted
            # for the plugins enabled at startup.
            signaler.plugin_tools_updated.connect(self._rebuild_action_toolbar)
            self.plugin_manager.plugin_state_changed.connect(self._rebuild_action_toolbar)
            self.plugin_manager.refresh_updates_available.connect(self._update_statusbar_plugin_updates_available)

        # Initially set the plugin updates available status in the status bar.
        self._update_statusbar_plugin_updates_available()

        theme.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self):
        """Update theme-dependent icons and stylesheets after a theme switch."""
        self._update_toolbar_theme()
        self._update_statusbar_plugin_icon()
        self.metadata_box.update()

    def _update_toolbar_theme(self):
        """Refresh toolbar icons and stylesheet for current theme."""
        if not self.toolbar:
            return
        for action in self._plugin_actions.values():
            self._update_plugin_button_icon(action)
        if theme.is_dark_theme:
            self._apply_toolbar_extension_button_dark_theme_styling(self.toolbar)
        else:
            self.toolbar.setStyleSheet("")
            ext_button = self.toolbar.findChild(QtWidgets.QToolButton, 'qt_toolbar_ext_button')
            if ext_button:
                ext_button.setIcon(QtGui.QIcon())

    def _update_plugin_button_icon(self, action):
        """Show the generic icon on the toolbar button of a plugin action without icon.

        The action stays unchanged, as the Plugin Tools menu shows it too.
        """
        if not self.toolbar or not action.icon().isNull():
            return
        button = self.toolbar.widgetForAction(action)
        if isinstance(button, QtWidgets.QToolButton):
            button.setIcon(plugin_icon())

    def _update_statusbar_plugin_icon(self):
        """Swap the plugin updates icon for the current theme."""
        if not self.plugin_updates_button:
            return
        self.plugin_updates_button.setIcon(plugin_icon())

    def _setup_player(self):
        # Local import: player depends on QtMultimedia which is an optional runtime dependency
        from picard.ui.player import get_now_playing_service, get_player
        from picard.ui.player.listenbrainz import ListenBrainzSubmissionService

        player = get_player(self)
        if not (player and player.available):
            return

        self.player = player
        self.player.error.connect(self._on_player_error)
        self.player.playback_available.connect(self._on_player_available_changed)

        # Setup now playing services
        self._now_playing_services: list[tuple[NowPlayingService, str]] = []
        now_playing_service = get_now_playing_service(player)
        if now_playing_service:
            self._now_playing_services.append((now_playing_service, 'player_now_playing'))
        self._now_playing_services.append(
            (ListenBrainzSubmissionService(player, self.tagger.webservice, self.tagger), 'listenbrainz_enabled')
        )
        self.update_now_playing_services()

    def update_now_playing_services(self):
        config = get_config()
        for service, config_key in getattr(self, '_now_playing_services', []):
            if config.setting[config_key]:
                service.enable()
            else:
                service.disable()

    def handle_settings_changed(self, name, old_value, new_value):
        if name in {'file_renaming_scripts', 'active_file_naming_script_id'}:
            self._check_and_repair_naming_scripts()
            self._make_script_selector_menu()
        if name in {'rename_files', 'move_files'}:
            self._update_script_editor_examples()

        # Update quick settings if needed
        config = get_config()
        if name in config.setting['quick_menu_items']:
            if not self.quick_settings_menu.isVisible():
                self._make_quick_settings_menu()

    def handle_profiles_changed(self, name, old_value, new_value):
        if name == SettingConfigSection.PROFILES_KEY:
            self._make_profile_selector_menu()

    def set_processing(self, processing=True):
        self.panel.set_processing(processing)

    def flash_busy_cursor(self):
        flash_busy_cursor()

    def disc_lookup_finished(self):
        """Sink for picard.disc.presentation: end the lookup busy cursor."""
        busy_cursor_stop()

    def present_disc_releases(self, disc, releases, files_to_match=None):
        """Sink for picard.disc.presentation: show the CD lookup release picker.

        Shows the modal :class:`CDLookupDialog` for the user to choose a
        release; when ``files_to_match`` is given, matches them to the chosen
        release once the user accepts.
        """
        # Imported here (not at module load) to keep the dialog dependency local
        # to this presentation sink.
        from picard.ui.cdlookup import CDLookupDialog

        dialog = CDLookupDialog(releases, disc, parent=self)
        if files_to_match:
            dialog.accepted.connect(partial(self._disc_dialog_accepted, dialog, files_to_match))
        dialog.exec()

    def _disc_dialog_accepted(self, dialog, files_to_match):
        release_id = dialog.get_selected_release_id()
        if release_id and files_to_match:
            album = self.tagger.load_album(release_id)
            self.tagger.move_files_to_album(files_to_match, album=album)

    def set_sorting(self, sorting=True):
        self.panel.set_sorting(sorting)

    def set_filters(self, processing=True):
        Filter.suspended = not processing

    def keyPressEvent(self, event):
        # On macOS Command+Backspace triggers the so called "Forward Delete".
        # It should be treated the same as the Delete button.
        is_forward_delete = (
            IS_MACOS
            and event.key() == QtCore.Qt.Key.Key_Backspace
            and event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
        )
        if event.matches(QtGui.QKeySequence.StandardKey.Delete) or is_forward_delete:
            if self.metadata_box.hasFocus():
                self.metadata_box.remove_selected_tags()
            else:
                self.remove_selected_objects()
        elif event.matches(QtGui.QKeySequence.StandardKey.Find):
            self.search_edit.setFocus(QtCore.Qt.FocusReason.ShortcutFocusReason)
        else:
            super().keyPressEvent(event)

    def show(self):
        self.restoreWindowState()
        super().show()
        if self.tagger.autoupdate_enabled:
            self._auto_update_check()
        self.metadata_box.restore_state()
        QtCore.QTimer.singleShot(100, self.show_startup_dialogs)
        QtCore.QTimer.singleShot(PLUGINS_BACKGROUND_CHECK_DELAY * 1000, self._check_for_plugin_updates)

    def showEvent(self, event):
        if not self.__shown:
            self.ready_for_display.emit()
            self.__shown = True
            self._make_script_selector_menu()
        super().showEvent(event)

    def closeEvent(self, event):
        if self._session_op_in_progress:
            event.ignore()
            return
        if not self.show_quit_confirmation():
            event.ignore()
            return
        if self.player:
            self.player.save_settings()
        self.saveWindowState()
        # Confirm loss of unsaved changes in script editor.
        if self.script_editor_dialog:
            if not self.script_editor_dialog.unsaved_changes_in_profile_confirmation():
                event.ignore()
                return
            else:
                # Silently close the script editor without displaying the confirmation a second time.
                self.script_editor_dialog.loading = True
        event.accept()
        PicardDialog.close_all_parentless()

    def _setup_desktop_status_indicator(self):
        if DesktopStatusIndicator:
            self._register_status_indicator(DesktopStatusIndicator(self.windowHandle()))

    def _register_status_indicator(self, indicator):
        self.status_indicators.append(indicator)

    def show_quit_confirmation(self):
        # If the application is already stopping, don't show a confirmation dialog.
        if self.tagger.stopping:
            return True

        if QuitConfirmationDialog.is_hidden():
            return True

        unsaved_files = sum(a.get_num_unsaved_files() for a in self.tagger.albums.values())
        if unsaved_files > 0:
            dialog = QuitConfirmationDialog(self, unsaved_files)
            if dialog.exec() == QtWidgets.QMessageBox.StandardButton.Cancel:
                return False

        return True

    def _has_session_content(self):
        """Return True if there is session content to save/close."""
        if self.tagger.files or self.tagger.albums:
            return True

        with suppress(AttributeError, TypeError):
            return bool(self.tagger.clusters and len(self.tagger.clusters) > 0)
        return False

    def _confirm_close_session_then(self, on_confirmed):
        """Confirm closing/saving the current session without a nested event loop."""
        if not self._has_session_content():
            on_confirmed()
            return

        QMessageBox = QtWidgets.QMessageBox
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        msg.setWindowTitle(_("Close Session"))
        msg.setText(_("Do you want to save the current session before continuing?"))
        msg.setInformativeText(_("Closing the session will clear all files, clusters and albums from the view."))
        cancel_btn = msg.addButton(QMessageBox.StandardButton.Cancel)
        save_btn = msg.addButton(_("&Save Session"), QMessageBox.ButtonRole.YesRole)
        msg.addButton(_("Do&n't Save"), QMessageBox.ButtonRole.NoRole)
        msg.setDefaultButton(save_btn)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == cancel_btn:
            return
        if clicked == save_btn:
            self._save_session_to_known_path_or_prompt_async(
                on_complete=lambda ok: on_confirmed() if ok else None,
            )
            return
        on_confirmed()

    _PROGRESS_DIALOG_DELAY_MS = 200

    def _run_async_session_save(self, path, on_complete=None) -> None:
        if self._session_op_in_progress:
            if on_complete is not None:
                on_complete(False)
            return
        config = get_config()
        self._session_op_in_progress = True
        dialog = SessionProgressDialog(
            _("Saving session"),
            _('Saving session to "%(path)s"…') % {'path': path},
            parent=self,
        )
        dialog.show_delayed(self._PROGRESS_DIALOG_DELAY_MS)

        def _done(result=None, error=None) -> None:
            self._session_op_in_progress = False
            dialog.finish()
            if error is not None:
                if isinstance(error, SessionOperationCancelled):
                    self.set_statusbar_message(N_("Session save cancelled"))
                else:
                    QtWidgets.QMessageBox.critical(self, _("Failed to save session"), str(error))
                if on_complete is not None:
                    on_complete(False)
                return
            config.persist['last_session_path'] = str(path)
            self.set_statusbar_message(N_('Session saved to "%(path)s"'), {'path': path})
            self._add_to_recent_sessions(path)
            if on_complete is not None:
                on_complete(True)

        try:
            save_session_to_path_async(
                self.tagger,
                path,
                on_complete=_done,
                cancel_event=dialog.cancel_event,
            )
        except Exception as e:
            _done(error=e)

    def _run_async_session_load(self, path, remove_recent_on_missing: bool = False) -> None:
        if self._session_op_in_progress:
            return
        config = get_config()
        self._session_op_in_progress = True
        self.set_statusbar_message(N_('Loading session from "%(path)s" …'), {'path': path})
        dialog = SessionProgressDialog(
            _("Loading session"),
            _('Loading session from "%(path)s"…') % {'path': path},
            parent=self,
        )
        dialog.show_delayed(self._PROGRESS_DIALOG_DELAY_MS)

        def _on_progress(stage: str, done: int, total: int) -> None:
            if stage == 'preload_cache':
                dialog.set_progress(
                    done,
                    total,
                    _('Preloading albums (%(done)d/%(total)d)…') % {'done': done, 'total': total},
                )

        def _on_restore_started() -> None:
            # Once the old workspace is about to be cleared, disable Cancel so
            # cancellation cannot leave the user with an empty workspace.
            dialog.disable_cancel(_("Restoring session (cannot be cancelled)…"))

        def _done(result=None, error=None) -> None:
            self._session_op_in_progress = False
            dialog.finish()
            if error is not None:
                if isinstance(error, SessionOperationCancelled):
                    self.set_statusbar_message(N_("Session load cancelled"))
                    return
                if isinstance(error, FileNotFoundError):
                    show_session_not_found_dialog(self, path)
                    if remove_recent_on_missing:
                        self._remove_from_recent_sessions(path)
                    return
                log.debug("Error loading session from %s: %s", path, error)
                QtWidgets.QMessageBox.critical(
                    self,
                    _("Failed to load session"),
                    _('Could not load session from "%(path)s":\n\n%(error)s')
                    % {'path': str(path), 'error': str(error)},
                )
                return
            config.persist['last_session_path'] = path
            self.set_statusbar_message(N_('Session loaded from "%(path)s"'), {'path': path})
            self._add_to_recent_sessions(path)
            self.tagger.warn_about_unknown_script_functions()

        try:
            load_session_from_path_async(
                self.tagger,
                path,
                on_complete=_done,
                on_progress=_on_progress,
                cancel_event=dialog.cancel_event,
                on_restore_started=_on_restore_started,
            )
        except Exception as e:
            _done(error=e)

    def _save_session_to_known_path_or_prompt_async(self, on_complete=None) -> None:
        config = get_config()
        path = config.persist['last_session_path'] or ''
        if path:
            self._run_async_session_save(path, on_complete=on_complete)
            return
        self.save_session_as(on_complete=on_complete)

    def saveWindowState(self):
        config = get_config()
        config.persist['window_state'] = self.saveState()
        is_maximized = bool(self.windowState() & QtCore.Qt.WindowState.WindowMaximized)
        self.save_geometry()
        config.persist['window_maximized'] = is_maximized
        config.persist['view_metadata_view'] = self.action_is_checked(MainAction.SHOW_METADATA_VIEW)
        config.persist['view_cover_art'] = self.action_is_checked(MainAction.SHOW_COVER_ART)
        config.persist['view_toolbar'] = self.action_is_checked(MainAction.SHOW_TOOLBAR)
        config.persist['view_filterbar'] = self.action_is_checked(MainAction.SHOW_FILTERBAR)
        config.persist['view_file_browser'] = self.action_is_checked(MainAction.SHOW_FILE_BROWSER)
        self.file_browser.save_state()
        self.panel.save_state()
        self.metadata_box.save_state()

    @restore_method
    def restoreWindowState(self):
        config = get_config()
        self.restoreState(config.persist['window_state'])
        self.restore_geometry()
        if config.persist['window_maximized']:
            self.setWindowState(QtCore.Qt.WindowState.WindowMaximized)
        splitters = config.persist['splitters_MainWindow']
        if splitters is None or 'main_window_bottom_splitter' not in splitters:
            self.centralWidget().setSizes([366, 194])
        self.file_browser.restore_state()

    def _create_statusbar(self):
        """Creates a new status bar."""
        statusbar = _StatusBar(self)
        self.setStatusBar(statusbar)
        statusbar.showMessage(_("Ready"))
        infostatus = InfoStatus(self)
        self._progress = infostatus.get_progress
        self.listening_label = QtWidgets.QLabel()
        self.listening_label.setStyleSheet("QLabel { margin: 0 4px 0 4px; }")
        self.listening_label.setVisible(False)
        self.listening_label.setToolTip(
            "<qt/>"
            + _(
                "Picard listens on this port to integrate with your browser. When "
                "you \"Search\" or \"Open in Browser\" from Picard, clicking the "
                "\"Tagger\" button on the web page loads the release into Picard."
            )
        )

        self.plugin_updates_button = QtWidgets.QToolButton()
        self.plugin_updates_button.setFixedSize(16, 16)
        self.plugin_updates_button.setIcon(plugin_icon())
        self.plugin_updates_button.setIconSize(QtCore.QSize(16, 16))
        self.plugin_updates_button.setStyleSheet("QToolButton { border: none; }")
        self.plugin_updates_button.setVisible(False)
        self.plugin_updates_button.setToolTip(
            _("There are updates available for installed plugins. Click to open the plugin manager.")
        )
        self.plugin_updates_button.clicked.connect(partial(self.show_options, page='plugins'))

        statusbar.addPermanentWidget(infostatus)
        statusbar.addPermanentWidget(self.listening_label)
        statusbar.addPermanentWidget(self.plugin_updates_button)
        infostatus.stop_requested.connect(self.stop_network_requests)
        workspace_events().tagger_stats_changed.connect(self._update_statusbar_stats)
        self.tagger.listen_port_changed.connect(self._update_statusbar_listen_port)
        self._register_status_indicator(infostatus)
        self._update_statusbar_stats()

    @throttle(100)
    def _update_statusbar_stats(self):
        """Updates the status bar information."""
        progress_status = ProgressStatus(
            files=len(self.tagger.files),
            albums=len(self.tagger.albums),
            pending_files=File.num_pending_files,
            pending_requests=self.tagger.webservice.num_pending_web_requests,
            progress=self._progress(),
        )
        for indicator in self.status_indicators:
            indicator.update(progress_status)

    def _update_statusbar_listen_port(self, listen_port):
        if listen_port:
            self.listening_label.setVisible(True)
            self.listening_label.setText(_("Listening on port %(port)d") % {"port": listen_port})
        else:
            self.listening_label.setVisible(False)

    def stop_network_requests(self):
        self.tagger.webservice.stop_and_notify()
        # Finalize albums still loading (queued requests that never
        # started won't have their handlers called by stop_and_notify).
        for album in list(self.tagger.albums.values()):
            if not album.loaded:
                album.abort_loading(reason=_("Stopped by user"))
        self.tagger.webservice.pending_requests_changed.emit()

    def _update_statusbar_plugin_updates_available(self):
        if not self.plugin_manager:
            self.plugin_updates_button.setVisible(False)
            return

        updates = self.plugin_manager.check_updates(skip_fetch=True)
        self.plugin_updates_button.setVisible(bool(updates))

    def set_statusbar_message(self, message, *args, **kwargs):
        """Set the status bar message.

        *args are passed to % operator, if args[0] is a mapping it is used for
        named place holders values
        >>> w.set_statusbar_message("File %(filename)s", {'filename': 'x.txt'})

        Keyword arguments:
        `echo` parameter defaults to `log.debug`, called before message is
        translated, it can be disabled passing None or replaced by ie.
        `log.error`. If None, skipped.

        `translate` is a method called on message before it is sent to history
        log and status bar, it defaults to `_()`. If None, skipped.

        `timeout` defines duration of the display in milliseconds

        `history` is a method called with translated message as argument, it
        defaults to `log.history_info`. If None, skipped.

        Empty messages are never passed to echo and history functions but they
        are sent to status bar (ie. to clear it).
        """

        def isdict(obj):
            return hasattr(obj, 'keys') and hasattr(obj, '__getitem__')

        echo = kwargs.get('echo', log.debug)
        translate = kwargs.get('translate', _)
        timeout = kwargs.get('timeout', 0)
        history = kwargs.get('history', log.history_info)
        if len(args) == 1 and isdict(args[0]):
            # named place holders
            mparms = args[0]
        else:
            # simple place holders, ensure compatibility
            mparms = args
        if message:
            if echo:
                echo(message % mparms)
            if translate:
                message = translate(message)
            message = message % mparms
            if history:
                history(message)
        thread.to_main(self.statusBar().showMessage, message, timeout)

    def _show_acoustid_apikey_info(self, title, text):
        """Tell that the AcoustID user API key is missing.

        Returns True if the user chose to open the AcoustID options.
        """
        msg = QtWidgets.QMessageBox(self)
        msg.setIcon(QtWidgets.QMessageBox.Icon.Information)
        msg.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        msg.setWindowTitle(title)
        msg.setText(text)
        open_options = QtWidgets.QPushButton(icontheme.lookup('preferences-desktop'), _("Open AcoustID options"))
        msg.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        msg.addButton(open_options, QtWidgets.QMessageBox.ButtonRole.YesRole)
        msg.exec()
        return msg.clickedButton() == open_options

    def _on_submit_acoustid(self):
        if self.tagger.use_acoustid:
            config = get_config()
            if not config.setting['acoustid_apikey']:
                if self._show_acoustid_apikey_info(
                    _("AcoustID submission not configured"),
                    _("You need to configure your AcoustID API key before you can submit fingerprints."),
                ):
                    self.show_options('fingerprinting')
            else:
                self.tagger.acoustid_manager.submit()

    def _on_submit_isrc(self):
        manager = self.tagger.isrc_submit_manager
        details = manager.pending_details()
        if not details:
            return
        dialog = ISRCSubmitDialog(details, parent=self)
        if dialog.exec():
            manager.submit(isrcs_to_submit=dialog.get_submitted_isrcs())

    def _on_lookup_isrc(self):
        objects = self.selected_objects
        if not objects:
            return
        # Find the first valid ISRC from selected files
        source_file = None
        isrc = None
        for obj in iter_files_from_objects(objects):
            for value in obj.metadata.getall('isrc'):
                isrc = valid_isrc(value)
                if isrc:
                    source_file = obj
                    break
            if isrc:
                break
        else:
            log.debug_if(DebugOpt.ISRC, "ISRC lookup: no ISRC found in selected files")
            return

        log.debug_if(
            DebugOpt.ISRC,
            "ISRC lookup: searching for ISRC %s",
            isrc,
        )
        dialog = TrackSearchDialog(self, force_advanced_search=True, matched_file=source_file)
        dialog.search(f'isrc:{escape_lucene_query(isrc)}')
        dialog.exec()

    def create_lookup_by_menu(self, parent):
        """Create a 'Lookup by…' submenu for use in context menus."""
        lookup_menu = create_qmenu(_("Lookup by…"), icontheme.lookup('system-search'), parent)
        lookup_menu.addAction(self.action_map[MainAction.LOOKUP_ISRC])
        return lookup_menu

    def _create_actions(self):
        self.action_map = dict(create_actions(self))

    def _create_cd_lookup_menu(self):
        menu = create_qmenu(_("Lookup &CD…"), icontheme.lookup('media-optical'))
        self.cd_lookup_menu = menu
        self._init_cd_lookup_menu()

    def _create_recent_sessions_menu(self):
        """Create and return the "Recent Sessions" submenu.

        The menu content is populated from the persisted recent sessions list.
        """
        self.recent_sessions_menu = create_qmenu(_("Recent Sessions"), icontheme.lookup('document-open-recent'))
        self._populate_recent_sessions_menu()
        return self.recent_sessions_menu

    def _get_recent_sessions(self):
        """Return the list of recent session paths from persistent config."""
        config = get_config()
        value = config.persist['recent_sessions']
        if isinstance(value, list):
            return [str(p) for p in value]
        return []

    def _set_recent_sessions(self, paths):
        """Persist the given list of recent session paths and refresh the menu."""
        config = get_config()
        config.persist['recent_sessions'] = list(paths)
        if hasattr(self, 'recent_sessions_menu') and isinstance(self.recent_sessions_menu, QtWidgets.QMenu):
            self._populate_recent_sessions_menu()

    def _add_to_recent_sessions(self, path):
        """Insert a path at the front of the recent sessions list, de-duplicated and capped."""
        if not path:
            return
        paths = self._get_recent_sessions()
        # De-duplicate while preserving order by removing existing entry first
        try:
            paths.remove(path)
        except ValueError:
            pass
        paths.insert(0, path)
        # Cap to configured maximum
        pruned = paths[: SessionConstants.RECENT_SESSIONS_MAX]
        self._set_recent_sessions(pruned)

    def clear_recent_sessions(self):
        """Clear all recent session entries from the persistent config."""
        self._set_recent_sessions([])
        self.set_statusbar_message(_("Recent sessions cleared"))

    def _remove_from_recent_sessions(self, path):
        """Remove a specific path from the recent sessions list."""
        if not path:
            return
        paths = self._get_recent_sessions()
        with suppress(ValueError):
            paths.remove(path)
            self._set_recent_sessions(paths)

    def _populate_recent_sessions_menu(self):
        """Populate the recent sessions submenu based on persisted list."""
        menu = self.recent_sessions_menu
        if not menu:
            return
        menu.clear()
        paths = self._get_recent_sessions()
        if not paths:
            empty = menu.addAction(_("Empty"))
            empty.setEnabled(False)
            menu.setEnabled(False)
            return
        menu.setEnabled(True)
        for index, path in enumerate(paths, start=1):
            path_obj = Path(path)
            label = f"{index}. {path_obj.name or path}"
            action = menu.addAction(label)
            action.setData(path)
            action.setToolTip(path)
            action.setStatusTip(path)
            action.triggered.connect(partial(self._load_session_from_recent, path))

        # Add separator and clear action at the bottom
        menu.addSeparator()
        clear_action = menu.addAction(_("Clear Recent Sessions"))
        clear_action.triggered.connect(self.clear_recent_sessions)

    def _init_cd_lookup_menu(self):
        if discid is None:
            log.warning(DISCID_NOT_LOADED_MESSAGE)
            self.enable_action(MainAction.CD_LOOKUP, False)
            self.enable_action(MainAction.DISCID_FROM_LOGFILE, False)
            self.update_cd_lookup_menu(None)
        else:
            if not has_isrc_support():
                log.warning(DISCID_NO_ISRC_MESSAGE)
            thread.run_task(get_cdrom_drives, self._update_cd_lookup_actions)

    def _update_cd_lookup_actions(self, result=None, error=None):
        if error:
            log.error("CDROM: Error on CD-ROM drive detection: %r", error)
        else:
            self.update_cd_lookup_menu(result)

    def update_cd_lookup_menu(self, drives):
        self.cd_lookup_menu.clear()
        if drives:
            config = get_config()
            shortcut_drive = config.setting['cd_lookup_device'].split(",")[0] if len(drives) > 1 else ""
            for drive in drives:
                action = self.cd_lookup_menu.addAction(drive)
                action.setMenuRole(QtGui.QAction.MenuRole.NoRole)
                action.triggered.connect(self.lookup_cd)
                action.setData(drive)
                if drive == shortcut_drive:
                    self._update_cd_lookup_default_action(action)
        self._set_cd_lookup_from_file_actions(drives)
        self._update_cd_lookup_button()

    def _set_cd_lookup_from_file_actions(self, drives):
        if drives:
            self.cd_lookup_menu.addSeparator()
        logfile_action = self.action_map[MainAction.DISCID_FROM_LOGFILE]
        self.cd_lookup_menu.addAction(logfile_action)
        if not drives:
            self._update_cd_lookup_default_action(logfile_action)
        self.cd_lookup_menu.addAction(self.action_map[MainAction.DISCID_FROM_TAGS])

    def _update_cd_lookup_default_action(self, action):
        if action:
            target = action.trigger
        else:
            target = self.lookup_cd
        reconnect(self.action_map[MainAction.CD_LOOKUP].triggered, target)

    def _update_cd_lookup_button(self):
        button = self.toolbar.widgetForAction(self.action_map[MainAction.CD_LOOKUP])
        enabled = bool(self.cd_lookup_menu.actions())
        self.cd_lookup_menu.setEnabled(enabled)
        if button:
            if enabled:
                button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.MenuButtonPopup)
                button.setMenu(self.cd_lookup_menu)
            else:
                button.setMenu(None)

    def lookup_cd(self, action=None):
        device = None
        if not isinstance(action, QtGui.QAction):
            action = self.sender()
        if isinstance(action, QtGui.QAction):
            device = action.data()
        self.tagger.lookup_cd(device)

    def lookup_discid_from_tags(self):
        """Perform a CD lookup based on disc ID tags from the selected cluster's files."""
        files = list(iter_files_from_objects(self.selected_objects))
        if files:
            self.tagger.lookup_discid_from_tags(files)

    def _reset_option_menu_state(self):
        self._make_quick_settings_menu()
        self._make_script_selector_menu()
        self._init_cd_lookup_menu()

    def _get_selected_or_unmatched_files(self):
        if self.selected_objects:
            files = list(iter_files_from_objects(self.selected_objects))
            if files:
                return files
        return self.tagger.unclustered_files.files

    def open_tags_from_filenames(self):
        files = self._get_selected_or_unmatched_files()
        if files:
            dialog = TagsFromFileNamesDialog(files, self)
            dialog.exec()

    def open_collection_in_browser(self):
        self.tagger.collection_lookup()

    def _create_menus(self):
        def add_menu(menu_title, *args):
            menu = self.menuBar().addMenu(menu_title)
            menu.setSeparatorsCollapsible(True)
            menu_builder(menu, self.action_map, *args)
            return menu

        add_menu(
            _("&File"),
            MainAction.ADD_DIRECTORY,
            MainAction.ADD_FILES,
            MainAction.CLOSE_WINDOW if self.show_close_window else None,
            '-',
            MainAction.PLAY_FILE_EXTERNAL,
            MainAction.OPEN_FOLDER,
            '-',
            MainAction.SAVE,
            MainAction.SUBMIT_ACOUSTID,
            MainAction.SUBMIT_ISRC,
            MainAction.TRASH,
            '-',
            MainAction.LOAD_SESSION,
            # Recent Sessions submenu
            self._create_recent_sessions_menu(),
            MainAction.SAVE_SESSION,
            MainAction.SAVE_SESSION_AS,
            MainAction.NEW_SESSION,
            '-',
            MainAction.EXIT,
        )

        edit_menu = add_menu(
            _("&Edit"),
            MainAction.CUT,
            MainAction.PASTE,
            '-',
            MainAction.VIEW_INFO,
            MainAction.REMOVE,
        )
        show_remove_shortcut_while_open(edit_menu, self.action_map[MainAction.REMOVE])

        add_menu(
            _("&View"),
            MainAction.SHOW_FILE_BROWSER,
            MainAction.SHOW_METADATA_VIEW,
            MainAction.SHOW_COVER_ART,
            '-',
            MainAction.SHOW_TOOLBAR,
            MainAction.SEARCH_TOOLBAR_TOGGLE,
            MainAction.SHOW_FILTERBAR,
            MainAction.PLAYER_TOOLBAR_TOGGLE if self.player else None,
        )

        self.file_naming_scripts_menu = create_qmenu(_("File naming &scripts"), icontheme.lookup('document-open'))
        self.file_naming_scripts_menu.aboutToHide.connect(self._schedule_profile_script_check)
        self._script_actions = []
        self._make_script_selector_menu()
        self.file_naming_scripts_menu.addSeparator()
        self.file_naming_scripts_menu.addAction(self.action_map[MainAction.SHOW_SCRIPT_EDITOR])

        self.profile_quick_selector_menu = create_qmenu(
            _("&Profiles"), self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self._profile_script_check_pending = False
        self._pending_profile_change = None
        self.profile_quick_selector_menu.aboutToHide.connect(self._schedule_profile_script_check)
        self._make_profile_selector_menu()

        self._setup_quick_settings_menu()

        options_menu = self.menuBar().addMenu(_("&Options"))
        assert options_menu is not None
        self.options_menu = options_menu
        self.options_menu.aboutToHide.connect(self._schedule_profile_script_check)
        self.options_menu.menuAction().setMenuRole(QtGui.QAction.MenuRole.NoRole)
        menu_builder(
            self.options_menu,
            self.action_map,
            self.quick_settings_menu,
            self.file_naming_scripts_menu,
            self.profile_quick_selector_menu,
            MainAction.OPTIONS,
        )

        add_menu(
            _("&Tools"),
            MainAction.REFRESH,
            self.cd_lookup_menu,
            MainAction.AUTOTAG,
            MainAction.ANALYZE,
            MainAction.CLUSTER,
            MainAction.BROWSER_LOOKUP,
            MainAction.SIMILAR_ITEMS_SEARCH,
            MainAction.ALBUM_OTHER_VERSIONS,
            '-',
            MainAction.GENERATE_FINGERPRINTS,
            MainAction.TAGS_FROM_FILENAMES,
            MainAction.OPEN_COLLECTION_IN_BROWSER,
        )

        self.plugin_tools_menu = self.menuBar().addMenu(_("&Plugin Tools"))
        self.plugin_tools_menu.menuAction().setVisible(False)
        self._make_plugin_tools_menu()

        self.menuBar().addSeparator()

        add_menu(
            _("&Help"),
            MainAction.HELP,
            '-',
            MainAction.VIEW_HISTORY,
            '-',
            MainAction.CHECK_UPDATE if self.tagger.autoupdate_enabled else None,
            MainAction.SHOW_SETUP_WIZARD,
            '-',
            MainAction.SUPPORT_FORUM,
            MainAction.REPORT_BUG,
            MainAction.VIEW_LOG,
            '-',
            MainAction.DONATE,
            MainAction.ABOUT,
        )

        self._menus_created = True

    def update_toolbar_style(self):
        config = get_config()
        style = QtCore.Qt.ToolButtonStyle.ToolButtonIconOnly
        if config.setting['toolbar_show_labels']:
            style = QtCore.Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        self.toolbar.setToolButtonStyle(style)
        if self.player:
            self.player_toolbar.setToolButtonStyle(style)

    def _create_toolbar(self):
        self._create_search_toolbar()
        if self.player:
            self._create_player_toolbar()
        self.create_action_toolbar()
        self.update_toolbar_style()

    def _apply_toolbar_extension_button_dark_theme_styling(self, toolbar):
        """Apply custom styling to toolbar extension button for dark theme.

        This is a workaround for Qt's toolbar extension button (overflow arrow)
        which uses a dark icon that is invisible on dark backgrounds. In dark theme,
        we apply custom styling and replace the icon with a light-colored version.

        This method must be called after the toolbar has been populated with actions,
        as Qt only creates the extension button when it determines that not all
        actions fit in the available space.

        Args:
            toolbar: The QToolBar to apply styling to
        """
        toolbar.setStyleSheet("""
            QToolBar QToolButton#qt_toolbar_ext_button {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 2px;
            }
            QToolBar QToolButton#qt_toolbar_ext_button:hover {
                background-color: rgba(255, 255, 255, 0.1);
                border: 1px solid rgba(255, 255, 255, 0.2);
            }
        """)

        ext_button = toolbar.findChild(QtWidgets.QToolButton, 'qt_toolbar_ext_button')
        if ext_button:
            ext_button.setIcon(QtGui.QIcon(':/images/toolbar-ext-arrow-dark-theme.png'))

    def create_action_toolbar(self):
        if self.toolbar:
            self.toolbar.clear()
            self.removeToolBar(self.toolbar)
            # removeToolBar() does not delete the toolbar, so delete it explicitly.
            self.toolbar.deleteLater()
        self.toolbar = toolbar = QtWidgets.QToolBar(_("Actions"))
        self.insertToolBar(self.search_toolbar, self.toolbar)
        toolbar.setObjectName('main_toolbar')

        if self._is_wayland:
            toolbar.setFloatable(False)  # https://bugreports.qt.io/browse/QTBUG-92191
        if IS_MACOS:
            toolbar.setMovable(False)

        def add_toolbar_action(action):
            toolbar.addAction(action)
            widget = toolbar.widgetForAction(action)
            widget.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
            widget.setAttribute(QtCore.Qt.WidgetAttribute.WA_MacShowFocusRect)

        self._toolbar_actions = {}
        config = get_config()
        for action_name in config.setting['toolbar_layout']:
            if action_name in {'-', 'separator'}:
                toolbar.addSeparator()
            elif is_plugin_action_id(action_name):
                # The same instance as in the Plugin Tools menu, so that both follow
                # when the plugin changes it, e.g. with setEnabled().
                action = self._plugin_actions.get(action_name)
                if action is None:
                    log.debug("Plugin toolbar action '%s' not available. Ignored.", action_name)
                    continue
                self._toolbar_actions[action_name] = action
                add_toolbar_action(action)
                self._update_plugin_button_icon(action)
            else:
                try:
                    action = self.action_map[MainAction(action_name)]
                except (ValueError, KeyError) as e:
                    log.warning("Warning: Unknown action name '%s' found in config. Ignored. %s", action_name, e)
                    continue
                self._toolbar_actions[action_name] = action
                add_toolbar_action(action)
        self._create_cd_lookup_menu()

        if theme.is_dark_theme:
            self._apply_toolbar_extension_button_dark_theme_styling(toolbar)

        self.show_toolbar()

    def _rebuild_action_toolbar(self):
        """Rebuild the action toolbar so plugin actions track enable/disable.

        Only rebuilds when a plugin action is actually on the toolbar, so the
        common case (no plugin actions) is not disturbed when plugins change.
        """
        config = get_config()
        if not any(is_plugin_action_id(name) for name in config.setting['toolbar_layout']):
            return
        self.create_action_toolbar()
        self.update_toolbar_style()
        self.set_tab_order()

    def _create_player_toolbar(self):
        """Create a toolbar with internal player control elements"""
        # Local import: player depends on QtMultimedia which is an optional runtime dependency
        from picard.ui.player.toolbar import PlayerToolbar

        toolbar = PlayerToolbar(self.player, self)
        self.addToolBar(QtCore.Qt.ToolBarArea.BottomToolBarArea, toolbar)
        if self._is_wayland:
            toolbar.setFloatable(False)  # https://bugreports.qt.io/browse/QTBUG-92191
        self.action_map[MainAction.PLAYER_TOOLBAR_TOGGLE] = toolbar.toggleViewAction()
        toolbar.hide()  # Hide by default
        self.player_toolbar = toolbar

    def _create_search_toolbar(self):
        self.search_toolbar = toolbar = self.addToolBar(_("Search"))
        self.action_map[MainAction.SEARCH_TOOLBAR_TOGGLE] = self.search_toolbar.toggleViewAction()
        toolbar.setObjectName('search_toolbar')
        if self._is_wayland:
            toolbar.setFloatable(False)  # https://bugreports.qt.io/browse/QTBUG-92191
        if IS_MACOS:
            self.search_toolbar.setMovable(False)

        search_panel = QtWidgets.QWidget(toolbar)
        hbox = QtWidgets.QHBoxLayout(search_panel)
        self.search_combo = QtWidgets.QComboBox(search_panel)
        self.search_combo.addItem(_("Album"), 'album')
        self.search_combo.addItem(_("Artist"), 'artist')
        self.search_combo.addItem(_("Track"), 'track')
        hbox.addWidget(self.search_combo, 0)
        self.search_edit = QtWidgets.QLineEdit(search_panel)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self._trigger_search_action)
        self.search_edit.textChanged.connect(self._toggle_search)
        hbox.addWidget(self.search_edit, 0)
        self.search_button = SearchButton(search_panel)
        self.search_button.setAutoRaise(True)
        self.search_button.setDefaultAction(self.action_map[MainAction.SEARCH])
        self.search_button.setIconSize(QtCore.QSize(22, 22))
        self.search_button.setAttribute(QtCore.Qt.WidgetAttribute.WA_MacShowFocusRect)
        hbox.addWidget(self.search_button)
        toolbar.addWidget(search_panel)

    def set_tab_order(self):
        tab_order = self.setTabOrder
        prev_action = None
        current_action = None
        # Setting toolbar widget tab-orders for accessibility
        config = get_config()
        for action_name in config.setting['toolbar_layout']:
            if action_name not in {'-', 'separator'}:
                action = self._toolbar_actions.get(action_name)
                if action is not None:
                    current_action = self.toolbar.widgetForAction(action)

            if prev_action is not None and prev_action != current_action:
                tab_order(prev_action, current_action)

            prev_action = current_action

        tab_order(prev_action, self.search_combo)
        tab_order(self.search_combo, self.search_edit)
        tab_order(self.search_edit, self.search_button)
        # Panels
        tab_order(self.search_button, self.file_browser)
        self.panel.tab_order(tab_order, self.file_browser, self.metadata_box)

    def _toggle_search(self):
        """Enable/disable the 'Search' action."""
        self.enable_action(MainAction.SEARCH, self.search_edit.text())

    def _trigger_search_action(self):
        action = self.action_map[MainAction.SEARCH]
        if action.isEnabled():
            action.trigger()

    def _search_mbid_found(self, entity, mbid):
        self.search_edit.setText('%s:%s' % (entity, mbid))

    def search(self):
        """Search for album, artist or track on the MusicBrainz website."""
        text = self.search_edit.text()
        entity = self.search_combo.itemData(self.search_combo.currentIndex())
        config = get_config()
        self.tagger.search(
            text,
            entity,
            config.setting['use_adv_search_syntax'],
            mbid_matched_callback=self._search_mbid_found,
        )

    def add_files(self):
        """Add files to the tagger."""
        formats = []
        extensions = []
        for exts, name in self.tagger.format_registry.supported_formats():
            exts = ["*" + e.lower() for e in exts]
            if not exts:
                continue
            if not IS_MACOS and not IS_WIN:
                # Also consider upper case extensions
                # macOS and Windows usually support case sensitive file names. Furthermore on both systems
                # the file dialog filters list all extensions we provide, which becomes a bit long when we give the
                # full list twice. Hence only do this trick on other operating systems.
                exts.extend([e.upper() for e in exts])
            exts.sort()
            formats.append("%s (%s)" % (name, " ".join(exts)))
            extensions.extend(exts)
        formats.sort()
        extensions.sort()
        formats.insert(0, _("All supported formats") + " (%s)" % " ".join(extensions))
        formats.insert(1, _("All files") + " (*)")
        directory, default_directory = _add_dialog_directories()
        files, _filter = FileDialog.getOpenFileNames(
            parent=self,
            directory=directory,
            filter=";;".join(formats),
            history_key='add_files',
            default_directory=default_directory,
        )
        if files:
            self.tagger.add_files(files)
            self.tutorial.show('add_files')

    def add_directory(self):
        """Add directory to the tagger."""
        dir_list = []
        config = get_config()
        start_directory, default_directory = _add_dialog_directories()
        if not config.setting['allow_multi_dirs_selection']:
            directory = FileDialog.getExistingDirectory(
                parent=self,
                directory=start_directory,
                history_key='add_directory',
                default_directory=default_directory,
            )
            if directory:
                dir_list.append(directory)
        else:
            dir_list = FileDialog.getMultipleDirectories(
                parent=self,
                directory=start_directory,
                history_key='add_directory',
                default_directory=default_directory,
            )

        dir_count = len(dir_list)
        if dir_count:
            parent = os.path.dirname(dir_list[0]) if dir_count > 1 else dir_list[0]
            if dir_count > 1:
                self.set_statusbar_message(
                    N_('Adding multiple directories from "%(directory)s" …'),
                    {'directory': parent},
                )
            else:
                self.set_statusbar_message(
                    N_('Adding directory: "%(directory)s" …'),
                    {'directory': dir_list[0]},
                )

            self.tagger.add_paths(dir_list)
            self.tutorial.show('add_files')

    def close_active_window(self):
        self.tagger.activeWindow().close()

    def show_about(self):
        return AboutDialog.show_instance(self)

    def show_options(self, page=None):
        ReadTheDocs.update_documentation_items()  # Retry updates if required
        options_dialog = OptionsDialog.show_instance(page, self)
        options_dialog.finished.connect(self._options_closed)
        if not modal_options():
            self._disable_while_dialog_shown(options_dialog)

        return options_dialog

    def _options_closed(self, result):
        self._make_profile_selector_menu()
        self._make_quick_settings_menu()
        # Wait until the options dialog has finished closing, including cleanup of profile overrides.
        settings_applied = result == QtWidgets.QDialog.DialogCode.Accepted
        QtCore.QTimer.singleShot(
            0, partial(self.tagger.warn_about_unknown_script_functions, settings_applied=settings_applied)
        )

    def _disable_while_dialog_shown(self, dialog):
        """Disable MainWindow while dialog is shown, re-enable when it closes.

        Connects to both `finished` (normal close path) and `destroyed`
        (safety net if the dialog is destroyed without emitting `finished`,
        e.g. via deleteLater or parent destruction). The isEnabled() guard
        prevents double-action when both signals fire in sequence.
        """

        def re_enable():
            if not self.isEnabled():
                self.setEnabled(True)

        dialog.destroyed.connect(re_enable)
        dialog.finished.connect(re_enable)
        self.setEnabled(False)
        dialog.setEnabled(True)

    def show_help(self):
        webbrowser2.open('documentation')

    def _show_log_dialog(self, dialog):
        dialog.show_nonmodal()

    def show_log(self):
        self._show_log_dialog(self.log_dialog)

    def show_history(self):
        self._show_log_dialog(self.history_dialog)

    def open_bug_report(self):
        webbrowser2.open('troubleshooting')

    def open_support_forum(self):
        webbrowser2.open('forum')

    def open_donation_page(self):
        webbrowser2.open('donate')

    def save(self):
        """Tell the tagger to save the selected objects."""
        self.tutorial.show('save')
        if SaveWarningDialog.is_hidden():
            proceed_with_save = True
        else:
            count = len(list(iter_files_from_objects(self.selected_objects)))
            proceed_with_save = SaveWarningDialog(self, count).exec() == QtWidgets.QMessageBox.StandardButton.Ok
        if proceed_with_save:
            self.tagger.save(self.selected_objects)

    def trash_files(self):
        files = list(iter_files_from_objects(self.selected_objects))
        if not files:
            return

        file_count = len(files)
        message = ngettext(
            'Move "{filename}" to trash?',
            'Move {count} files to trash?',
            file_count,
        )
        result = QtWidgets.QMessageBox.warning(
            self,
            _('Move files to trash'),
            message.format(count=file_count, filename=os.path.basename(files[0].filename)),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
        )

        if result == QtWidgets.QMessageBox.StandardButton.Yes:
            self.panel.trash_files(files)

    def _get_default_session_filename_from_metadata(self) -> str | None:
        """Gets a default session filename based on the first track's artist metadata.

        Returns
        -------
        str | None
            A sanitized artist name to use as a default filename, or None if no artist is found.
        """
        artist_tags = (
            'artist',
            'albumartist',
            'artists',
            'albumartists',
        )

        for file in self.tagger.iter_all_files():
            metadata = file.metadata
            for tag in artist_tags:
                artist_value = metadata.get(tag)

                if artist_value and str(artist_value).strip():
                    artist_name = str(artist_value).split(',')[0].strip()

                    if artist_name:
                        return sanitize_filename(artist_name, repl="_", win_compat=True)

        return None

    def _get_timestamped_session_filename(self) -> str:
        """Generate a timestamped session filename.

        Returns
        -------
        str
            Session filename with format 'sessions_yyyyMMddHHmmss'.
        """
        timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        return f"session_{timestamp}"

    def quick_save_session(self, _checked: bool = False, *, on_complete=None) -> None:
        """Save to known path asynchronously or delegate to Save As if unknown."""
        self._save_session_to_known_path_or_prompt_async(on_complete=on_complete)

    def save_session_as(self, _checked: bool = False, *, on_complete=None) -> None:
        """Always prompt for a session file path and save there asynchronously.

        When there is no known last session path, suggest a default filename
        based on current content.
        """
        config = get_config()

        # Use known path's parent directory if available, otherwise fall back to sessions folder
        known_path = config.persist['last_session_path'] or ''
        if known_path:
            start_dir = Path(known_path).parent
        else:
            start_dir = sessions_folder()

        # Use default filename only when path is not known
        default_name = self._get_default_session_filename_from_metadata() or self._get_timestamped_session_filename()
        default_filename = f"{default_name}{SessionConstants.SESSION_FILE_EXTENSION}"
        start_dir = Path(start_dir) / default_filename

        path, _filter = FileDialog.getSaveFileName(
            parent=self,
            directory=str(start_dir),
            filter=(
                _("MusicBrainz Picard Session (%s);;All files (*)") % ("*" + SessionConstants.SESSION_FILE_EXTENSION)
            ),
        )
        if path:
            self._run_async_session_save(path, on_complete=on_complete)
        elif on_complete is not None:
            on_complete(False)

    def load_session(self):
        def _after_confirm():
            config = get_config()
            last_session_path = config.persist['last_session_path'] or ''
            if last_session_path:
                start_dir = Path(str(last_session_path)).parent
            else:
                start_dir = sessions_folder()
            path, _filter = FileDialog.getOpenFileName(
                parent=self,
                directory=str(start_dir),
                filter=(
                    _("MusicBrainz Picard Session (%s);;All files (*)")
                    % ("*" + SessionConstants.SESSION_FILE_EXTENSION)
                ),
            )
            if path:
                self._run_async_session_load(resolve_fs_path(path))

        # Ask whether to save/close current session before loading a new one
        self._confirm_close_session_then(_after_confirm)

    def _load_session_from_recent(self, path):
        # Ask whether to save/close current session before loading a new one
        self._confirm_close_session_then(lambda: self._run_async_session_load(path, remove_recent_on_missing=True))

    def close_session(self):
        def _do_close():
            # Clear current state
            self.tagger.clear_session()
            self.update_selection([])
            # Reset last_session_path so subsequent saves prompt for a new path
            config = get_config()
            config.persist['last_session_path'] = ''

        # Use dedicated confirmation for closing sessions (save / don't save / cancel)
        self._confirm_close_session_then(_do_close)

    def remove_selected_objects(self):
        """Tell the tagger to remove the selected objects."""
        self.panel.remove(self.selected_objects)

    def analyze(self):
        def scan():
            self.tagger.analyze(self.selected_objects)
            self.tutorial.show('scan')

        def callback(fingerprinting_system):
            if fingerprinting_system:
                self._ensure_acoustid_apikey(scan)

        self._ensure_fingerprinting_configured(callback)

    def generate_fingerprints(self):
        def callback(fingerprinting_system):
            if fingerprinting_system:
                self.tagger.generate_fingerprints(self.selected_objects)

        self._ensure_fingerprinting_configured(callback)

    def play(self):
        if self.player:
            self.player.set_objects(self.selected_objects)
            self.player.play()

    def play_file_external(self):
        for file in iter_files_from_objects(self.selected_objects):
            open_local_path(file.filename)

    def _on_player_error(self, error, msg):
        self.set_statusbar_message(msg, echo=log.warning, translate=None)

    def _on_player_available_changed(self, available):
        if not available and self.selected_objects:
            # requeue currently selected items
            self._update_player_items()

    def _update_player_items(self):
        if self.player:
            # Run on event loop
            QtCore.QTimer.singleShot(0, partial(self.player.set_objects, self.selected_objects))

    def open_folder(self):
        folders = iter_unique(os.path.dirname(f.filename) for f in iter_files_from_objects(self.selected_objects))
        for folder in folders:
            open_local_path(folder)

    def _ensure_fingerprinting_configured(self, callback):
        config = get_config()

        if not config.setting['fingerprinting_system']:
            if self._show_analyze_settings_info():

                def on_finished(result):
                    callback(config.setting['fingerprinting_system'])

                dialog = self.show_options('fingerprinting')
                dialog.finished.connect(on_finished)
        else:
            callback(config.setting['fingerprinting_system'])

    def _ensure_acoustid_apikey(self, callback):
        """Call `callback` once AcoustID has the user API key it needs to look up fingerprints.

        If the key is missing, offer to open the AcoustID options; `callback` is
        called only if a key is set when the options are closed.
        """
        config = get_config()

        if not self.tagger.use_acoustid or config.setting['acoustid_apikey']:
            callback()
        elif self._show_acoustid_apikey_info(
            _("AcoustID API key required"),
            _("You need to configure your AcoustID API key before you can scan files."),
        ):

            def on_finished(result):
                if config.setting['acoustid_apikey']:
                    callback()

            dialog = self.show_options('fingerprinting')
            dialog.finished.connect(on_finished)

    def _show_analyze_settings_info(self):
        ret = QtWidgets.QMessageBox.question(
            self,
            _("Configuration Required"),
            _("Audio fingerprinting is not yet configured. Would you like to configure it now?"),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.Yes,
        )
        return ret == QtWidgets.QMessageBox.StandardButton.Yes

    def _get_first_obj_with_type(self, type):
        for obj in self.selected_objects:
            if isinstance(obj, type):
                return obj
        return None

    def show_similar_items_search(self):
        obj = self._get_first_obj_with_type(Cluster)
        if obj:
            self.show_more_albums()
        else:
            self.show_more_tracks()

    def show_more_tracks(self):
        if not self.selected_objects:
            return
        obj = self.selected_objects[0]
        if isinstance(obj, Track) and obj.files:
            obj = obj.files[0]
        if not isinstance(obj, File):
            log.debug("show_more_tracks expected a File, got %r", obj)
            return
        dialog = TrackSearchDialog(self, force_advanced_search=True)
        dialog.show_similar_tracks(obj)
        dialog.exec()

    def show_more_albums(self):
        obj = self._get_first_obj_with_type(Cluster)
        if not obj:
            log.debug("show_more_albums expected a Cluster, got %r", obj)
            return
        dialog = AlbumSearchDialog(self, force_advanced_search=True)
        dialog.show_similar_albums(obj)
        dialog.exec()

    def show_album_other_versions(self):
        obj = self._get_first_obj_with_type(Album)
        if obj and obj.release_group:
            AlbumSearchDialog.show_releasegroup_search(obj.release_group.id, obj)

    @staticmethod
    def _get_info_dialog(item: object) -> tuple[type, object] | None:
        """Resolve an item to the appropriate info dialog class and target object.

        Returns a (dialog_class, item) tuple, or None if no dialog can be shown.
        """
        if isinstance(item, Album):
            return (AlbumInfoDialog, item)
        elif isinstance(item, Cluster):
            return (ClusterInfoDialog, item)
        elif isinstance(item, Track):
            return (TrackInfoDialog, item)
        else:
            try:
                file = next(iter_files_from_objects([item]))
            except StopIteration:
                return None
            return (FileInfoDialog, file)

    def view_info(self, default_tab: int = 0, item: Item | None = None) -> None:
        """Open the info dialog for the given item or the current selection.

        Args:
            default_tab: Index of the tab to show initially.
            item: Item to show info for.  If None, uses the first item
                from selected_objects.
        """
        if item:
            if not item.can_view_info:
                return
            selected = item
        else:
            try:
                selected = self.selected_objects[0]
            except IndexError:
                log.debug("view_info: no item selected")
                return
        result = self._get_info_dialog(selected)
        if not result:
            return
        dialog_class, selected = result
        dialog = dialog_class(selected, self)
        dialog.ui.tabWidget.setCurrentIndex(default_tab)
        dialog.exec()

    def cluster(self):
        # Cluster all selected unclustered files. If there are no selected
        # unclustered files cluster all unclustered files.
        self.tagger.cluster(self.tagger.files_to_cluster(self.selected_objects), self._cluster_finished)

    def _cluster_finished(self):
        self.panel.update_current_view()
        # Select clusters if no other item or only empty unclustered files item is selected
        if not self.selected_objects or (
            len(self.selected_objects) == 1
            and self.tagger.unclustered_files in self.selected_objects
            and not self.tagger.unclustered_files.files
        ):
            self.panel.select_object(self.tagger.clusters)
        self._update_actions()
        self.tutorial.show('cluster')

    def refresh(self):
        self.tagger.refresh(self.selected_objects)

    def browser_lookup(self):
        if not self.selected_objects:
            return
        self.tagger.browser_lookup(self.selected_objects[0])

    def submit_cluster(self):
        if self.selected_objects and self._check_add_release():
            for obj in self.selected_objects:
                if isinstance(obj, Cluster):
                    addrelease.submit_cluster(obj)

    def submit_file(self, as_release=False):
        if self.selected_objects and self._check_add_release():
            for file in iter_files_from_objects(self.selected_objects):
                addrelease.submit_file(file, as_release=as_release)

    def _check_add_release(self):
        if addrelease.is_enabled():
            return True
        ret = QtWidgets.QMessageBox.question(
            self,
            _("Browser integration not enabled"),
            _(
                "Submitting releases to MusicBrainz requires the browser integration to be enabled. Do you want to enable the browser integration now?"
            ),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.Yes,
        )
        if ret == QtWidgets.QMessageBox.StandardButton.Yes:
            config = get_config()
            config.setting['browser_integration'] = True
            self.tagger.update_browser_integration()
            if addrelease.is_enabled():
                return True
            else:
                # Something went wrong, let the user configure browser integration manually
                self.show_options('network')
                return False
        else:
            return False

    @throttle(100)
    def _update_actions(self):
        can_remove = False
        can_save = False
        can_analyze = False
        can_refresh = False
        can_autotag = False
        can_submit = False
        single = self.selected_objects[0] if len(self.selected_objects) == 1 else None
        can_view_info = bool(single and single.can_view_info)
        can_browser_lookup = bool(single and single.can_browser_lookup)
        is_file = bool(single and isinstance(single, (File, Track)))
        is_album = bool(single and isinstance(single, Album))
        is_cluster = bool(single and isinstance(single, Cluster) and not single.special)

        if not self.selected_objects:
            have_objects = have_files = False
        else:
            have_objects = True
            try:
                next(iter_files_from_objects(self.selected_objects))
                have_files = True
            except StopIteration:
                have_files = False
            for obj in self.selected_objects:
                if obj is None:
                    continue
                # using x = x or obj.x() form prevents calling function
                # if x is already True
                can_analyze = can_analyze or obj.can_analyze
                can_autotag = can_autotag or obj.can_autotag
                can_refresh = can_refresh or obj.can_refresh
                can_remove = can_remove or obj.can_remove
                can_save = can_save or obj.can_save
                can_submit = can_submit or obj.can_submit
                # Skip further loops if all values now True.
                if can_analyze and can_autotag and can_refresh and can_remove and can_save and can_submit:
                    break

        can_trash = can_remove and have_files and self._supports_move_to_trash

        self.enable_action(MainAction.REMOVE, can_remove)
        self.enable_action(MainAction.TRASH, can_trash)
        self.enable_action(MainAction.SAVE, can_save)
        self.enable_action(MainAction.VIEW_INFO, can_view_info)
        self.enable_action(MainAction.ANALYZE, can_analyze)
        self.enable_action(MainAction.GENERATE_FINGERPRINTS, have_files)
        self.enable_action(MainAction.REFRESH, can_refresh)
        self.enable_action(MainAction.AUTOTAG, can_autotag)
        self.enable_action(MainAction.BROWSER_LOOKUP, can_browser_lookup)
        self.enable_action(MainAction.PLAY, have_files)
        self.enable_action(MainAction.PLAY_FILE_EXTERNAL, have_files)
        self.enable_action(MainAction.OPEN_FOLDER, have_files)
        self.enable_action(MainAction.DISCID_FROM_TAGS, have_files)
        self.enable_action(MainAction.CUT, have_objects)
        self.enable_action(MainAction.SUBMIT_CLUSTER, can_submit)
        self.enable_action(MainAction.SUBMIT_FILE_AS_RECORDING, have_files)
        self.enable_action(MainAction.SUBMIT_FILE_AS_RELEASE, have_files)
        self.enable_action(MainAction.TAGS_FROM_FILENAMES, self._get_selected_or_unmatched_files())
        self.enable_action(MainAction.SIMILAR_ITEMS_SEARCH, is_file or is_cluster)
        self.enable_action(MainAction.TRACK_SEARCH, is_file)
        self.enable_action(MainAction.ALBUM_SEARCH, is_cluster)
        self.enable_action(MainAction.LOOKUP_ISRC, have_files)
        self.enable_action(MainAction.ALBUM_OTHER_VERSIONS, is_album)

    def enable_action(self, action_id, enabled):
        if self.action_map[action_id]:
            self.action_map[action_id].setEnabled(bool(enabled))

    def _selection_changes_resumed(self):
        # Selected items updated while selection changes were ignored only
        # marked the selection for a rebuild (PICARD-3504), do it now. That
        # also updates the selection, otherwise update it as before.
        if self.ignore_selection_changes or not self.panel.resume_selection_changes():
            self.update_selection()

    def update_selection(self, objects=None, new_selection=True, drop_album_caches=False):
        # Always update the selected objects, even if selection changes are currently ignored.
        # This ensures the proper objects are processed once ignore_selection_changes suspends.
        if objects is not None:
            self.selected_objects = objects
        else:
            objects = self.selected_objects

        if self.ignore_selection_changes:
            return

        self._update_actions()

        obj = None

        # Clear any existing status bar messages
        self.set_statusbar_message("")

        if self.player:
            self._update_player_items()

        metadata_visible = self.metadata_view.isVisible()
        coverart_visible = metadata_visible and self.cover_art_box.isVisible()

        if len(objects) == 1:
            obj = list(objects)[0]
            if isinstance(obj, File):
                if obj.state == File.State.ERROR:
                    msg = N_("%(filename)s (error: %(error)s)")
                    mparms = {
                        'filename': obj.filename,
                        'error': obj.errors[0] if obj.errors else '',
                    }
                else:
                    msg = N_("%(filename)s")
                    mparms = {
                        'filename': obj.filename,
                    }
                self.set_statusbar_message(msg, mparms, echo=None, history=None)
            elif isinstance(obj, Track):
                if obj.num_linked_files == 1:
                    file = obj.files[0]
                    if file.has_error():
                        msg = N_("%(filename)s (%(similarity)d%%) (error: %(error)s)")
                        mparms = {
                            'filename': file.filename,
                            'similarity': file.similarity * 100,
                            'error': file.errors[0] if file.errors else '',
                        }
                    else:
                        msg = N_("%(filename)s (%(similarity)d%%)")
                        mparms = {
                            'filename': file.filename,
                            'similarity': file.similarity * 100,
                        }
                    self.set_statusbar_message(msg, mparms, echo=None, history=None)
        elif coverart_visible and new_selection:
            # A temporary aggregate over all selected items so the cover-art box
            # shows images from every selected object (albums/tracks/files), not
            # only their linked files (PICARD-3461). Cover-art drops still apply
            # to the underlying files via iterfiles().
            metadata_items = (obj for obj in objects if isinstance(obj, MetadataItem))
            obj = TempItemList(items=metadata_items)

        if coverart_visible and new_selection:
            self.cover_art_box.set_item(obj)

        if metadata_visible:
            if new_selection:
                self.metadata_box.selection_dirty = True
            self.metadata_box.update(drop_album_caches=drop_album_caches)

        # Show tutorial tips for metadata/cover art on first selection.
        # Metadata tip only for right pane items (album/track), so it shows
        # after files have been matched. Cover art shows on a later selection
        # if the metadata tip was already seen.
        if new_selection and objects:
            has_album_data = any(isinstance(o, (Album, Track)) for o in objects)
            if metadata_visible and has_album_data and not self.tutorial.show('metadata'):
                if coverart_visible and obj:
                    self.tutorial.show('cover_art')

        self.selection_updated.emit(objects)
        self._update_script_editor_example_files()

    def refresh_metadatabox(self):
        # During a bulk selection operation (e.g. moving many files between
        # containers) update_selection() is suppressed via
        # ignore_selection_changes and runs a single refresh when the operation
        # completes. The per-item refreshes triggered here by track/album
        # finalization must be skipped too, so both paths coalesce into that
        # one final refresh.
        if self.ignore_selection_changes:
            return
        self.tagger.window.metadata_box.selection_dirty = True
        self.tagger.window.metadata_box.update()

    def action_is_checked(self, action_id):
        return self.action_map[action_id].isChecked()

    def show_metadata_view(self):
        """Show/hide the metadata view (including the cover art box)."""
        show = self.action_is_checked(MainAction.SHOW_METADATA_VIEW)
        self.metadata_view.setVisible(show)
        self.enable_action(MainAction.SHOW_COVER_ART, show)
        if show:
            self.update_selection()

    def show_cover_art(self):
        """Show/hide the cover art box."""
        show = self.action_is_checked(MainAction.SHOW_COVER_ART)
        self.cover_art_box.setVisible(show)
        if show:
            self.update_selection()

    def show_toolbar(self):
        """Show/hide the Action toolbar."""
        if self.action_is_checked(MainAction.SHOW_TOOLBAR):
            self.toolbar.show()
        else:
            self.toolbar.hide()

    def show_file_browser(self):
        """Show/hide the file browser."""
        if self.action_is_checked(MainAction.SHOW_FILE_BROWSER):
            sizes = self.panel.sizes()
            if sizes[0] == 0:
                sizes[0] = sum(sizes) // 4
                self.panel.setSizes(sizes)
            self.file_browser.show()
        else:
            self.file_browser.hide()

    def _show_password_dialog(self, reply, authenticator):
        config = get_config()
        if reply.url().host() == config.setting['server_host']:
            # MB server authentication is handled by _show_authorization_dialog
            # which is triggered by the webservice's authorization_required signal.
            return
        dialog = PasswordDialog(authenticator, reply, parent=self)
        dialog.exec()

    def _show_authorization_dialog(self, provider: OAuthProvider):
        if provider is not METABRAINZ_PROVIDER:
            # The login of this provider is not offered by the GUI (yet): the
            # requests that wait for it go on without it, as when it is declined.
            log.warning("Login on %s required, but not available: going on without it", provider.name)
            self.tagger.webservice.discard_authorized_requests(provider)
            return
        config = get_config()
        features = []
        if config.setting['enable_ratings']:
            features.append(_("personal ratings"))
        if config.setting['enable_user_collections']:
            features.append(_("collections"))
        if config.setting['use_genres'] and config.setting['only_my_genres']:
            features.append(_("personal genres/tags"))
        if features:
            feature_list = "".join(f"<li>{f}</li>" for f in features)
            reason = "<p>%s</p><ul>%s</ul>" % (
                _("Your current settings require logging in to MusicBrainz to access:"),
                feature_list,
            )
        else:
            reason = "<p>%s</p>" % (_("A feature you are using requires logging in to MusicBrainz."),)
        message = "%s<p>%s</p>" % (reason, _("Would you like to log in now?"))
        ret = QtWidgets.QMessageBox.question(
            self,
            _("Authentication Required"),
            message,
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.Yes,
        )
        if ret == QtWidgets.QMessageBox.StandardButton.Yes:
            self.set_statusbar_message(
                N_("Waiting for MusicBrainz authentication…"),
                echo=log.info,
            )
            self.tagger.mb_login(self._on_mb_login_finished)
        else:
            self.set_statusbar_message(
                N_("MusicBrainz authentication declined"),
                echo=log.info,
            )
            self.tagger.webservice.discard_authorized_requests(METABRAINZ_PROVIDER)

    def _on_mb_login_finished(self, successful, error_msg):
        if successful:
            self.set_statusbar_message(
                N_("Successfully authenticated with MusicBrainz"),
                echo=log.info,
            )
            self.tagger.webservice.retry_authorized_requests(METABRAINZ_PROVIDER)
        else:
            self.set_statusbar_message(
                N_("MusicBrainz authentication failed: %(error)s"),
                {'error': error_msg},
                echo=log.warning,
            )
            self.tagger.webservice.discard_authorized_requests(METABRAINZ_PROVIDER)
            QtWidgets.QMessageBox.critical(
                self,
                _("Authentication failed"),
                _("Login failed: %s") % error_msg,
            )

    def _show_proxy_dialog(self, proxy, authenticator):
        dialog = ProxyDialog(authenticator, proxy, parent=self)
        dialog.exec()

    def autotag(self):
        self.tagger.autotag(self.selected_objects)
        self.tutorial.show('lookup')

    def copy_files(self, objects):
        mimeData = QtCore.QMimeData()
        mimeData.setUrls(QtCore.QUrl.fromLocalFile(f.filename) for f in iter_files_from_objects(objects))
        self.tagger.clipboard().setMimeData(mimeData)

    def paste_files(self, target):
        mimeData = self.tagger.clipboard().mimeData()
        if mimeData.hasUrls():
            BaseTreeView.drop_urls(mimeData.urls(), target)

    def cut(self):
        self.copy_files(self.selected_objects)
        self.enable_action(MainAction.PASTE, self.selected_objects)

    def paste(self):
        selected_objects = self.selected_objects
        if not selected_objects:
            target = self.tagger.unclustered_files
        else:
            target = selected_objects[0]
        self.paste_files(target)
        self.enable_action(MainAction.PASTE, False)

    def do_update_check(self):
        self._check_for_update(True)

    def _auto_update_check(self):
        config = get_config()
        check_for_updates = config.setting['check_for_updates']
        update_check_days = config.setting['update_check_days']
        last_update_check = config.persist['last_update_check']
        update_level = config.setting['update_level']
        today = datetime.date.today().toordinal()
        do_auto_update_check = (
            check_for_updates and update_check_days > 0 and today >= last_update_check + update_check_days
        )
        log.debug(
            (
                "%(check_status)s startup check for program updates."
                " Today: %(today_date)s,"
                " Last check: %(last_check)s (Check interval: %(check_interval)s days),"
                " Update level: %(update_level)s (%(update_level_name)s)"
            ),
            {
                'check_status': 'Initiating' if do_auto_update_check else 'Skipping',
                'today_date': datetime.date.today(),
                'last_check': str(datetime.date.fromordinal(last_update_check)) if last_update_check > 0 else 'never',
                'check_interval': update_check_days,
                'update_level': update_level,
                'update_level_name': PROGRAM_UPDATE_LEVELS[update_level]['name']
                if update_level in PROGRAM_UPDATE_LEVELS
                else 'unknown',
            },
        )
        if do_auto_update_check:
            self._check_for_update(False)

    def _check_for_update(self, show_always):
        config = get_config()
        self.tagger.updatecheckmanager.check_update(
            show_always=show_always,
            update_level=config.setting['update_level'],
            callback=update_last_check_date,
        )

    def _check_for_plugin_updates(self):
        config = get_config()
        if self.plugin_manager and config.setting['check_for_plugin_updates']:
            PluginUpdateChecker(self.plugin_manager).check_for_updates()
        else:
            log.info("Skipping plugin update checks based on user settings")

    def _check_and_repair_naming_scripts(self):
        """Check the 'file_renaming_scripts' config setting to ensure that the list of scripts
        is not empty.  Check that the 'active_file_naming_script_id' config setting points to
        a valid file naming script.
        """
        config = get_config()
        script_key = 'file_renaming_scripts'
        if not config.setting[script_key]:
            config.setting[script_key] = {script['id']: script.to_dict() for script in get_file_naming_script_presets()}
        naming_script_ids = list(config.setting[script_key])
        script_id_key = 'active_file_naming_script_id'
        if config.setting[script_id_key] not in naming_script_ids:
            if config.setting[script_id_key]:
                log.warning(
                    "Active file naming script '%s' not found, falling back to '%s'",
                    config.setting[script_id_key],
                    naming_script_ids[0],
                )
            config.setting[script_id_key] = naming_script_ids[0]

    def _check_and_repair_profiles(self):
        """Check the profiles and profile settings and repair the values if required.
        Checks that there is a settings dictionary for each profile, and that no profiles
        reference a non-existant file naming script.
        """
        script_id_key = 'active_file_naming_script_id'
        config = get_config()
        naming_scripts = config.setting['file_renaming_scripts']
        naming_script_ids = set(naming_scripts.keys())
        profile_settings = deepcopy(config.profiles[SettingConfigSection.SETTINGS_KEY])
        for profile in config.profiles[SettingConfigSection.PROFILES_KEY]:
            p_id = profile['id']
            # Add empty settings if none found for a profile
            if p_id not in profile_settings:
                log.warning(
                    "No settings dict found for profile '%s' ('%s'). Adding empty dict.",
                    p_id,
                    profile['title'],
                )
                profile_settings[p_id] = {}
            # Remove any invalid naming script ids from profiles
            if script_id_key in profile_settings[p_id]:
                if profile_settings[p_id][script_id_key] not in naming_script_ids:
                    log.warning(
                        "Removing invalid naming script id '%s' from profile '%s' ('%s')",
                        profile_settings[p_id][script_id_key],
                        p_id,
                        profile['title'],
                    )
                    profile_settings[p_id][script_id_key] = None
        config.profiles[SettingConfigSection.SETTINGS_KEY] = profile_settings

    def _make_script_selector_menu(self):
        """Update the file naming scripts menu with available scripts."""
        config = get_config()
        naming_scripts = config.setting['file_renaming_scripts']
        selected_script_id = config.setting['active_file_naming_script_id']

        # Remove only the script actions, keep the separator and editor action
        for action in self._script_actions:
            self.file_naming_scripts_menu.removeAction(action)
        self._script_actions = []
        self.file_naming_scripts_menu.setToolTipsVisible(True)

        group = QtGui.QActionGroup(self.file_naming_scripts_menu)
        group.setExclusive(True)

        # Tooltips require ScriptEditorExamples which accesses tagger.window;
        # skip on the initial build since the window isn't assigned yet.
        examples = ScriptEditorExamples(tagger=self.tagger) if self._menus_created else None

        # Insert script actions before the separator
        insert_before = self.file_naming_scripts_menu.actions()[0] if self.file_naming_scripts_menu.actions() else None

        def _add_menu_item(title, id, script_text):
            script_action = QtGui.QAction(title, self.file_naming_scripts_menu)
            script_action.setMenuRole(QtGui.QAction.MenuRole.NoRole)
            script_action.triggered.connect(partial(self._select_new_naming_script, id))
            script_action.setCheckable(True)
            script_action.setChecked(id == selected_script_id)
            if examples:
                tooltip = self._script_example_tooltip(examples, script_text)
                if tooltip:
                    script_action.setToolTip(tooltip)
            self.file_naming_scripts_menu.insertAction(insert_before, script_action)
            group.addAction(script_action)
            self._script_actions.append(script_action)

        for id, naming_script in sorted(naming_scripts.items(), key=lambda item: item[1]['title']):
            _add_menu_item(naming_script['title'], id, naming_script['script'])

    def _script_example_tooltip(self, examples, script_text):
        """Generate a tooltip showing example output filenames for a script.

        Args:
            examples (ScriptEditorExamples): Examples instance with sample files
            script_text (str): The file naming script text

        Returns:
            str: Tooltip text with example filenames, or empty string
        """
        examples.update_examples(script_text=script_text, override={'rename_files': True})
        return examples.get_examples_tooltip()

    def _select_new_naming_script(self, id):
        """Update the currently selected naming script ID in the settings.

        Args:
            id (str): ID of the selected file naming script
        """
        config = get_config()
        log.debug("Setting naming script to: %s", id)
        config.setting['active_file_naming_script_id'] = id
        # Recheck the selected script once the Options menus have closed.
        self._profile_script_check_pending = True
        self._schedule_profile_script_check()

    def open_file_naming_script_editor(self):
        """Open the file naming script editor / manager in a new window."""
        ReadTheDocs.update_documentation_items()  # Retry updates if required
        examples = ScriptEditorExamples(tagger=self.tagger)
        self.script_editor_dialog = ScriptEditorDialog.show_instance(parent=self, examples=examples)
        self.script_editor_dialog.load(reload=True)
        self.script_editor_dialog.finished.connect(self._script_editor_closed)
        self.enable_action(MainAction.SHOW_SCRIPT_EDITOR, False)

    def _script_editor_closed(self):
        """Process "finished" signal from the script editor."""
        self.enable_action(MainAction.SHOW_SCRIPT_EDITOR, True)
        self.script_editor_dialog = None

    def _update_script_editor_example_files(self):
        """Update the list of example files for the file naming script editor."""
        script_editor_dialog = self.script_editor_dialog
        if script_editor_dialog and script_editor_dialog.isVisible():
            script_editor_dialog.examples.update_sample_example_files()
            self._update_script_editor_examples()

    def _update_script_editor_examples(self):
        """Update the examples for the file naming script editor, using current settings."""
        script_editor_dialog = self.script_editor_dialog
        if script_editor_dialog and script_editor_dialog.isVisible():
            config = get_config()
            override = {
                "rename_files": config.setting["rename_files"],
                "move_files": config.setting["move_files"],
            }
            script_editor_dialog.examples.update_examples(override=override)
            script_editor_dialog.display_examples()

    def _make_profile_selector_menu(self):
        """Update the sub-menu of available option profiles."""
        config = get_config()
        option_profiles = config.profiles[SettingConfigSection.PROFILES_KEY]
        self.profile_quick_selector_menu.clear()
        self.profile_quick_selector_menu.setEnabled(True)

        # Use QWidgetAction with a QCheckBox so toggling does not close the menu.
        def _add_menu_item(title, checked, profile_id):
            action = create_checkable_menu_item(self.menuBar(), self.profile_quick_selector_menu, title, checked)
            action.toggled.connect(partial(self._set_profile_enabled, profile_id))
            self.profile_quick_selector_menu.addAction(action)

        if option_profiles:
            for profile in option_profiles:
                _add_menu_item(profile['title'], profile['enabled'], profile['id'])
        else:
            placeholder = QtGui.QAction(_("No profiles configured"), self.profile_quick_selector_menu)
            placeholder.setEnabled(False)
            placeholder.setMenuRole(QtGui.QAction.MenuRole.NoRole)
            self.profile_quick_selector_menu.addAction(placeholder)

        self.profile_quick_selector_menu.addSeparator()
        edit_action = QtGui.QAction(_("Configure profiles…"), self.profile_quick_selector_menu)
        edit_action.setMenuRole(QtGui.QAction.MenuRole.NoRole)
        edit_action.triggered.connect(lambda: self.show_options('profiles'))
        self.profile_quick_selector_menu.addAction(edit_action)

    def _set_profile_enabled(self, profile_id: str, enabled: bool) -> None:
        """Change a profile after checking whether it activates unavailable functions."""
        if self._pending_profile_change is not None:
            return
        config = get_config()
        option_profiles = config.profiles[SettingConfigSection.PROFILES_KEY]
        profile = next((p for p in option_profiles if p['id'] == profile_id), None)
        if profile is None or profile['enabled'] == enabled:
            return

        proposed_profiles = [dict(p, enabled=enabled) if p['id'] == profile_id else dict(p) for p in option_profiles]
        previous_errors = set(iter_unknown_script_functions(config))
        old_override = config.setting.profiles_override
        try:
            # Preview the effective settings without committing the profile change.
            config.setting.set_profiles_override(proposed_profiles)
            introduced_errors = set(iter_unknown_script_functions(config)) - previous_errors
        finally:
            config.setting.set_profiles_override(old_override)

        if introduced_errors:
            self._pending_profile_change = (profile_id, enabled, profile['title'], introduced_errors)
            # A modal dialog from a live QMenu callback would interrupt menu interaction.
            # Close both menus and show the confirmation in the next Qt event-loop turn.
            self.profile_quick_selector_menu.close()
            self.options_menu.close()
            QtCore.QTimer.singleShot(0, self._confirm_pending_profile_change)
        else:
            config.profiles[SettingConfigSection.PROFILES_KEY] = proposed_profiles
            self._reset_option_menu_state()
            self._profile_script_check_pending = True
            self._schedule_profile_script_check()

    def _confirm_pending_profile_change(self):
        """Ask whether to apply a profile change that introduces broken scripts."""
        pending = self._pending_profile_change
        if pending is None:
            return
        profile_id, enabled, title, errors = pending
        message = QtWidgets.QMessageBox(self)
        message.setWindowTitle(_("Unknown Script Functions"))
        message.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        message.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        if enabled:
            description = _(
                "Enabling profile '%(profile)s' would activate scripts with unavailable functions. "
                "Do you want to enable this profile anyway?"
            )
        else:
            description = _(
                "Disabling profile '%(profile)s' would activate scripts with unavailable functions. "
                "Do you want to disable this profile anyway?"
            )
        message.setText(description % {'profile': title})
        message.setInformativeText(
            '\n'.join(
                _("%(script)s: %(function)s") % {'script': name, 'function': function}
                for _page, name, function in sorted(errors)
            )
        )
        message.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Cancel)
        proceed_button = message.addButton(
            _("Enable Anyway") if enabled else _("Disable Anyway"),
            QtWidgets.QMessageBox.ButtonRole.AcceptRole,
        )
        message.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        message.setEscapeButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        message.exec()
        if message.clickedButton() == proceed_button:
            config = get_config()
            # A queued confirmation can outlive another source of config changes.
            profiles = config.profiles[SettingConfigSection.PROFILES_KEY]
            profile = next((p for p in profiles if p['id'] == profile_id), None)
            if profile is not None and profile['enabled'] != enabled:
                profile['enabled'] = enabled
                config.profiles[SettingConfigSection.PROFILES_KEY] = profiles
                self._reset_option_menu_state()
                self.tagger.acknowledge_unknown_script_functions(errors)
                self._profile_script_check_pending = True
        else:
            # QWidgetAction checked state may already have changed; restore it.
            self._make_profile_selector_menu()
        self._pending_profile_change = None
        self._schedule_profile_script_check()

    def _schedule_profile_script_check(self):
        if self._profile_script_check_pending:
            # aboutToHide is emitted before the menu is actually hidden.
            QtCore.QTimer.singleShot(0, self._check_pending_profile_scripts)

    def _check_pending_profile_scripts(self):
        if not self._profile_script_check_pending or self._pending_profile_change is not None:
            return
        # Never show a modal warning while the user is still using those menus.
        if (
            self.profile_quick_selector_menu.isVisible()
            or self.file_naming_scripts_menu.isVisible()
            or self.quick_settings_menu.isVisible()
            or self.options_menu.isVisible()
        ):
            return
        self._profile_script_check_pending = False
        self.tagger.warn_about_unknown_script_functions()

    def _make_plugin_tools_menu(self):
        """Update the Plugin Tools menu"""
        # clear() keeps actions that are shown on the toolbar or owned by a submenu.
        # Schedule all old ones for deletion first, as clear() deletes the rest at once.
        for action in self._plugin_actions.values():
            action.deleteLater()
        self._plugin_actions = {}
        actions = list(ext_point_plugin_tools_items)

        plugin_tools_menu = self.plugin_tools_menu
        if plugin_tools_menu is None:
            return
        plugin_tools_menu.clear()

        if not actions:
            plugin_tools_menu.menuAction().setVisible(False)
            return

        plugin_tools_menu.menuAction().setVisible(True)
        plugin_menus = {}

        for ActionClass in actions:
            # Instantiate action with API
            try:
                action = add_action_to_menu(ActionClass, plugin_tools_menu, plugin_menus)
                self._plugin_actions[plugin_action_toolbar_id(ActionClass)] = action
                # Qt copies the action's icon to its toolbar button on every change,
                # then emits changed.
                action.changed.connect(partial(self._update_plugin_button_icon, action))
            except Exception as ex:
                log.error("Error adding plugin action", exc_info=ex)

    def plugin_action(self, action_id):
        """Return the Plugin Tools menu action for ``action_id``, or None if it is not loaded."""
        return self._plugin_actions.get(action_id)

    def _on_plugin_state_changed(self, _plugin):
        """Rebuild quick settings after a plugin is enabled or disabled."""
        self._make_quick_settings_menu()

    def _setup_quick_settings_menu(self):
        self.quick_settings_menu = create_qmenu(_("&Quick settings"), icontheme.lookup('applications-system'))
        self.quick_settings_menu.aboutToHide.connect(self._schedule_profile_script_check)
        self.quick_settings_menu.aboutToShow.connect(self._make_quick_settings_menu)
        # Custom menu rows cover the action, so the popup itself has to allow
        # tooltips. Plugin rows use them to name the plugin.
        self.quick_settings_menu.setEnabled(True)
        self.quick_settings_menu.setToolTipsVisible(True)
        self.quick_settings_menu.setAttribute(QtCore.Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self._make_quick_settings_menu()

    def _make_quick_settings_menu(self):
        """Update the quick settings submenu."""
        menu = getattr(self, 'quick_settings_menu', None)
        if menu is None:
            return
        config = get_config()

        menu.clear()

        entries = active_quick_menu_entries(config)
        if entries:
            for entry in entries:
                action = create_checkable_menu_item(
                    self.menuBar(), menu, entry.label, entry.checked, tooltip=entry.tooltip
                )
                action.toggled.connect(partial(self._toggle_quick_setting, entry.key))
                menu.addAction(action)
        else:
            placeholder = QtGui.QAction(_("No quick settings configured"), menu)
            placeholder.setMenuRole(QtGui.QAction.MenuRole.NoRole)
            placeholder.setEnabled(False)
            menu.addAction(placeholder)

        menu.addSeparator()
        edit_action = QtGui.QAction(_("Configure quick settings…"), menu)
        edit_action.setMenuRole(QtGui.QAction.MenuRole.NoRole)
        edit_action.triggered.connect(lambda: self.show_options('interface_quick_menu'))
        menu.addAction(edit_action)

    def _toggle_quick_setting(self, setting_id):
        """Toggle the selected quick setting.

        Core keys are bare option names. Plugin keys are ``plugin.<uuid>/<name>``.
        An active profile override is updated in place.
        """
        # The menu row can outlive a plugin disable, which drops the registry
        # entry before the menu is rebuilt. Ignore that click.
        if get_quick_menu_item(setting_id) is None:
            return
        config = get_config()
        current = get_quick_menu_value(config, setting_id)
        if current is None:
            return
        new_value = not current
        set_quick_menu_value(config, setting_id, new_value)

        if setting_id in {'rename_files', 'move_files', 'save_images_to_files', 'enable_tagger_scripts'}:
            self._profile_script_check_pending = True
            self._schedule_profile_script_check()

        if setting_id == 'enable_user_collections' and new_value:
            load_user_collections()

    def show_startup_dialogs(self):
        self.show_new_user_dialog()
        self.show_setup_wizard()
        self.tutorial.show('overview')

    def show_setup_wizard(self, force=False) -> None:
        if SetupWizard.should_show() or force:
            wizard = SetupWizard(self)
            if wizard.exec() == QtWidgets.QDialog.DialogCode.Accepted:
                self.tagger.warn_about_unknown_script_functions()

    def show_new_user_dialog(self):
        if not NewUserDialog.is_hidden():
            NewUserDialog(self).exec()

    def show_plugins_options_page(self):
        self.show_options(page='plugins')

    def show_filter_bars(self):
        show_state = self.action_is_checked(MainAction.SHOW_FILTERBAR)
        self.panel.show_filter_bars(show_state)


def update_last_check_date(is_success):
    if is_success:
        config = get_config()
        config.persist['last_update_check'] = datetime.date.today().toordinal()
    else:
        log.debug('The update check was unsuccessful. The last update date will not be changed.')
