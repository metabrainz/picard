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

"""The "Other versions" menu of an album, built from picard.releasegroup.alternative_versions()."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from PyQt6 import (
    QtCore,
    QtWidgets,
)

from test.picardtestcase import load_test_json

from picard.releasegroup import (
    ReleaseGroup,
    alternative_versions,
)

import pytest

from picard.ui.itemviews.basetreeview import (
    _build_other_versions_actions,
    _load_other_versions,
)


def _version(release_id, name, extra=''):
    return {'id': release_id, 'name': name, 'extra': extra}


@pytest.fixture
def album():
    album = MagicMock()
    album.id = 'b'
    album.release_group.version_headings = 'Tracks / Year'
    return album


def _actions(qapp, album, alternatives):
    parent = QtCore.QObject()
    return parent, list(_build_other_versions_actions(parent, album, alternatives, lambda: None))


def test_a_heading_then_the_versions_divided_by_group(qapp, album):
    alternatives = [
        ((0, 0, 0), _version('a', 'A')),
        ((0, 0, 0), _version('b', 'B')),
        ((1, 0, 0), _version('c', 'C')),
    ]
    _parent, actions = _actions(qapp, album, alternatives)
    assert [action.text() for action in actions] == [
        'Tracks / Year / Country / Format / Label / Cat No',
        'A',
        'B',
        '',
        'C',
        '',
        'Configure…',
    ]
    assert actions[3].isSeparator()
    assert not actions[0].isEnabled()


def test_the_version_of_the_album_is_checked(qapp, album):
    _parent, actions = _actions(qapp, album, [((0, 0, 0), _version('a', 'A')), ((0, 0, 0), _version('b', 'B'))])
    assert [action.isChecked() for action in actions[1:3]] == [False, True]


def test_an_ampersand_of_a_name_is_shown_as_it_is(qapp, album):
    # A single & would make the next letter the shortcut key of the item.
    _parent, actions = _actions(qapp, album, [((0, 0, 0), _version('a', 'A&B Records'))])
    assert actions[1].text() == 'A&&B Records'


def test_the_disambiguation_is_the_tooltip(qapp, album):
    _parent, actions = _actions(qapp, album, [((0, 0, 0), _version('a', 'A', extra='Barcode: 123'))])
    assert actions[1].toolTip() == 'Barcode: 123'


@pytest.mark.parametrize(
    ('columns', 'versions', 'expected'),
    [
        (
            ['tracks', 'year'],
            [{'id': 'a', 'tracks': '10', 'year': ''}],
            ['Tracks / Year', '10 / —'],
        ),
        (
            ['tracks'],
            [
                {'id': 'a', 'tracks': '10', 'country': 'US', 'format': 'CD'},
                {'id': 'b', 'tracks': '10', 'country': 'DE', 'format': 'Vinyl'},
                {'id': 'c', 'tracks': '12', 'country': 'GB', 'format': 'CD'},
            ],
            ['Tracks', '10 / DE / Vinyl', '10 / US / CD', '', '12'],
        ),
    ],
)
def test_menu_formats_missing_fields_and_tracks_only(qapp, album, monkeypatch, columns, versions, expected):
    config = SimpleNamespace(
        setting={
            'other_versions_columns': columns,
            'preferred_release_countries': [],
            'preferred_release_formats': [],
        }
    )
    monkeypatch.setattr('picard.releasegroup.get_config', lambda: config)
    album.get_num_total_files.return_value = 10
    album.release_group.versions = [
        {**version, 'totaltracks': int(version['tracks']), 'countries': [], 'formats': []} for version in versions
    ]
    _parent, actions = _actions(qapp, album, alternative_versions(album))
    assert [action.text() for action in actions[: len(expected)]] == expected


def test_choosing_a_version_switches_the_album_to_it(qapp, album):
    _parent, actions = _actions(qapp, album, [((0, 0, 0), _version('a', 'A'))])
    actions[1].trigger()
    album.switch_release_version.assert_called_once()
    # The signal may pass the checked state along; the release ID comes first.
    assert album.switch_release_version.call_args.args[0] == 'a'


def _menu_texts(menu):
    return [action.text() for action in menu.actions()]


@pytest.fixture
def menu(qapp):
    menu = QtWidgets.QMenu()
    yield menu, menu.addAction('Show more details')
    menu.deleteLater()


def test_versions_already_loaded_are_shown_without_a_new_request(menu, album, monkeypatch):
    releases_menu, more_details = menu
    album.release_group.loaded = True
    album.release_group.load_error = None
    album.release_group.versions_count = 1
    monkeypatch.setattr(
        'picard.ui.itemviews.basetreeview.alternative_versions',
        lambda album, **kwargs: [((0, 0, 0), _version('b', 'B'))],
    )
    _load_other_versions(releases_menu, album, more_details, MagicMock(), lambda: None)
    album.release_group.load_versions.assert_not_called()
    assert _menu_texts(releases_menu) == [
        'Tracks / Year / Country / Format / Label / Cat No',
        'B',
        '',
        'Configure…',
        '',
        'Show more details',
    ]


def test_versions_are_requested_again_after_a_failed_request(menu, album):
    # PICARD-2810: a timeout must not be remembered as an empty list of versions.
    releases_menu, more_details = menu
    album.release_group.loaded = True
    album.release_group.load_error = 'Operation canceled'
    _load_other_versions(releases_menu, album, more_details, MagicMock(), lambda: None)
    album.release_group.load_versions.assert_called_once()
    assert _menu_texts(releases_menu) == ['Loading…', '', 'Show more details']


def test_a_failed_request_is_shown_in_the_menu(menu, album):
    releases_menu, more_details = menu
    album.release_group.loaded = False

    def fail(callback):
        album.release_group.loaded = True
        album.release_group.load_error = 'Operation canceled'
        callback()

    album.release_group.load_versions.side_effect = fail
    _load_other_versions(releases_menu, album, more_details, MagicMock(), lambda: None)
    texts = _menu_texts(releases_menu)
    assert texts == ['Could not load other versions', '', 'Show more details']
    assert not releases_menu.actions()[0].isEnabled()


@pytest.fixture
def requests(monkeypatch):
    """The handlers of the browse requests a real ReleaseGroup sends."""
    handlers = []

    def browse_releases(handler, **kwargs):
        handlers.append(handler)
        return f'request {len(handlers)}'

    mb_api = MagicMock()
    mb_api.browse_releases.side_effect = browse_releases
    monkeypatch.setattr('picard.releasegroup.services', lambda: SimpleNamespace(mb_api=mb_api))
    return handlers


def _fail(handler):
    http = MagicMock()
    http.errorString.return_value = 'Operation canceled'
    handler({}, http, True)


def test_the_versions_are_shown_once_a_retry_succeeds(qapp, album, requests):
    album.release_group = ReleaseGroup('rg')
    album.get_num_total_files.return_value = 5

    first = QtWidgets.QMenu()
    _load_other_versions(first, album, first.addAction('Show more details'), MagicMock(), lambda: None)
    _fail(requests[0])
    assert _menu_texts(first) == ['Could not load other versions', '', 'Show more details']

    second = QtWidgets.QMenu()
    _load_other_versions(second, album, second.addAction('Show more details'), MagicMock(), lambda: None)
    assert len(requests) == 2
    requests[1](load_test_json('release_group_2.json'), MagicMock(), None)
    names = [version['name'] for _group, version in alternative_versions(album)]
    assert len(names) == 3
    texts = _menu_texts(second)
    assert 'Could not load other versions' not in texts
    assert 'Loading…' not in texts
    assert texts[0] == 'Tracks / Year / Country / Format / Label / Cat No'
    assert sorted(texts[1:4]) == sorted(names)
    assert texts[4:] == ['', 'Configure…', '', 'Show more details']

    # Once loaded, the versions come from the release group without a new request.
    third = QtWidgets.QMenu()
    _load_other_versions(third, album, third.addAction('Show more details'), MagicMock(), lambda: None)
    assert len(requests) == 2
    assert _menu_texts(third) == texts


def test_the_pending_request_is_aborted_when_the_menu_is_destroyed(qapp, album, requests):
    album.release_group = ReleaseGroup('rg')
    webservice = MagicMock()
    releases_menu = QtWidgets.QMenu()
    _load_other_versions(releases_menu, album, releases_menu.addAction('Show more details'), webservice, lambda: None)
    webservice.abort_task.assert_not_called()

    releases_menu.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    webservice.abort_task.assert_called_once_with('request 1')
    # A reply that still arrives must not touch the deleted menu.
    requests[0](load_test_json('release_group_2.json'), MagicMock(), None)
