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

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import QUrl

from test.picardtestcase import get_test_data_path

from picard.config import get_config
from picard.file import File
from picard.i18n import setup_i18n
from picard.services import set_services_provider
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


def _image_types(item):
    return [image.mimetype for image in item.metadata.images]


def _setup_downloads(tagger, responses, on_download=None, box=None):
    def download_url(url, handler, **kwargs):
        if on_download:
            on_download(box)
        content_type, body = (responses or {}).get(url.toString(), (None, None))
        reply = Mock()
        reply.header.return_value = content_type
        handler(body or b'', reply, None if body else 'error')

    tagger.webservice.download_url.reset_mock()
    tagger.webservice.download_url.side_effect = download_url


def _drop(env, url, responses=None, item=None, fallback_data=None, on_download=None):
    """Drop image data and return the MIME types of all images the item has afterwards.

    `responses` maps URLs to the content type and data they return, all other downloads fail.
    `on_download` is called with the cover art box during each download.
    """
    item = _file() if item is None else item
    data = env.dropped_image if fallback_data is None else fallback_data
    env.box.item = item
    _setup_downloads(env.tagger, responses, on_download=on_download, box=env.box)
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
        IMAGE_URL: ('image/png', env.linked_image),
    }

    images = _drop(env, url, {u: available[u] for u in response_urls})

    assert images == ['image/png']


def test_local_image_is_added_once(env):
    images = _drop(env, QUrl.fromLocalFile(env.image_path).toString())

    assert images == ['image/png']


def test_image_dropped_signal_triggers_fetch_remote_image(env):
    item = _file()
    env.box.item = item
    _setup_downloads(env.tagger, {IMAGE_URL: ('image/png', env.linked_image)}, box=env.box)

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
            b'<img src="https://example.com/cover.png">',
            [PAGE_URL, IMAGE_URL],
            ['image/png'],
            id='html-with-img-src',
        ),
        pytest.param(
            PAGE_URL,
            {PAGE_URL: ('text/html', b'<html>')},
            b'<html>no image</html>',
            [PAGE_URL],
            [],
            id='html-without-img-src',
        ),
        pytest.param(
            GOOGLE_URL,
            {GOOGLE_URL: ('text/html', b'<html>'), IMAGE_URL: ('text/html', b'<html>')},
            b'<html>no image</html>',
            [GOOGLE_URL, IMAGE_URL],
            [],
            id='google-html-without-img-src',
        ),
    ],
)
def test_html_fallback_downloads_only_matched_img_url(
    env, url, responses, fallback_data, expected_urls, expected_images
):
    resolved_responses = {
        key: (ctype, env.linked_image if body == b'PNG' else body) for key, (ctype, body) in responses.items()
    }
    images = _drop(env, url, resolved_responses, fallback_data=fallback_data)

    assert _downloaded_urls(env.tagger) == expected_urls
    assert images == expected_images
