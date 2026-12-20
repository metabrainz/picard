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

"""The external services Picard talks to: those of Picard itself, and those of plugins.

A service is registered with the name of the module that registers it, as the
other extension points are: the services of a plugin are known only while the
plugin is enabled.
"""

from collections.abc import Iterator

from picard.extension_points import ExtensionPoint
from picard.external_services import builtins
from picard.external_services.service import ExternalService


ext_point_external_services = ExtensionPoint[ExternalService](label='external_services')


def register_external_service(service: ExternalService, module: str) -> None:
    """Make ``service`` known, registered by ``module`` (the ``__name__`` of the module that registers it).

    Its identifier must not be that of a known service. The configuration has
    to be set up, as it is when a plugin is enabled.
    """
    if any(known.id == service.id for known in ext_point_external_services):
        raise ValueError(f"External service {service.id!r} is already registered")
    ext_point_external_services.register(module, service)


def external_service(service_id: str) -> ExternalService:
    """The service of identifier ``service_id``; KeyError if there is none."""
    for service in ext_point_external_services:
        if service.id == service_id:
            return service
    raise KeyError(service_id)


def external_services() -> Iterator[ExternalService]:
    """The known services, in the order they were registered."""
    return iter(tuple(ext_point_external_services))


# Those of Picard itself, distinct. Registered when this module is imported,
# which may be before the configuration is set up: register_external_service()
# looks at the known services, which needs it.
for _service in builtins.BUILTIN_SERVICES:
    ext_point_external_services.register(builtins.__name__, _service)
