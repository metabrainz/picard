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

"""The `option` commands, driven through the dispatcher."""

import io
from unittest.mock import MagicMock

from test.cli.engine.test_options import _OptionsTestBase

from picard.cli.engine.builtins import register_builtins
from picard.cli.engine.commands import EngineCommandRegistry
from picard.cli.engine.completion import complete
from picard.cli.engine.dispatch import dispatch
from picard.cli.engine.render import render_result
from picard.cli.engine.session import LocalEngineSession
from picard.cli.output import CliOutput


class _OptionCommandTestBase(_OptionsTestBase):
    def setUp(self):
        super().setUp()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())

    def _run(self, line):
        return dispatch(self.session, self.reg, line)


class OptionLsTest(_OptionCommandTestBase):
    def test_nothing_is_listed_while_everything_is_at_its_default(self):
        result = self._run('option ls')
        self.assertTrue(result.ok, result.error)
        self.assertEqual([], result.items)

    def test_options_not_at_their_default_are_listed(self):
        self.config.setting['move_files'] = True
        result = self._run('option ls')
        (item,) = result.items
        self.assertEqual(('move_files', 'config'), (item.handle, item.status))
        self.assertEqual(True, item.data['value'])
        self.assertEqual(False, item.data['default'])

    def test_pattern_lists_matching_options_whatever_their_value(self):
        result = self._run('option ls move')
        self.assertEqual(['move_files', 'move_files_to'], [item.handle for item in result.items])
        self.assertEqual({'default'}, {item.status for item in result.items})

    def test_pattern_may_be_a_glob_or_part_of_a_title(self):
        self.assertEqual(['move_files_to'], [i.handle for i in self._run('option ls *_to').items])
        self.assertEqual(['query_limit'], [i.handle for i in self._run('option ls results').items])

    def test_items_are_serializable(self):
        result = self._run('option ls move')
        self.assertEqual(
            {'value', 'default', 'type', 'title', 'settable'},
            set(result.to_dict()['items'][0]['data']),
        )

    def test_the_rendering_shows_the_value_and_the_default(self):
        self.config.setting['move_files'] = True
        buf = io.StringIO()
        render_result(self._run('option ls move_files'), CliOutput(stdout=buf, stderr=buf, color=False))
        line = buf.getvalue().splitlines()[0]
        self.assertTrue(line.startswith('move_files  config'), line)
        self.assertIn('value=True', line)
        self.assertIn('default=False', line)
        self.assertIn('title=Move files', line)


class OptionRenderingRangeTest(_OptionCommandTestBase):
    """The console says what an option accepts, as the data of the result does."""

    def _line(self, line):
        buf = io.StringIO()
        render_result(self._run(line), CliOutput(stdout=buf, stderr=buf, color=False))
        return buf.getvalue().splitlines()[0]

    def test_a_number_with_bounds_shows_its_range(self):
        line = self._line('option get query_limit')
        self.assertIn('range=1..100', line)
        self.assertLess(line.index('default=50'), line.index('range=1..100'))
        self.assertLess(line.index('range=1..100'), line.index('title='))

    def test_a_range_open_on_one_side(self):
        self.assertIn('range=1..  ', self._line('option get check_days') + '  ')

    def test_an_enum_shows_its_choices_with_their_names_and_numbers(self):
        line = self._line('option get resize_mode')
        self.assertIn('choices=FIT (0), CROP (1), STRETCH (2)', line)
        self.assertNotIn('range=', line)

    def test_the_listing_shows_them_too(self):
        buf = io.StringIO()
        render_result(self._run('option ls *'), CliOutput(stdout=buf, stderr=buf, color=False))
        text = buf.getvalue()
        self.assertIn('range=1..100', text)
        self.assertIn('choices=FIT (0)', text)

    def test_an_option_without_either_shows_neither(self):
        line = self._line('option get move_files')
        self.assertNotIn('range=', line)
        self.assertNotIn('choices=', line)


class OptionGetTest(_OptionCommandTestBase):
    def test_get(self):
        result = self._run('option get query_limit')
        self.assertTrue(result.ok, result.error)
        (item,) = result.items
        self.assertEqual(('query_limit', 'default'), (item.handle, item.status))
        self.assertEqual(
            {
                'value': 50,
                'default': 50,
                'type': 'int',
                'title': "Search results limit",
                'settable': True,
                'min': 1,
                'max': 100,
            },
            item.data,
        )

    def test_get_says_where_the_value_comes_from(self):
        self.config.setting['query_limit'] = 20
        self.assertEqual('config', self._run('option get query_limit').items[0].status)

    def test_unknown_option_is_a_failure_with_suggestions(self):
        result = self._run('option get move_file')
        self.assertFalse(result.ok)
        self.assertIn("unknown option 'move_file'", result.error)
        self.assertIn('move_files', result.error)

    def test_usage(self):
        result = self._run('option get')
        self.assertFalse(result.ok)
        self.assertIn('usage', result.error)

    def test_options_are_not_taken_for_selectors(self):
        # An option name is the handle of its item; it must not be looked up as a
        # path (and so does not get one).
        self.assertEqual('', self._run('option get move_files').items[0].path)


class OptionSetTest(_OptionCommandTestBase):
    def test_set_for_the_session(self):
        result = self._run('option set move_files true')
        self.assertTrue(result.ok, result.error)
        (item,) = result.items
        self.assertEqual(('move_files', 'session'), (item.handle, item.status))
        self.assertIs(True, item.data['value'])
        self.assertIs(True, self.config.setting['move_files'])

    def test_the_value_is_seen_by_the_other_commands(self):
        self._run('option set query_limit 20')
        self.assertEqual(20, self._run('option get query_limit').items[0].data['value'])
        self.assertEqual(['query_limit'], [i.handle for i in self._run('option ls').items])

    def test_the_configuration_is_not_written(self):
        self._run('option set move_files true')
        self.assertNotIn('move_files', self._file_text())

    def test_the_value_may_have_spaces_without_quotes(self):
        self._run('option set move_files_to /tmp/my music/out')
        self.assertEqual('/tmp/my music/out', self.config.setting['move_files_to'])

    def test_quoted_value(self):
        self._run('option set move_files_to "/tmp/a  b"')
        self.assertEqual('/tmp/a  b', self.config.setting['move_files_to'])

    def test_empty_value(self):
        self._run('option set preserved_tags a,b')
        result = self._run('option set preserved_tags ""')
        self.assertTrue(result.ok, result.error)
        self.assertEqual([], self.config.setting['preserved_tags'])

    def test_bad_value(self):
        for line, expected in (
            ('option set move_files maybe', 'true or false'),
            ('option set query_limit many', 'whole number'),
            ('option set query_limit 500', 'out of range'),
        ):
            with self.subTest(line=line):
                result = self._run(line)
                self.assertFalse(result.ok)
                self.assertTrue(result.error.startswith('option set: '), result.error)
                self.assertIn(expected, result.error)
        self.assertEqual(50, self.config.setting['query_limit'])

    def test_option_that_cannot_be_set(self):
        result = self._run('option set ui_theme dark')
        self.assertFalse(result.ok)
        self.assertIn('cannot be changed for a session', result.error)

    def test_unknown_option(self):
        result = self._run('option set move_file true')
        self.assertFalse(result.ok)
        self.assertIn('move_files', result.error)

    def test_usage(self):
        for line in ('option set', 'option set move_files'):
            with self.subTest(line=line):
                result = self._run(line)
                self.assertFalse(result.ok)
                self.assertIn('usage', result.error)


class OptionUnsetTest(_OptionCommandTestBase):
    def test_unset_goes_back_to_what_is_below(self):
        self.config.setting['query_limit'] = 20
        self._run('option set query_limit 30')
        result = self._run('option unset query_limit')
        self.assertTrue(result.ok, result.error)
        (item,) = result.items
        self.assertEqual(('query_limit', 'config', 20), (item.handle, item.status, item.data['value']))
        self.assertEqual(20, self.config.setting['query_limit'])

    def test_unknown_option(self):
        result = self._run('option unset nonsense')
        self.assertFalse(result.ok)
        self.assertIn('unknown option', result.error)

    def test_usage(self):
        result = self._run('option unset')
        self.assertFalse(result.ok)
        self.assertIn('usage', result.error)


class OptionSaveTest(_OptionCommandTestBase):
    def test_save_everything_set_in_the_session(self):
        self._run('option set move_files true')
        self._run('option set query_limit 10')
        result = self._run('option save')
        self.assertTrue(result.ok, result.error)
        self.assertEqual({'move_files': 'config', 'query_limit': 'config'}, {i.handle: i.status for i in result.items})
        self.assertIn('written', result.message)
        self.assertIn('move_files', self._file_text())
        self.assertEqual(10, self.config.setting['query_limit'])

    def test_save_only_the_options_named(self):
        self._run('option set move_files true')
        self._run('option set query_limit 10')
        result = self._run('option save move_files')
        self.assertEqual(['move_files'], [i.handle for i in result.items])
        self.assertEqual('session', self._run('option get query_limit').items[0].status)

    def test_save_of_several_names(self):
        self._run('option set move_files true')
        self._run('option set query_limit 10')
        result = self._run('option save move_files query_limit')
        self.assertEqual(['move_files', 'query_limit'], [i.handle for i in result.items])

    def test_nothing_to_save(self):
        result = self._run('option save')
        self.assertTrue(result.ok, result.error)
        self.assertEqual([], result.items)
        self.assertIn('no option was set', result.message)

    def test_an_option_not_set_in_the_session_cannot_be_saved(self):
        self._run('option set move_files true')
        result = self._run('option save query_limit')
        self.assertFalse(result.ok)
        self.assertIn('has not been set', result.error)
        self.assertTrue(result.error.startswith('option save: '))
        self.assertNotIn('move_files', self.config.setting)

    def test_unknown_option(self):
        result = self._run('option save nonsense')
        self.assertFalse(result.ok)
        self.assertIn('unknown option', result.error)

    def test_the_shell_asks_before_saving(self):
        # It changes the configuration the GUI uses, so it is confirmed like trash.
        self.assertTrue(self.reg.get('option save').destructive)
        for name in ('option ls', 'option get', 'option set', 'option unset'):
            self.assertFalse(self.reg.get(name).destructive, name)


class OptionCompletionTest(_OptionCommandTestBase):
    def _complete(self, line):
        # Emulate readline: the word being completed is the last one.
        text = '' if line.endswith(' ') else line.split(' ')[-1]
        return complete(line, text, self.reg, self.session)

    def test_option_names(self):
        for command in ('option get', 'option set', 'option unset', 'option save', 'option ls'):
            with self.subTest(command=command):
                self.assertEqual(['move_files', 'move_files_to'], self._complete(f'{command} move'))

    def test_every_name_when_nothing_is_typed(self):
        self.assertEqual(self.session.option_names(), self._complete('option get '))

    def test_save_completes_several_names(self):
        self.assertIn('query_limit', self._complete('option save move_files qu'))

    def test_value_of_a_yes_no_option(self):
        self.assertEqual(['false', 'true'], self._complete('option set move_files '))
        self.assertEqual(['false'], self._complete('option set move_files f'))

    def test_value_of_a_text_or_number_option_is_the_current_one(self):
        self.assertEqual(['/music'], self._complete('option set move_files_to '))
        self.assertEqual(['50'], self._complete('option set query_limit '))
        self._run('option set query_limit 20')
        self.assertEqual(['20'], self._complete('option set query_limit '))

    def test_value_of_an_enum_option_is_one_of_the_names_of_its_choices(self):
        self.assertEqual(['CROP', 'FIT', 'STRETCH'], self._complete('option set resize_mode '))
        self.assertEqual(['CROP'], self._complete('option set resize_mode C'))

    def test_the_names_of_the_choices_complete_as_option_set_reads_them(self):
        # In any case, and with - for _, as 'option set' accepts them.
        self.assertEqual(['CROP'], self._complete('option set resize_mode cr'))
        self.assertEqual(['ASPECT_RATIO'], self._complete('option set multi_word_mode aspect-'))
        self.assertEqual(['ASPECT_RATIO'], self._complete('option set multi_word_mode Aspect_r'))
        self.assertEqual([], self._complete('option set resize_mode zoom'))

    def test_what_is_completed_for_an_enum_is_accepted_by_option_set(self):
        for name in self._complete('option set resize_mode '):
            with self.subTest(name=name):
                self.assertTrue(self._run(f'option set resize_mode {name}').ok)

    def test_the_other_values_are_completed_in_any_case_too(self):
        self.assertEqual(['true'], self._complete('option set move_files T'))

    def test_no_value_is_offered_for_what_cannot_be_set_or_has_no_obvious_one(self):
        self.assertEqual([], self._complete('option set ui_theme '))
        self.assertEqual([], self._complete('option set preserved_tags '))
        self.assertEqual([], self._complete('option set nonsense '))
