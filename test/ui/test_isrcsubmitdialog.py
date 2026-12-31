# Picard, the next-generation MusicBrainz tagger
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


from unittest.mock import Mock

from PyQt6 import QtWidgets
from PyQt6.QtCore import (
    QEvent,
    Qt,
)

from picard.album import Album
from picard.file import File
from picard.isrcsubmit import ISRCSubmitManager
from picard.track import Track
from picard.webservice.api_helpers import MBAPIHelper

import pytest

from picard.ui.isrcsubmitdialog import ISRCSubmitDialog
from picard.ui.mainwindow import MainWindow


@pytest.fixture()
def window(qapp, config, patch_tagger_instance, monkeypatch):
    patch_tagger_instance('picard.item', 'picard.ui')
    config.setting['server_host'] = 'musicbrainz.org'
    parent = QtWidgets.QWidget()
    tagger = Mock(webservice=Mock(), albums={})
    monkeypatch.setattr(parent, 'tagger', tagger, raising=False)
    monkeypatch.setattr('picard.file.services', lambda: tagger)
    tagger.isrc_submit_manager = ISRCSubmitManager(MBAPIHelper(tagger.webservice))
    yield parent
    parent.deleteLater()


def add_edition(window, release_id, recording='rec-1'):
    album = Album(release_id)
    window.tagger.albums[release_id] = album
    album.metadata['album'] = 'Same title'
    album.metadata['albumartist'] = 'Artist'
    track = Track('track', album)
    album.tracks.append(track)
    track.orig_metadata['musicbrainz_recordingid'] = recording
    file = File('private/folder/track.mp3')
    file.parent_item = track
    file.orig_metadata['isrc'] = 'USRC17607839'
    file.isrc_update()
    return file


def test_unchecked_edition_sharing_recording_and_isrc_stays_pending(window, monkeypatch):
    first = add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    second = add_edition(window, '91f23d34-b7ea-49c9-bb77-25b1fd5452a9')

    def select_first(dialog):
        tree = dialog._tree
        assert tree.topLevelItemCount() == 2
        a, b = tree.topLevelItem(0), tree.topLevelItem(1)
        assert a.text(0) != b.text(0)
        assert a.toolTip(0) == first.parent_item.album.id
        assert b.toolTip(0) == second.parent_item.album.id
        b.child(0).setCheckState(0, Qt.CheckState.Unchecked)
        a.child(0).setCheckState(0, Qt.CheckState.Unchecked)
        assert not dialog._submit_button.isEnabled()
        a.child(0).setCheckState(0, Qt.CheckState.Checked)
        assert dialog._submit_button.isEnabled()
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(ISRCSubmitDialog, 'exec', select_first)
    MainWindow._on_submit_isrc(window)
    post = window.tagger.webservice.post_url
    post.assert_called_once()
    request = post.call_args.kwargs
    assert first.parent_item.album.id in request['data']
    assert second.parent_item.album.id not in request['data']
    assert 'private' not in request['data']
    request['handler']({}, None, None)
    # The manager starts the next queued request only after the first reply.
    post.assert_called_once()
    manager = window.tagger.isrc_submit_manager
    assert manager.is_submitted(first)
    assert not manager.is_submitted(second)


@pytest.mark.parametrize('same_group', [False, True])
def test_prefix_collisions_are_scoped_to_the_same_artist_and_title(window, same_group):
    first = '60a834bf-31fb-4d35-8c7e-10bb216770c0'
    third = '60a834bf-7ea1-49c9-bb77-25b1fd5452a9'
    add_edition(window, first)
    add_edition(window, '91f23d34-b7ea-49c9-bb77-25b1fd5452a9')
    other = add_edition(window, third)
    if not same_group:
        other.parent_item.album.metadata['albumartist'] = 'Other artist'

    dialog = ISRCSubmitDialog(window.tagger.isrc_submit_manager.pending_details(), parent=window)
    a, b, c = (dialog._tree.topLevelItem(i) for i in range(3))
    assert a is not None and b is not None and c is not None
    assert a.text(0) == f'[{first if same_group else first[:8]}] Artist - Same title'
    assert b.text(0) == '[91f23d34] Artist - Same title'
    assert c.text(0) == (f'[{third}] Artist - Same title' if same_group else 'Other artist - Same title')
    assert a.toolTip(0) == first


def test_conflict_across_editions_disables_submit(window):
    add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    add_edition(window, '91f23d34-b7ea-49c9-bb77-25b1fd5452a9', 'rec-2')
    dialog = ISRCSubmitDialog(window.tagger.isrc_submit_manager.pending_details(), parent=window)
    assert dialog._tree.topLevelItemCount() == 2
    assert dialog._submit_button is not None and not dialog._submit_button.isEnabled()
    assert not dialog.get_selected_rows()


def test_cancel_sends_nothing_and_releases_dialog(window, monkeypatch, qapp):
    add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    monkeypatch.setattr(ISRCSubmitDialog, 'exec', lambda self: QtWidgets.QDialog.DialogCode.Rejected)
    MainWindow._on_submit_isrc(window)
    window.tagger.webservice.post_url.assert_not_called()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not window.findChildren(ISRCSubmitDialog)


@pytest.mark.parametrize('recording', ['rec-2', None])
def test_recording_changes_before_confirmation(window, recording, monkeypatch):
    notifier = Mock()
    monkeypatch.setattr('picard.isrcsubmit.notifier', lambda: notifier)
    file = add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    manager = window.tagger.isrc_submit_manager
    rows = manager.pending_details()[file.parent_item.album.id].tracks
    if recording is None:
        del file.parent_item.orig_metadata['musicbrainz_recordingid']
    else:
        file.parent_item.orig_metadata['musicbrainz_recordingid'] = recording
    manager.submit(selected_rows=rows)
    window.tagger.webservice.post_url.assert_not_called()
    notifier.status_message.assert_called_with(
        'Some ISRCs were skipped because the pending data changed', echo=None, timeout=3000
    )
    assert manager.is_submitted(file)
    assert manager.unsubmitted_count == 0
    assert not manager.pending_details()

    file.parent_item.orig_metadata['musicbrainz_recordingid'] = 'rec-1'
    assert not manager.is_submitted(file)
    assert manager.unsubmitted_count == 1
    assert manager.pending_details()[file.parent_item.album.id].tracks[0].submittable
    window.tagger.webservice.post_url.assert_not_called()


@pytest.mark.parametrize(
    'change, destination',
    [
        ({'use_server_for_submission': False}, 'musicbrainz.org'),
        ({'server_port': 8043}, 'mirror.example.com:8043'),
    ],
)
def test_submission_server_change_requires_new_confirmation(window, config, monkeypatch, change, destination):
    notifier = Mock()
    monkeypatch.setattr('picard.isrcsubmit.notifier', lambda: notifier)
    config.setting.update(server_host='mirror.example.com', server_port=8042, use_server_for_submission=True)
    first = add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    second = add_edition(window, '91f23d34-b7ea-49c9-bb77-25b1fd5452a9')
    monkeypatch.setattr(ISRCSubmitDialog, 'exec', lambda self: QtWidgets.QDialog.DialogCode.Accepted)
    MainWindow._on_submit_isrc(window)
    post = window.tagger.webservice.post_url
    assert post.call_args.kwargs['url'].authority() == 'mirror.example.com:8042'
    config.setting.update(change)
    post.call_args.kwargs['handler']({}, None, None)
    post.assert_called_once()
    notifier.status_message.assert_called_with(
        'The submission server changed. Review the remaining ISRCs and submit again.', echo=None, timeout=3000
    )
    manager = window.tagger.isrc_submit_manager
    assert manager.is_submitted(first)
    assert not manager.is_submitted(second)

    MainWindow._on_submit_isrc(window)
    assert post.call_count == 2
    request = post.call_args.kwargs
    assert request['url'].authority() == destination
    assert f'{destination}/release/{second.parent_item.album.id}' in request['data']
    request['handler']({}, None, None)
    assert manager.unsubmitted_count == 0


def test_lookup_mirror_change_keeps_same_submission_server(window, config):
    config.setting.update(server_host='first.example.com', use_server_for_submission=False)
    add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    add_edition(window, '91f23d34-b7ea-49c9-bb77-25b1fd5452a9')
    manager = window.tagger.isrc_submit_manager
    manager.submit()
    post = window.tagger.webservice.post_url
    config.setting['server_host'] = 'second.example.com'
    post.call_args.kwargs['handler']({}, None, None)
    assert post.call_count == 2
    assert post.call_args.kwargs['url'].authority() == 'musicbrainz.org'
    post.call_args.kwargs['handler']({}, None, None)
    assert manager.unsubmitted_count == 0


@pytest.mark.parametrize('opt_in, host', [(False, 'musicbrainz.org'), (True, 'mirror.example.com')])
def test_file_and_second_disc_share_one_request_and_submission_host(window, config, monkeypatch, opt_in, host):
    config.setting.update(server_host='mirror.example.com', server_port=8042, use_server_for_submission=opt_in)
    monkeypatch.setattr('picard.album.services', lambda: window.tagger)
    file = add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    file.parent_item.metadata['discnumber'] = '1'
    album = file.parent_item.album
    disc_track = Track('second', album)
    album.tracks.append(disc_track)
    disc_track.metadata['discnumber'] = '2'
    disc_track.metadata['~musicbrainz_discids'] = 'disc-two'
    disc_track.metadata['musicbrainz_recordingid'] = 'rec-2'
    album._discids.add('disc-two')
    album._disc_isrcs = {1: 'GBAYE0000351'}
    album._submit_disc_isrcs()

    monkeypatch.setattr(ISRCSubmitDialog, 'exec', lambda self: QtWidgets.QDialog.DialogCode.Accepted)
    MainWindow._on_submit_isrc(window)
    post = window.tagger.webservice.post_url
    post.assert_called_once()
    request = post.call_args.kwargs
    assert request['url'].host() == host
    assert f"{request['url'].authority()}/release/{album.id}" in request['data']
    assert 'file tags and disc data' in request['data']
    assert 'GBAYE0000351' in request['data']
    assert 'USRC17607839' in request['data']
    request['handler']({}, None, None)
    assert window.tagger.isrc_submit_manager.unsubmitted_count == 0


def test_stop_before_a_request_starts_allows_retry(window):
    file = add_edition(window, '60a834bf-31fb-4d35-8c7e-10bb216770c0')
    file.parent_item.album.loaded = True
    manager = window.tagger.isrc_submit_manager
    manager.submit()
    MainWindow.stop_network_requests(window)
    manager.submit()
    assert window.tagger.webservice.post_url.call_count == 2
