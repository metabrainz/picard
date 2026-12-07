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

"""A fake section of the configuration, for tests that do not set up a real one.

It has the access of ``picard.config.ConfigSection`` that Picard uses (``[]``,
``remove()``, ``raw_value()``, ``key()``), without QSettings. Reading a key
that was not set gives the default of the option registered for it, if any;
otherwise it raises KeyError, as the real section does.
"""

from contextlib import suppress


class FakeConfigSection(dict):
    """A dict-like section of the configuration that defaults to the defaults of the options."""

    def __init__(self, section_name, data=None):
        super().__init__(data or {})
        self._section_name = section_name

    def __getitem__(self, name):
        if dict.__contains__(self, name):
            return dict.__getitem__(self, name)
        # Late import to ensure the Option registry is available
        from picard.config import Option

        opt = Option.get(self._section_name, name)
        if opt is not None:
            return opt.default
        raise KeyError(name)

    def raw_value(self, name, qtype=None):  # qtype kept for API compatibility
        return dict.get(self, name)

    def key(self, name):
        return f"{self._section_name}/{name}"

    def remove(self, name):
        with suppress(KeyError):
            del self[name]

    def as_dict(self):
        from picard.config import Option

        return {key: self[key] for section, key in list(Option.registry) if section == self._section_name}
