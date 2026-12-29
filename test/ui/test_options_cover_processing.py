# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Gitesh Goyal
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


from picard.config import get_config
from picard.const.cover_processing import (
    DEFAULT_COVER_RESIZE_TRANSFORMATION,
    ResizeTransformation,
)

import pytest

from picard.ui.options.cover_processing import CoverProcessingOptionsPage


@pytest.fixture()
def cover_processing_options_page(qapp, patch_tagger_instance):
    patch_tagger_instance('picard.ui.options')
    page = CoverProcessingOptionsPage()
    page.load()
    return page


@pytest.mark.parametrize(
    'stored_value,expected_value',
    [
        (ResizeTransformation.SMOOTH.value, ResizeTransformation.SMOOTH.value),
        (ResizeTransformation.FAST.value, ResizeTransformation.FAST.value),
        ('unknown', DEFAULT_COVER_RESIZE_TRANSFORMATION.value),
        (None, DEFAULT_COVER_RESIZE_TRANSFORMATION.value),
        (1, DEFAULT_COVER_RESIZE_TRANSFORMATION.value),
        (True, DEFAULT_COVER_RESIZE_TRANSFORMATION.value),
    ],
)
def test_options_page_load_resize_transformation(cover_processing_options_page, stored_value, expected_value):
    config = get_config()
    config.setting['cover_resize_transformation'] = stored_value
    cover_processing_options_page.load()
    assert cover_processing_options_page.ui.resize_transformation.currentData() == expected_value


def test_options_page_save_resize_transformation(cover_processing_options_page):
    config = get_config()
    combo = cover_processing_options_page.ui.resize_transformation
    combo.setCurrentIndex(combo.findData(ResizeTransformation.FAST.value))
    cover_processing_options_page.save()
    assert config.setting['cover_resize_transformation'] == ResizeTransformation.FAST.value
