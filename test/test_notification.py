# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Indraneel Rananaware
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

from unittest.mock import MagicMock

from test.picardtestcase import PicardTestCase

from picard.notification import (
    format_status_message,
    notifier,
    set_notifier_sink,
)


class FormatStatusMessageTest(PicardTestCase):
    def test_literal_percent_sign_is_not_a_placeholder(self):
        # A plugin may pass a message it has already formatted, e.g. an album
        # title containing "%" (PICARD-3636).
        self.assertEqual(
            'Calculating ReplayGain for 100% Hits…', format_status_message('Calculating ReplayGain for 100% Hits…', ())
        )

    def test_named_placeholders(self):
        self.assertEqual('Loading abc', format_status_message('Loading %(id)s', {'id': 'abc'}))

    def test_positional_placeholders(self):
        self.assertEqual('1 of 2', format_status_message('%s of %s', (1, 2)))

    def test_placeholders_that_do_not_fit_leave_the_message_as_it_is(self):
        self.assertEqual('Loading %(id)s', format_status_message('Loading %(id)s', {'other': 'abc'}))
        self.assertEqual('%s of %s', format_status_message('%s of %s', (1,)))

    def test_message_without_placeholders(self):
        self.assertEqual('Loading', format_status_message('Loading', ()))

    def test_escaped_percent_is_left_alone_when_there_is_nothing_to_substitute(self):
        # A plugin hands over a message it has already formatted; with no
        # parameters there is nothing to substitute, so "%%" must survive as
        # the caller wrote it (PICARD-3636).
        self.assertEqual('100%% Pure', format_status_message('100%% Pure', ()))
        self.assertEqual('100%% Pure', format_status_message('100%% Pure', {}))
        self.assertEqual('100%% Pure', format_status_message('100%% Pure', None))

    def test_falsy_scalar_parameters_are_still_substituted(self):
        # 0 and '' are real parameters, not "no parameters" (PICARD-3636).
        self.assertEqual('Removed 0 files', format_status_message('Removed %d files', 0))
        self.assertEqual('Renamed to ', format_status_message('Renamed to %s', ''))
        self.assertEqual('Removed 0 files', format_status_message('Removed %d files', (0,)))
        self.assertEqual('Removed 0 files', format_status_message('Removed %(count)d files', {'count': 0}))


class NotifierStatusMessageTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        set_notifier_sink(None)
        self.addCleanup(set_notifier_sink, None)
        self.echo = MagicMock()

    def test_logs_a_message_that_does_not_format(self):
        notifier().status_message('Calculating ReplayGain for 100% Hits…', echo=self.echo)
        self.echo.assert_called_once_with('Calculating ReplayGain for 100% Hits…')

    def test_logs_the_formatted_message(self):
        notifier().status_message('Loading %(id)s', {'id': 'abc'}, echo=self.echo)
        self.echo.assert_called_once_with('Loading abc')

    def test_logs_the_formatted_message_with_a_falsy_parameter(self):
        notifier().status_message('Removed %d files', 0, echo=self.echo)
        self.echo.assert_called_once_with('Removed 0 files')

    def test_logs_the_formatted_message_with_an_empty_string_parameter(self):
        notifier().status_message('Renamed to %s', '', echo=self.echo)
        self.echo.assert_called_once_with('Renamed to ')
