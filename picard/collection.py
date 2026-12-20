# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2013 Michael Wiencek
# Copyright (C) 2014 Lukáš Lalinský
# Copyright (C) 2014, 2017 Sophist-UK
# Copyright (C) 2014, 2017-2021, 2023-2026 Laurent Monin
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2019, 2021-2022, 2024, 2026 Philipp Wolfer
# Copyright (C) 2025 Bob Swift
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


from collections.abc import (
    Callable,
    Sequence,
)
from functools import partial
from typing import (
    Any,
    Protocol,
)

from PyQt6.QtNetwork import QNetworkReply

from picard import log
from picard.config import get_config
from picard.external_services.metabrainz import metabrainz_oauth_manager
from picard.i18n import (
    N_,
    ngettext,
)
from picard.notification import notifier
from picard.services import services


user_collections: dict[str, 'Collection'] = {}


class CollectionsLoaded(Protocol):
    """The callback of :func:`load_user_collections`: told why the collections could not be loaded, if they could not."""

    def __call__(self, error: str | None = None) -> Any: ...


class Collection:
    def __init__(self, collection_id: str) -> None:
        self.id = collection_id
        self.name = ''
        self.size = 0
        self.pending_releases: set[str] = set()
        self.releases: set[str] = set()

    @property
    def size(self) -> int:
        return self._size

    @size.setter
    def size(self, value: int | str) -> None:
        self._size = int(value)

    def __repr__(self) -> str:
        return '<Collection %s (%s)>' % (self.name, self.id)

    def _modify(
        self,
        api_method: Callable[[str, list[str], Callable[..., None]], None],
        success_handler: Callable[[set[str], Callable], None],
        releases: set[str],
        callback: Callable,
    ) -> None:
        releases -= self.pending_releases
        if releases:
            self.pending_releases |= releases
            when_done = partial(self._finished, success_handler, callback)
            api_method(self.id, list(releases), when_done)

    def add_releases(self, releases: set[str], callback: Callable) -> None:
        api_method = services().mb_api.put_to_collection
        self._modify(api_method, self._success_add, set(releases), callback)

    def remove_releases(self, releases: set[str], callback: Callable) -> None:
        api_method = services().mb_api.delete_from_collection
        self._modify(api_method, self._success_remove, set(releases), callback)

    def _finished(
        self,
        success_handler: Callable[[set[str], Callable], None],
        callback: Callable,
        releases: Sequence[str],
        document: Any,
        reply: QNetworkReply,
        error: QNetworkReply.NetworkError | Exception | None,
    ) -> None:
        # Called once for each batch of releases sent, with the releases of that batch
        unique_releases = set(releases)
        self.pending_releases -= unique_releases
        if not error:
            success_handler(unique_releases, callback)
        else:
            self._error(reply, callback)

    def _error(self, reply: QNetworkReply, callback: Callable) -> None:
        error_text = reply.errorString()
        notifier().status_message(
            N_("Error while modifying collections: %(error)s"),
            {'error': error_text},
            echo=log.error,
        )
        callback(error=error_text)

    def _success_add(self, releases: set[str], callback: Callable) -> None:
        count = len(releases)
        self.releases |= releases
        self.size += count
        status_msg = ngettext(
            'Added %(count)i release to collection "%(name)s"',
            'Added %(count)i releases to collection "%(name)s"',
            count,
        )
        debug_msg = 'Added %(count)i release(s) to collection "%(name)s"'
        self._success(count, callback, status_msg, debug_msg)

    def _success_remove(self, releases: set[str], callback: Callable) -> None:
        count = len(releases)
        self.releases -= releases
        self.size -= count
        status_msg = ngettext(
            'Removed %(count)i release from collection "%(name)s"',
            'Removed %(count)i releases from collection "%(name)s"',
            count,
        )
        debug_msg = 'Removed %(count)i release(s) from collection "%(name)s"'
        self._success(count, callback, status_msg, debug_msg)

    def _success(self, count: int, callback: Callable, status_msg: str, debug_msg: str) -> None:
        callback()
        mparms = {
            'count': count,
            'name': self.name,
        }
        log.debug(debug_msg % mparms)
        notifier().status_message(
            status_msg,
            mparms,
            translate=None,
            echo=None,
        )


def get_user_collection(collection_id: str) -> Collection:
    collection = user_collections.get(collection_id)
    if collection is None:
        collection = user_collections[collection_id] = Collection(collection_id)
    return collection


def load_user_collections(callback: CollectionsLoaded | None = None) -> None:
    """Load the release collections of the user logged in to MusicBrainz into ``user_collections``.

    Without a login, or when ``enable_user_collections`` is off, there are none.
    ``callback`` is always called once it is done: with no argument when the
    collections are known, or with ``error`` (the reason, as text) when the
    request failed, the collections known so far being kept then.
    """
    config = get_config()

    def finished(error: str | None = None) -> None:
        if callback:
            if error is None:
                callback()
            else:
                callback(error=error)

    def request_finished(
        document: dict[str, Any] | None,
        reply: QNetworkReply,
        error: QNetworkReply.NetworkError | Exception | None,
    ) -> None:
        if error:
            error_text = reply.errorString()
            notifier().status_message(
                N_("Error loading collections: %(error)s"),
                {'error': error_text},
                echo=log.error,
            )
            finished(error=error_text)
            return
        if document and 'collections' in document:
            collection_list = document['collections']
            new_collections: set[str] = set()

            for node in collection_list:
                if node['entity-type'] != 'release':
                    continue
                col_id = node['id']
                new_collections.add(col_id)
                collection = get_user_collection(col_id)
                collection.name = node['name']
                collection.size = node['release-count']

            # remove collections which aren't returned by the web service anymore
            old_collections = set(user_collections) - new_collections
            for collection_id in old_collections:
                del user_collections[collection_id]

            log.debug("User collections: %r", [(k, v.name) for k, v in user_collections.items()])
        finished()

    if metabrainz_oauth_manager().is_authorized() and config.setting['enable_user_collections']:
        services().mb_api.get_collection_list(partial(request_finished))
    else:
        user_collections.clear()
        finished()


def add_release_to_user_collections(release_node: dict[str, Any]) -> None:
    """Add album to collections"""
    # Check for empty collection list
    if 'collections' in release_node:
        release_id = release_node['id']
        # The names are compared without case. The API gives the name of the
        # account as it is, but Picard keeps the one it got at login (it is
        # not fetched again when the token is refreshed): an account renamed
        # since with only a change of case is still the same.
        username_lower = metabrainz_oauth_manager().username.lower()
        for node in release_node['collections']:
            if node['editor'].lower() == username_lower:
                collection = get_user_collection(node['id'])
                collection.name = node['name']
                collection.size = node['release-count']

                collection.releases.add(release_id)
                log.debug("Adding release %r to %r", release_id, collection)
