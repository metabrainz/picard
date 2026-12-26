# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2008, 2011-2012, 2014 Lukáš Lalinský
# Copyright (C) 2007 Nikolai Prokoschenko
# Copyright (C) 2008 Gary van der Merwe
# Copyright (C) 2008 Robert Kaye
# Copyright (C) 2008 Will
# Copyright (C) 2008-2010, 2015, 2018-2023, 2025-2026 Philipp Wolfer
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
# Copyright (C) 2018, 2021-2023, 2025 Bob Swift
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


from functools import partial

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard.browser import addrelease
from picard.config import get_config
from picard.const.sys import IS_MACOS
from picard.external_services.metabrainz import metabrainz_oauth_manager
from picard.i18n import gettext as _
from picard.util import icontheme
from picard.util.qt import create_qaction

from picard.ui.enums import MainAction


_actions_functions = {}


def add_action(action_name):
    def decorator(fn):
        _actions_functions[action_name] = fn
        return fn

    return decorator


def create_actions(parent):
    for action_name, action in _actions_functions.items():
        yield (action_name, action(parent))


@add_action(MainAction.OPTIONS)
def _create_options_action(parent):
    action = create_qaction(_("&Options…"), icontheme.lookup('preferences-desktop'), parent)
    action.setMenuRole(QtGui.QAction.MenuRole.PreferencesRole)
    action.triggered.connect(parent.show_options)
    return action


@add_action(MainAction.SHOW_PLUGIN_MANAGER)
def _create_show_plugin_manager_action(parent):
    action = create_qaction(_("&Plugin manager…"), parent=parent)
    action.triggered.connect(lambda: parent.show_options(page='plugins'))
    return action


@add_action(MainAction.SHOW_SCRIPT_EDITOR)
def _create_show_script_editor_action(parent):
    action = create_qaction(_("&Edit scripts…"), parent=parent)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+S")))
    action.triggered.connect(parent.open_file_naming_script_editor)
    return action


@add_action(MainAction.CUT)
def _create_cut_action(parent):
    action = create_qaction(_("&Cut"), icontheme.lookup('edit-cut', icontheme.ICON_SIZE_MENU), parent)
    action.setShortcut(QtGui.QKeySequence.StandardKey.Cut)
    action.setEnabled(False)
    action.triggered.connect(parent.cut)
    return action


@add_action(MainAction.PASTE)
def _create_paste_action(parent):
    action = create_qaction(_("&Paste"), icontheme.lookup('edit-paste', icontheme.ICON_SIZE_MENU), parent)
    action.setShortcut(QtGui.QKeySequence.StandardKey.Paste)
    action.setEnabled(False)
    action.triggered.connect(parent.paste)
    return action


@add_action(MainAction.HELP)
def _create_help_action(parent):
    action = create_qaction(_("&Help…"), parent=parent)
    action.setShortcut(QtGui.QKeySequence.StandardKey.HelpContents)
    action.triggered.connect(parent.show_help)
    return action


@add_action(MainAction.ABOUT)
def _create_about_action(parent):
    action = create_qaction(_("&About…"), parent=parent)
    action.setMenuRole(QtGui.QAction.MenuRole.AboutRole)
    action.triggered.connect(parent.show_about)
    return action


@add_action(MainAction.DONATE)
def _create_donate_action(parent):
    action = create_qaction(_("&Donate…"), parent=parent)
    action.triggered.connect(parent.open_donation_page)
    return action


@add_action(MainAction.REPORT_BUG)
def _create_report_bug_action(parent):
    action = create_qaction(_("&Report a Bug…"), parent=parent)
    action.triggered.connect(parent.open_bug_report)
    return action


@add_action(MainAction.SUPPORT_FORUM)
def _create_support_forum_action(parent):
    action = create_qaction(_("&Support Forum…"), parent=parent)
    action.triggered.connect(parent.open_support_forum)
    return action


@add_action(MainAction.ADD_FILES)
def _create_add_files_action(parent):
    action = create_qaction(_("&Add Files…"), icontheme.lookup('document-open'), parent)
    action.setStatusTip(_("Add files to the tagger"))
    # TR: Keyboard shortcut for "Add Files…"
    action.setShortcut(QtGui.QKeySequence.StandardKey.Open)
    action.triggered.connect(parent.add_files)
    return action


@add_action(MainAction.ADD_DIRECTORY)
def _create_add_directory_action(parent):
    action = create_qaction(_("Add Fold&er…"), icontheme.lookup('folder'), parent)
    action.setStatusTip(_("Add a folder to the tagger"))
    # TR: Keyboard shortcut for "Add Directory…"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+E")))
    action.triggered.connect(parent.add_directory)
    return action


@add_action(MainAction.CLOSE_WINDOW)
def _create_close_window_action(parent):
    if parent.show_close_window:
        action = create_qaction(_("Close Window"), parent=parent)
        action.setShortcut(QtGui.QKeySequence(_("Ctrl+W")))
        action.triggered.connect(parent.close_active_window)
    else:
        action = None
    return action


@add_action(MainAction.SAVE)
def _create_save_action(parent):
    action = create_qaction(_("&Save"), icontheme.lookup('document-save'), parent)
    action.setStatusTip(_("Save selected files"))
    # TR: Keyboard shortcut for "Save"
    action.setShortcut(QtGui.QKeySequence.StandardKey.Save)
    action.setEnabled(False)
    action.triggered.connect(parent.save)
    return action


@add_action(MainAction.TRASH)
def _create_trash_action(parent):
    icon = parent.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_TrashIcon)
    action = create_qaction(_("Move to &trash"), icon, parent)
    action.setStatusTip(_("Move files to trash"))
    action.setShortcut(QtGui.QKeySequence(_("Shift+Del")))
    action.setEnabled(False)
    action.triggered.connect(parent.trash_files)
    return action


@add_action(MainAction.SUBMIT_ACOUSTID)
def _create_submit_acoustid_action(parent):
    action = create_qaction(_("S&ubmit AcoustIDs"), icontheme.lookup('acoustid-fingerprinter'), parent)
    action.setStatusTip(_("Submit acoustic fingerprints"))
    action.setEnabled(False)
    action.triggered.connect(parent._on_submit_acoustid)
    return action


@add_action(MainAction.SUBMIT_ISRC)
def _create_submit_isrc_action(parent):
    action = create_qaction(_("Submit &ISRCs"), icontheme.lookup('isrc-submit'), parent)
    action.setStatusTip(_("Submit ISRCs to MusicBrainz"))
    action.setEnabled(False)
    action.triggered.connect(parent._on_submit_isrc)
    return action


@add_action(MainAction.EXIT)
def _create_exit_action(parent):
    action = create_qaction(_("E&xit"), parent=parent)
    action.setMenuRole(QtGui.QAction.MenuRole.QuitRole)
    # TR: Keyboard shortcut for "Exit"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Q")))
    action.triggered.connect(parent.close)
    return action


@add_action(MainAction.REMOVE)
def _create_remove_action(parent):
    action = create_qaction(_("&Remove"), icontheme.lookup('list-remove'), parent)
    action.setStatusTip(_("Remove selected files/albums"))
    action.setEnabled(False)
    # The shortcut is only shown in menus (WidgetShortcut).
    # Delete itself is handled by MainWindow.keyPressEvent(),
    # which removes tags when the metadata box has focus (PICARD-1754).
    # Not on macOS, see show_remove_shortcut_while_open().
    if not IS_MACOS:
        action.setShortcut(QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Delete))
        action.setShortcutContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
    action.triggered.connect(parent.remove_selected_objects)
    return action


def show_remove_shortcut_while_open(menu, action):
    """On macOS, give the Remove action its shortcut only while the menu is open.

    The native macOS menu bar ignores shortcut contexts, so with a permanent
    shortcut Delete would trigger Remove from any widget or window, e.g. the
    log window. This way the menu still shows the shortcut, but there is
    nothing to trigger once it is closed.
    """
    if not IS_MACOS:
        return
    shortcut = QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Delete)
    menu.aboutToShow.connect(lambda: action.setShortcut(shortcut))
    menu.aboutToHide.connect(lambda: action.setShortcut(QtGui.QKeySequence()))


@add_action(MainAction.BROWSER_LOOKUP)
def _create_browser_lookup_action(parent):
    action = create_qaction(_("Lookup in &Browser"), icontheme.lookup('lookup-musicbrainz'), parent)
    action.setStatusTip(_("Lookup selected item on MusicBrainz website"))
    action.setEnabled(False)
    # TR: Keyboard shortcut for "Lookup in Browser"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+L")))
    action.triggered.connect(parent.browser_lookup)
    return action


@add_action(MainAction.LOOKUP_ISRC)
def _create_lookup_isrc_action(parent):
    action = create_qaction(_("Lookup by &ISRC"), parent=parent)
    action.setStatusTip(_("Lookup selected item by ISRC"))
    action.setEnabled(False)
    action.triggered.connect(parent._on_lookup_isrc)
    return action


@add_action(MainAction.SUBMIT_CLUSTER)
def _create_submit_cluster_action(parent):
    if addrelease.is_available():
        action = create_qaction(_("Submit cluster as release…"), parent=parent)
        action.setStatusTip(_("Submit cluster as a new release to MusicBrainz"))
        action.setEnabled(False)
        action.triggered.connect(parent.submit_cluster)
    else:
        action = None
    return action


@add_action(MainAction.SUBMIT_FILE_AS_RECORDING)
def _create_submit_file_as_recording_action(parent):
    if addrelease.is_available():
        action = create_qaction(_("Submit file as standalone recording…"), parent=parent)
        action.setStatusTip(_("Submit file as a new recording to MusicBrainz"))
        action.setEnabled(False)
        action.triggered.connect(parent.submit_file)
    else:
        action = None
    return action


@add_action(MainAction.SUBMIT_FILE_AS_RELEASE)
def _create_submit_file_as_release_action(parent):
    if addrelease.is_available():
        action = create_qaction(_("Submit file as release…"), parent=parent)
        action.setStatusTip(_("Submit file as a new release to MusicBrainz"))
        action.setEnabled(False)
        action.triggered.connect(partial(parent.submit_file, as_release=True))
    else:
        action = None
    return action


@add_action(MainAction.SIMILAR_ITEMS_SEARCH)
def _create_similar_items_search_action(parent):
    action = create_qaction(_("Search for similar items…"), icontheme.lookup('system-search'), parent)
    action.setIconText(_("Similar items"))
    action.setStatusTip(_("View similar releases or recordings and optionally choose a different one"))
    action.setEnabled(False)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+T")))
    action.triggered.connect(parent.show_similar_items_search)
    return action


@add_action(MainAction.ALBUM_SEARCH)
def _create_album_search_action(parent):
    action = create_qaction(_("Search for similar albums…"), icontheme.lookup('system-search'), parent)
    action.setStatusTip(_("View similar releases and optionally choose a different release"))
    action.setEnabled(False)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+T")))
    action.triggered.connect(parent.show_more_albums)
    return action


@add_action(MainAction.TRACK_SEARCH)
def _create_track_search_action(parent):
    action = create_qaction(_("Search for similar tracks…"), icontheme.lookup('system-search'), parent)
    action.setStatusTip(_("View similar tracks and optionally choose a different release"))
    action.setEnabled(False)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+T")))
    action.triggered.connect(parent.show_more_tracks)
    return action


@add_action(MainAction.ALBUM_OTHER_VERSIONS)
def _create_album_other_versions_action(parent):
    action = create_qaction(_("Show &other album versions…"), parent=parent)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+O")))
    action.triggered.connect(parent.show_album_other_versions)
    return action


@add_action(MainAction.SHOW_FILE_BROWSER)
def _create_show_file_browser_action(parent):
    config = get_config()
    action = create_qaction(_("File &Browser"), parent=parent)
    action.setCheckable(True)
    if config.persist['view_file_browser']:
        action.setChecked(True)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+B")))
    action.triggered.connect(parent.show_file_browser)
    return action


@add_action(MainAction.SHOW_METADATA_VIEW)
def _create_show_metadata_view_action(parent):
    config = get_config()
    action = create_qaction(_("&Metadata"), parent=parent)
    action.setCheckable(True)
    if config.persist['view_metadata_view']:
        action.setChecked(True)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+M")))
    action.triggered.connect(parent.show_metadata_view)
    return action


@add_action(MainAction.SHOW_COVER_ART)
def _create_show_cover_art_action(parent):
    config = get_config()
    action = create_qaction(_("&Cover Art"), parent=parent)
    action.setCheckable(True)
    if config.persist['view_cover_art']:
        action.setChecked(True)
    action.setEnabled(config.persist['view_metadata_view'])
    action.triggered.connect(parent.show_cover_art)
    return action


@add_action(MainAction.SHOW_TOOLBAR)
def _create_show_toolbar_action(parent):
    config = get_config()
    action = create_qaction(_("&Actions"), parent=parent)
    action.setCheckable(True)
    if config.persist['view_toolbar']:
        action.setChecked(True)
    action.triggered.connect(parent.show_toolbar)
    return action


@add_action(MainAction.SHOW_FILTERBAR)
def _create_filter_bar_action(parent):
    config = get_config()
    action = create_qaction(_("Filter Items"), parent=parent)
    action.setStatusTip(_("Toggle filtering of items based on specific tag values."))
    action.setCheckable(True)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+F")))
    if config.persist['view_filterbar']:
        action.setChecked(True)
    action.triggered.connect(parent.show_filter_bars)
    return action


@add_action(MainAction.SEARCH)
def _create_search_action(parent):
    action = create_qaction(_("Search"), icontheme.lookup('system-search'), parent)
    action.setEnabled(False)
    action.triggered.connect(parent.search)
    return action


@add_action(MainAction.CD_LOOKUP)
def _create_cd_lookup_action(parent):
    action = create_qaction(_("Lookup &CD…"), icontheme.lookup('media-optical'), parent)
    action.setStatusTip(_("Lookup the details of the CD in your drive"))
    # TR: Keyboard shortcut for "Lookup CD"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+K")))
    action.triggered.connect(parent.lookup_cd)
    return action


@add_action(MainAction.DISCID_FROM_LOGFILE)
def _lookup_discid_from_logfile_action(parent):
    action = create_qaction(_("Lookup CD &log file…"), icontheme.lookup('file-disc'), parent)
    action.setStatusTip(_("Lookup release from a CD ripping log file"))
    action.setEnabled(True)
    action.triggered.connect(parent.tagger.lookup_discid_from_logfile)
    return action


@add_action(MainAction.DISCID_FROM_TAGS)
def _lookup_discid_from_tags_action(parent):
    action = create_qaction(_("Lookup TOC &tag…"), icontheme.lookup('media-optical-disc-id'), parent)
    action.setStatusTip(_("Lookup release via disc identifiers from track tags"))
    action.setEnabled(False)
    action.triggered.connect(parent.lookup_discid_from_tags)
    return action


@add_action(MainAction.ANALYZE)
def _create_analyze_action(parent):
    action = create_qaction(_("&Scan"), icontheme.lookup('picard-analyze'), parent)
    action.setStatusTip(
        _("Use AcoustID audio fingerprint to identify the files by the actual music, even if they have no metadata")
    )
    action.setEnabled(False)
    action.setToolTip(_("Identify the file using its AcoustID audio fingerprint"))
    # TR: Keyboard shortcut for "Analyze"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Y")))
    action.triggered.connect(parent.analyze)
    return action


@add_action(MainAction.GENERATE_FINGERPRINTS)
def _create_generate_fingerprints_action(parent):
    action = create_qaction(_("&Generate AcoustID Fingerprints"), icontheme.lookup('fingerprint'), parent)
    action.setIconText(_("Generate Fingerprints"))
    action.setStatusTip(_("Generate the AcoustID audio fingerprints for the selected files without doing a lookup"))
    action.setEnabled(False)
    action.setToolTip(_("Generate the AcoustID audio fingerprints for the selected files"))
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+Y")))
    action.triggered.connect(parent.generate_fingerprints)
    return action


@add_action(MainAction.CLUSTER)
def _create_cluster_action(parent):
    action = create_qaction(_("Cl&uster"), icontheme.lookup('picard-cluster'), parent)
    action.setStatusTip(_("Cluster files into album clusters"))
    action.setEnabled(False)
    # TR: Keyboard shortcut for "Cluster"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+U")))
    action.triggered.connect(parent.cluster)
    return action


@add_action(MainAction.AUTOTAG)
def _create_autotag_action(parent):
    action = create_qaction(_("&Lookup"), icontheme.lookup('picard-auto-tag'), parent)
    tip = _("Lookup selected items in MusicBrainz")
    action.setToolTip(tip)
    action.setStatusTip(tip)
    action.setEnabled(False)
    # TR: Keyboard shortcut for "Lookup"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+L")))
    action.triggered.connect(parent.autotag)
    return action


@add_action(MainAction.VIEW_INFO)
def _create_view_info_action(parent):
    action = create_qaction(_("&Info…"), icontheme.lookup('picard-edit-tags'), parent)
    action.setEnabled(False)
    # TR: Keyboard shortcut for "Info"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+I")))
    action.triggered.connect(parent.view_info)
    return action


@add_action(MainAction.REFRESH)
def _create_refresh_action(parent):
    action = create_qaction(_("&Refresh"), icontheme.lookup('view-refresh', icontheme.ICON_SIZE_MENU), parent)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+R")))
    action.triggered.connect(parent.refresh)
    return action


@add_action(MainAction.TAGS_FROM_FILENAMES)
def _create_tags_from_filenames_action(parent):
    action = create_qaction(_("Tags From &File Names…"), icontheme.lookup('picard-tags-from-filename'), parent)
    action.setIconText(_("Parse File Names…"))
    action.setToolTip(_("Set tags based on the file names"))
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+T")))
    action.setEnabled(False)
    action.triggered.connect(parent.open_tags_from_filenames)
    return action


@add_action(MainAction.OPEN_COLLECTION_IN_BROWSER)
def _create_open_collection_in_browser_action(parent):
    action = create_qaction(_("&Open My Collections in Browser"), parent=parent)
    action.setEnabled(metabrainz_oauth_manager().is_logged_in())
    action.triggered.connect(parent.open_collection_in_browser)
    return action


@add_action(MainAction.VIEW_LOG)
def _create_view_log_action(parent):
    action = create_qaction(_("View &Error/Debug Log"), parent=parent)
    # TR: Keyboard shortcut for "View Error/Debug Log"
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+G")))
    action.triggered.connect(parent.show_log)
    return action


@add_action(MainAction.VIEW_HISTORY)
def _create_view_history_action(parent):
    action = create_qaction(_("View Activity &History"), parent=parent)
    # TR: Keyboard shortcut for "View Activity History"
    # On macOS ⌘+H is a system shortcut to hide the window. Use ⌘+Shift+H instead.
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+H") if IS_MACOS else _("Ctrl+H")))
    action.triggered.connect(parent.show_history)
    return action


@add_action(MainAction.PLAY)
def _create_play_file_action(parent):
    action = create_qaction(_("&Play"), icontheme.lookup('play'), parent)
    action.setStatusTip(_("Play selected files"))
    action.setEnabled(False)
    action.setShortcut(QtGui.QKeySequence(_("Ctrl+Shift+P")))
    action.triggered.connect(parent.play)
    return action


@add_action(MainAction.PLAY_FILE_EXTERNAL)
def _create_play_file_external_action(parent):
    action = create_qaction(_("Open in System &Media Player"), icontheme.lookup('play-music'), parent)
    action.setStatusTip(_("Play the file in your default media player"))
    action.setEnabled(False)
    action.triggered.connect(parent.play_file_external)
    return action


@add_action(MainAction.OPEN_FOLDER)
def _create_open_folder_action(parent):
    action = create_qaction(_("Open Containing &Folder"), icontheme.lookup('folder', icontheme.ICON_SIZE_MENU), parent)
    action.setStatusTip(_("Open the containing folder in your file explorer"))
    action.setEnabled(False)
    action.triggered.connect(parent.open_folder)
    return action


@add_action(MainAction.CHECK_UPDATE)
def _create_check_update_action(parent):
    if parent.tagger.autoupdate_enabled:
        action = create_qaction(_("&Check for Update…"), parent=parent)
        action.setMenuRole(QtGui.QAction.MenuRole.ApplicationSpecificRole)
        action.triggered.connect(parent.do_update_check)
    else:
        action = None
    return action


@add_action(MainAction.SHOW_SETUP_WIZARD)
def _create_show_setup_wizard_action(parent):
    action = create_qaction(_("Show Setup &Wizard…"), parent=parent)
    action.setMenuRole(QtGui.QAction.MenuRole.ApplicationSpecificRole)
    action.triggered.connect(partial(parent.show_setup_wizard, True))
    return action


@add_action(MainAction.SAVE_SESSION_AS)
def _create_save_session_action(parent):
    action = create_qaction(_("Save Session &As…"), icontheme.lookup('document-save'), parent)
    action.setStatusTip(_("Save the current session to a new file"))
    action.triggered.connect(parent.save_session_as)
    return action


@add_action(MainAction.SAVE_SESSION)
def _create_quick_save_session_action(parent):
    action = create_qaction(_("&Save Session"), icontheme.lookup('document-save'), parent)
    action.setStatusTip(_("Save the current session to the last used file"))
    action.triggered.connect(parent.quick_save_session)
    return action


@add_action(MainAction.LOAD_SESSION)
def _create_load_session_action(parent):
    action = create_qaction(_("&Load Session…"), icontheme.lookup('document-open'), parent)
    action.setStatusTip(_("Load a session file"))
    action.triggered.connect(parent.load_session)
    return action


@add_action(MainAction.NEW_SESSION)
def _create_close_session_action(parent):
    action = create_qaction(_("&New Session"), parent=parent)
    action.setStatusTip(_("Close the current session"))
    action.triggered.connect(parent.close_session)
    return action


@add_action(MainAction.CLEAR_RECENT_SESSIONS)
def _create_clear_recent_sessions_action(parent):
    action = create_qaction(_("Clear Recent Sessions"), parent=parent)
    action.setStatusTip(_("Clear all recent session entries"))
    action.triggered.connect(parent.clear_recent_sessions)
    return action
