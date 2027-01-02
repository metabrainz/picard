# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2015, 2018-2021, 2023-2026 Laurent Monin
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2017 Ville Skyttä
# Copyright (C) 2019-2021, 2025-2026 Philipp Wolfer
# Copyright (C) 2026 Bob Swift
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


import os
import re
from typing import ClassVar

from picard import log
from picard.config import get_config
from picard.coverart.image import LocalFileCoverArtImage
from picard.coverart.providers.provider import (
    CoverArtProvider,
    ProviderOptions,
)
from picard.coverart.utils import CAA_TYPES
from picard.i18n import (
    N_,
    gettext as _,
)
from picard.script.parser import ScriptError
from picard.util import samefile
from picard.util.filenaming import WinPathTooLong

from picard.ui.forms.ui_provider_options_local import Ui_LocalOptions
from picard.ui.options import PageOptionConfigs
from picard.ui.playground import Playground


class ProviderOptionsLocal(ProviderOptions):
    """
    Options for Local Files cover art provider
    """

    NAME = "provider_local"
    HELP_URL = '/config/options_local_files.html'

    OPTIONS: ClassVar[PageOptionConfigs] = {
        'local_cover_regex': {'widgets': ['local_cover_regex_edit']},
    }

    _options_ui = Ui_LocalOptions

    def __init__(self, parent=None):
        super().__init__(parent)

        self.playground = Playground(_("Test file name matching:"), parent=self)
        self.playground.set_description(
            description=_("Enter file names to test, one per line."),
            match_meaning=_("the file name matches"),
            skip_meaning=_("the file name does not match"),
        )
        self.ui.verticalLayout.insertWidget(self.ui.verticalLayout.count() - 1, self.playground)

        self.ui.local_cover_regex_edit.textChanged.connect(self._update_test_coverart_filter)
        self.playground.textChanged.connect(self._update_test_coverart_filter)

    def load(self):
        config = get_config()
        self.ui.local_cover_regex_edit.setText(config.setting['local_cover_regex'])

    def save(self):
        config = get_config()
        config.setting['local_cover_regex'] = self.ui.local_cover_regex_edit.text()

    def _update_test_coverart_filter(self):
        regex_text = self.ui.local_cover_regex_edit.text()
        try:
            coverart_filter = re.compile(regex_text, re.IGNORECASE) if regex_text else None
            self.playground.clear_error()
        except re.error as e:
            coverart_filter = None
            self.playground.set_error(_("Invalid regular expression: %s") % e)

        if coverart_filter:

            def check_line(line: str) -> bool:
                return bool(coverart_filter.search(line))

            self.playground.update(check_line)
        else:
            self.playground.update(None)


class CoverArtProviderLocal(CoverArtProvider):
    """Get cover art from local files"""

    NAME = "Local Files"
    TITLE = N_("Local Files")
    OPTIONS = ProviderOptionsLocal

    _types_split_re = re.compile('[^a-z0-9]', re.IGNORECASE)
    _known_types = frozenset(t['name'] for t in CAA_TYPES)
    _default_types = ('front',)

    def queue_images(self):
        config = get_config()
        regex = config.setting['local_cover_regex']
        if regex:
            _match_re = re.compile(regex, re.IGNORECASE)
            dirs_done = set()

            for file in self.album.iterfiles():
                current_dir = os.path.dirname(file.filename)
                if current_dir in dirs_done:
                    continue
                dirs_done.add(current_dir)
                for image in self.find_local_images(current_dir, _match_re):
                    self.queue_put(image)
        return CoverArtProvider.QueueState.FINISHED

    def get_types(self, string):
        found = {x.lower() for x in self._types_split_re.split(string) if x}
        return list(found.intersection(self._known_types))

    def find_local_images(self, current_dir, match_re):
        target_failed = False
        for root, _dirs, files in os.walk(current_dir):
            primary = None
            others = []
            for filename in sorted(files):
                m = match_re.search(filename)
                if not m:
                    continue
                filepath = os.path.join(root, filename)
                if not os.path.exists(filepath):
                    continue
                try:
                    type_from_filename = self.get_types(m.group(1))
                except IndexError:
                    type_from_filename = []
                types = type_from_filename or self._default_types
                image = LocalFileCoverArtImage(
                    filepath,
                    types=types,
                    support_types=True,
                    support_multi_types=True,
                )
                is_primary = False
                if primary is None and 'front' in types and not target_failed:
                    try:
                        target = image.get_save_filename(current_dir, self.metadata)
                    except (ScriptError, WinPathTooLong) as e:
                        # Log once per call so a bad target setting does not spam per file.
                        log.warning(
                            "Could not resolve primary cover image filename %r: %r",
                            get_config().setting['cover_image_filename'],
                            e,
                        )
                        target_failed = True
                    else:
                        target_path = target + os.path.splitext(filepath)[1]
                        # Use samefile to match OS case and macOS NFD normalization semantics.
                        try:
                            is_primary = samefile(filepath, target_path)
                        except OSError:
                            is_primary = False
                if is_primary:
                    primary = image
                else:
                    others.append(image)

            if primary is not None:
                primary.is_front = True
                yield primary
            for image in others:
                if primary is not None and 'front' in image.types:
                    image.is_front = False
                yield image
