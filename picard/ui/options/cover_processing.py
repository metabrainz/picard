# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024, 2026 Bob Swift
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2025-2026 Philipp Wolfer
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
from typing import ClassVar

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QSpinBox

from picard.config import get_config
from picard.const.cover_processing import (
    ALLOWED_QT_FORMATS,
    COVER_RESIZE_MODES,
    COVER_RESIZE_TRANSFORMATIONS,
    ImageFormat,
    ResizeModes,
    ResizeTransformation,
)
from picard.extension_points.options_pages import register_options_page
from picard.i18n import (
    N_,
    gettext_constants,
)

from picard.ui.forms.ui_options_cover_processing import (
    Ui_CoverProcessingOptionsPage,
)
from picard.ui.options import (
    OptionsPage,
    PageOptionConfigs,
)


class CoverProcessingOptionsPage(OptionsPage):
    NAME = 'cover_processing'
    TITLE = N_("Processing")
    PARENT = 'cover'
    SORT_ORDER = 0
    HELP_URL = "/config/options_cover_art_processing.html"

    OPTIONS: ClassVar[PageOptionConfigs] = {
        'filter_cover_by_size': {'widgets': ['filtering']},
        'cover_minimum_width': {'widgets': ['filtering_width_value']},
        'cover_minimum_height': {'widgets': ['filtering_height_value']},
        'cover_tags_enlarge': {'widgets': ['tags_scale_up']},
        'cover_tags_resize': {'widgets': ['tags_scale_down']},
        'cover_tags_resize_target_width': {'widgets': ['tags_resize_width_value']},
        'cover_tags_resize_target_height': {'widgets': ['tags_resize_height_value']},
        'cover_tags_resize_mode': {'widgets': ['tags_resize_mode']},
        'cover_tags_convert_images': {'widgets': ['convert_tags']},
        'cover_tags_convert_to_format': {'widgets': ['convert_tags_format']},
        'cover_file_enlarge': {'widgets': ['file_scale_up']},
        'cover_file_resize': {'widgets': ['file_scale_down']},
        'cover_file_resize_target_width': {'widgets': ['file_resize_width_value']},
        'cover_file_resize_target_height': {'widgets': ['file_resize_height_value']},
        'cover_file_resize_mode': {'widgets': ['file_resize_mode']},
        'cover_file_convert_images': {'widgets': ['convert_file']},
        'cover_file_convert_to_format': {'widgets': ['convert_file_format']},
        'cover_image_quality': {'widgets': ['cover_image_quality_value']},
        'cover_resize_transformation': {'widgets': ['resize_transformation']},
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui = Ui_CoverProcessingOptionsPage()
        self.ui.setupUi(self)

        self.apply_option_bounds(self.ui.filtering_width_value, 'cover_minimum_width')
        self.apply_option_bounds(self.ui.filtering_height_value, 'cover_minimum_height')
        self.apply_option_bounds(self.ui.tags_resize_width_value, 'cover_tags_resize_target_width')
        self.apply_option_bounds(self.ui.tags_resize_height_value, 'cover_tags_resize_target_height')
        self.apply_option_bounds(self.ui.file_resize_width_value, 'cover_file_resize_target_width')
        self.apply_option_bounds(self.ui.file_resize_height_value, 'cover_file_resize_target_height')
        self.apply_option_bounds(self.ui.cover_image_quality_value, 'cover_image_quality')

        for resize_mode in COVER_RESIZE_MODES:
            self.ui.tags_resize_mode.addItem(gettext_constants(resize_mode.title), resize_mode.mode.value)
            self.ui.file_resize_mode.addItem(gettext_constants(resize_mode.title), resize_mode.mode.value)
            self.ui.tags_resize_mode.setItemData(
                resize_mode.mode, gettext_constants(resize_mode.tooltip), Qt.ItemDataRole.ToolTipRole
            )
            self.ui.file_resize_mode.setItemData(
                resize_mode.mode, gettext_constants(resize_mode.tooltip), Qt.ItemDataRole.ToolTipRole
            )

        for index, transformation in enumerate(COVER_RESIZE_TRANSFORMATIONS):
            self.ui.resize_transformation.addItem(gettext_constants(transformation.title), transformation.mode.value)
            self.ui.resize_transformation.setItemData(
                index,
                gettext_constants(transformation.tooltip),
                Qt.ItemDataRole.ToolTipRole,
            )

        for item in list(ImageFormat):
            if item.can_convert and item.value in ALLOWED_QT_FORMATS:
                self.ui.convert_tags_format.addItem(item.title, userData=item)
                self.ui.convert_file_format.addItem(item.title, userData=item)

        self.tags_resize_mode_changed = partial(
            self._resize_mode_changed, self.ui.tags_resize_width_widget, self.ui.tags_resize_height_widget
        )
        self.file_resize_mode_changed = partial(
            self._resize_mode_changed, self.ui.file_resize_width_widget, self.ui.file_resize_height_widget
        )
        self.ui.tags_resize_mode.currentIndexChanged.connect(self.tags_resize_mode_changed)
        self.ui.file_resize_mode.currentIndexChanged.connect(self.file_resize_mode_changed)
        self.ui.tags_scale_down.toggled.connect(self._tags_resize_toggled)
        self.ui.file_scale_down.toggled.connect(self._file_resize_toggled)

    def _tags_resize_toggled(self, checked):
        if checked:
            self.tags_resize_mode_changed(self.ui.tags_resize_mode.currentIndex())
        self._update_resize_transformation_enabled()

    def _file_resize_toggled(self, checked):
        if checked:
            self.file_resize_mode_changed(self.ui.file_resize_mode.currentIndex())
        self._update_resize_transformation_enabled()

    def _update_resize_transformation_enabled(self):
        enabled = self.ui.tags_scale_down.isChecked() or self.ui.file_scale_down.isChecked()
        self.ui.resize_transformation_widget.setEnabled(enabled)

    def _resize_mode_changed(self, width_widget, height_widget, index):
        width_visible = True
        height_visible = True
        if index == ResizeModes.SCALE_TO_WIDTH:
            height_visible = False
        elif index == ResizeModes.SCALE_TO_HEIGHT:
            width_visible = False
        width_widget.setEnabled(width_visible)
        width_spinbox = width_widget.findChildren(QSpinBox)[0]
        width_spinbox.lineEdit().setVisible(width_visible)
        height_widget.setEnabled(height_visible)
        height_spinbox = height_widget.findChildren(QSpinBox)[0]
        height_spinbox.lineEdit().setVisible(height_visible)

    def load(self):
        config = get_config()
        self.ui.filtering.setChecked(config.setting['filter_cover_by_size'])
        self.ui.filtering_width_value.setValue(config.setting['cover_minimum_width'])
        self.ui.filtering_height_value.setValue(config.setting['cover_minimum_height'])
        self.ui.tags_scale_up.setChecked(config.setting['cover_tags_enlarge'])
        self.ui.tags_resize_width_value.setValue(config.setting['cover_tags_resize_target_width'])
        self.ui.tags_resize_height_value.setValue(config.setting['cover_tags_resize_target_height'])
        tags_mode_index = self.ui.tags_resize_mode.findData(config.setting['cover_tags_resize_mode'])
        self.ui.tags_resize_mode.setCurrentIndex(
            tags_mode_index if tags_mode_index != -1 else ResizeModes.MAINTAIN_ASPECT_RATIO
        )
        self.ui.tags_scale_down.setChecked(config.setting['cover_tags_resize'])
        self.ui.convert_tags.setChecked(config.setting['cover_tags_convert_images'])
        self.ui.convert_tags_format.setCurrentIndex(
            self.ui.convert_tags_format.findData(config.setting['cover_tags_convert_to_format'])
        )
        self.ui.file_scale_up.setChecked(config.setting['cover_file_enlarge'])
        self.ui.file_resize_width_value.setValue(config.setting['cover_file_resize_target_width'])
        self.ui.file_resize_height_value.setValue(config.setting['cover_file_resize_target_height'])
        file_mode_index = self.ui.file_resize_mode.findData(config.setting['cover_file_resize_mode'])
        self.ui.file_resize_mode.setCurrentIndex(
            file_mode_index if file_mode_index != -1 else ResizeModes.MAINTAIN_ASPECT_RATIO
        )
        self.ui.file_scale_down.setChecked(config.setting['cover_file_resize'])
        self.ui.convert_file.setChecked(config.setting['cover_file_convert_images'])
        self.ui.convert_file_format.setCurrentIndex(
            self.ui.convert_file_format.findData(config.setting['cover_file_convert_to_format'])
        )
        self.ui.cover_image_quality_value.setValue(config.setting['cover_image_quality'])
        transformation = ResizeTransformation.from_setting(config.setting['cover_resize_transformation'])
        self.ui.resize_transformation.setCurrentIndex(self.ui.resize_transformation.findData(transformation.value))
        self._update_resize_transformation_enabled()

    def save(self):
        config = get_config()
        config.setting['filter_cover_by_size'] = self.ui.filtering.isChecked()
        config.setting['cover_minimum_width'] = self.ui.filtering_width_value.value()
        config.setting['cover_minimum_height'] = self.ui.filtering_height_value.value()
        config.setting['cover_tags_enlarge'] = self.ui.tags_scale_up.isChecked()
        config.setting['cover_tags_resize'] = self.ui.tags_scale_down.isChecked()
        config.setting['cover_tags_resize_target_width'] = self.ui.tags_resize_width_value.value()
        config.setting['cover_tags_resize_target_height'] = self.ui.tags_resize_height_value.value()
        config.setting['cover_tags_resize_mode'] = self.ui.tags_resize_mode.currentData()
        config.setting['cover_tags_convert_images'] = self.ui.convert_tags.isChecked()
        config.setting['cover_tags_convert_to_format'] = self.ui.convert_tags_format.currentData()
        config.setting['cover_file_enlarge'] = self.ui.file_scale_up.isChecked()
        config.setting['cover_file_resize'] = self.ui.file_scale_down.isChecked()
        config.setting['cover_file_resize_target_width'] = self.ui.file_resize_width_value.value()
        config.setting['cover_file_resize_target_height'] = self.ui.file_resize_height_value.value()
        config.setting['cover_file_resize_mode'] = self.ui.file_resize_mode.currentData()
        config.setting['cover_file_convert_images'] = self.ui.convert_file.isChecked()
        config.setting['cover_file_convert_to_format'] = self.ui.convert_file_format.currentData()
        config.setting['cover_image_quality'] = self.ui.cover_image_quality_value.value()
        config.setting['cover_resize_transformation'] = self.ui.resize_transformation.currentData()


register_options_page(CoverProcessingOptionsPage)
