# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2021-2023, 2025 Bob Swift
# Copyright (C) 2021-2025 Philipp Wolfer
# Copyright (C) 2021-2026 Laurent Monin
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
from copy import deepcopy
from functools import partial

from PyQt6 import (
    QtCore,
    QtGui,
    QtWidgets,
)

from picard import log
from picard.config import (
    SettingConfigSection,
    get_config,
)
from picard.const.defaults import (
    DEFAULT_COPY_TEXT,
    DEFAULT_NAMING_PRESET_ID,
    DEFAULT_SCRIPT_NAME,
)
from picard.i18n import (
    N_,
    gettext as _,
    gettext_constants,
)
from picard.script import (
    ScriptParser,
    get_file_naming_script_presets,
)
from picard.script.serializer import (
    FileNamingScriptInfo,
    ScriptSerializerImportExportError,
)
from picard.util import (
    get_base_title,
    icontheme,
    unique_numbered_title,
    webbrowser2,
)
from picard.util.display_title_base import HasDisplayTitle

from .previewdiff import (
    PreviewDiffDelegate,
    highlight_preview,
)
from .utils import (
    confirmation_dialog,
    populate_script_selection_combo_box,
    synchronize_vertical_scrollbars,
)

from picard.ui import (
    PicardDialog,
    SingletonDialog,
)
from picard.ui.colors import stylesheet_validation_error
from picard.ui.forms.ui_scripteditor import Ui_ScriptEditor
from picard.ui.forms.ui_scripteditor_details import Ui_ScriptDetails
from picard.ui.options.scripting import (
    OptionsCheckError,
    ScriptCheckError,
)
from picard.ui.theme import theme
from picard.ui.util import (
    add_accept_button,
    set_widget_fixed_width_for_text,
)
from picard.ui.widgets.scriptdocumentation import ScriptingDocumentationWidget


class ScriptFileError(OptionsCheckError):
    pass


class NotEmptyValidator(QtGui.QValidator):
    def validate(self, text: str | None, pos: int) -> tuple[QtGui.QValidator.State, str, int]:
        if text is None:
            text = ""
        if bool(text.strip()):
            state = QtGui.QValidator.State.Acceptable
        else:
            state = QtGui.QValidator.State.Intermediate  # so that field can be made empty temporarily
        return state, text, pos


class ScriptEditorDialog(PicardDialog, SingletonDialog, HasDisplayTitle):
    """File Naming Script Editor Page"""

    TITLE = N_("File naming script editor")
    modality = QtCore.Qt.WindowModality.NonModal

    help_url = 'doc_naming_script_edit'

    signal_save = QtCore.pyqtSignal()
    signal_update = QtCore.pyqtSignal()
    signal_selection_changed = QtCore.pyqtSignal()
    signal_index_changed = QtCore.pyqtSignal()

    Profile = namedtuple('Profile', ['id', 'title', 'script_id'])

    @classmethod
    def show_instance(cls, *args, **kwargs):
        if cls._instance:
            # Accommodate condition where OptionsPage closing may have destroyed the
            # ScriptEditorDialog instance without resetting the cls._instance property
            cls._instance.show()
            if not cls._instance.isVisible():
                cls._instance = None
        instance = super().show_instance(*args, **kwargs)

        # Manually set examples in case of re-using an existing instance of the dialog
        instance.examples = kwargs['examples']
        instance.update_examples()

        # Reset formatting lost when changing parent.
        instance.ui.label.setWordWrap(False)

        return instance

    def __init__(self, parent=None, examples=None):
        """Stand-alone file naming script editor.

        Args:
            parent (QMainWindow or OptionsPage, optional): Parent object. Defaults to None.
            examples (ScriptEditorExamples, required): Object containing examples to display. Defaults to None.
        """
        super().__init__(parent=parent)
        assert examples is not None
        self.examples = examples
        self._preview_mode = None

        self.set_window_title(self.display_title())
        self.loading = True
        self.ui = Ui_ScriptEditor()
        self.ui.setupUi(self)
        self.make_menu()

        self.ui.label.setWordWrap(False)

        self.installEventFilter(self)

        # Dialog buttons
        self.reset_button = self.ui.buttonbox.addButton(QtWidgets.QDialogButtonBox.StandardButton.Reset)
        self.reset_button.setToolTip(self.reset_action.toolTip())
        self.reset_button.clicked.connect(self.reload_from_config)

        self.save_button = add_accept_button(self.ui.buttonbox)
        self.save_button.setToolTip(self.save_action.toolTip())
        self.ui.buttonbox.accepted.connect(self.make_it_so)

        self.close_button = self.ui.buttonbox.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.close_button.setToolTip(self.close_action.toolTip())
        self.ui.buttonbox.rejected.connect(self.close)

        self.ui.buttonbox.addButton(QtWidgets.QDialogButtonBox.StandardButton.Help)
        self.ui.buttonbox.helpRequested.connect(self.show_help)

        # Prevent splitter from completely hiding editor or documentation panels
        self.ui.splitter_between_editor_and_documentation.setCollapsible(0, False)
        self.ui.splitter_between_editor_and_documentation.setCollapsible(1, False)

        # Prevent splitter from completely hiding before or after example panels
        self.ui.splitter_between_before_and_after.setCollapsible(0, False)
        self.ui.splitter_between_before_and_after.setCollapsible(1, False)

        # Add links to edit script metadata
        self.ui.script_title.installEventFilter(self)
        self.ui.script_title.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.ActionsContextMenu)
        self.ui.script_title.addAction(self.details_action)

        self.ui.file_naming_format.setEnabled(True)

        # Add documentation to frame
        doc_widget = ScriptingDocumentationWidget(include_link=False, parent=self)
        self.ui.documentation_frame_layout.addWidget(doc_widget)

        document = self.ui.file_naming_format.document()
        assert document is not None
        self._script_edit_pending = False
        document.contentsChange.connect(self._mark_script_edit)
        self.ui.file_naming_format.textChanged.connect(self._on_script_text_changed)
        self.ui.script_title.textChanged.connect(self.update_script_title)
        self.ui.script_title.setValidator(NotEmptyValidator(self.ui.script_title))

        self._sampled_example_files = []

        self.ui.example_filename_after.itemSelectionChanged.connect(self.match_before_to_after)
        self.ui.example_filename_before.itemSelectionChanged.connect(self.match_after_to_before)

        self.ui.preset_naming_scripts.currentIndexChanged.connect(
            partial(self.select_script, update_last_selected=True)
        )

        preview_lists = (self.ui.example_filename_before, self.ui.example_filename_after)
        synchronize_vertical_scrollbars(preview_lists)
        for view in preview_lists:
            view.setItemDelegate(PreviewDiffDelegate(view))
        theme.colors_changed.connect(self._on_colors_changed)

        self.toggle_documentation()  # Force update to display
        self.examples_current_row = -1

        self.selected_script_index = 0
        self.current_item_dict = None

        self.original_script_id = ''
        self.original_script_title = ''

        self.last_selected_id = ''

        self.load()
        self.loading = False

    def setParent(self, parent):
        """Custom setParent() method to check that parent is different to avoid display problems.

        Args:
            parent (object): Parent to set for the instance
        """
        if self.parent() != parent:
            flags = self.windowFlags() | QtCore.Qt.WindowType.Window
            super().setParent(parent, flags)

    def make_menu(self):
        """Build the menu bar."""
        config = get_config()
        main_menu = QtWidgets.QMenuBar()

        # File menu settings
        file_menu = main_menu.addMenu(_("&File"))
        file_menu.setToolTipsVisible(True)

        self.import_action = QtGui.QAction(_("&Import a script file"), self)
        self.import_action.setToolTip(_("Import a file as a new script"))
        self.import_action.setIcon(icontheme.lookup('document-open'))
        self.import_action.triggered.connect(self.import_script)
        file_menu.addAction(self.import_action)

        self.export_action = QtGui.QAction(_("&Export a script file"), self)
        self.export_action.setToolTip(_("Export the script to a file"))
        self.export_action.setIcon(icontheme.lookup('document-save'))
        self.export_action.triggered.connect(self.export_script)
        file_menu.addAction(self.export_action)

        self.reset_action = QtGui.QAction(_("&Reset all scripts"), self)
        self.reset_action.setToolTip(_("Reset all scripts to the saved values"))
        self.reset_action.setIcon(icontheme.lookup('view-refresh'))
        self.reset_action.triggered.connect(self.reload_from_config)
        file_menu.addAction(self.reset_action)

        self.save_action = QtGui.QAction(_("&Save and exit"), self)
        self.save_action.setToolTip(_("Save changes to the script settings and exit"))
        self.save_action.setIcon(icontheme.lookup('document-save'))
        self.save_action.triggered.connect(self.make_it_so)
        file_menu.addAction(self.save_action)

        self.close_action = QtGui.QAction(_("E&xit without saving"), self)
        self.close_action.setToolTip(_("Close the script editor without saving changes"))
        self.close_action.triggered.connect(self.close)
        file_menu.addAction(self.close_action)

        # Script menu settings
        script_menu = main_menu.addMenu(_("&Script"))
        script_menu.setToolTipsVisible(True)

        self.details_action = QtGui.QAction(_("View/Edit Script &Metadata"), self)
        self.details_action.setToolTip(_("Display the details for the script"))
        self.details_action.triggered.connect(self.view_script_details)
        self.details_action.setShortcut(QtGui.QKeySequence(_("Ctrl+M")))
        script_menu.addAction(self.details_action)

        self.add_action = QtWidgets.QMenu(_("Add a &new script"))
        self.add_action.setIcon(icontheme.lookup('add-item'))
        self.make_script_template_selector_menu()
        script_menu.addMenu(self.add_action)

        self.copy_action = QtGui.QAction(_("&Copy the current script"), self)
        self.copy_action.setToolTip(_("Save a copy of the script as a new script"))
        self.copy_action.setIcon(icontheme.lookup('edit-copy'))
        self.copy_action.triggered.connect(self.copy_script)
        script_menu.addAction(self.copy_action)

        self.delete_action = QtGui.QAction(_("&Delete the current script"), self)
        self.delete_action.setToolTip(_("Delete the script"))
        self.delete_action.setIcon(icontheme.lookup('list-remove'))
        self.delete_action.triggered.connect(self.delete_script)
        script_menu.addAction(self.delete_action)

        self.reset_current_script_action = QtGui.QAction(_("Rese&t current script"), self)
        self.reset_current_script_action.setToolTip(_("Discard changes and reset to the last saved version"))
        self.reset_current_script_action.setIcon(icontheme.lookup('view-refresh'))
        self.reset_current_script_action.triggered.connect(self.revert_script)
        script_menu.addAction(self.reset_current_script_action)

        # Display menu settings
        display_menu = main_menu.addMenu(_("&View"))
        display_menu.setToolTipsVisible(True)

        self.examples_action = QtGui.QAction(_("&Reload random example files"), self)
        self.examples_action.setToolTip(self.examples.get_tooltip_text())
        self.examples_action.setIcon(icontheme.lookup('view-refresh'))
        self.examples_action.triggered.connect(self.update_example_files)
        display_menu.addAction(self.examples_action)

        display_menu.addAction(self.ui.file_naming_format.wordwrap_action)
        display_menu.addAction(self.ui.file_naming_format.show_tooltips_action)

        self.docs_action = QtGui.QAction(_("&Show documentation"), self)
        self.docs_action.setToolTip(_("View the scripting documentation in a sidebar"))
        self.docs_action.triggered.connect(self.toggle_documentation)
        self.docs_action.setShortcut(QtGui.QKeySequence(_("Ctrl+H")))
        self.docs_action.setCheckable(True)
        self.docs_action.setChecked(config.persist["script_editor_show_documentation"])
        display_menu.addAction(self.docs_action)

        # Help menu settings
        help_menu = main_menu.addMenu(_("&Help"))
        help_menu.setToolTipsVisible(True)

        self.help_action = QtGui.QAction(_("&Help…"), self)
        self.help_action.setShortcut(QtGui.QKeySequence.StandardKey.HelpContents)
        self.help_action.triggered.connect(self.show_help)
        help_menu.addAction(self.help_action)

        self.scripting_docs_action = QtGui.QAction(_("&Scripting documentation…"), self)
        self.scripting_docs_action.setToolTip(_("Open the scripting documentation in your browser"))
        self.scripting_docs_action.triggered.connect(self.docs_browser)
        help_menu.addAction(self.scripting_docs_action)

        self.ui.layout_for_menubar.addWidget(main_menu)

    def make_script_template_selector_menu(self):
        """Update the sub-menu of available file naming script templates."""

        self.add_action.clear()

        def _add_menu_item(title, script):
            script_action = QtGui.QAction(title, self.add_action)
            script_action.triggered.connect(partial(self.new_script, script))
            self.add_action.addAction(script_action)

        # Add blank script template
        _add_menu_item(_("Empty / blank script"), f"$noop( {_('New Script')} )")

        # Add preset script templates
        for script_item in get_file_naming_script_presets():
            _add_menu_item(script_item['title'], script_item['script'])

    def load(self, reload=False):
        """Load initial configuration."""
        config = get_config()
        self.naming_scripts = config.setting['file_renaming_scripts']
        self.selected_script_id = config.setting['active_file_naming_script_id']
        if not self.selected_script_id or self.selected_script_id not in self.naming_scripts:
            self.selected_script_id = DEFAULT_NAMING_PRESET_ID
        self.last_selected_id = self.selected_script_id
        if not reload:
            self.examples.settings = config.setting
            self.original_script_id = self.selected_script_id
            self.original_script_title = self.all_scripts()[self.original_script_id]['title']
        self.selected_script_index = 0
        self.populate_script_selector()
        if not self.loading:
            self.select_script()

    def all_scripts(self, scripts=None):
        """Get dictionary of all current scripts.

        Returns:
            dict: All current scripts
        """
        return deepcopy(scripts if scripts is not None else self.naming_scripts)

    def reload_from_config(self):
        """Reload the scripts and selected script from the configuration."""
        if not confirmation_dialog(self, _("Reset all scripts to their last saved versions?")):
            return
        if self.unsaved_changes_in_profile_confirmation():
            self.load(reload=True)

    def revert_script(self):
        """Revert the current script to its last saved version from config."""
        if not confirmation_dialog(self, _("Reset the current script to its last saved version?")):
            return
        config = get_config()
        saved_scripts = config.setting['file_renaming_scripts']
        script_id = self.selected_script_id
        if script_id in saved_scripts:
            saved = saved_scripts[script_id]
            idx = self.ui.preset_naming_scripts.currentIndex()
            self.ui.preset_naming_scripts.setItemData(idx, saved)
            self.ui.preset_naming_scripts.setItemText(idx, saved['title'])
            self.naming_scripts[script_id] = saved
            self.select_script(save=False)

    def docs_browser(self):
        """Open the scriping documentation in a browser."""
        webbrowser2.open('doc_scripting')

    def eventFilter(self, object, event):
        """Process selected events."""
        evtype = event.type()
        if evtype in {QtCore.QEvent.Type.WindowActivate, QtCore.QEvent.Type.FocusIn}:
            self.update_examples()
        elif object == self.ui.script_title and evtype == QtCore.QEvent.Type.MouseButtonDblClick:
            self.details_action.trigger()
            return True
        return False

    def closeEvent(self, event):
        """Custom close event handler to check for unsaved changes."""
        self.save_geometry()
        if self.unsaved_changes_in_profile_confirmation():
            self.reset_script_in_settings()
            self.set_selector_states(save_enabled=True)
            event.ignore()
            super().closeEvent(event)
        else:
            event.ignore()

    def unsaved_changes_in_profile_confirmation(self):
        """Confirm reset of selected script in profile if it points to an unsaved script.

        Returns:
            bool: False if user chooses to cancel, otherwise True.
        """
        all_naming_scripts = self.all_scripts()
        profiles_with_scripts = self.scripts_in_profiles()
        for script_id in self.unsaved_scripts():
            profile = self.is_used_in_profile(script_id=script_id, profiles=profiles_with_scripts)
            if not profile:
                continue
            old_script_title = all_naming_scripts[script_id]['title']
            new_script_title = self.original_script_title
            if confirmation_dialog(
                self,
                _(
                    'At least one unsaved script has been attached to an option profile.\n\n'
                    '   Profile: {profile_title}\n'
                    '   Script: {old_script_title}\n\n'
                    'Continuing without saving will reset the selected script in the profile to:\n\n'
                    '   {new_script_title}\n\n'
                    'Are you sure that you want to continue?'
                ).format(
                    profile_title=profile.title,
                    old_script_title=old_script_title,
                    new_script_title=new_script_title,
                ),
            ):
                self.reset_script_in_profiles()
                break
            else:
                return False
        return True

    def reset_script_in_settings(self):
        """Reset the currently selected script if it was not saved and is no longer available."""
        config = get_config()
        unsaved = set(self.unsaved_scripts())
        if config.setting['active_file_naming_script_id'] in unsaved:
            config.setting['active_file_naming_script_id'] = self.original_script_id
        self.naming_scripts = config.setting['file_renaming_scripts']
        all_scripts = self.all_scripts()
        if self.selected_script_id not in all_scripts:
            if self.last_selected_id in all_scripts:
                self.selected_script_id = self.last_selected_id
            if self.selected_script_id not in all_scripts:
                self.selected_script_id = next(iter(all_scripts))
        script_text = all_scripts[self.selected_script_id]['script']
        self.update_examples(script_text=script_text)
        self.signal_selection_changed.emit()

    def reset_script_in_profiles(self):
        """Reset the selected script in profiles if it was not saved and is no longer available."""
        config = get_config()
        profiles_with_scripts = self.scripts_in_profiles()
        profiles_settings = config.profiles[SettingConfigSection.SETTINGS_KEY]
        for script_id in self.unsaved_scripts():
            profile = self.is_used_in_profile(script_id=script_id, profiles=profiles_with_scripts)
            if profile:
                profiles_settings[profile.id]['active_file_naming_script_id'] = self.original_script_id

    def unsaved_scripts(self):
        """Generate ID codes of scripts that have not been saved.

        Yields:
            str: ID code for the unsaved script
        """
        config = get_config()
        cfg_naming_scripts = config.setting['file_renaming_scripts']
        all_naming_scripts = self.all_scripts(scripts=cfg_naming_scripts)
        for script_id in self.naming_scripts.keys():
            if script_id not in all_naming_scripts:
                yield script_id

    def scripts_in_profiles(self):
        """Get list of script IDs saved to option profiles.

        Returns:
            list: List of Profile named tuples
        """
        profiles_list = []
        config = get_config()
        profiles = config.profiles[SettingConfigSection.PROFILES_KEY]
        profile_settings = config.profiles[SettingConfigSection.SETTINGS_KEY]
        for profile in profiles:
            settings = profile_settings[profile['id']]
            if 'active_file_naming_script_id' in settings:
                profiles_list.append(
                    self.Profile(
                        profile['id'],
                        profile['title'],
                        settings['active_file_naming_script_id'],
                    )
                )
        return profiles_list

    def update_script_text(self):
        """Updates the combo box item with changes to the current script."""
        selected, script_item = self.get_selected_index_and_item()
        script_item['script'] = self.get_script()
        self.update_combo_box_item(selected, script_item)

    def check_duplicate_script_title(self, new_title=None):
        """Checks the script title to see if it is a duplicate of an existing script title.
        If no title is provided, then it will be extracted from the item data for the
        currently selected script.

        Args:
            new_title (string, optional): New title to check. Defaults to None.

        Returns:
            bool: True if the title is unique, otherwise False.
        """
        selected, script_item = self.get_selected_index_and_item()
        title = script_item['title'] if new_title is None else new_title
        for i in range(self.ui.preset_naming_scripts.count()):
            if i == selected:
                continue
            if title == self.ui.preset_naming_scripts.itemData(i)['title']:
                return False
        return True

    def update_script_title(self):
        """Update the script selection combo box after updating the script title."""
        selected, script_item = self.get_selected_index_and_item()
        title = str(self.ui.script_title.text()).strip()
        if title:
            if self.check_duplicate_script_title(new_title=title):
                script_item['title'] = title
                self.update_combo_box_item(selected, script_item)
                self.save_script()
                self.signal_selection_changed.emit()
            else:
                self.display_error(OptionsCheckError(_("Error"), _("There is already a script with that title.")))
                self.ui.script_title.setFocus()
        else:
            self.display_error(OptionsCheckError(_("Error"), _("The script title must not be empty.")))
            self.ui.script_title.setText(script_item['title'])
            self.ui.script_title.setFocus()

    def populate_script_selector(self):
        """Populate the script selection combo box."""
        idx = populate_script_selection_combo_box(
            self.naming_scripts, self.selected_script_id, self.ui.preset_naming_scripts
        )
        self.set_selected_script_index(idx)

    def toggle_documentation(self):
        """Toggle the display of the scripting documentation sidebar."""
        checked = self.docs_action.isChecked()
        config = get_config()
        config.persist['script_editor_show_documentation'] = checked
        self.ui.documentation_frame.setVisible(checked)

    def view_script_details(self):
        """View and edit the metadata associated with the script."""
        self.current_item_dict = self.get_selected_item()
        details_page = ScriptDetailsEditor(self.current_item_dict, parent=self)
        details_page.signal_save.connect(self.update_from_details)
        details_page.show_modal()

    def update_from_details(self):
        """Update the script selection combo box and script list after updates from the script details dialog."""
        selected, script_item = self.get_selected_index_and_item()
        new_title = self.current_item_dict['title']
        old_title = script_item['title']
        if not self.check_duplicate_script_title(new_title=new_title):
            self.current_item_dict['title'] = old_title
        self.update_combo_box_item(selected, self.current_item_dict)
        self.ui.script_title.setText(new_title)
        self.save_script()

    def _set_combobox_index(self, idx):
        """Sets the index of the script selector combo box.

        Args:
            idx (int): New index position
        """
        widget = self.ui.preset_naming_scripts
        with QtCore.QSignalBlocker(widget):
            widget.setCurrentIndex(idx)
        self.selected_script_index = idx
        self.signal_index_changed.emit()

    def _insert_item(self, script_item):
        """Insert a new item into the script selection combo box and update the script list in the settings.

        Args:
            script_item (dict): File naming script to insert as produced by FileNamingScriptInfo().to_dict()
        """
        self.selected_script_id = script_item['id']
        self.naming_scripts[self.selected_script_id] = script_item
        idx = populate_script_selection_combo_box(
            self.naming_scripts,
            self.selected_script_id,
            self.ui.preset_naming_scripts,
        )
        self._set_combobox_index(idx)
        self.naming_scripts = self.get_scripts_dict()
        self.select_script(update_last_selected=False)
        self.save_script()

    def new_script_name(self, base_title=None):
        """Get new unique script name."""
        default_title = base_title if base_title is not None else gettext_constants(DEFAULT_SCRIPT_NAME)
        existing_titles = set(script['title'] for script in self.naming_scripts.values())
        return unique_numbered_title(default_title, existing_titles)

    def new_script(self, script):
        """Add a new script to the script selection combo box and script list."""
        script_item = FileNamingScriptInfo(script=script)
        script_item.title = self.new_script_name()
        self._insert_item(script_item.to_dict())

    def copy_script(self):
        """Add a copy of the script as a new editable script to the script selection combo box."""
        selected, script_item = self.get_selected_index_and_item()
        new_item = FileNamingScriptInfo.create_from_dict(script_dict=script_item).copy()

        base_title = "%s %s" % (get_base_title(script_item['title']), gettext_constants(DEFAULT_COPY_TEXT))
        new_item.title = self.new_script_name(base_title)

        self._insert_item(new_item.to_dict())

    def make_it_so(self):
        """Save the scripts and settings to configuration and exit."""
        script_item = self.get_selected_item()
        self.naming_scripts = self.get_scripts_dict()
        config = get_config()
        config.setting['file_renaming_scripts'] = self.naming_scripts
        # Re-read active ID after save, as it may have been repaired if the
        # previously active script was deleted.
        active_script_id = config.setting['active_file_naming_script_id']
        if script_item['id'] != active_script_id:
            if self._ask_activate_script(script_item['title']):
                config.setting['active_file_naming_script_id'] = script_item['id']
        self.selected_script_id = script_item['id']
        self.close()

    def _ask_activate_script(self, script_title):
        """Ask the user if they want to make the edited script the active one.

        Args:
            script_title (str): Title of the script being saved

        Returns:
            bool: True if user wants to activate the script
        """
        result = QtWidgets.QMessageBox.question(
            self,
            _("Activate script?"),
            _("The script \"%s\" is not the active file naming script. Do you want to make it active?") % script_title,
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        return result == QtWidgets.QMessageBox.StandardButton.Yes

    def get_scripts_dict(self):
        """Get dictionary of scripts from the combo box items suitable for saving to the configuration settings.

        Returns:
            dict: Dictionary of scripts
        """
        naming_scripts = {}
        for idx in range(self.ui.preset_naming_scripts.count()):
            script_item = self.ui.preset_naming_scripts.itemData(idx)
            naming_scripts[script_item['id']] = script_item
        return naming_scripts

    def get_script_item(self, idx):
        return self.ui.preset_naming_scripts.itemData(idx)

    def get_selected_index_and_item(self):
        idx = self.ui.preset_naming_scripts.currentIndex()
        return idx, self.get_script_item(idx)

    def get_selected_item(self):
        """Get the specified item from the script selection combo box.

        Returns:
            dict: File naming script dictionary as produced by FileNamingScriptInfo().to_dict()
        """
        return self.get_script_item(self.ui.preset_naming_scripts.currentIndex())

    def set_selected_script_id(self, id):
        """Select the script with the specified ID.

        Args:
            id (str): ID of the script to select
        """
        idx = 0
        for i in range(self.ui.preset_naming_scripts.count()):
            script_item = self.get_script_item(i)
            if script_item['id'] == id:
                idx = i
                break
        self.set_selected_script_index(idx)

    def set_selected_script_index(self, idx):
        """Select the script at the specified combo box index.

        Args:
            idx (int): Index of the script to select
        """
        self._set_combobox_index(idx)
        self.select_script()

    def select_script(self, update_last_selected=True, save=True):
        """Load the current script from the combo box into the editor."""
        self.selected_script_index, script_item = self.get_selected_index_and_item()
        # A title edit would save the previous script text into the newly selected item.
        with QtCore.QSignalBlocker(self.ui.script_title):
            self.ui.script_title.setText(script_item['title'])
        self.ui.file_naming_format.setPlainText(str(script_item['script']).strip())
        self.selected_script_id = script_item['id']
        if update_last_selected:
            self.last_selected_id = self.selected_script_id
        if not self.loading and save:
            self.save_script()
            self.signal_save.emit()
        self.set_button_states()
        self.update_examples()
        if not self.loading:
            self.signal_selection_changed.emit()

    def update_combo_box_item(self, idx, script_item):
        """Update the title and item data for the specified script selection combo box item.

        Args:
            idx (int): Index of the item to update
            script_item (dict): Updated file naming script information as produced by FileNamingScriptInfo().to_dict()
        """
        self.ui.preset_naming_scripts.setItemData(idx, script_item)
        title = script_item['title']
        self.ui.preset_naming_scripts.setItemText(idx, title)
        self.naming_scripts = self.get_scripts_dict()
        if not self.loading:
            self.signal_save.emit()

    def set_selector_states(self, save_enabled=True):
        """Set the script selector enabled states based on the save_enabled state of the currently selected
        item in the script selection combo box.

        Args:
            save_enabled (bool, optional): Allow selection of different script item. Defaults to True.
        """
        self.ui.preset_naming_scripts.setEnabled(save_enabled)

    def set_button_states(self, save_enabled=True):
        """Set the button states based on the readonly and deletable attributes of the currently selected
        item in the script selection combo box.

        Args:
            save_enabled (bool, optional): Allow updates to be saved to this item. Defaults to True.
        """
        selected = self.ui.preset_naming_scripts.currentIndex()
        if selected < 0:
            return

        # Script selectors
        self.set_selector_states(save_enabled=save_enabled)

        # Loading an invalid preset must still allow switching to another script.
        can_save = save_enabled and not self.ui.renaming_error.text()
        self.save_action.setEnabled(can_save)
        self.save_button.setEnabled(can_save)

        # Menu items
        self.add_action.setEnabled(save_enabled)
        self.copy_action.setEnabled(save_enabled)
        self.delete_action.setEnabled(save_enabled and self.ui.preset_naming_scripts.count() > 1)
        self.import_action.setEnabled(save_enabled)
        self.export_action.setEnabled(save_enabled)
        self.reset_current_script_action.setEnabled(
            save_enabled and self.selected_script_id in get_config().setting['file_renaming_scripts']
        )

    def match_after_to_before(self):
        """Sets the selected item in the 'after' list to the corresponding item in the 'before' list."""
        self.examples.synchronize_selected_example_lines(
            self.examples_current_row,
            self.ui.example_filename_before,
            self.ui.example_filename_after,
        )

    def match_before_to_after(self):
        """Sets the selected item in the 'before' list to the corresponding item in the 'after' list."""
        self.examples.synchronize_selected_example_lines(
            self.examples_current_row,
            self.ui.example_filename_after,
            self.ui.example_filename_before,
        )

    def delete_script(self):
        """Removes the currently selected script from the script selection combo box and script list."""
        profile = self.is_used_in_profile()
        if profile is not None:
            QtWidgets.QMessageBox(
                QtWidgets.QMessageBox.Icon.Warning,
                _("Error Deleting Script"),
                _("The script could not be deleted because it is used in one of the user profiles.\n\nProfile: %s")
                % profile.title,
                QtWidgets.QMessageBox.StandardButton.Ok,
                self,
            ).exec()
            return

        if confirmation_dialog(self, _("Are you sure that you want to delete the script?")):
            widget = self.ui.preset_naming_scripts
            idx = widget.currentIndex()
            with QtCore.QSignalBlocker(widget):
                widget.removeItem(idx)
            if idx >= widget.count():
                idx = widget.count() - 1
            self._set_combobox_index(idx)
            self.selected_script_index = idx
            self.naming_scripts = self.get_scripts_dict()
            self.select_script(update_last_selected=False)

    def is_used_in_profile(self, script_id=None, profiles=None):
        """Check if the script is included in any profile settings.

        Args:
            script_id (str, optional): ID of the script to check or ID of current script if not specified.
            profiles (list, optional): List of Profile named tuples.

        Returns:
            Profile: Named tuple of profile script information if the script is used in a profile otherwise None
        """
        if script_id is None:
            script_id = self.selected_script_id
        if profiles is None:
            profiles = self.scripts_in_profiles()
        for profile in profiles:
            if profile.script_id == script_id:
                return profile
        return None

    def save_script(self):
        """Saves changes to the current script to the script list and combo box item."""
        title = str(self.ui.script_title.text()).strip()
        if title:
            selected, script_item = self.get_selected_index_and_item()
            if self.check_duplicate_script_title(new_title=title):
                script_item['title'] = title
            script_item['script'] = self.get_script()
            self.update_combo_box_item(selected, script_item)
        else:
            self.display_error(OptionsCheckError(_("Error"), _("The script title must not be empty.")))

    def get_script(self):
        """Provides the text of the file naming script currently loaded into the editor.

        Returns:
            str: File naming script
        """
        return str(self.ui.file_naming_format.toPlainText()).strip()

    def update_example_files(self):
        """Update the before and after file naming examples list."""
        self.examples.update_sample_example_files()
        self.display_examples()

    def update_examples_for_settings(self):
        """Refresh the preview when Quick Settings or a profile changes Rename or Move."""
        settings = get_config().setting
        rename_files = settings['rename_files']
        move_files = settings['move_files']
        # Only a blank script changes validity when renaming is toggled.
        if not self.get_script() and bool(self.ui.renaming_error.text()) != rename_files:
            self.test(settings_changed=True)
        elif (rename_files, move_files) == self._preview_mode:
            return
        self.examples.update_examples(override={'rename_files': rename_files, 'move_files': move_files})
        self.display_examples()

    def update_examples(self, script_text=None):
        """Update the before and after file naming examples using the current file naming script in the editor."""
        if script_text is None:
            script_text = self.get_script()
        self.examples.update_examples(script_text=script_text)
        self.display_examples()

    def display_examples(self):
        """Update the display of the before and after file naming examples."""
        # The examples can reference the live settings, which already have the new values at signal time.
        self._preview_mode = (self.examples.settings['rename_files'], self.examples.settings['move_files'])
        self.examples_current_row = -1
        self.examples.update_example_listboxes(self.ui.example_filename_before, self.ui.example_filename_after)
        self._highlight_examples()
        if not self.loading:
            self.signal_update.emit()

    @QtCore.pyqtSlot()
    def _on_colors_changed(self):
        if self.ui.renaming_error.text():
            self.ui.renaming_error.setStyleSheet(stylesheet_validation_error())
        self._highlight_examples()

    def _highlight_examples(self):
        # Clearing the editor can leave the previous script's examples visible.
        script = self.get_script()
        valid = (
            not self.ui.renaming_error.text()
            and script == self.examples.script_text
            and (bool(script) or not self.examples.settings['rename_files'])
        )
        highlight_preview(self.ui.example_filename_before, self.ui.example_filename_after, valid=valid)

    def output_file_error(self, fmt, filename, msg):
        """Log file error and display error message dialog.

        Args:
            fmt (str): Format for the error type being displayed
            filename (str): Name of the file being imported or exported
            msg (str): Error message to display
        """
        log.error(fmt, filename, msg)
        error_message = _(fmt) % (filename, _(msg))
        self.display_error(ScriptFileError(_("File Error"), error_message))

    def import_script(self):
        """Import from an external text file to a new script. Import can be either a plain text script or
        a naming script package.
        """
        try:
            script_item = FileNamingScriptInfo().import_script(self)
        except ScriptSerializerImportExportError as error:
            self.output_file_error(error.format, error.filename, error.error_msg)
            return
        if script_item:
            title = script_item.title.strip()
            for id in self.naming_scripts:
                existing_script = self.naming_scripts[id]
                if title != existing_script['title']:
                    continue
                box = QtWidgets.QMessageBox()
                box.setIcon(QtWidgets.QMessageBox.Icon.Question)
                box.setWindowTitle(_("Confirm"))
                box.setText(
                    _(
                        "A script named \"{script_name}\" already exists.\n"
                        "\n"
                        "Do you want to overwrite it, add as a copy or cancel?"
                    ).format(
                        script_name=title,
                    )
                )
                box.setStandardButtons(
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.No
                    | QtWidgets.QMessageBox.StandardButton.Cancel
                )
                buttonY = box.button(QtWidgets.QMessageBox.StandardButton.Yes)
                buttonY.setText(_("Overwrite"))
                buttonN = box.button(QtWidgets.QMessageBox.StandardButton.No)
                buttonN.setText(_("Copy"))
                box.setDefaultButton(QtWidgets.QMessageBox.StandardButton.Cancel)
                box.exec()

                if box.clickedButton() == buttonY:
                    # Overwrite pressed
                    script_item.id = id
                elif box.clickedButton() == buttonN:
                    # Copy pressed
                    titles = [self.naming_scripts[id]['title'] for id in self.naming_scripts]
                    script_item.title = unique_numbered_title(title, titles)
                else:
                    return

            self._insert_item(script_item.to_dict())

    def export_script(self):
        """Export the current script to an external file. Export can be either as a plain text
        script or a naming script package.
        """
        selected = self.get_selected_item()
        script_item = FileNamingScriptInfo.create_from_dict(script_dict=selected, create_new_id=False)
        script_item.title = get_base_title(script_item.title)
        try:
            script_item.export_script(parent=self)
        except ScriptSerializerImportExportError as error:
            self.output_file_error(error.format, error.filename, error.error_msg)

    def _mark_script_edit(self):
        # setPlainText can emit two document changes but only one textChanged,
        # or none at all when the editor's signals are blocked.
        self._script_edit_pending = not self.ui.file_naming_format.signalsBlocked()

    def _on_script_text_changed(self):
        # Recoloring the syntax highlighter also emits textChanged, without a document edit.
        if self._script_edit_pending:
            self._script_edit_pending = False
            self.check_formats()

    def check_formats(self):
        """Checks for valid file naming script and settings, and updates the examples."""
        self.test()
        self.update_examples()

    def check_format(self):
        """Parse the file naming script and check for errors."""
        config = get_config()
        parser = ScriptParser()
        script_text = self.get_script()
        try:
            parser.eval(script_text)
        except Exception as e:
            raise ScriptCheckError("", str(e)) from None
        if config.setting['rename_files']:
            if not self.get_script():
                raise ScriptCheckError("", _("The file naming format must not be empty."))

    def display_error(self, error):
        """Display an error message for the specified error.

        Args:
            error (Exception): The exception to display.
        """
        # Ignore scripting errors, those are handled inline
        if not isinstance(error, ScriptCheckError):
            dialog = QtWidgets.QMessageBox(
                QtWidgets.QMessageBox.Icon.Warning,
                error.title,
                error.info,
                QtWidgets.QMessageBox.StandardButton.Ok,
                self,
            )
            dialog.exec()

    def test(self, *, settings_changed=False):
        """Parse the script and display any errors."""
        self.ui.renaming_error.setStyleSheet("")
        self.ui.renaming_error.setText("")
        allow_switch = True
        try:
            self.check_format()
            # A settings change can make a previously invalid draft acceptable.
            if not settings_changed or self.get_selected_item()['script'] != self.get_script():
                self.update_script_text()
        except ScriptCheckError as e:
            self.ui.renaming_error.setStyleSheet(stylesheet_validation_error())
            self.ui.renaming_error.setText(e.info)
            allow_switch = False
            if settings_changed:
                # Keep the selector enabled if the saved preset itself became invalid.
                saved = get_config().setting['file_renaming_scripts'].get(self.selected_script_id)
                allow_switch = bool(saved and str(saved['script']).strip() == self.get_script())
        self.set_button_states(save_enabled=allow_switch)


class ScriptDetailsEditor(PicardDialog, HasDisplayTitle):
    """View / edit the metadata details for a script."""

    NAME = 'scriptdetails'
    TITLE = N_("Script Details")

    signal_save = QtCore.pyqtSignal()

    def __init__(self, script_item, parent=None):
        """Script metadata viewer / editor.

        Args:
            script_item (dict): The script whose metadata is displayed
            parent (optional): The parent object, passed to PicardDialog
        """
        super().__init__(parent=parent)
        self.script_item = script_item
        self.ui = Ui_ScriptDetails()
        self.ui.setupUi(self)
        set_widget_fixed_width_for_text(self.ui.script_version, "00.00.00", padding=10)
        set_widget_fixed_width_for_text(self.ui.script_last_updated, "0000-00-00 00:00 UTC", padding=10)

        self.ui.buttonBox.accepted.connect(self.save_changes)
        self.ui.buttonBox.rejected.connect(self.close_window)
        self.ui.last_updated_now.clicked.connect(self.set_last_updated)

        self.ui.script_title.setText(self.script_item['title'])
        self.ui.script_author.setText(self.script_item['author'])
        self.ui.script_version.setText(self.script_item['version'])
        self.ui.script_last_updated.setText(self.script_item['last_updated'])
        self.ui.script_license.setText(self.script_item['license'])
        self.ui.script_description.setPlainText(self.script_item['description'])

        self.ui.buttonBox.setFocus()

        self.setWindowTitle(_(self.display_title()))
        self.skip_change_check = False

    def has_changed(self):
        """Check if the current script metadata has pending edits that have not been saved.

        Returns:
            bool: True if there are unsaved changes, otherwise false.
        """
        return (
            self.script_item['title'] != self.ui.script_title.text().strip()
            or self.script_item['author'] != self.ui.script_author.text().strip()
            or self.script_item['version'] != self.ui.script_version.text().strip()
            or self.script_item['license'] != self.ui.script_license.text().strip()
            or self.script_item['description'] != self.ui.script_description.toPlainText().strip()
        )

    def change_check(self):
        """Confirm whether the unsaved changes should be lost.

        Returns:
            bool: True if changes can be lost, otherwise False.
        """
        return confirmation_dialog(
            self,
            _("There are unsaved changes to the current metadata.\n\nDo you want to continue and lose these changes?"),
        )

    def set_last_updated(self):
        """Set the last updated value to the current timestamp."""
        self.ui.script_last_updated.setText(FileNamingScriptInfo.make_last_updated())
        self.ui.script_last_updated.setModified(True)

    def save_changes(self):
        """Update the script object with any changes to the metadata."""
        title = self.ui.script_title.text().strip()
        if not title:
            QtWidgets.QMessageBox(
                QtWidgets.QMessageBox.Icon.Critical,
                _("Error"),
                _("The script title must not be empty."),
                QtWidgets.QMessageBox.StandardButton.Ok,
                self,
            ).exec()
            return
        if self.has_changed():
            last_updated = self.ui.script_last_updated
            if not last_updated.isModified() or not last_updated.text().strip():
                self.set_last_updated()
            self.script_item['title'] = self.ui.script_title.text().strip()
            self.script_item['author'] = self.ui.script_author.text().strip()
            self.script_item['version'] = self.ui.script_version.text().strip()
            self.script_item['license'] = self.ui.script_license.text().strip()
            self.script_item['description'] = self.ui.script_description.toPlainText().strip()
            self.script_item['last_updated'] = self.ui.script_last_updated.text().strip()
            self.signal_save.emit()
        self.skip_change_check = True
        self.close_window()

    def close_window(self):
        """Close the script metadata editor window."""
        self.close()

    def closeEvent(self, event):
        """Custom close event handler to check for unsaved changes."""
        if self.skip_change_check or not self.has_changed() or (self.has_changed() and self.change_check()):
            event.accept()
        else:
            event.ignore()
