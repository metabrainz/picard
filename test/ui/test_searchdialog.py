# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Shubham Prasad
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


from unittest.mock import MagicMock

from PyQt6 import QtGui

from picard.tagger import Tagger

import pytest

from picard.ui.searchdialog.album import AlbumSearchDialog
from picard.ui.searchdialog.artist import ArtistSearchDialog
from picard.ui.searchdialog.track import TrackSearchDialog


@pytest.fixture
def fake_tagger(monkeypatch):
    tagger = MagicMock()
    tagger.webservice = MagicMock()
    tagger.mb_api = MagicMock()
    tagger.mb_api.find_releases.return_value = MagicMock(name='release_task')
    tagger.mb_api.find_artists.return_value = MagicMock(name='artist_task')
    tagger.mb_api.find_tracks.return_value = MagicMock(name='track_task')
    monkeypatch.setattr(Tagger, 'instance', staticmethod(lambda: tagger))
    return tagger


@pytest.mark.parametrize(
    ('dialog_cls', 'api_method'),
    [
        (AlbumSearchDialog, 'find_releases'),
        (ArtistSearchDialog, 'find_artists'),
        (TrackSearchDialog, 'find_tracks'),
    ],
)
def test_search_passes_retry_handler_and_aborts_previous_task(qapp, fake_tagger, dialog_cls, api_method):
    dialog = dialog_cls(None)
    first_task = MagicMock(name='first_task')
    second_task = MagicMock(name='second_task')
    getattr(fake_tagger.mb_api, api_method).side_effect = [first_task, second_task]

    dialog.search('query one')

    call_kwargs = getattr(fake_tagger.mb_api, api_method).call_args.kwargs
    assert call_kwargs['retry_handler'] == dialog.show_retry_progress
    assert dialog._search_task is first_task
    assert dialog._progress_label is not None
    assert 'Loading' in dialog._progress_label.text()

    # Starting a new search aborts the previous pending task
    dialog.search('query two')
    fake_tagger.webservice.abort_task.assert_called_once_with(first_task)
    assert dialog._search_task is second_task

    # Rejecting/closing stops any retry timer, stops the spinner, and aborts the active task
    movie = dialog._progress_movie
    assert movie is not None
    dialog.show_retry_progress(4000)
    assert dialog._retry_timer.isActive()
    dialog.reject()
    assert not dialog._retry_timer.isActive()
    assert movie.state() == QtGui.QMovie.MovieState.NotRunning
    assert dialog._progress_movie is None
    assert fake_tagger.webservice.abort_task.call_count == 2
    fake_tagger.webservice.abort_task.assert_called_with(second_task)
    assert dialog._search_task is None


def test_show_retry_progress_countdown_via_timer_signal(qapp, fake_tagger):
    dialog = AlbumSearchDialog(None)
    dialog.show_progress()

    dialog.show_retry_progress(2500)
    assert dialog._retry_timer.isActive()
    assert dialog._retry_remaining_seconds == 3
    assert 'waiting 3 seconds' in dialog._progress_label.text()

    dialog._retry_timer.timeout.emit()
    assert dialog._retry_remaining_seconds == 2
    assert 'waiting 2 seconds' in dialog._progress_label.text()

    dialog._retry_timer.timeout.emit()
    assert dialog._retry_remaining_seconds == 1
    assert 'waiting 1 second' in dialog._progress_label.text()
    assert '1 seconds' not in dialog._progress_label.text()

    dialog._retry_timer.timeout.emit()
    assert not dialog._retry_timer.isActive()
    assert 'Server busy, waiting…' in dialog._progress_label.text()

    dialog.reject()


@pytest.mark.parametrize('delay_ms', [None, 0])
def test_show_retry_progress_without_positive_delay(qapp, fake_tagger, delay_ms):
    dialog = ArtistSearchDialog(None)
    dialog.show_progress()

    dialog.show_retry_progress(delay_ms)
    assert not dialog._retry_timer.isActive()
    assert 'Server busy, waiting…' in dialog._progress_label.text()

    dialog.reject()


def test_retry_timer_and_movie_stop_when_results_or_error_displayed(qapp, fake_tagger):
    dialog = TrackSearchDialog(None)
    dialog.show_progress()
    movie = dialog._progress_movie
    assert movie is not None

    dialog.show_retry_progress(5000)
    assert dialog._retry_timer.isActive()

    dialog.no_results_found()
    assert not dialog._retry_timer.isActive()
    assert movie.state() == QtGui.QMovie.MovieState.NotRunning
    assert dialog._progress_movie is None
    assert dialog._progress_label is None

    # Late retry callbacks after progress widget is gone do not restart the timer
    dialog.show_retry_progress(3000)
    assert not dialog._retry_timer.isActive()

    dialog.reject()
