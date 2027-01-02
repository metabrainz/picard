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
    call,
    patch,
)

from test.picardtestcase import (
    PicardTestCase,
    create_fake_png,
    subtest_cases,
)

from picard.album import Album
from picard.coverart import CoverArt
from picard.coverart.image import (
    CaaThumbnailCoverArtImage,
    CoverArtImage,
    CoverArtImageIOError,
)
from picard.coverart.providers import CoverArtProvider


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


class CoverArtFinishQueueTest(PicardTestCase):
    @subtest_cases(
        'new_errors,updates',
        {'errors': (['Coverart error: failed'], [call(update_tracks=False)]), 'no errors': ([], [])},
    )
    def test_album_is_updated_to_show_errors(self, new_errors, updates):
        """Cover art errors come after the album was loaded, the album must be redrawn (PICARD-2523)."""
        album = Mock(errors=[])
        coverart = CoverArt(album, Mock(), {})
        # Processing errors are only there once wait_for_processing() has returned.
        with patch.object(
            coverart.image_processing,
            'wait_for_processing',
            side_effect=lambda: album.errors.extend(new_errors),
        ):
            coverart._finish_queue()
        self.assertEqual(updates, album.update.call_args_list)


class CoverArtDownloadIOErrorTest(PicardTestCase):
    @patch('picard.coverart.image.DataHash', side_effect=OSError(28, 'No space left on device'))
    @patch('picard.coverart.log.error')
    def test_unwritable_temp_file_aborts_queue(self, log_error, _datahash):
        """A thumbnail that can't be written must end the queue, not crash Picard (PICARD-3658)."""
        album = Mock(errors=[])
        album.error_append.side_effect = album.errors.append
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
        self.assertEqual(album.errors, ['Coverart error: [Errno 28] No space left on device'])
        album.update.assert_called_once_with(update_tracks=False)

    def test_io_error_on_queued_image_is_shown_on_album(self):
        """An IO error on a queued image must show the error icon too (PICARD-2523)."""
        album = Mock(errors=[], id='album-id')
        album.error_append.side_effect = album.errors.append
        album.tagger.albums = {album.id: album}
        coverart = CoverArt(album, Mock(), {})
        coverart.queue_put(CoverArtImage(url='https://example.org/front.png', types=['front']))
        coverart._queue_generator = coverart._start_queue()
        error = CoverArtImageIOError(OSError(28, 'No space left on device'))
        with patch.object(coverart, '_handle_queued_image', side_effect=error):
            coverart.next_in_queue()
        self.assertIsNone(coverart._queue_generator)
        self.assertEqual(album.errors, ['Coverart error: [Errno 28] No space left on device'])
        album.update.assert_called_once_with(update_tracks=False)


class CoverArtStaleReleaseTest(PicardTestCase):
    """Callbacks of the previous release must not change the switched album (PICARD-2523)."""

    def setUp(self):
        super().setUp()
        self.album = Mock(id='old-release')
        self.coverart = CoverArt(self.album, Mock(), {})
        self.image = CaaThumbnailCoverArtImage(
            url='https://example.org/front.png', types=['front'], data=create_fake_png()
        )
        self.album.id = 'new-release'

    @subtest_cases(
        'data,http_error',
        {'download error': (b'', True), 'temp folder full': (create_fake_png(b'a' * 1000), None)},
    )
    @patch('picard.coverart.image.DataHash', side_effect=OSError(28, 'No space left on device'))
    def test_download_is_ignored(self, data, http_error, _datahash):
        self.album.reset_mock()
        with patch.object(self.coverart, 'next_in_queue') as next_in_queue:
            self.coverart._coverart_downloaded(self.image, data, Mock(), http_error)
        self.album.complete_task.assert_not_called()
        self.album.error_append.assert_not_called()
        next_in_queue.assert_not_called()

    @patch('picard.coverart.thread.to_main')
    def test_processed_image_is_ignored(self, to_main):
        with patch.object(self.coverart, '_set_metadata') as set_metadata:
            self.coverart._finish_process_image_data(self.image, Exception('failed'))
        self.album.complete_task.assert_not_called()
        self.album.error_append.assert_not_called()
        set_metadata.assert_not_called()
        to_main.assert_not_called()

    @patch('picard.album.log.warning')
    def test_stale_callbacks_do_not_warn_unknown_task(self, log_warning):
        album = Album('old-release')
        coverart = CoverArt(album, Mock(), {})
        album.id = 'new-release'
        # load() clears _pending_tasks when switching to the new release.
        album._pending_tasks.clear()
        coverart._coverart_downloaded(self.image, b'', Mock(), True)
        coverart._finish_process_image_data(self.image, Exception('failed'))
        log_warning.assert_not_called()

    @subtest_cases('release,errors', {'switched': ('new-release', []), 'same': ('old-release', [call('failed')])})
    def test_provider_error(self, release, errors):
        self.album.reset_mock()
        self.album.id = release
        CoverArtProvider(self.coverart).error('failed')
        self.assertEqual(errors, self.album.error_append.call_args_list)

    def test_queue_does_not_continue(self):
        queue = iter([None])
        self.coverart._queue_generator = queue
        with patch.object(self.coverart, '_finish_queue') as finish_queue:
            self.coverart.next_in_queue()
            self.coverart.next_in_queue()
        finish_queue.assert_not_called()
        self.assertEqual([None], list(queue))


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
        self.coverart = CoverArt(Mock(), Mock(), {})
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
