#
# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Mrityunjay Singh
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


"""Tests for the start directory of the cover art box local file dialog."""

from pathlib import Path
from unittest.mock import Mock

from PyQt6 import sip
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
)

from picard.album import Album
from picard.cluster import TempItemList
from picard.file import File
from picard.i18n import setup_i18n
from picard.services import set_services_provider
from picard.track import Track

import pytest

from picard.ui.coverartbox import CoverArtBox
from picard.ui.util import (
    get_file_dialog_directory,
    set_file_dialog_directory,
)


@pytest.fixture
def box(qapp, config, patch_tagger_instance, monkeypatch):
    setup_i18n(None, 'C')
    tagger = patch_tagger_instance(
        'picard.item',
        'picard.track',
        'picard.ui.coverartbox',
        'picard.ui.coverartbox.coverartthumbnail',
    )
    tagger.primaryScreen.return_value.devicePixelRatio.return_value = 1.0
    tagger.acoustid_manager = tagger.isrc_submit_manager = Mock()
    monkeypatch.setattr(config.setting, 'setting_changed', Mock(), raising=False)
    set_services_provider(tagger)
    box = CoverArtBox()
    try:
        yield box
    finally:
        sip.delete(box)
        set_services_provider(None)


@pytest.fixture
def remembered(config, tmp_path):
    """The directory remembered from an earlier selection."""
    path = tmp_path / 'previous'
    path.mkdir()
    set_file_dialog_directory('cover_art_file', str(path))
    return path


def _album(*paths):
    album = Album('album')
    for number, path in enumerate(paths):
        track = Track(f'track{number}', album)
        album.tracks.append(track)
        file = File(str(path))
        file.parent_item = track
        track.add_file(file)
    return album


def _unmatched_album(path):
    album = _album()
    album.unmatched_files.add_file(File(str(path)))
    return album


def _sibling_path(path, directory_name):
    sibling = path.parent.parent / directory_name / path.name
    sibling.parent.mkdir()
    return sibling


def _multi_disc_album(path):
    return _album(path, _sibling_path(path, 'CD2'))


def _multi_selection(path):
    return TempItemList(items=[File(str(path)), File(str(_sibling_path(path, 'other')))])


def _empty_first_selection(path):
    return TempItemList(items=[_album(), File(str(path)), File(str(_sibling_path(path, 'other')))])


def _dialog_directory(box, monkeypatch):
    opened = []

    def fake_exec(dialog):
        opened.append(Path(dialog.directory().absolutePath()))
        return 0

    monkeypatch.setattr(QFileDialog, 'exec', fake_exec)
    box.choose_local_file()
    return opened[0]


@pytest.mark.parametrize(
    'make_item',
    [_album, _unmatched_album, _multi_disc_album, _multi_selection, _empty_first_selection],
    ids=['album', 'unmatched-only', 'multi-disc', 'multi-selection', 'empty-first-item'],
)
def test_dialog_opens_in_directory_of_first_file(box, remembered, tmp_path, monkeypatch, make_item):
    current = tmp_path / 'album' / 'CD1'
    current.mkdir(parents=True)
    box.item = make_item(current / '01.mp3')

    assert _dialog_directory(box, monkeypatch) == current


@pytest.mark.parametrize(
    'make_item',
    [
        lambda tmp_path: None,
        lambda tmp_path: _album(),
        lambda tmp_path: _album(tmp_path / 'gone' / '01.mp3'),
    ],
    ids=['no-item', 'album-without-files', 'missing-directory'],
)
def test_dialog_falls_back_to_remembered_directory(box, remembered, tmp_path, monkeypatch, make_item):
    box.item = make_item(tmp_path)

    assert _dialog_directory(box, monkeypatch) == remembered


def test_accepted_selection_is_remembered(box, remembered, tmp_path, monkeypatch):
    current = tmp_path / 'current'
    chosen = tmp_path / 'chosen'
    current.mkdir()
    chosen.mkdir()
    image = chosen / 'cover.png'
    image.touch()
    box.item = _album(current / '01.mp3')
    fetch = Mock()
    monkeypatch.setattr(box, 'fetch_remote_image', fetch)

    def fake_exec(dialog):
        dialog.selectFile(str(image))
        dialog.done(QDialog.DialogCode.Accepted)
        return 1

    monkeypatch.setattr(QFileDialog, 'exec', fake_exec)
    box.choose_local_file()

    assert Path(get_file_dialog_directory('cover_art_file')) == chosen
    assert [Path(call.args[0].toLocalFile()) for call in fetch.call_args_list] == [image]
