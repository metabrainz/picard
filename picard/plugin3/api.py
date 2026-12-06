# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Bob Swift
# Copyright (C) 2025 The MusicBrainz Picard Team
# Copyright (C) 2025-2026 Laurent Monin
# Copyright (C) 2025-2026 Philipp Wolfer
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


from picard.cluster import Cluster
from picard.debug_opts import DebugOpt
from picard.extension_points.cover_art_processors import ProcessingImage
from picard.item import MetadataItem
from picard.plugin3.api_impl import (
    Album,
    BaseAction,
    CoverArtImage,
    CoverArtProvider,
    File,
    ImageInfo,
    ImageProcessor,
    Interface,
    Metadata,
    MetadataTagAction,
    OptionsPage,
    PluginApi,
    PluginLogger,
    ProviderOptions,
    ScriptExample,
    ScriptFunctionCategory,
    Track,
    t_,
)
from picard.script import ScriptParser
from picard.util.externalcommand import (
    CommandError,
    CommandResult,
)
from picard.version import Version

from picard.ui.options import PageOptionConfigs


__all__ = [
    'Album',
    'BaseAction',
    'Cluster',
    'CommandError',
    'CommandResult',
    'CoverArtImage',
    'CoverArtProvider',
    'DebugOpt',
    'File',
    'ImageInfo',
    'ImageProcessor',
    'Interface',
    'Metadata',
    'MetadataItem',
    'MetadataTagAction',
    'OptionsPage',
    'PageOptionConfigs',
    'PluginApi',
    'PluginLogger',
    'ProcessingImage',
    'ProviderOptions',
    'ScriptExample',
    'ScriptFunctionCategory',
    'ScriptParser',
    'Track',
    'Version',
    't_',
]
