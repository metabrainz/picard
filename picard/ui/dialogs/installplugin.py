# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2025-2026 Philipp Wolfer
# Copyright (C) 2026 Bob Swift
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


from collections.abc import Callable
import os

from PyQt6 import (
    QtCore,
    QtWidgets,
)

from picard import log
from picard.i18n import (
    gettext as _,
)
from picard.plugin3.asyncops.manager import AsyncPluginManager
from picard.plugin3.categories import PluginCategorySet
from picard.plugin3.installable import (
    LocalInstallablePlugin,
    RegistryInstallablePlugin,
    UrlInstallablePlugin,
)
from picard.plugin3.manager import PluginSignatureError
from picard.plugin3.registry import RegistryPlugin

from picard.ui import PicardDialog
from picard.ui.colors import interface_colors
from picard.ui.dialogs.installconfirm import InstallConfirmDialog
from picard.ui.dialogs.plugin_error import show_plugin_error
from picard.ui.dialogs.plugininfo import PluginInfoDialog
from picard.ui.theme import theme
from picard.ui.util import (
    FileDialog,
    context_menu_global_pos,
    context_menu_item,
    font_scaled_size,
)
from picard.ui.widgets.pluginformat import unsupported_interface_text


render_markdown: Callable[[str], str] | None = None

try:
    from markdown import markdown as render_markdown  # type: ignore[unresolved-import,no-redef]
except ImportError:
    pass


# Tab positions
TAB_REGISTRY = 0
TAB_URL = 1
TAB_LOCAL = 2


class PluginTableWidget(QtWidgets.QTableWidget):
    """Table widget that resolves the target item and position for context menus.

    Handling ``contextMenuEvent`` gives access to the event, so both mouse and
    keyboard requests are resolved consistently via
    :func:`~picard.ui.util.context_menu_item` and
    :func:`~picard.ui.util.context_menu_global_pos`.
    """

    #: Emitted with (item, global_pos) when a context menu is requested.
    context_menu_requested = QtCore.pyqtSignal(object, QtCore.QPoint)

    def contextMenuEvent(self, event):
        item = context_menu_item(self, event)
        if item is not None:
            self.context_menu_requested.emit(item, context_menu_global_pos(self, event))
        event.accept()


class InstallPluginDialog(PicardDialog):
    """Dialog for installing plugins."""

    defaultsize = QtCore.QSize(500, 300)
    plugin_installed = QtCore.pyqtSignal(str)  # Emits plugin_id when installed

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_("Install Plugin"))
        self.setMinimumSize(font_scaled_size(self, 60, 20))

        # Cache frequently accessed objects
        self.plugin_manager = self.tagger.get_plugin_manager()
        self._local_path_valid = False

        self.setup_ui()

        # Fetch registry on dialog open, fallback to cache if network fails
        log.debug('InstallPluginDialog: Fetching registry on dialog open')

        def on_registry_fetched(success, error):
            if success:
                self._load_registry_plugins()
            else:
                log.debug('InstallPluginDialog: Registry fetch failed: %s', error)

        self.plugin_manager._registry.fetch_registry(use_cache=True, callback=on_registry_fetched)

    def setup_ui(self):
        """Setup the dialog UI."""
        layout = QtWidgets.QVBoxLayout(self)

        # Tab widget for different install methods
        self.tab_widget = QtWidgets.QTabWidget()
        layout.addWidget(self.tab_widget)

        # Registry tab
        registry_widget = QtWidgets.QWidget()
        registry_layout = QtWidgets.QVBoxLayout(registry_widget)

        # Search/filter controls
        search_layout = QtWidgets.QHBoxLayout()
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText(_("Search plugins…"))
        self.search_edit.textChanged.connect(self._filter_plugins)
        search_layout.addWidget(self.search_edit)

        self.category_combo = QtWidgets.QComboBox()
        self.category_combo.addItem(_("All Categories"), "")
        self.category_combo.currentTextChanged.connect(self._filter_plugins)
        search_layout.addWidget(self.category_combo)

        registry_layout.addLayout(search_layout)

        # Plugin table
        self.plugin_table = PluginTableWidget()
        self.plugin_table.setColumnCount(3)
        self.plugin_table.setHorizontalHeaderLabels([_("Trust"), _("Name"), _("Categories")])
        self.plugin_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.plugin_table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.plugin_table.setAlternatingRowColors(True)
        self.plugin_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.plugin_table.context_menu_requested.connect(self._show_context_menu)
        self.plugin_table.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.plugin_table.itemSelectionChanged.connect(self._validate_input)

        # Set column widths
        header = self.plugin_table.horizontalHeader()
        header.setStretchLastSection(True)
        header.resizeSection(0, 60)  # Trust column
        header.resizeSection(1, 250)  # Name column

        registry_layout.addWidget(self.plugin_table)

        instructions = QtWidgets.QLabel(_("Double-click a plugin for detailed information."))
        registry_layout.addWidget(instructions)

        self.tab_widget.addTab(registry_widget, _("Registry"))

        # URL tab
        url_widget = QtWidgets.QWidget()
        url_layout = QtWidgets.QVBoxLayout(url_widget)

        url_group = QtWidgets.QGroupBox(_("Install from URL"))
        url_form = QtWidgets.QFormLayout(url_group)

        self.url_edit = QtWidgets.QLineEdit()
        self.url_edit.setPlaceholderText(_("https://github.com/user/plugin"))
        url_form.addRow(_("Git URL:"), self.url_edit)

        self.ref_edit = QtWidgets.QLineEdit()
        self.ref_edit.setPlaceholderText(_("main"))
        url_form.addRow(_("Ref/Tag:"), self.ref_edit)

        url_layout.addWidget(url_group)
        url_layout.addStretch()
        self.tab_widget.addTab(url_widget, _("URL"))

        # Local directory tab
        local_widget = QtWidgets.QWidget()
        local_layout = QtWidgets.QVBoxLayout(local_widget)

        local_group = QtWidgets.QGroupBox(_("Install from Local Directory"))
        local_form = QtWidgets.QFormLayout(local_group)

        # Directory path with browse button
        path_layout = QtWidgets.QHBoxLayout()
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText(_("/path/to/plugin/directory"))
        path_layout.addWidget(self.path_edit)

        browse_button = QtWidgets.QPushButton()
        icon = self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_DirOpenIcon)
        browse_button.setIcon(icon)
        browse_button.setAccessibleName(_("Select directory"))
        browse_button.setToolTip(_("Select directory"))
        browse_button.clicked.connect(self._browse_directory)
        path_layout.addWidget(browse_button)

        local_form.addRow(_("Directory:"), path_layout)

        self.local_ref_edit = QtWidgets.QLineEdit()
        self.local_ref_edit.setPlaceholderText(_("main"))
        local_form.addRow(_("Ref/Tag:"), self.local_ref_edit)

        self.no_git_checkbox = QtWidgets.QCheckBox(_("Load in-place (ignore git)"))
        self.no_git_checkbox.setToolTip(
            _(
                "If checked, the plugin will be loaded directly from disk without git features "
                "(no updates, no ref switching). Useful for active development."
            )
        )
        self.no_git_checkbox.setEnabled(False)
        self.no_git_checkbox.toggled.connect(self._validate_local_path)
        local_form.addRow("", self.no_git_checkbox)

        local_layout.addWidget(local_group)
        local_layout.addStretch()
        self.tab_widget.addTab(local_widget, _("Local"))

        # Warning label
        self.warning_label = QtWidgets.QLabel()
        self._apply_warning_style()
        self.warning_label.setWordWrap(True)
        self.warning_label.hide()
        layout.addWidget(self.warning_label)
        theme.colors_changed.connect(self._apply_warning_style)

        # Progress bar
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        # Status label
        self.status_label = QtWidgets.QLabel()
        layout.addWidget(self.status_label)

        # Buttons
        button_box = QtWidgets.QDialogButtonBox()
        self.install_button = QtWidgets.QPushButton(_("Install…"))
        button_box.addButton(self.install_button, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        button_box.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self._install_plugin)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        # Local tab status label (shown below the group box)
        self.local_status_label = QtWidgets.QLabel()
        self.local_status_label.setWordWrap(True)
        self.local_status_label.hide()
        local_layout.insertWidget(1, self.local_status_label)

        # Connect input changes to validation
        self.url_edit.textChanged.connect(self._validate_input)
        self.path_edit.textChanged.connect(self._validate_local_path)
        self.local_ref_edit.textChanged.connect(self._validate_input)
        self.tab_widget.currentChanged.connect(self._validate_input)
        self._load_registry_plugins()
        self._validate_input()

    def _apply_warning_style(self):
        """Apply warning color stylesheet from current interface colors."""
        self.warning_label.setStyleSheet("color: %s; font-weight: bold;" % interface_colors.get_color('log_warning'))

    def _validate_input(self):
        """Validate input and update UI."""
        current_tab = self.tab_widget.currentIndex()

        if current_tab == TAB_REGISTRY:  # Registry tab
            selected = self.plugin_table.currentRow() >= 0
            self.install_button.setEnabled(selected)
        elif current_tab == TAB_URL:  # URL tab
            url = self.url_edit.text().strip()
            self.install_button.setEnabled(bool(url))
            if url:
                self._check_trust_level(url)
        else:  # TAB_LOCAL - Local directory tab
            self.install_button.setEnabled(self._local_path_valid)

    def _validate_local_path(self, *args):
        """Validate local path and update Ref/Tag field and status."""
        if getattr(self, '_validating_local_path', False):
            return
        self._validating_local_path = True
        try:
            self._do_validate_local_path()
        finally:
            self._validating_local_path = False

    def _do_validate_local_path(self):
        """Internal validation logic for local path."""
        path = self.path_edit.text().strip()
        self._local_path_valid = False
        no_git = self.no_git_checkbox.isChecked()

        if not path:
            self.local_ref_edit.setEnabled(True)
            self.no_git_checkbox.setEnabled(False)
            self.local_status_label.hide()
        elif not os.path.isdir(path):
            self.local_ref_edit.setEnabled(False)
            self.no_git_checkbox.setEnabled(False)
            self.local_status_label.setStyleSheet("color: %s;" % interface_colors.get_color('log_error'))
            self.local_status_label.setText(_("The selected path is not a directory."))
            self.local_status_label.show()
        elif not os.path.isfile(os.path.join(path, "MANIFEST.toml")):
            self.local_ref_edit.setEnabled(False)
            self.no_git_checkbox.setEnabled(False)
            self.local_status_label.setStyleSheet("color: %s;" % interface_colors.get_color('log_error'))
            self.local_status_label.setText(_("The directory does not contain a MANIFEST.toml file."))
            self.local_status_label.show()
        elif not os.path.exists(os.path.join(path, ".git")):
            self.local_ref_edit.setEnabled(False)
            self.local_ref_edit.clear()
            self.no_git_checkbox.setEnabled(False)
            # Block signals to avoid re-triggering _validate_local_path
            with QtCore.QSignalBlocker(self.no_git_checkbox):
                self.no_git_checkbox.setChecked(False)
            self.local_status_label.setStyleSheet("color: %s;" % interface_colors.get_color('log_warning'))
            self.local_status_label.setText(
                _(
                    "This plugin is not managed by git. "
                    "It will be installed as a local non-git plugin without version management or updates."
                )
            )
            self.local_status_label.show()
            self._local_path_valid = True
        elif no_git:
            self.local_ref_edit.setEnabled(False)
            if self.local_ref_edit.text():
                self.local_ref_edit.clear()
            self.no_git_checkbox.setEnabled(True)
            self.local_status_label.setStyleSheet("color: %s;" % interface_colors.get_color('log_warning'))
            self.local_status_label.setText(
                _(
                    "Git features (updates, refs) will be disabled. "
                    "The plugin will be loaded directly from this directory."
                )
            )
            self.local_status_label.show()
            self._local_path_valid = True
        else:
            self.local_ref_edit.setEnabled(True)
            self.no_git_checkbox.setEnabled(True)
            self.local_status_label.hide()
            self._local_path_valid = True

        self._validate_input()

    def _load_registry_plugins(self):
        """Load plugins from registry."""
        try:
            registry = self.plugin_manager._registry
            plugins = registry.list_plugins()

            # Populate categories (clear existing entries first to avoid duplicates)
            self.category_combo.clear()
            self.category_combo.addItem(_("All Categories"), "")
            categories = PluginCategorySet()
            for plugin in plugins:
                categories.update(plugin.get('categories', []))

            for category, title in categories.items():
                self.category_combo.addItem(title, category)

            self._all_plugins = sorted(plugins)
            self._filter_plugins()
        except Exception as e:
            log.error('Failed to load registry plugins: %s', e)

    def _filter_plugins(self):
        """Filter plugins based on search and category."""
        if not hasattr(self, '_all_plugins'):
            return

        search_text = self.search_edit.text().lower()
        category = self.category_combo.currentData()

        # Get installed plugin UUIDs
        installed_uuids = self._get_installed_plugin_uuids()

        self.plugin_table.setRowCount(0)

        trust_badges = {
            'official': '🛡️',
            'trusted': '✓',
            'community': '⚠️',
            'unregistered': '🔓',
        }

        trust_tooltips = {
            'official': _("Official plugin - reviewed by Picard team"),
            'trusted': _("Trusted plugin - from known developers"),
            'community': _("Community plugin - not reviewed"),
            'unregistered': _("Unregistered plugin - not in official registry"),
        }

        for plugin in self._all_plugins:
            # Create registry plugin wrapper for i18n support
            registry_plugin = RegistryPlugin(plugin)

            # Skip if already installed
            if registry_plugin.uuid and registry_plugin.uuid in installed_uuids:
                continue

            # Category filter
            if category and category not in registry_plugin.categories:
                continue

            # Search filter
            if search_text:
                searchable = f"{registry_plugin.name_i18n()} {registry_plugin.description_i18n()} {' '.join(registry_plugin.categories)}".lower()
                if search_text not in searchable:
                    continue

            row = self.plugin_table.rowCount()
            self.plugin_table.insertRow(row)

            # Trust level column
            trust_text = trust_badges.get(registry_plugin.trust_level, '?')
            trust_tooltip = trust_tooltips.get(registry_plugin.trust_level, registry_plugin.trust_level)
            if registry_plugin.signing_keys:
                # Mark signed plugins; a lock with a pen denotes a required
                # signature, a plain key denotes an optional (warn-only) one.
                if registry_plugin.require_signature:
                    trust_text += ' 🔏'
                    trust_tooltip += '\n' + _(
                        "Signature required: checked against the registry's keys on install and update"
                    )
                else:
                    trust_text += ' 🔑'
                    trust_tooltip += '\n' + _("Signed: checked against the registry's keys on install and update")
            trust_item = QtWidgets.QTableWidgetItem(trust_text)
            trust_item.setToolTip(trust_tooltip)
            trust_item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            trust_item.setData(QtCore.Qt.ItemDataRole.UserRole, plugin)
            self.plugin_table.setItem(row, 0, trust_item)

            # Name column
            registry_plugin = RegistryPlugin(plugin)
            name_item = QtWidgets.QTableWidgetItem(registry_plugin.name_i18n() or registry_plugin.id)
            desc = registry_plugin.description_i18n()

            # Build tooltip with description and click hint
            tooltip_parts = []
            if desc:
                if render_markdown:
                    html_desc = render_markdown(desc, output_format='html')
                    tooltip_parts.append(html_desc)
                else:
                    tooltip_parts.append(desc)

            tooltip_parts.append(_("Double-click to view detailed plugin information"))
            name_item.setToolTip('\n\n'.join(tooltip_parts))

            self.plugin_table.setItem(row, 1, name_item)

            # Categories column
            cat_item = QtWidgets.QTableWidgetItem(str(PluginCategorySet(registry_plugin.categories)))
            self.plugin_table.setItem(row, 2, cat_item)

    def _get_installed_plugin_uuids(self):
        """Get set of installed plugin UUIDs."""
        installed_uuids = set()
        try:
            for plugin in self.plugin_manager.plugins:
                try:
                    uuid = plugin.uuid
                    if uuid:
                        installed_uuids.add(uuid)
                except AttributeError:
                    # Plugin doesn't have uuid attribute, skip
                    pass
        except Exception as e:
            log.debug('Error accessing plugin manager plugins: %s', e)
        return installed_uuids

    def showEvent(self, event):
        """Refresh plugin filtering when dialog is shown."""
        super().showEvent(event)
        if hasattr(self, '_all_plugins'):
            self._filter_plugins()

    def _install_selected_plugin(self):
        """Install the selected plugin from registry."""
        if self.plugin_table.currentRow() >= 0:
            self._install_plugin()

    def _on_item_double_clicked(self, item):
        """Handle item double-click - show plugin info if name column, install otherwise."""
        if item and item.column() == 1:  # Name column
            self._show_plugin_info()
        else:
            # Double-click on other columns installs the plugin
            self._install_selected_plugin()

    def _show_context_menu(self, item, global_pos):
        """Show context menu for plugin table."""
        menu = QtWidgets.QMenu(self)
        info_action = menu.addAction(_("Info"))
        info_action.triggered.connect(self._show_plugin_info)
        menu.exec(global_pos)

    def _show_plugin_info(self):
        """Show detailed plugin information dialog."""
        current_row = self.plugin_table.currentRow()
        if current_row < 0:
            return

        trust_item = self.plugin_table.item(current_row, 0)
        plugin_data = trust_item.data(QtCore.Qt.ItemDataRole.UserRole)

        dialog = PluginInfoDialog(plugin_data, self)
        dialog.exec()

    def _browse_directory(self):
        """Open directory browser for local plugin selection."""
        typed_path = self.path_edit.text().strip()
        directory = FileDialog.getExistingDirectory(
            parent=self,
            caption=_("Select Plugin Directory"),
            # Anything other than an existing directory would bypass the history
            directory=typed_path if os.path.isdir(typed_path) else None,
            options=QtWidgets.QFileDialog.Option.ShowDirsOnly | QtWidgets.QFileDialog.Option.DontResolveSymlinks,
            history_key='plugin_directory',
        )
        if directory:
            self.path_edit.setText(directory)

    def _check_registry_plugin(self, plugin_id):
        """Check registry plugin and show info if needed."""
        try:
            registry = self.plugin_manager._registry
            # Try to find plugin in registry
            plugin_data = registry.find_plugin(plugin_id=plugin_id)
            if plugin_data:
                trust_level = registry.get_trust_level(plugin_data.get('url', ''))
                if trust_level in {"community", "unregistered"}:
                    self._show_trust_warning(trust_level)
                else:
                    self.warning_label.hide()
            else:
                self.warning_label.setText(_("Plugin not found in registry"))
                self.warning_label.show()
        except Exception as e:
            log.debug('Error checking registry plugin %s: %s', plugin_id, e)
            self.warning_label.hide()

    def _show_trust_warning(self, trust_level):
        """Show trust level warning."""
        if trust_level == "community":
            self.warning_label.setText(
                _(
                    "Warning: This is a community plugin. "
                    "Community plugins are not reviewed by the Picard team. "
                    "Only install plugins from sources you trust."
                )
            )
            self.warning_label.show()
        elif trust_level == "unregistered":
            self.warning_label.setText(
                _(
                    "Warning: This plugin is not in the official registry. "
                    "Installing unregistered plugins may pose security risks. "
                    "Only install plugins from sources you trust."
                )
            )
            self.warning_label.show()
        else:
            self.warning_label.hide()

    def _check_trust_level(self, url):
        """Check trust level and show warning if needed."""
        if not self.plugin_manager:
            return

        try:
            registry = self.plugin_manager._registry
            trust_level = registry.get_trust_level(url)
            self._show_trust_warning(trust_level)
        except Exception as e:
            log.debug('Error checking trust level for URL %s: %s', url, e)
            self.warning_label.hide()

    def _create_registry_plugin(self):
        """Create RegistryInstallablePlugin from selected registry plugin."""
        current_row = self.plugin_table.currentRow()
        if current_row < 0:
            return None

        trust_item = self.plugin_table.item(current_row, 0)
        plugin_data = trust_item.data(QtCore.Qt.ItemDataRole.UserRole)
        registry_plugin = RegistryPlugin(plugin_data)
        return RegistryInstallablePlugin(registry_plugin, self.plugin_manager._registry)

    def _create_url_plugin(self):
        """Create UrlInstallablePlugin from URL input."""
        url = self.url_edit.text().strip()
        ref = self.ref_edit.text().strip() or None
        if not url:
            return None
        return UrlInstallablePlugin(url, ref, self.plugin_manager._registry)

    def _create_local_plugin(self):
        """Create LocalInstallablePlugin from local path input."""
        url = self.path_edit.text().strip()
        ref = self.local_ref_edit.text().strip() or None
        no_git = self.no_git_checkbox.isChecked()
        if not url:
            QtWidgets.QMessageBox.warning(
                self, _("No Directory Selected"), _("Please select a local plugin directory.")
            )
            return None

        # Validate directory
        if not os.path.isdir(url):
            QtWidgets.QMessageBox.critical(self, _("Invalid Directory"), _("The selected path is not a directory."))
            return None

        # Check for MANIFEST.toml
        manifest_path = os.path.join(url, "MANIFEST.toml")
        if not os.path.isfile(manifest_path):
            QtWidgets.QMessageBox.critical(
                self,
                _("Invalid Plugin Directory"),
                _("The selected directory does not contain a MANIFEST.toml file."),
            )
            return None

        git_path = os.path.join(url, ".git")
        has_git = os.path.exists(git_path)

        if not has_git:
            # No .git: warn about non-git limitations
            result = QtWidgets.QMessageBox.warning(
                self,
                _("Plugin Not Managed by Git"),
                _(
                    "This plugin is not managed by git.\n\n"
                    "A git repository is required to distribute a plugin"
                    " and to have it added to the official registry."
                    " Without git, version management and automatic updates"
                    " are not available.\n\n"
                    "Do you want to continue?"
                ),
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if result != QtWidgets.QMessageBox.StandardButton.Yes:
                return None
            ref = None
        elif no_git:
            # .git exists but user wants local mode
            ref = None

        return LocalInstallablePlugin(url, ref, self.plugin_manager._registry)

    def _disable_ui_for_installation(self):
        """Disable UI elements during installation."""
        print("_disable_ui_for_installation")
        for widget in self.findChildren(QtWidgets.QWidget):
            if widget not in {self.progress_bar, self.status_label}:
                widget.setEnabled(False)

    def _enable_ui_after_installation(self):
        """Re-enable UI elements after installation."""
        for widget in self.findChildren(QtWidgets.QWidget):
            widget.setEnabled(True)
        self._validate_input()  # Restore proper button states

    def _install_plugin(self):
        """Install the plugin."""
        current_tab = self.tab_widget.currentIndex()

        # Create appropriate InstallablePlugin instance
        if current_tab == TAB_REGISTRY:
            plugin = self._create_registry_plugin()
        elif current_tab == TAB_URL:
            plugin = self._create_url_plugin()
        else:  # TAB_LOCAL
            plugin = self._create_local_plugin()

        if not plugin:
            return

        # Validate plugin has install URL
        url = plugin.get_install_url()
        if not url:
            QtWidgets.QMessageBox.critical(self, _("Error"), _("Plugin has no repository URL"))
            return

        # Determine no_git flag for local tab
        no_git = current_tab == TAB_LOCAL and self.no_git_checkbox.isChecked()

        # Disable UI before showing confirmation dialog to prevent interaction
        self._disable_ui_for_installation()

        if getattr(plugin, 'ref', None) is None:
            # Show confirmation dialog
            plugin_name = plugin.get_display_name()
            plugin_uuid = plugin.plugin_uuid
            # Hide ref selector for non-git local plugins
            show_ref_selector = not (
                current_tab == TAB_LOCAL and (not os.path.exists(os.path.join(url, ".git")) or no_git)
            )
            confirm_dialog = InstallConfirmDialog(
                plugin_name, url, self, plugin_uuid, None, show_ref_selector=show_ref_selector
            )
            confirm_dialog.finished.connect(
                lambda result: self._on_install_confirm_finished(
                    result, confirm_dialog, url, plugin, current_tab, no_git
                )
            )
            confirm_dialog.open()
        else:
            self._proceed_with_install(url, plugin.ref, plugin, current_tab, no_git=no_git)

    def _on_install_confirm_finished(self, result, confirm_dialog, url, plugin, current_tab, no_git=False):
        if result != QtWidgets.QDialog.DialogCode.Accepted:
            self._enable_ui_after_installation()
            return
        ref = confirm_dialog.selected_ref.shortname if confirm_dialog.selected_ref else None
        self._proceed_with_install(url, ref, plugin, current_tab, no_git=no_git)

    def _proceed_with_install(self, url, ref, plugin, current_tab, no_git=False, allow_unverified=False):
        # Use versioning scheme for registry plugins when no ref specified
        if current_tab == TAB_REGISTRY and ref is None:
            # Get original plugin data for versioning scheme
            current_row = self.plugin_table.currentRow()
            trust_item = self.plugin_table.item(current_row, 0)
            plugin_data = trust_item.data(QtCore.Qt.ItemDataRole.UserRole)
            ref = self.plugin_manager.select_ref_for_plugin(plugin_data)
        elif hasattr(plugin, 'ref') and ref is None:
            ref = plugin.ref

        # Show progress bar
        self.progress_bar.show()
        self.progress_bar.setValue(0)

        # Remember the plugin being installed so a failure dialog can offer a
        # plugin-specific "report this issue" link when the info is available,
        # and so an "install anyway" retry can reuse the same parameters.
        self._installing_plugin = plugin
        self._install_params = {
            'url': url,
            'ref': ref,
            'plugin': plugin,
            'current_tab': current_tab,
            'no_git': no_git,
        }

        # Start async installation
        async_manager = AsyncPluginManager(self.plugin_manager)
        async_manager.install_plugin(
            url=url,
            ref=ref,
            no_git=no_git,
            allow_unverified=allow_unverified,
            progress_callback=self._on_progress,
            callback=self._on_complete,
        )

    def _not_enabled_reason(self, plugin_id):
        """Why the installed plugin could not be enabled, None if nothing prevented it."""
        plugin = self.plugin_manager.plugin_id_to_plugin(plugin_id)
        if plugin is None or self.plugin_manager.is_plugin_compatible(plugin):
            return None
        return unsupported_interface_text(plugin, self.plugin_manager.interface)

    def _on_progress(self, update):
        """Handle installation progress."""
        self.progress_bar.setValue(update.percent)
        self.status_label.setText(update.message)

    def _on_complete(self, result):
        """Handle installation completion."""
        self.progress_bar.hide()

        if result.success:
            self.status_label.setText(_("Plugin installed successfully"))
            self.plugin_installed.emit(result.result)
            reason = self._not_enabled_reason(result.result)
            if reason:
                QtWidgets.QMessageBox.information(
                    self, _("Plugin Not Enabled"), _("The plugin was installed, but not enabled.") + '\n\n' + reason
                )
            # No need to re-enable UI, we're closing the dialog
            QtCore.QTimer.singleShot(1000, self.accept)  # Close after 1 second
        elif self._is_overridable_signature_error(result.error):
            if self._offer_install_unverified(result.error):
                # Retrying with the override; the dialog stays as it is
                return
            # Declined: the prompt already said why, no second dialog
            self.status_label.setText(_("Installation failed"))
            self._enable_ui_after_installation()
        else:
            self.status_label.setText(_("Installation failed"))
            error_msg = str(result.error) if result.error else _("Unknown error")
            show_plugin_error(
                self,
                _("Installation Failed"),
                _("Failed to install the plugin."),
                error=error_msg,
                plugin=getattr(self, '_installing_plugin', None),
            )
            # Re-enable UI
            self._enable_ui_after_installation()

    def _is_overridable_signature_error(self, error):
        """Whether the user may be offered to install despite this error."""
        return (
            isinstance(error, PluginSignatureError)
            and error.reason == 'unverifiable'
            and bool(getattr(self, '_install_params', None))
        )

    def _offer_install_unverified(self, error):
        """Offer to install anyway when a required signature is merely unverifiable.

        A wrong, missing or unsupported signature is never overridable, only the
        case where the verifier tool is unavailable is.

        Returns:
            True if the user accepted and the installation was restarted.
        """
        if error.reason != 'unverifiable' or not getattr(self, '_install_params', None):
            return False
        answer = QtWidgets.QMessageBox.warning(
            self,
            _("Signature Could Not Be Verified"),
            _(
                "%s\n\nInstall the required verifier tool to verify the signature, "
                "or install without verification at your own risk."
            )
            % str(error),
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            QtWidgets.QMessageBox.StandardButton.No,
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return False
        self._proceed_with_install(**self._install_params, allow_unverified=True)
        return True
