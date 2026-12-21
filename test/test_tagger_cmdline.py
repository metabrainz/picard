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

from contextlib import redirect_stdout
from io import StringIO
import os
from unittest.mock import patch

from test.picardtestcase import PicardTestCase

from picard.tagger import process_cmdline_args


class ProcessCmdlineArgsExecTest(PicardTestCase):
    """PICARD-3025: combining -e commands with files, as shown in --help."""

    def _parse(self, *args):
        with patch('sys.argv', ['picard', *args]):
            return process_cmdline_args()

    def test_path_after_exec_goes_to_the_command(self):
        # Without -- the path is an argument of the last -e command
        args = self._parse('-e', 'cluster', '-e', 'lookup', 'clustered', 'music')
        self.assertEqual(['cluster ', 'lookup clustered', 'lookup music'], args.processable)

    def test_double_dash_separates_files_from_exec(self):
        args = self._parse('-e', 'cluster', '-e', 'lookup', 'clustered', '--', 'music')
        self.assertEqual(
            [f"LOAD {os.path.abspath('music')}", 'cluster ', 'lookup clustered'],
            args.processable,
        )

    def test_exec_load(self):
        args = self._parse('-e', 'load', 'music', '-e', 'cluster', '-e', 'lookup', 'clustered')
        self.assertEqual(['load music', 'cluster ', 'lookup clustered'], args.processable)

    def test_help_explains_combining_exec_with_files(self):
        output = StringIO()
        with (
            patch('picard.tagger.is_windowed_app', return_value=False),
            redirect_stdout(output),
            self.assertRaises(SystemExit),
        ):
            self._parse('--help')
        help_text = output.getvalue()
        self.assertIn('picard -e cluster -e lookup clustered -- /path/to/music', help_text)
        self.assertIn('picard -e load /path/to/music -e cluster -e lookup clustered', help_text)
