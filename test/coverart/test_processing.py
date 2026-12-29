# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2024 Giorgio Fontanive
# Copyright (C) 2024-2026 Philipp Wolfer
# Copyright (C) 2025-2026 Laurent Monin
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


from copy import copy
import threading
import time
from types import MappingProxyType
from unittest.mock import (
    Mock,
    patch,
)

from PyQt6.QtCore import (
    QBuffer,
    Qt,
    QThreadPool,
)
from PyQt6.QtGui import (
    QColor,
    QColorSpace,
    QImage,
    QPainter,
)

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
    subtest_cases,
)

from picard import config
from picard.album import Album
from picard.const.cover_processing import (
    ALLOWED_QT_FORMATS,
    ImageFormat,
    ResizeModes,
    ResizeTransformation,
)
from picard.coverart.image import (
    CoverArtImage,
    CoverArtImageIOError,
)
from picard.coverart.processing import (
    CoverArtImageProcessing,
    run_image_filters,
    run_image_metadata_filters,
)
from picard.coverart.processing.filters import (
    bigger_previous_image_filter,
    filter_image_for_file,
    image_types_filter,
    size_filter,
    size_metadata_filter,
)
from picard.coverart.processing.processors import (
    ConvertImage,
    ResizeImage,
)
from picard.extension_points.cover_art_processors import (
    CoverArtDecodingError,
    CoverArtProcessingError,
    ImageProcessor,
    ProcessingImage,
)
from picard.plugin import ExtensionPoint
from picard.util import imageinfo
from picard.util.imagelist import ImageList


def create_fake_image(width, height, image_format):
    buffer = QBuffer()
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.save(buffer, image_format)
    buffer.close()
    data = buffer.data()
    try:
        info = imageinfo.identify(data)
    except imageinfo.IdentificationError:
        info = None
    return data.data(), info


def mock_to_main(func, *args, **kwargs):
    func(*args, **kwargs)


class ImageFiltersTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        settings = {
            'filter_cover_by_size': True,
            'cover_minimum_width': 500,
            'cover_minimum_height': 500,
            'dont_replace_with_smaller_cover': True,
            'dont_replace_cover_of_types': True,
            'dont_replace_included_types': ['front', 'booklet'],
            'save_images_to_tags': True,
        }
        self.set_config_values(settings)

    def test_filter_by_size(self):
        image1, info1 = create_fake_image(400, 600, 'png')
        image2, info2 = create_fake_image(500, 500, 'jpeg')
        image3, info3 = create_fake_image(600, 600, 'png')
        self.assertFalse(size_filter(image1, info1, None, None))
        self.assertTrue(size_filter(image2, info2, None, None))
        self.assertTrue(size_filter(image3, info3, None, None))

    def test_filter_by_size_metadata(self):
        image_metadata1 = {'width': 400, 'height': 600}
        image_metadata2 = {'width': 500, 'height': 500}
        image_metadata3 = {'width': 600, 'height': 600}
        self.assertFalse(size_metadata_filter(image_metadata1))
        self.assertTrue(size_metadata_filter(image_metadata2))
        self.assertTrue(size_metadata_filter(image_metadata3))

    def _create_fake_album(self):
        previous_coverartimage = CoverArtImage(types=['front'], support_types=True)
        previous_coverartimage.width = 1000
        previous_coverartimage.height = 1000
        album = Album(None)
        album.orig_metadata.images = ImageList([previous_coverartimage])
        return album

    def test_filter_by_previous_image_size(self):
        album = self._create_fake_album()
        previous_images = album.orig_metadata.images
        coverartimage = CoverArtImage(types=['front'], support_types=True)
        coverartimage.width = 500
        coverartimage.height = 500
        self.assertFalse(bigger_previous_image_filter(coverartimage, previous_images))
        coverartimage = CoverArtImage(types=['front'], support_types=True)
        coverartimage.width = 2000
        coverartimage.height = 2000
        self.assertTrue(bigger_previous_image_filter(coverartimage, previous_images))
        coverartimage = CoverArtImage(types=['back'], support_types=True)
        coverartimage.width = 500
        coverartimage.height = 500
        self.assertTrue(bigger_previous_image_filter(coverartimage, previous_images))

    def test_filter_by_size_disabled(self):
        """With the option off, no image is rejected for its size."""
        self.set_config_values({'filter_cover_by_size': False})
        image, info = create_fake_image(1, 1, 'png')
        self.assertTrue(size_filter(image, info, None, None))
        self.assertTrue(size_metadata_filter({'width': 1, 'height': 1}))

    def test_filter_by_size_metadata_without_dimensions(self):
        """Metadata that does not report both dimensions cannot be filtered."""
        self.assertTrue(size_metadata_filter({}))
        self.assertTrue(size_metadata_filter({'width': 400}))
        self.assertTrue(size_metadata_filter({'height': 400}))

    def test_filter_by_size_metadata_unknown_dimension(self):
        """A dimension of -1 is unknown and must not be considered."""
        self.assertTrue(size_metadata_filter({'width': -1, 'height': -1}))
        self.assertTrue(size_metadata_filter({'width': -1, 'height': 600}))
        # The known dimension is still checked
        self.assertFalse(size_metadata_filter({'width': -1, 'height': 400}))

    @subtest_cases(
        "types,width,height,expected",
        {
            'smaller image of a protected type': (['front'], 500, 500, False),
            'bigger image of a protected type': (['front'], 2000, 2000, False),
            'image of an unprotected type': (['spine'], 2000, 2000, True),
        },
    )
    def test_filter_image_for_file(self, types, width, height, expected):
        """Previously embedded art is a front image of 1000x1000.

        `dont_replace_included_types` protects 'front' and 'booklet'.
        """
        previous_images = self._create_fake_album().orig_metadata.images
        coverartimage = CoverArtImage(types=types, support_types=True)
        coverartimage.width = width
        coverartimage.height = height
        self.assertEqual(filter_image_for_file(coverartimage, previous_images), expected)

    def test_run_image_filters(self):
        """The registered cover art filters are applied to the image data."""
        rejected, rejected_info = create_fake_image(400, 600, 'png')
        accepted, accepted_info = create_fake_image(600, 600, 'png')
        self.assertFalse(run_image_filters(rejected, rejected_info, None, None))
        self.assertTrue(run_image_filters(accepted, accepted_info, None, None))

        # With every filter satisfied, even a tiny image is accepted
        self.set_config_values({'filter_cover_by_size': False})
        tiny, tiny_info = create_fake_image(1, 1, 'png')
        self.assertTrue(run_image_filters(tiny, tiny_info, None, None))

    def test_run_image_metadata_filters(self):
        """The registered metadata filters are applied to provider metadata."""
        self.assertFalse(run_image_metadata_filters({'width': 400, 'height': 600}))
        self.assertTrue(run_image_metadata_filters({'width': 600, 'height': 600}))
        # Metadata without dimensions cannot be filtered
        self.assertTrue(run_image_metadata_filters({}))

    @subtest_cases(
        "ext_point_name,run_filters,args",
        {
            'image filter': ('ext_point_cover_art_filters', run_image_filters, (b'', None, None, None)),
            'metadata filter': ('ext_point_cover_art_metadata_filters', run_image_metadata_filters, ({},)),
        },
    )
    def test_failing_filter_is_ignored(self, ext_point_name, run_filters, args):
        """A filter that raises is logged and the other filters still decide (PICARD-3658)."""
        for other_result in (True, False):
            ext_point = ExtensionPoint(label='test_filters')
            ext_point.register(__name__, Mock(side_effect=RuntimeError('broken filter')))
            ext_point.register(__name__, Mock(return_value=other_result))
            with (
                patch(f'picard.coverart.processing.{ext_point_name}', ext_point),
                patch('picard.plugin.log.error') as log_error,
            ):
                self.assertIs(run_filters(*args), other_result)
            log_error.assert_called_once()

    def test_filter_by_image_type(self):
        album = self._create_fake_album()
        previous_images = album.orig_metadata.images
        coverartimage1 = CoverArtImage(types=['front'], support_types=True)
        coverartimage2 = CoverArtImage(types=['back'], support_types=True)
        coverartimage3 = CoverArtImage(types=['front', 'back'], support_types=True)
        coverartimage4 = CoverArtImage(types=['spine'], support_types=True)
        coverartimage5 = CoverArtImage(types=['booklet', 'spine'], support_types=True)
        self.assertFalse(image_types_filter(coverartimage1, previous_images))
        self.assertTrue(image_types_filter(coverartimage2, previous_images))
        self.assertFalse(image_types_filter(coverartimage3, previous_images))
        self.assertTrue(image_types_filter(coverartimage4, previous_images))
        self.assertTrue(image_types_filter(coverartimage5, previous_images))


class ImageProcessorsTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.util.thread')
        self.settings = {
            'enabled_plugins': [],
            'cover_tags_resize': True,
            'cover_tags_enlarge': True,
            'cover_tags_resize_target_width': 500,
            'cover_tags_resize_target_height': 500,
            'cover_tags_resize_mode': ResizeModes.MAINTAIN_ASPECT_RATIO,
            'cover_tags_convert_images': False,
            'cover_tags_convert_to_format': ImageFormat.JPEG,
            'cover_file_resize': True,
            'cover_file_enlarge': True,
            'cover_file_resize_target_width': 750,
            'cover_file_resize_target_height': 750,
            'cover_file_resize_mode': ResizeModes.MAINTAIN_ASPECT_RATIO,
            'save_images_to_tags': True,
            'save_images_to_files': True,
            'cover_file_convert_images': False,
            'cover_file_convert_to_format': ImageFormat.JPEG,
        }

    def _check_image_processors(self, size, expected_tags_size, expected_file_size=None):
        coverartimage = CoverArtImage()
        image, info = create_fake_image(size[0], size[1], 'jpg')
        album = Album(None)
        image_processing = CoverArtImageProcessing(album)
        callback = Mock()
        with patch('picard.util.thread.to_main', mock_to_main):
            image_processing.run_image_processors(coverartimage, image, info, callback)
            image_processing.wait_for_processing()
            callback.assert_called_once_with(coverartimage, None)
        tags_size = (coverartimage.width, coverartimage.height)
        if config.setting['save_images_to_tags']:
            self.assertEqual(tags_size, expected_tags_size)
        else:
            self.assertEqual(tags_size, size)
        if config.setting['save_images_to_files']:
            external_cover = coverartimage.external_file_coverart
            file_size = (external_cover.width, external_cover.height)
            self.assertEqual(file_size, expected_file_size)
        else:
            self.assertIsNone(coverartimage.external_file_coverart)
        extension = coverartimage.extension[1:]
        self.assertEqual(extension, 'jpg')

    def test_image_processors_save_to_both(self):
        self.set_config_values(self.settings)
        self._check_image_processors((1000, 1000), (500, 500), (750, 750))
        self._check_image_processors((600, 600), (500, 500), (750, 750))
        self._check_image_processors((400, 400), (500, 500), (750, 750))

    @subtest_cases(
        "stored_mode,expected_qt_mode,other_qt_mode",
        {
            'smooth transformation': (
                ResizeTransformation.SMOOTH.value,
                Qt.TransformationMode.SmoothTransformation,
                Qt.TransformationMode.FastTransformation,
            ),
            'fast transformation': (
                ResizeTransformation.FAST.value,
                Qt.TransformationMode.FastTransformation,
                Qt.TransformationMode.SmoothTransformation,
            ),
            'unknown string falls back to smooth': (
                'unknown',
                Qt.TransformationMode.SmoothTransformation,
                Qt.TransformationMode.FastTransformation,
            ),
            'None falls back to smooth': (
                None,
                Qt.TransformationMode.SmoothTransformation,
                Qt.TransformationMode.FastTransformation,
            ),
            'int falls back to smooth': (
                1,
                Qt.TransformationMode.SmoothTransformation,
                Qt.TransformationMode.FastTransformation,
            ),
            'bool falls back to smooth': (
                True,
                Qt.TransformationMode.SmoothTransformation,
                Qt.TransformationMode.FastTransformation,
            ),
        },
    )
    def test_resize_transformation_mode(self, stored_mode, expected_qt_mode, other_qt_mode):
        settings = copy(self.settings)
        settings['cover_tags_resize_target_width'] = 2
        settings['cover_tags_resize_target_height'] = 2
        settings['cover_resize_transformation'] = stored_mode
        self.set_config_values(settings)

        src = QImage(4, 4, QImage.Format.Format_ARGB32)
        black = QColor(0, 0, 0)
        white = QColor(255, 255, 255)
        for y in range(4):
            for x in range(4):
                src.setPixelColor(x, y, black if (x + y) % 2 == 0 else white)

        image = ProcessingImage(src)
        ResizeImage().run(image, ImageProcessor.Target.TAGS)
        expected = src.scaled(2, 2, Qt.AspectRatioMode.IgnoreAspectRatio, expected_qt_mode)
        other = src.scaled(2, 2, Qt.AspectRatioMode.IgnoreAspectRatio, other_qt_mode)

        result = image.get_qimage()
        self.assertEqual(result, expected)
        self.assertNotEqual(result, other)

    def test_processing_worker_does_not_wait_on_the_thread_pool(self):
        """A worker waiting on its own pool deadlocks once all threads do so."""
        self.set_config_values(self.settings)
        coverartimage = CoverArtImage()
        image, info = create_fake_image(1000, 1000, 'jpg')
        image_processing = CoverArtImageProcessing(Album(None))
        with patch('picard.coverart.processing.thread.run_task') as run_task:
            image_processing._run_image_processors(coverartimage, image, info)
        run_task.assert_not_called()
        self.assertEqual((coverartimage.width, coverartimage.height), (500, 500))
        external_cover = coverartimage.external_file_coverart
        self.assertEqual((external_cover.width, external_cover.height), (750, 750))

    def test_image_processors_save_to_tags(self):
        settings = copy(self.settings)
        settings['save_images_to_files'] = False
        self.set_config_values(settings)
        self._check_image_processors((1000, 1000), (500, 500))
        self._check_image_processors((600, 600), (500, 500))
        self._check_image_processors((400, 400), (500, 500))
        self.set_config_values(self.settings)

    def test_image_processors_save_to_file(self):
        settings = copy(self.settings)
        settings['save_images_to_tags'] = False
        self.set_config_values(settings)
        self._check_image_processors((1000, 1000), (1000, 1000), (750, 750))
        self._check_image_processors((600, 600), (600, 600), (750, 750))
        self._check_image_processors((400, 400), (400, 400), (750, 750))
        self.set_config_values(self.settings)

    def test_image_processors_save_to_none(self):
        settings = copy(self.settings)
        settings['save_images_to_tags'] = False
        settings['save_images_to_files'] = False
        self.set_config_values(settings)
        self._check_image_processors((1000, 1000), (1000, 1000), (1000, 1000))
        self.set_config_values(self.settings)

    def _check_resize_image(self, size, expected_size):
        image = ProcessingImage(*create_fake_image(size[0], size[1], 'jpg'))
        processor = ResizeImage()
        processor.run(image, ImageProcessor.Target.TAGS)
        new_size = (image.get_qimage().width(), image.get_qimage().height())
        new_info_size = (image.info.width, image.info.height)
        self.assertEqual(new_size, expected_size)
        self.assertEqual(new_info_size, expected_size)

    def test_scale_down_both_dimensions(self):
        self.set_config_values(self.settings)
        self._check_resize_image((1000, 1000), (500, 500))
        self._check_resize_image((1000, 500), (500, 250))
        self._check_resize_image((600, 1200), (250, 500))

    def test_scale_down_only_width(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_mode'] = ResizeModes.SCALE_TO_WIDTH
        self.set_config_values(settings)
        self._check_resize_image((1000, 1000), (500, 500))
        self._check_resize_image((1000, 500), (500, 250))
        self._check_resize_image((600, 1200), (500, 1000))
        self.set_config_values(self.settings)

    def test_scale_down_only_height(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_mode'] = ResizeModes.SCALE_TO_HEIGHT
        self.set_config_values(settings)
        self._check_resize_image((1000, 1000), (500, 500))
        self._check_resize_image((1000, 500), (1000, 500))
        self._check_resize_image((600, 1200), (250, 500))
        self.set_config_values(self.settings)

    def test_scale_up_both_dimensions(self):
        self.set_config_values(self.settings)
        self._check_resize_image((250, 250), (500, 500))
        self._check_resize_image((400, 500), (400, 500))
        self._check_resize_image((250, 150), (500, 300))

    def test_scale_up_only_width(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_mode'] = ResizeModes.SCALE_TO_WIDTH
        self.set_config_values(settings)
        self._check_resize_image((250, 250), (500, 500))
        self._check_resize_image((400, 500), (500, 625))
        self._check_resize_image((500, 250), (500, 250))
        self.set_config_values(self.settings)

    def test_scale_up_only_height(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_mode'] = ResizeModes.SCALE_TO_HEIGHT
        self.set_config_values(settings)
        self._check_resize_image((250, 250), (500, 500))
        self._check_resize_image((400, 500), (400, 500))
        self._check_resize_image((500, 250), (1000, 500))
        self.set_config_values(self.settings)

    def test_scale_priority(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_target_width'] = 500
        settings['cover_tags_resize_target_height'] = 1000
        self.set_config_values(settings)
        self._check_resize_image((750, 750), (500, 500))
        self.set_config_values(self.settings)

    def test_stretch_both_dimensions(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_mode'] = ResizeModes.STRETCH_TO_FIT
        self.set_config_values(settings)
        self._check_resize_image((1000, 100), (500, 500))
        self._check_resize_image((200, 500), (500, 500))
        self._check_resize_image((200, 2000), (500, 500))
        self.set_config_values(self.settings)

    def test_crop_both_dimensions(self):
        settings = copy(self.settings)
        settings['cover_tags_resize_mode'] = ResizeModes.CROP_TO_FIT
        self.set_config_values(settings)
        self._check_resize_image((1000, 100), (500, 500))
        self._check_resize_image((750, 1000), (500, 500))
        self._check_resize_image((250, 1000), (500, 500))
        self.set_config_values(self.settings)

    def _check_convert_image(self, format: ImageFormat, expected_format: ImageFormat):
        image = ProcessingImage(*create_fake_image(100, 100, format.value))
        processor = ConvertImage()
        processor.run(image, ImageProcessor.Target.TAGS)
        new_image = image.get_result()
        new_info = imageinfo.identify(new_image)
        self.assertIn(expected_format.value, new_info.format_info.aliases)

    def test_format_conversion(self):
        settings = copy(self.settings)
        settings['cover_tags_convert_images'] = True
        for format in [x for x in list(ImageFormat) if x.can_convert and x.value in ALLOWED_QT_FORMATS]:
            settings['cover_tags_convert_to_format'] = format
            self.set_config_values(settings)
            self._check_convert_image(ImageFormat.JPEG, format)
        self.set_config_values(self.settings)

    def _check_processing_error(self, image, info):
        self.set_config_values(self.settings)
        coverartimage = CoverArtImage()
        album = Album(None)
        image_processing = CoverArtImageProcessing(album)
        callback = Mock()
        with patch('picard.util.thread.to_main', mock_to_main):
            image_processing.run_image_processors(coverartimage, image, info, callback)
            image_processing.wait_for_processing()
            callback.assert_called_once_with(coverartimage, None)
        self.assertNotEqual(album.errors, [])
        for error in album.errors:
            self.assertIsInstance(error, CoverArtProcessingError)

    def test_image_that_cannot_be_processed_is_passed_through(self):
        """An image flagged as unprocessable keeps its original data."""
        image, _info = create_fake_image(400, 400, 'png')
        coverartimage = CoverArtImage()
        coverartimage.can_be_processed = False
        album = Album(None)
        image_processing = CoverArtImageProcessing(album)
        callback = Mock()
        with patch('picard.util.thread.to_main', mock_to_main):
            image_processing.run_image_processors(coverartimage, image, None, callback)
            self.assertFalse(image_processing.wait_for_processing())
        callback.assert_called_once_with(coverartimage, None)
        self.assertEqual(coverartimage.data, image)
        self.assertEqual(album.errors, [])

    def test_wait_for_processing_reports_io_errors(self):
        """An I/O error is reported to the album and flagged to the caller."""
        album = Album(None)
        image_processing = CoverArtImageProcessing(album)
        image_processing.errors.put(CoverArtImageIOError('failed to write'))
        self.assertTrue(image_processing.wait_for_processing())
        self.assertEqual(len(album.errors), 1)

        # Other processing errors are reported but are not I/O errors
        image_processing.errors.put(CoverArtProcessingError('other'))
        self.assertFalse(image_processing.wait_for_processing())
        self.assertEqual(len(album.errors), 2)

    def test_identification_error(self):
        image, info = create_fake_image(0, 0, "jpg")
        self._check_processing_error(image, info)

    @subtest_cases(
        "overrides",
        {
            'separate tags and file resize': {},
            'same resize for tags and file': {
                'cover_file_resize_target_width': 500,
                'cover_file_resize_target_height': 500,
            },
            'conversion only': {
                'cover_tags_resize': False,
                'cover_file_resize': False,
                'cover_tags_convert_images': True,
                'cover_file_convert_images': True,
                'cover_tags_convert_to_format': ImageFormat.PNG,
                'cover_file_convert_to_format': ImageFormat.PNG,
            },
        },
    )
    def test_undecodable_image_is_skipped(self, overrides):
        """An image Qt cannot decode, e.g. too large, gets no data (PICARD-3583)."""
        self.set_config_values({**self.settings, **overrides})
        data = create_fake_png()
        coverartimage = CoverArtImage()
        album = Album(None)
        image_processing = CoverArtImageProcessing(album)
        with patch('picard.util.thread.to_main', mock_to_main):
            image_processing.run_image_processors(coverartimage, data, imageinfo.identify(data), Mock())
            image_processing.wait_for_processing()
        self.assertIsNone(coverartimage.datahash)
        self.assertIsNone(coverartimage.external_file_coverart)
        self.assertEqual(len(album.errors), 1)
        self.assertIsInstance(album.errors[0], CoverArtDecodingError)

    def test_pdf_is_not_skipped(self):
        self.set_config_values(self.settings)
        data = b'%PDF-1.4' + b'\0' * 1000
        coverartimage = CoverArtImage()
        image_processing = CoverArtImageProcessing(Album(None))
        with patch('picard.util.thread.to_main', mock_to_main):
            image_processing.run_image_processors(coverartimage, data, imageinfo.identify(data), Mock())
            image_processing.wait_for_processing()
        self.assertEqual(coverartimage.data, data)

    def test_encoding_error(self):
        image, info = create_fake_image(500, 500, "jpg")
        info.format_info = ImageFormat.PDF
        self._check_processing_error(image, info)


class ImageProcessorTargetTest(PicardTestCase):
    """Test how the processors decide which targets they apply to.

    The baseline treats tags and files identically, so each case only states
    what it changes.
    """

    BASELINE = MappingProxyType(
        {
            'cover_tags_resize': True,
            'cover_tags_enlarge': True,
            'cover_tags_resize_target_width': 500,
            'cover_tags_resize_target_height': 500,
            'cover_tags_resize_mode': ResizeModes.MAINTAIN_ASPECT_RATIO,
            'cover_file_resize': True,
            'cover_file_enlarge': True,
            'cover_file_resize_target_width': 500,
            'cover_file_resize_target_height': 500,
            'cover_file_resize_mode': ResizeModes.MAINTAIN_ASPECT_RATIO,
            'cover_tags_convert_images': True,
            'cover_tags_convert_to_format': ImageFormat.JPEG,
            'cover_file_convert_images': True,
            'cover_file_convert_to_format': ImageFormat.JPEG,
        }
    )

    def _assert_target(self, processor, overrides, expected):
        self.set_config_values({**self.BASELINE, **overrides})
        self.assertEqual(processor().target(), expected)

    @subtest_cases(
        "overrides,expected",
        {
            'both, identical parameters': ({}, ImageProcessor.Target.SAME),
            'both, differing width': (
                {'cover_file_resize_target_width': 750},
                ImageProcessor.Target.TAGS | ImageProcessor.Target.FILE,
            ),
            'both, differing enlarge': (
                {'cover_file_enlarge': False},
                ImageProcessor.Target.TAGS | ImageProcessor.Target.FILE,
            ),
            'both, differing resize mode': (
                {'cover_file_resize_mode': ResizeModes.SCALE_TO_WIDTH},
                ImageProcessor.Target.TAGS | ImageProcessor.Target.FILE,
            ),
            'tags only': ({'cover_file_resize': False}, ImageProcessor.Target.TAGS),
            'file only': ({'cover_tags_resize': False}, ImageProcessor.Target.FILE),
            'neither': ({'cover_tags_resize': False, 'cover_file_resize': False}, ImageProcessor.Target.NONE),
        },
    )
    def test_resize_image_target(self, overrides, expected):
        self._assert_target(ResizeImage, overrides, expected)

    @subtest_cases(
        "overrides,expected",
        {
            'both, same format': ({}, ImageProcessor.Target.SAME),
            'both, differing format': (
                {'cover_file_convert_to_format': ImageFormat.PNG},
                ImageProcessor.Target.TAGS | ImageProcessor.Target.FILE,
            ),
            'tags only': ({'cover_file_convert_images': False}, ImageProcessor.Target.TAGS),
            'file only': ({'cover_tags_convert_images': False}, ImageProcessor.Target.FILE),
            'neither': (
                {'cover_tags_convert_images': False, 'cover_file_convert_images': False},
                ImageProcessor.Target.NONE,
            ),
        },
    )
    def test_convert_image_target(self, overrides, expected):
        self._assert_target(ConvertImage, overrides, expected)


class ProcessingImageTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.util.thread')

    def test_image_from_binary(self):
        data, info = create_fake_image(500, 500, "jpg")
        image = ProcessingImage(data, info)
        self.assertEqual(image.info, info)
        self.assertIsInstance(image._qimage, QImage)
        self.assertEqual(image._raw_data, data)
        self.assertFalse(image.is_modified())

    def test_image_from_binary_identify_info(self):
        data, info = create_fake_image(500, 500, "jpg")
        image = ProcessingImage(data)
        self.assertEqual(image.info, info)
        self.assertIsInstance(image._qimage, QImage)

    def test_image_from_qimage(self):
        data, info = create_fake_image(500, 500, "jpg")
        qimage = QImage.fromData(data)
        image = ProcessingImage(qimage)
        self.assertEqual(image.info.height, info.height)
        self.assertEqual(image.info.width, info.width)
        self.assertEqual(image._qimage, qimage)
        self.assertIsNone(image._raw_data)
        self.assertFalse(image.is_modified())

    def test_image_from_binary_not_modified(self):
        data, info = create_fake_image(200, 200, "jpg")
        image = ProcessingImage(data, info)
        self.assertFalse(image.is_modified())
        self.assertEqual(image.get_result(), data)

    def test_image_from_binary_modified(self):
        data, info = create_fake_image(200, 200, "jpg")
        image = ProcessingImage(data, info)
        self.assertFalse(image.is_modified())
        new_data, _info = create_fake_image(100, 100, "jpg")
        image.set_result(new_data)
        self.assertTrue(image.is_modified())
        self.assertNotEqual(image.get_result(), data)

    def test_transparent_png_to_jpeg_uses_white_background(self):
        src = QImage(16, 16, QImage.Format.Format_ARGB32)
        src.fill(QColor(0, 0, 0, 0))
        for y in range(6, 10):
            for x in range(6, 10):
                src.setPixelColor(x, y, QColor(0, 0, 0, 255))
        src.setPixelColor(15, 15, QColor(255, 255, 255, 0))

        image = ProcessingImage(src)
        jpeg_bytes = image.get_result(ImageFormat.JPEG, quality=95)
        decoded_jpeg = QImage.fromData(jpeg_bytes)
        self.assertFalse(decoded_jpeg.isNull())
        for x, y in ((0, 0), (15, 15)):
            color = decoded_jpeg.pixelColor(x, y)
            self.assertGreater(color.red(), 240)
            self.assertGreater(color.green(), 240)
            self.assertGreater(color.blue(), 240)
        center = decoded_jpeg.pixelColor(8, 8)
        self.assertLess(center.red(), 30)
        self.assertLess(center.green(), 30)
        self.assertLess(center.blue(), 30)

        # Exporting as JPEG must not mutate the underlying QImage or affect PNG export.
        self.assertTrue(image.get_qimage().hasAlphaChannel())
        png_bytes = image.get_result(ImageFormat.PNG)
        decoded_png = QImage.fromData(png_bytes)
        self.assertTrue(decoded_png.hasAlphaChannel())
        self.assertEqual(decoded_png.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(decoded_png.pixelColor(8, 8).alpha(), 255)

    def test_resized_palette_png_to_jpeg_uses_white_background(self):
        self.set_config_values(
            {
                'cover_tags_enlarge': False,
                'cover_tags_resize_target_width': 16,
                'cover_tags_resize_target_height': 16,
                'cover_tags_resize_mode': ResizeModes.MAINTAIN_ASPECT_RATIO,
                'cover_resize_transformation': ResizeTransformation.SMOOTH.value,
            }
        )

        src = QImage(32, 32, QImage.Format.Format_Indexed8)
        src.setColorTable([QColor(0, 0, 0, 0).rgba(), QColor(0, 0, 0, 255).rgba()])
        src.fill(0)
        for y in range(12, 20):
            for x in range(12, 20):
                src.setPixel(x, y, 1)

        image = ProcessingImage(src)
        ResizeImage().run(image, ImageProcessor.Target.TAGS)
        jpeg_bytes = image.get_result(ImageFormat.JPEG, quality=95)
        decoded = QImage.fromData(jpeg_bytes)
        self.assertFalse(decoded.isNull())
        corner = decoded.pixelColor(0, 0)
        self.assertGreater(corner.red(), 240)
        self.assertGreater(corner.green(), 240)
        self.assertGreater(corner.blue(), 240)
        center = decoded.pixelColor(8, 8)
        self.assertLess(center.red(), 30)
        self.assertLess(center.green(), 30)
        self.assertLess(center.blue(), 30)

    def test_alpha_edge_cases_for_jpeg_and_webp(self):
        # Unresized indexed PNG with transparent color table entry -> JPEG white bg, PNG keeps alpha.
        idx = QImage(16, 16, QImage.Format.Format_Indexed8)
        idx.setColorTable([QColor(0, 0, 0, 0).rgba(), QColor(0, 0, 0, 255).rgba()])
        idx.fill(0)
        for y in range(6, 10):
            for x in range(6, 10):
                idx.setPixel(x, y, 1)
        idx_image = ProcessingImage(idx)
        idx_jpeg = QImage.fromData(idx_image.get_result(ImageFormat.JPEG, quality=95))
        self.assertGreater(idx_jpeg.pixelColor(0, 0).red(), 240)
        self.assertLess(idx_jpeg.pixelColor(8, 8).red(), 30)
        idx_png = QImage.fromData(idx_image.get_result(ImageFormat.PNG))
        self.assertEqual(idx_png.pixelColor(0, 0).alpha(), 0)

        # Premultiplied semi-transparent pixel should blend onto white as mid-gray, not black/white.
        pm = QImage(16, 16, QImage.Format.Format_ARGB32_Premultiplied)
        pm.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pm)
        painter.fillRect(6, 6, 4, 4, QColor(0, 0, 0, 128))
        painter.end()
        pm_jpeg = QImage.fromData(ProcessingImage(pm).get_result(ImageFormat.JPEG, quality=95))
        self.assertGreater(pm_jpeg.pixelColor(0, 0).red(), 240)
        self.assertTrue(100 <= pm_jpeg.pixelColor(8, 8).red() <= 155)

        if ImageFormat.WEBP.value in ALLOWED_QT_FORMATS:
            argb = QImage(16, 16, QImage.Format.Format_ARGB32)
            argb.fill(QColor(0, 0, 0, 0))
            webp_decoded = QImage.fromData(ProcessingImage(argb).get_result(ImageFormat.WEBP, quality=95))
            self.assertTrue(webp_decoded.hasAlphaChannel())
            self.assertEqual(webp_decoded.pixelColor(0, 0).alpha(), 0)

    def test_transparent_png_to_jpeg_preserves_icc_profile_and_dpr(self):
        src = QImage(16, 16, QImage.Format.Format_ARGB32)
        src.fill(QColor(0, 0, 0, 0))
        for y in range(8, 16):
            for x in range(8, 16):
                src.setPixelColor(x, y, QColor(0, 0, 0, 255))
        color_space = QColorSpace(QColorSpace.NamedColorSpace.DisplayP3)
        src.setColorSpace(color_space)
        src.setDevicePixelRatio(2.0)

        jpeg_bytes = ProcessingImage(src).get_result(ImageFormat.JPEG, quality=95)
        decoded = QImage.fromData(jpeg_bytes)
        self.assertFalse(decoded.isNull())
        # ICC profile must survive compositing onto the white RGB32 image.
        self.assertTrue(decoded.colorSpace().isValid())
        self.assertEqual(decoded.colorSpace().description(), color_space.description())
        # At dpr=2.0, the bottom-right black quadrant must not be clipped away.
        self.assertGreater(decoded.pixelColor(0, 0).red(), 240)
        self.assertLess(decoded.pixelColor(12, 12).red(), 30)

    def test_no_reencoding_without_processors(self):
        """Test that images are not re-encoded when no processors run."""
        settings = {
            'enabled_plugins': [],
            'cover_tags_resize': False,
            'cover_tags_convert_images': False,
            'cover_file_resize': False,
            'cover_file_convert_images': False,
            'save_images_to_tags': True,
            'save_images_to_files': False,
        }
        self.set_config_values(settings)

        coverartimage = CoverArtImage()
        original_data, info = create_fake_image(500, 500, 'jpg')
        album = Album(None)
        image_processing = CoverArtImageProcessing(album)
        callback = Mock()

        with patch('picard.util.thread.to_main', mock_to_main):
            image_processing.run_image_processors(coverartimage, original_data, info, callback)
            image_processing.wait_for_processing()
            callback.assert_called_once_with(coverartimage, None)

        # Image data should be identical to original (no re-encoding)
        self.assertEqual(coverartimage.data, original_data)


class ImageProcessingThreadPoolTest(PicardTestCase):
    """Image processing must not exhaust the thread pool it runs on (PICARD-3586)."""

    POOL_SIZE = 2

    def setUp(self):
        super().setUp()
        self.patch_tagger_instance('picard.util.thread')
        self.set_config_values(
            {
                'enabled_plugins': [],
                'cover_tags_resize': False,
                'cover_tags_convert_images': False,
                'cover_file_resize': False,
                'cover_file_convert_images': False,
                'save_images_to_tags': True,
                'save_images_to_files': True,
            }
        )
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(self.POOL_SIZE)
        self.tagger.thread_pool = self.pool

        def release_pool():
            # If the code under test deadlocked, let the queued sub-tasks run
            # so the blocked threads are released and the test run can exit.
            self.pool.setMaxThreadCount(32)
            self.pool.waitForDone(10000)

        self.addCleanup(release_pool)

    def test_concurrent_processing_does_not_deadlock(self):
        # More concurrent processing tasks than pool threads, as happens
        # when many albums finish loading at once.
        count = self.POOL_SIZE * 3
        done = threading.Semaphore(0)

        def callback(coverartimage, error):
            done.release()

        image_processing = CoverArtImageProcessing(Album(None))
        image, info = create_fake_image(100, 100, 'jpg')
        with patch('picard.util.thread.to_main', mock_to_main):
            for _i in range(count):
                image_processing.run_image_processors(CoverArtImage(), image, info, callback)
            deadline = time.monotonic() + 5
            finished = sum(done.acquire(timeout=max(0, deadline - time.monotonic())) for _i in range(count))
        self.assertEqual(finished, count, "image processing deadlocked: the thread pool is exhausted")
