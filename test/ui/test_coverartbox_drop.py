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


"""Tests for adding images dropped on the cover art box."""

from functools import partial
import gc
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import (
    Mock,
    patch,
)

from PyQt6.QtCore import QUrl

from test.picardtestcase import get_test_data_path

from picard.album import (
    Album,
    NatAlbum,
)
from picard.cluster import (
    Cluster,
    TempItemList,
)
from picard.config import get_config
from picard.coverart.image import CoverArtImage
from picard.coverart.setters import CoverArtSetter
from picard.file import File
from picard.i18n import (
    N_,
    setup_i18n,
)
from picard.services import set_services_provider
from picard.track import (
    NonAlbumTrack,
    Track,
)
from picard.util import (
    normpath,
    resolve_fs_path,
)
from picard.workspace import (
    Workspace,
    set_workspace_provider,
)

import pytest

from picard.ui.coverartbox import CoverArtBox


IMAGE_URL = 'https://example.com/cover.png'
PAGE_URL = 'https://example.com/page.html'
GOOGLE_URL = 'https://www.google.com/imgres?imgurl=' + IMAGE_URL
BING_URL = 'https://www.bing.com/images/search?mediaurl=' + IMAGE_URL
HTML_IMG = b'<img src="https://example.com/cover.png">'


@pytest.fixture
def env(qapp, patch_tagger_instance, monkeypatch):
    setup_i18n(None, 'C')
    tagger = patch_tagger_instance(
        'picard.item',
        'picard.track',
        'picard.ui.coverartbox',
        'picard.ui.coverartbox.coverartthumbnail',
    )
    tagger.primaryScreen.return_value.devicePixelRatio.return_value = 1.0
    wks = Workspace()
    tagger.albums = wks.albums
    tagger.clusters = wks.clusters
    tagger.files = wks.files
    tagger.nats = None
    tagger.acoustid_manager = tagger.acoustid_client = tagger.isrc_submit_manager = Mock()
    set_services_provider(tagger)
    set_workspace_provider(wks)

    config = get_config()
    config.setting['load_image_behavior'] = 'append'
    config.setting['save_images_to_tags'] = True
    monkeypatch.setattr(config.setting, 'setting_changed', Mock(), raising=False)

    box = CoverArtBox()
    image_path = str(get_test_data_path('mb.png'))
    try:
        yield SimpleNamespace(
            box=box,
            tagger=tagger,
            wks=wks,
            config=config,
            image_path=image_path,
            linked_image=Path(image_path).read_bytes(),
            dropped_image=Path(get_test_data_path('mb.jpg')).read_bytes(),
        )
    finally:
        box.deleteLater()
        set_workspace_provider(None)
        set_services_provider(None)


def _file(name='a.mp3'):
    file = File(name)
    file.metadata['title'] = 'title'
    return file


def _album_with_track(wks, album_id='a1', track_id='t1', file_name='a.mp3'):
    album = Album(album_id)
    album.metadata['album'] = 'album'
    track = Track(track_id, album)
    track.metadata['title'] = 'title'
    file = _file(file_name)
    file.parent_item = track
    track.add_file(file)
    album.tracks.append(track)
    wks.files[file.filename] = file
    wks.albums[album.id] = album
    return album, track, file


def _nat_album_with_tracks(env, *track_ids):
    nats = NatAlbum()
    env.wks.albums[nats.id] = env.wks.nats = env.tagger.nats = nats
    tracks = []
    for track_id in track_ids:
        track = NonAlbumTrack(track_id)
        track.metadata['title'] = 'title'
        file = _file(f'{track_id}.mp3')
        file.parent_item = track
        track.add_file(file)
        env.wks.files[file.filename] = file
        nats.tracks.append(track)
        tracks.append(track)
    return nats, tracks


def _image_types(item):
    return [image.mimetype for image in item.metadata.images]


def _setup_downloads(env, responses, on_download=None):
    def download_url(url, handler, **kwargs):
        if on_download:
            on_download()
        content_type, body = (responses or {}).get(url.toString(), (None, None))
        if body == b'PNG':
            body = env.linked_image
        reply = Mock()
        reply.header.return_value = content_type
        handler(body or b'', reply, None if body else 'error')

    env.tagger.webservice.download_url.reset_mock()
    env.tagger.webservice.download_url.side_effect = download_url


def _drop(env, url, responses=None, item=None, fallback_data=None, on_download=None):
    item = _file() if item is None else item
    data = env.dropped_image if fallback_data is None else fallback_data
    env.box.item = item
    _setup_downloads(env, responses, on_download=on_download)
    env.box.fetch_remote_image(QUrl(url), data)
    return _image_types(item)


def _downloaded_urls(tagger):
    return [call.kwargs['url'].toString() for call in tagger.webservice.download_url.call_args_list]


@pytest.mark.parametrize(
    ('url', 'response_urls'),
    [
        pytest.param(IMAGE_URL, [IMAGE_URL], id='image'),
        pytest.param(GOOGLE_URL, [GOOGLE_URL, IMAGE_URL], id='google-imgurl'),
        pytest.param(BING_URL, [BING_URL, IMAGE_URL], id='bing-mediaurl'),
    ],
)
def test_linked_image_is_added_once(env, url, response_urls):
    available = {
        GOOGLE_URL: ('text/html', b'<html>'),
        BING_URL: ('text/html', b'<html>'),
        IMAGE_URL: ('image/png', b'PNG'),
    }
    assert _drop(env, url, {u: available[u] for u in response_urls}) == ['image/png']


def test_local_image_is_added_once(env):
    assert _drop(env, QUrl.fromLocalFile(env.image_path).toString()) == ['image/png']


def test_image_dropped_signal_triggers_fetch_remote_image(env):
    item = _file()
    env.box.item = item
    _setup_downloads(env, {IMAGE_URL: ('image/png', b'PNG')})

    env.box.cover_art.image_dropped.emit(QUrl(IMAGE_URL), env.dropped_image)

    assert _image_types(item) == ['image/png']
    assert _downloaded_urls(env.tagger) == [IMAGE_URL]


@pytest.mark.parametrize(
    ('url', 'responses'),
    [
        pytest.param('', {}, id='no-url'),
        pytest.param(IMAGE_URL, {}, id='download-fails'),
        pytest.param(PAGE_URL, {PAGE_URL: ('text/html', b'<html>')}, id='link-to-web-page'),
        pytest.param(IMAGE_URL, {IMAGE_URL: (None, b'data')}, id='no-content-type'),
        pytest.param(GOOGLE_URL, {GOOGLE_URL: ('text/html', b'<html>')}, id='google-search-fails'),
        pytest.param('file:///does/not/exist.png', {}, id='missing-local-file'),
        pytest.param(QUrl.fromLocalFile(__file__).toString(), {}, id='local-file-not-image'),
    ],
)
def test_dropped_data_is_added_once_without_linked_image(env, url, responses):
    assert _drop(env, url, responses) == ['image/jpeg']


@pytest.mark.parametrize(
    ('url', 'responses', 'fallback_data', 'expected_urls', 'expected_images'),
    [
        pytest.param(
            PAGE_URL,
            {PAGE_URL: ('text/html', b'<html>'), IMAGE_URL: ('image/png', b'PNG')},
            HTML_IMG,
            [PAGE_URL, IMAGE_URL],
            ['image/png'],
            id='html-with-img-src',
        ),
        pytest.param(
            PAGE_URL, {PAGE_URL: ('text/html', b'<html>')}, b'<html>no image</html>', [PAGE_URL], [], id='html-no-img'
        ),
        pytest.param(
            GOOGLE_URL,
            {GOOGLE_URL: ('text/html', b'<html>'), IMAGE_URL: ('text/html', b'<html>')},
            b'<html>no image</html>',
            [GOOGLE_URL, IMAGE_URL],
            [],
            id='google-html-no-img',
        ),
    ],
)
def test_html_fallback_downloads_only_matched_img_url(
    env, url, responses, fallback_data, expected_urls, expected_images
):
    images = _drop(env, url, responses, fallback_data=fallback_data)
    assert _downloaded_urls(env.tagger) == expected_urls
    assert images == expected_images


@pytest.mark.parametrize(
    ('url', 'expected'),
    [
        pytest.param(IMAGE_URL, ['image/png'], id='image'),
        pytest.param(GOOGLE_URL, ['image/png'], id='google-imgurl'),
        pytest.param(PAGE_URL, ['image/jpeg'], id='dropped-data'),
    ],
)
def test_image_is_added_to_the_item_it_was_dropped_on(env, url, expected):
    responses = {
        IMAGE_URL: ('image/png', b'PNG'),
        GOOGLE_URL: ('text/html', b'<html>'),
        PAGE_URL: ('text/html', b'<html>'),
    }
    other = _file('other.mp3')
    images = _drop(env, url, responses, on_download=partial(setattr, env.box, 'item', other))
    assert images == expected
    assert _image_types(other) == []


@pytest.mark.parametrize(
    ('behavior', 'with_existing', 'expected'),
    [
        pytest.param('replace', False, ['image/png'], id='replace'),
        pytest.param('append', True, ['image/jpeg', 'image/png'], id='append-keeps-existing'),
    ],
)
def test_image_is_added_to_all_files_it_was_dropped_on(env, behavior, with_existing, expected):
    env.config.setting['load_image_behavior'] = behavior
    files = [_file('a.mp3'), _file('b.mp3')]
    if with_existing:
        for file in files:
            file.metadata.images.append(
                CoverArtImage(url='file:///existing.jpg', types=['front'], data=env.dropped_image)
            )
    selection = TempItemList(items=files)

    def deselect():
        # CoverArtBox empties the list as soon as the selection changes
        selection.clear()
        env.box.item = None

    _drop(env, IMAGE_URL, {IMAGE_URL: ('image/png', b'PNG')}, item=selection, on_download=deselect)
    assert [_image_types(file) for file in files] == [expected, expected]


def test_temp_item_list_is_cleared_when_set_coverart_raises(env):
    files = [_file('a.mp3'), _file('b.mp3')]
    env.box.item = TempItemList(items=files)
    _setup_downloads(env, {IMAGE_URL: ('image/png', b'PNG')})

    with (
        patch('picard.ui.coverartbox.CoverArtSetter.set_coverart', side_effect=RuntimeError('boom')),
        patch.object(TempItemList, 'clear', autospec=True) as mock_clear,
    ):
        with pytest.raises(RuntimeError, match='boom'):
            env.box.fetch_remote_image(QUrl(IMAGE_URL), b'')

    mock_clear.assert_called_once()
    assert mock_clear.call_args.args[0] is not env.box.item
    assert list(mock_clear.call_args.args[0].items) == files


@pytest.mark.parametrize(
    ('start_behavior', 'later_behavior', 'expected'),
    [
        pytest.param('append', 'replace', ['image/jpeg', 'image/png'], id='append-to-replace'),
        pytest.param('replace', 'append', ['image/png'], id='replace-to-append'),
    ],
)
def test_load_image_behavior_is_captured_at_download_start(env, start_behavior, later_behavior, expected):
    env.config.setting['load_image_behavior'] = start_behavior
    file = _file()
    file.metadata.images.append(CoverArtImage(url='file:///existing.jpg', types=['front'], data=env.dropped_image))
    images = _drop(
        env,
        IMAGE_URL,
        {IMAGE_URL: ('image/png', b'PNG')},
        item=file,
        on_download=partial(env.config.setting.__setitem__, 'load_image_behavior', later_behavior),
    )
    assert images == expected


@pytest.mark.parametrize(
    'kind',
    [
        'file',
        'album',
        'nat-album',
        'track-album-removed',
        'track-refreshed',
        'cluster',
        'unmatched-files',
        'gc-album-cluster',
    ],
)
def test_removed_item_does_not_receive_cover_art(env, monkeypatch, kind):
    extra_items = []
    if kind == 'file':
        file = _file()
        item = file
        remove = file.remove
    elif kind == 'album':
        album, track, file = _album_with_track(env.wks)
        item, extra_items = album, [track, file]
        remove = partial(env.wks.remove_album, album)
    elif kind == 'nat-album':
        nats, [nat_track] = _nat_album_with_tracks(env, 'nat1')
        item, extra_items = nats, [nat_track]
        remove = partial(env.wks.remove_album, nats)
    elif kind == 'track-album-removed':
        album, track, file = _album_with_track(env.wks)
        item, extra_items = track, [file]
        remove = partial(env.wks.remove_album, album)
    elif kind == 'track-refreshed':
        album, old_track, _file_obj = _album_with_track(env.wks)
        new_track = Track('t1', album)
        item, extra_items = old_track, [new_track, _file_obj]
        remove = partial(setattr, album, 'tracks', [new_track])
    elif kind == 'cluster':
        item = Cluster('My Cluster')
        env.wks.clusters.append(item)
        remove = partial(env.wks.remove_cluster, item)
    elif kind == 'unmatched-files':
        album, _track, _file_obj = _album_with_track(env.wks)
        unmatched_file = _file('unmatched.mp3')
        album.unmatched_files.add_file(unmatched_file, new_album=False)
        env.wks.files[unmatched_file.filename] = unmatched_file
        item, extra_items = album.unmatched_files, [unmatched_file]
        remove = partial(env.wks.remove_album, album)
    else:
        album = Album('a1')
        env.wks.albums[album.id] = album
        # Standalone cluster (no album signal back-reference) so GC clears its weakref.
        item = Cluster('Unmatched Files', special=True, related_album=album, hide_if_empty=True)
        # Avoid pytest's LogCaptureHandler (and Mock.call_args) retaining album.
        monkeypatch.setattr('picard.workspace.log', SimpleNamespace(debug=lambda *_args, **_kwargs: None))

        def _noop(_album):
            return None

        def remove():
            nonlocal album
            env.tagger.isrc_submit_manager.remove_album = _noop
            env.wks.remove_album(album)
            album = None
            gc.collect()
            assert item.album is None

    ui_item = Mock()
    item.ui_item = ui_item

    def remove_and_reset():
        remove()
        ui_item.reset_mock()

    with patch('picard.ui.coverartbox.CoverArtSetter', wraps=CoverArtSetter) as spy_setter:
        _drop(env, IMAGE_URL, {IMAGE_URL: ('image/png', b'PNG')}, item=item, on_download=remove_and_reset)

    spy_setter.assert_not_called()
    ui_item.update.assert_not_called()
    assert all(_image_types(obj) == [] for obj in [item, *extra_items])


@pytest.mark.parametrize('kind', ['file', 'non-album-track', 'unmatched-files'])
def test_partial_removal_applies_only_to_live_item(env, kind):
    if kind == 'file':
        removed, live = _file('removed.mp3'), _file('live.mp3')
        remove = removed.remove
    elif kind == 'non-album-track':
        _nats, [removed, live] = _nat_album_with_tracks(env, 'nat1', 'nat2')
        remove = partial(env.wks.remove_nat, removed)
    else:
        album, _track, _file_obj = _album_with_track(env.wks)
        removed, live = album.unmatched_files, _file('live.mp3')
        remove = partial(env.wks.remove_album, album)

    with patch('picard.ui.coverartbox.CoverArtSetter', wraps=CoverArtSetter) as spy_setter:
        _drop(
            env,
            IMAGE_URL,
            {IMAGE_URL: ('image/png', b'PNG')},
            item=TempItemList(items=[removed, live]),
            on_download=remove,
        )

    assert spy_setter.call_args.args[2] is live
    assert _image_types(removed) == []
    assert _image_types(live) == ['image/png']


@pytest.mark.parametrize(
    ('url', 'responses', 'fallback_data', 'use_unmatched'),
    [
        pytest.param(GOOGLE_URL, {GOOGLE_URL: ('text/html', b'<html>')}, b'dropped', False, id='google-imgurl'),
        pytest.param(BING_URL, {BING_URL: ('text/html', b'<html>')}, b'dropped', False, id='bing-mediaurl'),
        pytest.param(PAGE_URL, {PAGE_URL: ('text/html', b'<html>')}, HTML_IMG, False, id='html-fallback'),
        pytest.param(GOOGLE_URL, {GOOGLE_URL: ('text/html', b'<html>')}, b'dropped', True, id='unmatched-google'),
        pytest.param(PAGE_URL, {PAGE_URL: ('text/html', b'<html>')}, HTML_IMG, True, id='unmatched-html'),
    ],
)
def test_item_removed_during_lookup_skips_followup(env, url, responses, fallback_data, use_unmatched):
    if use_unmatched:
        album, _track, _file_obj = _album_with_track(env.wks)
        item = album.unmatched_files
        remove = partial(env.wks.remove_album, album)
    else:
        item = _file()
        remove = item.remove

    images = _drop(env, url, responses, item=item, fallback_data=fallback_data, on_download=remove)

    assert _downloaded_urls(env.tagger) == [url]
    assert images == []


@pytest.mark.parametrize('kind', ['special-cluster', 'unmatched-files', 'redirected-album'])
def test_live_special_items_still_receive_cover_art(env, kind):
    on_download = None
    if kind == 'special-cluster':
        item = Cluster('Special', special=True)
        file = _file()
        file.parent_item = item
        item.files.append(file)
    elif kind == 'unmatched-files':
        album, _track, _file_obj = _album_with_track(env.wks)
        item = album.unmatched_files
        file = _file('unmatched.mp3')
        item.add_file(file, new_album=False)
    else:
        item, _track, file = _album_with_track(env.wks, album_id='old-id')
        on_download = partial(item._hande_release_redirect, {'id': 'new-id'})

    assert _drop(env, IMAGE_URL, {IMAGE_URL: ('image/png', b'PNG')}, item=item, on_download=on_download) == [
        'image/png'
    ]
    assert _image_types(file) == ['image/png']


def test_unlinked_track_after_deleting_files_is_passed_to_setter(env):
    album, track, file = _album_with_track(env.wks)
    # _handle_filelist rebuilds track.metadata.images from children on exit,
    # which clears the image when track.files is empty.
    with patch('picard.ui.coverartbox.CoverArtSetter', wraps=CoverArtSetter) as spy_setter:
        _drop(
            env,
            IMAGE_URL,
            {IMAGE_URL: ('image/png', b'PNG')},
            item=track,
            on_download=partial(env.wks.remove, [track]),
        )

    assert track in album.tracks
    assert spy_setter.call_args.args[2] is track
    assert _image_types(track) == []
    assert _image_types(file) == []


def test_removed_item_before_local_apply_skips_fallback_and_setter(env, monkeypatch):
    file = _file()
    env.box.item = file
    real_open = open
    target_path = resolve_fs_path(normpath(env.image_path))

    def remove_on_read(path, *args, **kwargs):
        if str(path) == target_path:
            file.remove()
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr('picard.ui.coverartbox.open', remove_on_read, raising=False)
    with (
        patch('picard.ui.coverartbox.CoverArtSetter') as mock_setter,
        patch.object(env.box, 'load_remote_image', wraps=env.box.load_remote_image) as spy_load,
    ):
        env.box.fetch_remote_image(QUrl.fromLocalFile(env.image_path), env.dropped_image)

    assert spy_load.call_count == 1
    mock_setter.assert_not_called()
    assert _image_types(file) == []


@pytest.mark.parametrize(
    ('url', 'responses', 'fallback_data', 'setup_item', 'expected_called'),
    [
        pytest.param('http://example.com/cover.png', {}, None, 'file', True, id='http'),
        pytest.param(IMAGE_URL, {IMAGE_URL: ('image/png', b'PNG')}, None, 'file', True, id='https'),
        pytest.param(
            GOOGLE_URL,
            {GOOGLE_URL: ('text/html', b'<html>'), IMAGE_URL: ('image/png', b'PNG')},
            b'x',
            'file',
            True,
            id='google-redirect',
        ),
        pytest.param(
            BING_URL,
            {BING_URL: ('text/html', b'<html>'), IMAGE_URL: ('image/png', b'PNG')},
            b'x',
            'file',
            True,
            id='bing-redirect',
        ),
        pytest.param(
            PAGE_URL,
            {PAGE_URL: ('text/html', b'<html>'), IMAGE_URL: ('image/png', b'PNG')},
            HTML_IMG,
            'file',
            True,
            id='html-fallback',
        ),
        pytest.param('file:///does/not/exist.png', {}, None, 'file', False, id='file'),
        pytest.param('', {}, None, 'file', False, id='empty-url'),
        pytest.param(IMAGE_URL, {}, None, 'removed', False, id='removed-item'),
        pytest.param(IMAGE_URL, {}, None, 'empty-selection', False, id='empty-selection'),
    ],
)
def test_statusbar_message(env, url, responses, fallback_data, setup_item, expected_called):
    if setup_item == 'removed':
        item = _file()
        item.remove()
    elif setup_item == 'empty-selection':
        item = TempItemList(items=[])
    else:
        item = _file()

    _drop(env, url, responses, item=item, fallback_data=fallback_data)

    if expected_called:
        env.tagger.window.set_statusbar_message.assert_called_once_with(N_('Downloading cover art…'), timeout=5000)
    else:
        env.tagger.window.set_statusbar_message.assert_not_called()
        env.tagger.webservice.download_url.assert_not_called()
