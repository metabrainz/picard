# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Yuvraj Singh Negi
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

from picard.file import File
from picard.track import Track

import pytest

from picard.ui.infodialog import TrackInfoDialog
from picard.ui.infodialog.utils import text_as_html


@pytest.fixture(autouse=True)
def _tagger(patch_tagger_instance):
    return patch_tagger_instance('picard.item', 'picard.ui')


def _make_track(track_errors=(), file_errors=()):
    track = Track('track-1')
    for error in track_errors:
        track.error_append(error)
    for filename, errors in file_errors:
        file_ = File(filename)
        for error in errors:
            file_.error_append(error)
        track.files.append(file_)
    return track


def test_track_info_dialog_hides_error_tab_without_errors(qapp):
    track = _make_track(file_errors=[('/music/track.mp3', ())])
    dialog = TrackInfoDialog(track)
    assert dialog.ui.tabWidget.indexOf(dialog.ui.error_tab) == -1


def test_track_info_dialog_shows_file_errors(qapp):
    track = _make_track(file_errors=[('/music/track.mp3', ('Cannot save file: permission denied.',))])
    dialog = TrackInfoDialog(track)
    assert dialog.ui.tabWidget.indexOf(dialog.ui.error_tab) != -1
    assert text_as_html('/music/track.mp3: Cannot save file: permission denied.') in dialog.ui.error.text()


def test_track_info_dialog_shows_multiple_file_and_track_errors(qapp):
    track = _make_track(
        track_errors=('Network error',),
        file_errors=[
            ('/music/one.mp3', ('Cannot save file: permission denied.',)),
            ('/music/two.mp3', ('Read error',)),
        ],
    )
    dialog = TrackInfoDialog(track)
    assert dialog.ui.tabWidget.indexOf(dialog.ui.error_tab) != -1
    error_text = dialog.ui.error.text()
    assert text_as_html('Network error') in error_text
    assert text_as_html('/music/one.mp3: Cannot save file: permission denied.') in error_text
    assert text_as_html('/music/two.mp3: Read error') in error_text


def test_track_info_dialog_shows_track_errors_without_files(qapp):
    track = _make_track(track_errors=('Track metadata error',))
    dialog = TrackInfoDialog(track)
    assert dialog.ui.tabWidget.indexOf(dialog.ui.error_tab) != -1
    assert text_as_html('Track metadata error') in dialog.ui.error.text()
