# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 The MusicBrainz Team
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
from unittest.mock import (
    MagicMock,
    patch,
)

from test.picardtestcase import PicardTestCase

from picard.extension_points import (
    ExtensionPoint,
    companion_files,
)
from picard.extension_points.companion_files import (
    normalize_companion_extension,
    register_track_companion_extension,
    track_companion_extensions,
)
from picard.plugin3.api_impl import PluginApi


class NormalizeCompanionExtensionTest(PicardTestCase):
    def test_adds_single_leading_dot(self):
        self.assertEqual('.lrc', normalize_companion_extension('lrc'))
        self.assertEqual('.lrc', normalize_companion_extension('.lrc'))
        self.assertEqual('.lrc', normalize_companion_extension('..lrc'))
        self.assertEqual('.lrc', normalize_companion_extension(' .lrc '))

    def test_keeps_casing(self):
        self.assertEqual('.LRC', normalize_companion_extension('.LRC'))

    def test_keeps_inner_dots(self):
        self.assertEqual('.en.lrc', normalize_companion_extension('.en.lrc'))

    def test_invalid(self):
        for ext in (
            '',
            '.',
            '  ',
            'a' + os.sep + 'b',
            '../foo',
            'a..b',
            '. lrc',
            'l rc',
            '*.lrc',
            'lr?',
            '.lrc,',
            '.lrc;.cue',
            None,
            42,
        ):
            with self.subTest(ext=ext):
                self.assertIsNone(normalize_companion_extension(ext))


class CompanionExtensionPointsTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        patchers = (
            patch(
                'picard.extension_points.companion_files.ext_point_track_companion_extensions',
                ExtensionPoint[str](label='test_track_companions'),
            ),
            # Without config every registered item is yielded
            patch('picard.extension_points.get_config', return_value=None),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_nothing_registered(self):
        self.assertEqual([], track_companion_extensions())

    def test_register_track_extension(self):
        register_track_companion_extension('picard.plugins.a', 'ttml')
        self.assertEqual(['.ttml'], track_companion_extensions())

    def test_duplicates_are_merged(self):
        register_track_companion_extension('picard.plugins.a', '.ttml')
        register_track_companion_extension('picard.plugins.a', 'ttml')
        register_track_companion_extension('picard.plugins.b', '.ttml')
        register_track_companion_extension('picard.plugins.b', '.srt')
        self.assertEqual(['.ttml', '.srt'], track_companion_extensions())

    def test_invalid_extension_raises(self):
        with self.assertRaises(ValueError):
            register_track_companion_extension('picard.plugins.a', '../x')
        self.assertEqual([], track_companion_extensions())

    def test_unregister_module(self):
        register_track_companion_extension('picard.plugins.a', '.ttml')
        register_track_companion_extension('picard.plugins.b', '.srt')
        companion_files.ext_point_track_companion_extensions.unregister_module('a')
        self.assertEqual(['.srt'], track_companion_extensions())


class PluginApiCompanionExtensionsTest(PicardTestCase):
    def _api(self):
        api = MagicMock(spec=PluginApi)
        api.module_path = 'picard.plugins.testplugin'
        return api

    def test_register_track_companion_extension(self):
        api = self._api()
        with patch('picard.plugin3.api_impl.register_track_companion_extension') as mock:
            PluginApi.register_track_companion_extension(api, '.ttml')
        mock.assert_called_once_with('picard.plugins.testplugin', '.ttml')
