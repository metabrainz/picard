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


from unittest.mock import (
    Mock,
    patch,
)

from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import QNetworkReply

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
    subtest_cases,
)

from picard.coverart import CoverArt
from picard.coverart.image import (
    CaaThumbnailCoverArtImage,
    CoverArtImage,
)


class CoverArtFinishProcessingTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.coverart = CoverArt(Mock(), Mock(), {})

    @patch('picard.coverart.thread.to_main')
    def test_image_without_data_is_not_stored(self, to_main):
        """An image whose processing left no data must not reach metadata (PICARD-3583)."""
        image = CoverArtImage(url='https://example.org/front.png', types=['front'])
        with patch.object(self.coverart, '_set_metadata') as set_metadata:
            self.coverart._finish_process_image_data(image, Exception('failed'))
        set_metadata.assert_not_called()
        to_main.assert_called_once_with(self.coverart.next_in_queue)

    @patch('picard.coverart.thread.to_main')
    def test_image_with_data_is_stored(self, to_main):
        image = CoverArtImage(url='https://example.org/front.png', types=['front'], data=create_fake_png())
        with patch.object(self.coverart, '_set_metadata') as set_metadata:
            self.coverart._finish_process_image_data(image, None)
        set_metadata.assert_called_once_with(image)


class CoverArtDownloadIOErrorTest(PicardTestCase):
    @patch('picard.coverart.image.DataHash', side_effect=OSError(28, 'No space left on device'))
    @patch('picard.coverart.log.error')
    def test_unwritable_temp_file_aborts_queue(self, log_error, _datahash):
        """A thumbnail that can't be written must end the queue, not crash Picard (PICARD-3658)."""
        album = Mock()
        coverart = CoverArt(album, Mock(), {})
        coverart._queue_generator = Mock()
        image = CaaThumbnailCoverArtImage(url='https://example.org/front.png', types=['front'])
        with (
            patch.object(coverart, 'next_in_queue') as next_in_queue,
            patch.object(coverart.image_processing, 'wait_for_processing') as wait_for_processing,
        ):
            coverart._coverart_downloaded(image, create_fake_png(b'a' * 1000), Mock(), None)
        next_in_queue.assert_not_called()
        self.assertIsNone(coverart._queue_generator)
        wait_for_processing.assert_called_once_with()
        log_error.assert_called_once()
        album.complete_task.assert_called_with(f'coverart_processing_{id(image)}')


class CoverArtAllImagesSatisfiedTest(PicardTestCase):
    """Tests for CoverArt._all_images_satisfied optimization."""

    def setUp(self):
        super().setUp()
        album = Mock()
        album.tagger = Mock()
        metadata = Mock()
        release = {}
        self.coverart = CoverArt(album, metadata, release)

    def _make_config(self, save_to_tags=True, embed_only_front=True, save_to_files=True, save_only_front_file=False):
        config = Mock()
        config.setting = {
            'save_images_to_tags': save_to_tags,
            'embed_only_one_front_image': embed_only_front,
            'save_images_to_files': save_to_files,
            'save_only_one_front_image': save_only_front_file,
        }
        return config

    def test_not_satisfied_when_no_front_found(self):
        """Never satisfied if no front image has been found yet."""
        self.coverart.front_image_found = False
        config = self._make_config()
        self.assertFalse(self.coverart._all_images_satisfied(config))

    @subtest_cases(
        "config_overrides,expected",
        {
            'tags want only the front, no external files': ({'save_to_files': False}, True),
            'tags want all images': ({'embed_only_front': False, 'save_to_files': False}, False),
            'files want all images': ({}, False),
            'both want only the front': ({'save_only_front_file': True}, True),
            'files want only the front, tags disabled': (
                {'save_to_tags': False, 'embed_only_front': False, 'save_only_front_file': True},
                True,
            ),
            'both destinations disabled': (
                {'save_to_tags': False, 'embed_only_front': False, 'save_to_files': False},
                True,
            ),
        },
    )
    def test_all_images_satisfied(self, config_overrides, expected):
        """A front image has been found; check each combination of destinations.

        Each case lists only the settings that differ from `_make_config()`'s
        defaults (save_to_tags=True, embed_only_front=True, save_to_files=True,
        save_only_front_file=False).
        """
        self.coverart.front_image_found = True
        config = self._make_config(**config_overrides)
        # assertTrue/assertFalse rather than assertEqual, to keep the original
        # truthiness checks rather than requiring exactly True/False
        check = self.assertTrue if expected else self.assertFalse
        check(self.coverart._all_images_satisfied(config))


class CoverArtDownloadedTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.album = Mock()
        self.coverart = CoverArt(self.album, Mock(), {})
        self.image = CoverArtImage(url='https://example.org/front.png', types=['front'])

    @patch('picard.coverart.log.warning')
    def test_unidentified_image_advances_queue(self, warning):
        """An unrecognized download must not stall the remaining covers (PICARD-3655)."""
        with patch.object(self.coverart, 'next_in_queue') as next_in_queue:
            self.coverart._coverart_downloaded(self.image, b'x' * 1000, Mock(), None)
        next_in_queue.assert_called_once_with()
        warning.assert_called_once()
        self.assertEqual(warning.call_args.args[:2], ("Couldn't identify image %r: %s", self.image))

    def test_valid_image_leaves_queue_to_processing(self):
        """_process_image_data advances the queue, so advancing here too would skip a step."""
        data = create_fake_png(b'a' * 1000)
        with (
            patch.object(self.coverart, '_process_image_data') as process_image_data,
            patch.object(self.coverart, 'next_in_queue') as next_in_queue,
        ):
            self.coverart._coverart_downloaded(self.image, data, Mock(), None)
        process_image_data.assert_called_once()
        next_in_queue.assert_not_called()

    def test_not_found_tries_fallback_urls(self):
        """A missing image size falls back to the next one (PICARD-2033)."""
        other_image = CoverArtImage(url='https://example.org/back.png', types=['back'])
        self.coverart.queue_put(other_image)
        self.image.fallback_urls = [
            (QUrl('https://example.org/500.png'), 500),
            (QUrl('https://example.org/250.png'), 250),
        ]
        not_found = QNetworkReply.NetworkError.ContentNotFoundError
        gone = QNetworkReply.NetworkError.ContentGoneError
        with (
            patch.object(self.coverart, 'next_in_queue') as next_in_queue,
            patch('picard.coverart.run_image_metadata_filters', return_value=True),
        ):
            for error, expected_url in (
                (not_found, 'https://example.org/500.png'),
                (gone, 'https://example.org/250.png'),
            ):
                self.coverart._coverart_downloaded(self.image, b'', Mock(), error)
                next_in_queue.assert_called_once_with()
                next_in_queue.reset_mock()
                # The same image is tried again before the other queued images
                self.assertIs(self.coverart._queue_get(), self.image)
                self.assertEqual(self.image.url, QUrl(expected_url))
            self.album.error_append.assert_not_called()

            # No size left, this is an error now
            self.coverart._coverart_downloaded(self.image, b'', Mock(), not_found)
            next_in_queue.assert_called_once_with()
        self.album.error_append.assert_called_once()
        self.assertIs(self.coverart._queue_get(), other_image)
        self.assertTrue(self.coverart._queue_empty())

    @patch('picard.coverart.log.warning')
    @patch('picard.coverart.run_image_metadata_filters', side_effect=lambda data: data['width'] != 500)
    def test_fallback_urls_are_filtered_when_needed(self, run_filters, log_warning):
        urls = [(QUrl(f'https://example.org/{width}.png'), width) for width in (500, 250)]
        not_found = QNetworkReply.NetworkError.ContentNotFoundError
        with patch.object(self.coverart, 'next_in_queue'), patch.object(self.coverart, '_process_image_data'):
            # The filters are not used if the image exists
            self.image.fallback_urls = list(urls)
            self.coverart._coverart_downloaded(self.image, create_fake_png(b'a' * 1000), Mock(), None)
            run_filters.assert_not_called()

            # Rejected sizes are skipped, and both URLs are logged
            self.coverart._coverart_downloaded(self.image, b'', Mock(), not_found)
            self.assertEqual(self.image.url, QUrl('https://example.org/250.png'))
            message = log_warning.call_args.args[0] % log_warning.call_args.args[1:]
            self.assertIn('https://example.org/front.png', message)
            self.assertIn('https://example.org/250.png', message)
            self.album.error_append.assert_not_called()
            self.assertIs(self.coverart._queue_get(), self.image)

            # It is an error if all the sizes left are rejected
            self.image.fallback_urls = urls[:1]
            self.coverart._coverart_downloaded(self.image, b'', Mock(), not_found)
            self.album.error_append.assert_called_once()
            self.assertTrue(self.coverart._queue_empty())

            # Images which can't be filtered (e.g. PDF thumbnails) use any size
            self.image.can_be_filtered = False
            self.image.fallback_urls = urls[:1]
            self.coverart._coverart_downloaded(self.image, b'', Mock(), not_found)
            self.assertEqual(self.image.url, QUrl('https://example.org/500.png'))

    def test_other_errors_do_not_try_fallback_urls(self):
        self.image.fallback_urls = [(QUrl('https://example.org/500.png'), 500)]
        with patch.object(self.coverart, 'next_in_queue') as next_in_queue:
            self.coverart._coverart_downloaded(self.image, b'', Mock(), QNetworkReply.NetworkError.HostNotFoundError)
        next_in_queue.assert_called_once_with()
        self.album.error_append.assert_called_once()
        self.assertTrue(self.coverart._queue_empty())
