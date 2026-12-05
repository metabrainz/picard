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

"""The external services of Picard itself."""

from picard.const import METABRAINZ_OAUTH_SCOPES
from picard.external_services.metabrainz import METABRAINZ_PROVIDER
from picard.external_services.service import (
    ApiKeyAuth,
    ExternalService,
    OAuth2Auth,
)
from picard.i18n import N_


# The login on MusicBrainz, typed as such for the code that does it.
MUSICBRAINZ_AUTH = OAuth2Auth(provider=METABRAINZ_PROVIDER, scopes=METABRAINZ_OAUTH_SCOPES)

MUSICBRAINZ = ExternalService(
    id='musicbrainz',
    title=N_("MusicBrainz"),
    credentials=(MUSICBRAINZ_AUTH,),
)

ACOUSTID = ExternalService(
    id='acoustid',
    title=N_("AcoustID"),
    credentials=(ApiKeyAuth(option='acoustid_apikey', get_key_url='acoustid_apikey'),),
)

LISTENBRAINZ = ExternalService(
    id='listenbrainz',
    title=N_("ListenBrainz"),
    credentials=(ApiKeyAuth(option='listenbrainz_token'),),
)

BUILTIN_SERVICES = (MUSICBRAINZ, ACOUSTID, LISTENBRAINZ)
