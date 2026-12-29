# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2007 Lukáš Lalinský
# Copyright (C) 2013-2015, 2018-2026 Laurent Monin
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Frederik “Freso” S. Olesen
# Copyright (C) 2017 Sophist-UK
# Copyright (C) 2018 Vishal Choudhary
# Copyright (C) 2019, 2021-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025-2026 Bob Swift
# Copyright (C) 2026 Bryan Roessler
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


from collections.abc import (
    Callable,
    Iterable,
)
from contextlib import contextmanager
from html import escape as html_escape
import os

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard import (
    PICARD_DISPLAY_NAME,
    log,
    tagger_instance,
)
from picard.config import (
    ConfigSection,
    get_config,
)
from picard.const import BUSY_CURSOR_FLASH_DELAY_MS
from picard.const.sys import (
    IS_LINUX,
    IS_SNAP,
)
from picard.env import parse_bool_env
from picard.i18n import gettext as _
from picard.util import (
    find_existing_path,
    run_executable,
)

from picard.ui.colors import interface_colors
from picard.ui.enums import MainAction
from picard.ui.theme import theme


def plugin_icon() -> QtGui.QIcon:
    """The generic plugin icon for the current theme."""
    icon = ":/images/plugin-dark.png" if theme.is_dark_theme else ":/images/plugin.png"
    return QtGui.QIcon(icon)


def _make_it_so_enabled() -> bool:
    """Return whether dialog accept buttons should use the "Make It So!" label.

    Enabled by default (preserving the long-standing Easter egg) and can be
    disabled at runtime by setting the ``PICARD_MAKE_IT_SO`` environment
    variable to a falsy value. There is deliberately no configuration option:
    the "Make It So!" reference does not translate well, so a user-facing
    setting would have no effect in many languages.
    """
    return parse_bool_env('PICARD_MAKE_IT_SO', default=True)


def add_accept_button(
    buttonbox: QtWidgets.QDialogButtonBox,
    role: QtWidgets.QDialogButtonBox.StandardButton = QtWidgets.QDialogButtonBox.StandardButton.Ok,
) -> QtWidgets.QPushButton:
    """Add the accept button to a dialog button box with Picard's themed label.

    Creates the standard accept button (``Ok`` by default) on ``buttonbox``.
    When ``role`` is ``Ok`` and the "Make It So!" Easter egg is enabled (see
    :func:`_make_it_so_enabled`, which is on by default and controlled by the
    ``PICARD_MAKE_IT_SO`` environment variable), the button is relabeled with
    the Star Trek themed "Make It So!" text. In any other case the standard
    button keeps its native, Qt-translated label. Centralizing this here gives
    every dialog consistent behavior. Returns the created button so callers can
    set tooltips, connect signals, etc.
    """
    button = buttonbox.addButton(role)
    # addButton() with a standard button always returns a valid button; assert
    # to satisfy the type checker (the stub types it as Optional) and callers.
    assert button is not None
    if role == QtWidgets.QDialogButtonBox.StandardButton.Ok and _make_it_so_enabled():
        button.setText(_("Make It So!"))
    return button


def open_local_path(path: str) -> None:
    url = QtCore.QUrl.fromLocalFile(path)
    if IS_SNAP:
        run_executable('xdg-open', url.toString())
    else:
        QtGui.QDesktopServices.openUrl(url)


def _find_existing_directory(path: str) -> str:
    """Return the closest existing parent of `path`, or an empty string if there is none.

    `find_existing_path()` can return a path that doesn't exist when even the
    topmost component is missing (e.g. a disconnected drive on Windows).
    """
    path = find_existing_path(path)
    return path if path and os.path.isdir(path) else ''


def find_starting_directory() -> str:
    """Return the configured starting directory, or the home directory if there is none."""
    config = get_config()
    if config.setting['starting_directory']:
        path = config.setting['starting_directory_path']
    else:
        path = QtCore.QDir.homePath()
    return _find_existing_directory(path)


class DirectoryHistory:
    """Directories remembered per key, stored as a dict option of a config section.

    Picard core uses `CORE_DIRECTORY_HISTORY`. Another storage, e.g. a plugin's
    own persist section, can be used by creating another instance and passing it
    as `history` to `FileDialog`, which keeps its keys out of the core namespace.

    `get_section` is called on each access, so the section is never kept around.
    The option must be registered in that section; a value that is not a dict
    is treated as an empty history.
    """

    def __init__(self, get_section: Callable[[], ConfigSection], option_name: str = 'file_dialog_directories'):
        self._get_section = get_section
        self._option_name = option_name

    def _directories(self) -> dict[str, str]:
        # Be tolerant of an unset or corrupted value: this runs when opening a dialog
        directories = self._get_section()[self._option_name]
        return dict(directories) if isinstance(directories, dict) else {}

    def get(self, key: str) -> str:
        path = self._directories().get(key, '')
        return path if isinstance(path, str) else ''

    def set(self, key: str, path: str) -> None:
        directories = self._directories()
        directories[key] = path
        self._get_section()[self._option_name] = directories


CORE_DIRECTORY_HISTORY = DirectoryHistory(lambda: get_config().persist)


def get_file_dialog_directory(
    history_key: str,
    history: DirectoryHistory | None = None,
    default_directory: str = "",
) -> str:
    """Return the directory the file dialog identified by `history_key` should start in.

    This is the directory last used with this key, or the closest existing
    parent of it. Without history, `default_directory` is returned: an empty
    string lets Qt choose, as for a dialog without history.
    """
    path = (history or CORE_DIRECTORY_HISTORY).get(history_key)
    return _find_existing_directory(path) or default_directory


def set_file_dialog_directory(history_key: str, path: str, history: DirectoryHistory | None = None) -> None:
    """Store `path` as the directory to start from the next time the file dialog identified by `history_key` is used."""
    (history or CORE_DIRECTORY_HISTORY).set(history_key, path)


def _remember_selection(
    history_key: str | None,
    selection: Iterable[str],
    history: DirectoryHistory | None = None,
) -> None:
    """Remember the location of the first selected path for the dialog identified by `history_key`.

    This is the directory containing the selection: for a directory selection it is
    its parent, so the dialog shows the previously selected directory next time.
    """
    if not history_key:
        return
    for path in selection:
        if path:
            set_file_dialog_directory(history_key, os.path.dirname(os.path.normpath(path)), history)
        break


def _filedialog_directory(
    directory: str | None,
    history_key: str | None,
    history: DirectoryHistory | None = None,
    default_directory: str = "",
) -> str:
    """Return the directory a dialog should start in.

    The explicit `directory` comes first, then the remembered one, then `default_directory`.
    """
    if directory:
        return directory
    if not history_key:
        return default_directory
    return get_file_dialog_directory(history_key, history, default_directory)


def apply_removal_overlay(pixmap: QtGui.QPixmap) -> QtGui.QPixmap:
    """Draw a dotted translucent red overlay signaling the image will be removed from tags."""
    overlaid = QtGui.QPixmap(pixmap)
    painter = QtGui.QPainter(overlaid)
    color = interface_colors.get_qcolor('tagstatus_removed')
    color.setAlpha(200)  # Translucent
    brush = QtGui.QBrush(color, QtCore.Qt.BrushStyle.Dense4Pattern)
    painter.fillRect(overlaid.rect(), brush)
    painter.end()
    return overlaid


def strikethrough_removal_text(text: str) -> str:
    """Style rich text as struck-through red, signaling removal from tags."""
    color = interface_colors.get_color('tagstatus_removed')
    return f'<span style="color:{color}; text-decoration:line-through;">{text}</span>'


def _picardize_caption(caption: str) -> str:
    return _("%s - %s") % (caption, PICARD_DISPLAY_NAME)


def _filedialog_caption(caption: str | None, default_caption: str = "") -> str:
    if not caption:
        caption = default_caption
    return _picardize_caption(caption)


def _filedialog_options(
    options: QtWidgets.QFileDialog.Option | None, default: QtWidgets.QFileDialog.Option | None = None
) -> QtWidgets.QFileDialog.Option:
    if options is None:
        # returns default flags or empty enum flag
        return default or QtWidgets.QFileDialog.Option(0)
    else:
        return options


class FileDialog(QtWidgets.QFileDialog):
    """Wrap QFileDialog & its static methods

    If `history_key` is given, the dialog starts in the directory last used with
    the same key (unless an explicit `directory` is given), and remembers the
    location of the selection when accepted. When nothing is remembered, it
    starts in `default_directory`, or where Qt chooses if that is empty.
    Keys are shared across sessions and must be stable identifiers, one per
    kind of selection.

    Picard core keys are stored in `CORE_DIRECTORY_HISTORY`. Pass another
    `DirectoryHistory` as `history` to keep the keys in a separate storage.
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        caption: str = "",
        directory: str = "",
        filter: str = "",
        history_key: str | None = None,
        history: DirectoryHistory | None = None,
        default_directory: str = "",
    ):
        if not caption:
            caption = _("Select a file or a directory")
        caption = _picardize_caption(caption)
        self._history_key = history_key
        self._history = history
        directory = _filedialog_directory(directory, history_key, history, default_directory)
        super().__init__(parent=parent, caption=caption, directory=directory, filter=filter)

    def done(self, result: int) -> None:
        if result == QtWidgets.QDialog.DialogCode.Accepted:
            _remember_selection(self._history_key, self.selectedFiles(), self._history)
        super().done(result)

    @staticmethod
    def getSaveFileName(
        parent: QtWidgets.QWidget | None = None,
        caption: str | None = "",
        directory: str | None = "",
        filter: str | None = "",
        initialFilter: str | None = "",
        options: QtWidgets.QFileDialog.Option | None = None,
        history_key: str | None = None,
        history: DirectoryHistory | None = None,
        default_directory: str = "",
    ):
        caption = _filedialog_caption(caption, _("Select a target file"))
        options = _filedialog_options(options)
        path, selected_filter = QtWidgets.QFileDialog.getSaveFileName(
            parent=parent,
            caption=caption,
            directory=_filedialog_directory(directory, history_key, history, default_directory),
            filter=filter,
            initialFilter=initialFilter,
            options=options,
        )
        _remember_selection(history_key, [path], history)
        return path, selected_filter

    @staticmethod
    def getOpenFileName(
        parent: QtWidgets.QWidget | None = None,
        caption: str | None = "",
        directory: str | None = "",
        filter: str | None = "",
        initialFilter: str | None = "",
        options: QtWidgets.QFileDialog.Option | None = None,
        history_key: str | None = None,
        history: DirectoryHistory | None = None,
        default_directory: str = "",
    ):
        caption = _filedialog_caption(caption, _("Select a file"))
        options = _filedialog_options(options)
        path, selected_filter = QtWidgets.QFileDialog.getOpenFileName(
            parent=parent,
            caption=caption,
            directory=_filedialog_directory(directory, history_key, history, default_directory),
            filter=filter,
            initialFilter=initialFilter,
            options=options,
        )
        _remember_selection(history_key, [path], history)
        return path, selected_filter

    @staticmethod
    def getOpenFileNames(
        parent: QtWidgets.QWidget | None = None,
        caption: str | None = "",
        directory: str | None = "",
        filter: str | None = "",
        initialFilter: str | None = "",
        options: QtWidgets.QFileDialog.Option | None = None,
        history_key: str | None = None,
        history: DirectoryHistory | None = None,
        default_directory: str = "",
    ):
        caption = _filedialog_caption(caption, _("Select one or more files"))
        options = _filedialog_options(options)
        paths, selected_filter = QtWidgets.QFileDialog.getOpenFileNames(
            parent=parent,
            caption=caption,
            directory=_filedialog_directory(directory, history_key, history, default_directory),
            filter=filter,
            initialFilter=initialFilter,
            options=options,
        )
        _remember_selection(history_key, paths, history)
        return paths, selected_filter

    @staticmethod
    def getExistingDirectory(
        parent: QtWidgets.QWidget | None = None,
        caption: str | None = "",
        directory: str | None = "",
        options: QtWidgets.QFileDialog.Option | None = None,
        history_key: str | None = None,
        history: DirectoryHistory | None = None,
        default_directory: str = "",
    ) -> str:
        caption = _filedialog_caption(caption, _("Select a directory"))
        options = _filedialog_options(options, default=QtWidgets.QFileDialog.Option.ShowDirsOnly)
        path = QtWidgets.QFileDialog.getExistingDirectory(
            parent=parent,
            caption=caption,
            directory=_filedialog_directory(directory, history_key, history, default_directory),
            options=options,
        )
        _remember_selection(history_key, [path], history)
        return path

    @staticmethod
    def getMultipleDirectories(
        parent: QtWidgets.QWidget | None = None,
        caption: str | None = "",
        directory: str = "",
        filter: str = "",
        history_key: str | None = None,
        history: DirectoryHistory | None = None,
        default_directory: str = "",
    ) -> tuple[str, ...]:
        """Custom file selection dialog which allows the selection
        of multiple directories.
        Depending on the platform, dialog may fallback on non-native.
        """
        if not caption:
            caption = _("Select one or more directories")
        file_dialog = FileDialog(
            parent=parent,
            caption=caption,
            directory=directory,
            filter=filter,
            history_key=history_key,
            history=history,
            default_directory=default_directory,
        )
        file_dialog.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
        file_dialog.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly)
        # The native dialog doesn't allow selecting >1 directory
        file_dialog.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog)
        for view in file_dialog.findChildren((QtWidgets.QListView, QtWidgets.QTreeView)):
            if isinstance(view.model(), QtGui.QFileSystemModel):
                view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)

        # Allow access to all mounted drives in the sidebar
        root_volume = "/"
        volume_paths = []
        for volume in QtCore.QStorageInfo.mountedVolumes():
            if volume.isValid() and volume.isReady():
                path = volume.rootPath()
                if volume.isRoot():
                    root_volume = path
                elif not IS_LINUX or (path.startswith("/media/") or path.startswith("/mnt/")):
                    volume_paths.append(path)
        paths = [
            root_volume,
            QtCore.QDir.homePath(),
            QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.MusicLocation),
        ]
        file_dialog.setSidebarUrls(QtCore.QUrl.fromLocalFile(p) for p in paths + sorted(volume_paths) if p)
        dirs = ()
        if file_dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            dirs = file_dialog.selectedFiles()
        return tuple(dirs)


def get_text_width(font: QtGui.QFont, text: str) -> int:
    """Calculate the pixel width of text rendered in the given font.

    Uses QFontMetrics to measure the text, ensuring the result adapts
    to the user's font size settings.
    """
    metrics = QtGui.QFontMetrics(font)
    return metrics.size(QtCore.Qt.TextFlag.TextSingleLine, text).width()


def _get_widget_text(widget) -> str:
    """Extract the current display text from a widget.

    For QComboBox, returns the longest item text to ensure the widget
    is wide enough for all options.

    For QSpinBox, computes the widest possible display string by
    considering prefix, suffix, min/max values, and special value text.
    """
    if isinstance(widget, QtWidgets.QSpinBox):
        font = widget.font()
        candidates = [
            str(widget.minimum()),
            str(widget.maximum()),
            widget.specialValueText(),
        ]
        number_text = max(candidates, key=lambda t: get_text_width(font, t))
        text = widget.prefix() + number_text + widget.suffix()
        return text
    if isinstance(widget, QtWidgets.QComboBox):
        longest = ''
        for i in range(widget.count()):
            text = widget.itemText(i)
            if len(text) > len(longest):
                longest = text
        return longest
    if hasattr(widget, 'text'):
        return widget.text()
    return ''


def set_widget_fixed_width_for_text(
    widget: QtWidgets.QWidget, reference_text: str | None = None, padding: int = 0
) -> None:
    """Set a widget's fixed width based on the pixel width of reference_text.

    Uses font metrics instead of hardcoded pixel widths, so the result
    adapts to the user's font size settings.

    Args:
        widget: The QWidget to resize.
        reference_text: A representative text string (e.g. "99999" for a
            5-digit number field).  If not provided, the widget's current
            text is used.
        padding: Extra pixels to add (e.g. for margins/borders).
    """
    if reference_text is None:
        reference_text = _get_widget_text(widget)
    width = get_text_width(widget.font(), reference_text) + padding
    widget.setFixedWidth(width)


def font_scaled_size(widget: QtWidgets.QWidget, width_chars: int, height_lines: int) -> QtCore.QSize:
    """Return a QSize scaled to the widget's font metrics.

    Args:
        widget: The QWidget whose font is used for measurement.
        width_chars: Desired width expressed as number of '0' characters.
        height_lines: Desired height expressed as number of text lines.
    """
    metrics = QtGui.QFontMetrics(widget.font())
    char_width = metrics.horizontalAdvance('0')
    line_height = metrics.height()
    return QtCore.QSize(char_width * width_chars, line_height * height_lines)


def qlistwidget_items(qlistwidget: QtWidgets.QListWidget) -> Iterable[QtWidgets.QListWidgetItem]:
    """Yield all items from a QListWidget"""
    for i in range(qlistwidget.count()):
        yield qlistwidget.item(i)


def changes_require_restart_warning(parent: QtWidgets.QWidget | None, warnings: list[str], notes=None):
    """Display a warning dialog about modified options requiring a restart"""
    if not warnings:
        return
    text = '<p><ul>'
    for warning in warnings:
        text += '<li>' + html_escape(warning) + '</li>'
    text += "</ul></p>"
    if notes:
        for note in notes:
            text += "<p><em>" + html_escape(note) + "</em></p>"
    text += "<p><strong>" + _("You have to restart Picard for the changes to take effect.") + "</strong></p>"
    QtWidgets.QMessageBox.warning(parent, _("Changes only applied on restart"), text)


def show_session_not_found_dialog(parent: QtWidgets.QWidget | None, path: str) -> None:
    """Show a friendly dialog for a missing session file.

    Parameters
    ----------
    parent : QWidget
        Parent widget for the dialog.
    path : str
        Full path of the missing session file to show to the user.
    """
    QtWidgets.QMessageBox.warning(
        parent,
        _("Load Session"),
        _('The session file "%(path)s" was not found.') % {'path': path},
    )


def menu_builder(
    menu: QtWidgets.QMenu, main_actions, *args: QtGui.QAction | QtWidgets.QMenu | MainAction | str | None
) -> None:
    """Adds each argument to menu, depending on their type"""
    for arg in args:
        if arg is None:
            continue
        if arg == '-':
            menu.addSeparator()
        elif isinstance(arg, QtWidgets.QMenu):
            menu.addMenu(arg)
        elif isinstance(arg, MainAction) and main_actions[arg]:
            menu.addAction(main_actions[arg])
        elif isinstance(arg, QtGui.QAction):
            menu.addAction(arg)
        else:
            log.error('Invalid menu action: %r', arg)


def busy_cursor_start() -> None:
    """Show the application-wide busy (wait) cursor.

    Pushes a wait cursor onto Qt's override-cursor stack. Must be paired with a
    matching :func:`busy_cursor_stop`. Use this for operations that have a clear
    completion point (typically an async callback) where the cursor should stay
    busy for the whole duration; for fire-and-forget actions whose completion is
    not tracked, use :func:`flash_busy_cursor` instead.

    Qt's override cursor behaves consistently across Linux, macOS and Windows.
    """
    tagger = tagger_instance()
    tagger.setOverrideCursor(QtGui.QCursor(QtCore.Qt.CursorShape.WaitCursor))


def busy_cursor_stop() -> None:
    """Restore the cursor after a :func:`busy_cursor_start`.

    Pops the wait cursor previously pushed by :func:`busy_cursor_start`.
    """
    tagger = tagger_instance()
    tagger.restoreOverrideCursor()


def flash_busy_cursor(msecs: int | None = None) -> None:
    """Briefly show the busy cursor to acknowledge an asynchronous action.

    Shows the application busy cursor immediately and schedules its automatic
    restoration after ``msecs`` milliseconds. This is meant for background
    operations (e.g. a MusicBrainz lookup) whose completion time is unknown and
    where the user is still expected to interact: it gives immediate "something
    happened" feedback without trapping the user under a busy cursor.

    Args:
        msecs: How long to keep the busy cursor, in milliseconds. Defaults to
            :data:`picard.const.BUSY_CURSOR_FLASH_DELAY_MS`. This is currently a
            constant but is read here (rather than at call sites) so it can be
            promoted to a user-configurable option later without touching
            callers.
    """
    if msecs is None:
        msecs = BUSY_CURSOR_FLASH_DELAY_MS
    busy_cursor_start()
    QtCore.QTimer.singleShot(msecs, busy_cursor_stop)


def is_keyboard_context_menu_event(event: QtGui.QContextMenuEvent) -> bool:
    """Return whether a ``QContextMenuEvent`` was triggered by the keyboard.

    The keyboard "context menu"/"menu" key (and Shift+F10) makes Qt synthesize a
    :class:`~PyQt6.QtGui.QContextMenuEvent` whose position does **not** track the
    mouse cursor. Callers use this to decide whether to anchor the menu at the
    current selection instead of at ``event.pos()``.
    """
    return event.reason() == QtGui.QContextMenuEvent.Reason.Keyboard


def context_menu_item(
    view: QtWidgets.QListWidget | QtWidgets.QTreeWidget | QtWidgets.QTableWidget,
    event: QtGui.QContextMenuEvent,
) -> QtWidgets.QListWidgetItem | QtWidgets.QTreeWidgetItem | QtWidgets.QTableWidgetItem | None:
    """Return the item a ``contextMenuEvent`` targets on an item-based widget.

    For mouse events this is the item under ``event.pos()``. For keyboard events
    the position is meaningless, so the current item is used instead (otherwise
    ``itemAt()`` would miss the selected row and the menu would not appear).
    """
    if is_keyboard_context_menu_event(event):
        return view.currentItem()
    return view.itemAt(event.pos())


def keyboard_menu_anchor_global_pos(widget: QtWidgets.QWidget) -> QtCore.QPoint:
    """Compute a sensible global anchor position for a keyboard-triggered menu.

    Given the widget the context menu belongs to, return the global point where
    the menu should be shown when triggered by the keyboard. The anchor is chosen
    based on the widget's current state, in order of preference:

    - Header views (:class:`QHeaderView`): just below the header's top-left, so
      the menu drops down from the header.
    - Item views (:class:`QAbstractItemView`): the bottom-left of the current
      item's rectangle, so the menu drops down from the selected row/cell. Falls
      back to the viewport's top-left when there is no current item.
    - Text edits exposing ``cursorRect()`` (e.g. :class:`QPlainTextEdit`,
      :class:`QTextEdit`): the bottom-left of the text cursor rectangle.
    - Any other widget: the widget's top-left corner.

    Args:
        widget: The widget receiving the context-menu request.

    Returns:
        The global :class:`~PyQt6.QtCore.QPoint` to pass to ``QMenu.exec()``.
    """
    # Header views come first because QHeaderView is a QAbstractItemView subclass
    # but has no meaningful "current" item for keyboard navigation.
    if isinstance(widget, QtWidgets.QHeaderView):
        return widget.mapToGlobal(QtCore.QPoint(0, widget.height()))

    # Item views: anchor at the current item (or the viewport origin if none).
    if isinstance(widget, QtWidgets.QAbstractItemView):
        viewport = widget.viewport() or widget
        index = widget.currentIndex()
        anchor = widget.visualRect(index).bottomLeft() if index.isValid() else QtCore.QPoint(0, 0)
        return viewport.mapToGlobal(anchor)

    # Text edits: anchor at the caret. cursorRect() is in viewport coordinates.
    cursor_rect = getattr(widget, 'cursorRect', None)
    if callable(cursor_rect):
        viewport = getattr(widget, 'viewport', lambda: widget)() or widget
        return viewport.mapToGlobal(cursor_rect().bottomLeft())

    # Fallback: top-left corner of the widget.
    return widget.mapToGlobal(QtCore.QPoint(0, 0))


def context_menu_global_pos(widget: QtWidgets.QWidget, event: QtGui.QContextMenuEvent) -> QtCore.QPoint:
    """Return the global position to show a context menu for ``event``.

    For mouse-triggered events this is ``event.globalPos()``. For keyboard-triggered
    events (the context-menu/menu key) the mouse position is meaningless, so the
    menu is anchored at the widget's current selection via
    :func:`keyboard_menu_anchor_global_pos`.

    Args:
        widget: The widget whose ``contextMenuEvent`` is being handled.
        event: The :class:`~PyQt6.QtGui.QContextMenuEvent` received.

    Returns:
        The global :class:`~PyQt6.QtCore.QPoint` to pass to ``QMenu.exec()``.
    """
    if is_keyboard_context_menu_event(event):
        return keyboard_menu_anchor_global_pos(widget)
    return event.globalPos()


@contextmanager
def keep_cursor_after_removal(view: QtWidgets.QListView):
    """Make the removal of the selected rows of a list leave the cursor in place.

    With extended selection Qt moves the current row to the previous one and
    clears the selection when rows are removed. The usual expectation in lists
    is that the row following the removed ones becomes current, or the previous
    row if the removed rows were the last ones.

    Wrap the removal of the selected rows in this context manager::

        with keep_cursor_after_removal(view):
            remove_the_selected_rows()
    """
    rows = {index.row() for index in view.selectedIndexes()}
    model = view.model()
    candidates = []
    if rows and model is not None:
        # Out of range rows give invalid indexes, skipped below
        candidates = [QtCore.QPersistentModelIndex(model.index(row, 0)) for row in (max(rows) + 1, min(rows) - 1)]
    try:
        yield
    finally:
        neighbor = next((c for c in candidates if c.isValid()), None)
        if neighbor is not None:
            view.setCurrentIndex(QtCore.QModelIndex(neighbor))
