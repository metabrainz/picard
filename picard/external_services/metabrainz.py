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

"""The MetaBrainz OAuth provider, which authorizes Picard on MusicBrainz."""

from typing import TYPE_CHECKING

from picard.const import (
    METABRAINZ_OAUTH_CLIENT_ID,
    METABRAINZ_OAUTH_CLIENT_SECRET,
    METABRAINZ_OAUTH_HOST,
)
from picard.external_services.oauth_provider import (
    OAuthProvider,
    persist_storage,
)
from picard.services import services


if TYPE_CHECKING:
    from picard.oauth import OAuthManager


METABRAINZ_PROVIDER = OAuthProvider(
    name='metabrainz',
    host=METABRAINZ_OAUTH_HOST,
    client_id=METABRAINZ_OAUTH_CLIENT_ID,
    # The keys of existing configurations: 'oauth_refresh_token', 'oauth_username', ...
    storage=persist_storage('oauth'),
    client_secret=METABRAINZ_OAUTH_CLIENT_SECRET,
)


def metabrainz_oauth_manager() -> 'OAuthManager':
    """The OAuth manager of the application that authorizes Picard on MusicBrainz."""
    return services().webservice.oauth_manager_for(METABRAINZ_PROVIDER)
