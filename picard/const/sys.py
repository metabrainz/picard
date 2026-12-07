# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2019, 2023 Philipp Wolfer
# Copyright (C) 2019-2021, 2024, 2026 Laurent Monin
# Copyright (C) 2026 OscarL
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
import sys


# Operating system detection
IS_WIN: bool = sys.platform == 'win32'
IS_LINUX: bool = sys.platform == 'linux'
IS_MACOS: bool = sys.platform == 'darwin'
IS_HAIKU: bool = sys.platform == 'haiku'

# Detect whether running as a Snap package
IS_SNAP: bool = IS_LINUX and os.getenv('SNAP_NAME', '') == 'picard'

# Detect whether running as a Flatpak (this file exists in every Flatpak sandbox)
IS_FLATPAK: bool = IS_LINUX and os.path.exists('/.flatpak-info')

# These variables are set by pyinstaller if running from a packaged build
# See http://pyinstaller.readthedocs.io/en/stable/runtime-information.html
IS_FROZEN: bool = getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS')
FROZEN_TEMP_PATH: str = getattr(sys, '_MEIPASS', '')
