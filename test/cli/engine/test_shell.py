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

from argparse import ArgumentParser
import io
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import (
    MagicMock,
    patch,
)

from test.cli.engine.test_render import _output
from test.picardtestcase import PicardTestCase

from picard import log
from picard.album import Album
from picard.cli.base import ExitCode
from picard.cli.engine.builtins import register_builtins
from picard.cli.engine.commands import (
    EngineCommand,
    EngineCommandRegistry,
)
from picard.cli.engine.dispatch import dispatch
from picard.cli.engine.render import render_result
from picard.cli.engine.result import (
    EngineResult,
)
from picard.cli.engine.session import LocalEngineSession
from picard.cli.output import CliOutput
from picard.cli.shell import (
    History,
    ShellSubcommand,
    _ask_secret,
    _history_size,
    _needs_confirmation,
    _prompt,
    _run_json_shell,
    _run_shell,
    _without_secret,
    run_json_repl,
    run_repl,
    run_system_command,
)
from picard.cli.status import ShellStatus
from picard.config import get_config
from picard.const.sys import IS_WIN
from picard.workspace import workspace


def _must_not_ask(question):
    """A confirmation that fails the test if the console asks it."""
    raise AssertionError("must not ask")


class RunReplTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.out, self.buf = _output()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())
        wks = workspace()
        wks.albums = {'rel-1': Album('rel-1')}
        # Where an option comes from is looked up in the profiles.
        self.set_config_values(profiles={'user_profiles': [], 'user_profile_settings': {}})

    def _lines(self, *lines):
        it = iter(lines)

        def read_line():
            try:
                return next(it)
            except StopIteration:
                raise EOFError from None

        return read_line

    def test_quit_leaves(self):
        run_repl(self.session, self.reg, self.out, self._lines('quit'))
        # Should return without error; nothing dispatched.
        self.assertNotIn('unknown command', self.buf.getvalue())

    def test_eof_leaves(self):
        run_repl(self.session, self.reg, self.out, self._lines())  # immediate EOF
        # No exception; loop exits cleanly.

    def test_blank_lines_skipped(self):
        run_repl(self.session, self.reg, self.out, self._lines('', '   ', 'quit'))
        self.assertEqual('', self.buf.getvalue().replace('\n', ''))

    def test_help_lists_commands(self):
        run_repl(self.session, self.reg, self.out, self._lines('help', 'quit'))
        text = self.buf.getvalue()
        self.assertIn('ls', text)
        self.assertIn('cluster lookup', text)
        self.assertIn('selectors', text)
        self.assertIn('quit', text)

    def test_help_of_a_command_is_not_followed_by_how_to_leave(self):
        run_repl(self.session, self.reg, self.out, self._lines('help ls', 'quit'))
        self.assertIn('ls [selector]', self.buf.getvalue())
        self.assertNotIn('quit', self.buf.getvalue())

    def test_ls_dispatched_and_rendered(self):
        run_repl(self.session, self.reg, self.out, self._lines('ls', 'quit'))
        # The album handle a1 is minted and rendered.
        self.assertIn('a1', self.buf.getvalue())

    def test_unknown_command_rendered_as_error(self):
        run_repl(self.session, self.reg, self.out, self._lines('bogus thing', 'quit'))
        self.assertIn('unknown command', self.buf.getvalue())

    def test_ctrl_c_at_prompt_cancels_line_and_continues(self):
        # Ctrl-C at the prompt raises KeyboardInterrupt from read_line; the loop
        # must swallow it, return to the prompt, and NOT exit or crash.
        calls = iter([KeyboardInterrupt(), 'ls', 'quit'])

        def read_line():
            value = next(calls)
            if isinstance(value, BaseException):
                raise value
            return value

        run_repl(self.session, self.reg, self.out, read_line)
        # The command after the interrupt still ran (a1 rendered).
        self.assertIn('a1', self.buf.getvalue())

    def test_ctrl_c_during_command_is_caught(self):
        # Ctrl-C while a command runs (dispatch) must abort that command and
        # return to the prompt rather than propagating out of run_repl.
        # KeyboardInterrupt is a BaseException, so dispatch's `except Exception`
        # does not swallow it; run_repl must catch it around dispatch.
        def boom(session, args):
            raise KeyboardInterrupt()

        self.reg.register(EngineCommand(name='hang', run=boom))
        run_repl(self.session, self.reg, self.out, self._lines('hang', 'quit'))
        self.assertIn('interrupted', self.buf.getvalue())

    def _register_destructive(self):
        ran = []

        def wipe(session, args):
            ran.append(args)
            return EngineResult()

        self.reg.register(EngineCommand(name='wipe', run=wipe, destructive=True))
        return ran

    def test_destructive_command_runs_when_confirmed(self):
        ran = self._register_destructive()
        questions = []

        def confirm(question):
            questions.append(question)
            return True

        run_repl(self.session, self.reg, self.out, self._lines('wipe x', 'quit'), confirm=confirm)
        self.assertEqual(1, len(ran))
        self.assertIn('wipe x', questions[0])

    def test_destructive_command_is_cancelled_when_declined(self):
        ran = self._register_destructive()
        run_repl(self.session, self.reg, self.out, self._lines('wipe x', 'quit'), confirm=lambda question: False)
        self.assertEqual([], ran)
        self.assertIn('cancelled', self.buf.getvalue())

    def test_save_is_confirmed_as_the_gui_does(self):
        self.assertTrue(self.reg.get('save').destructive)
        questions = []

        def confirm(question):
            questions.append(question)
            return False

        run_repl(self.session, self.reg, self.out, self._lines('save a1', 'quit'), confirm=confirm)
        self.assertEqual(1, len(questions))
        self.assertIn('cancelled', self.buf.getvalue())

    def test_save_is_not_confirmed_when_it_is_turned_off_in_the_configuration(self):
        self.set_config_values(persist={'shell_confirmations_off': ['save']})

        run_repl(self.session, self.reg, self.out, self._lines('save a1', 'quit'), confirm=_must_not_ask)
        self.assertNotIn('cancelled', self.buf.getvalue())

    def test_a_secret_the_command_asks_for_is_read_and_the_command_run_again(self):
        self.set_config_values(setting={'acoustid_apikey': ''})
        questions = []

        def read_secret(question):
            questions.append(question)
            return 'a1b2c3'

        run_repl(
            self.session, self.reg, self.out, self._lines('service login acoustid', 'quit'), read_secret=read_secret
        )
        self.assertEqual(1, len(questions))
        self.assertIn('AcoustID API key', questions[0])
        self.assertEqual('a1b2c3', get_config().setting['acoustid_apikey'])
        self.assertIn('key_set', self.buf.getvalue())
        self.assertNotIn('a1b2c3', self.buf.getvalue())

    def test_a_secret_is_not_asked_when_the_line_gives_it(self):
        self.set_config_values(setting={'acoustid_apikey': ''})

        def read_secret(question):
            raise AssertionError("must not ask")

        run_repl(
            self.session,
            self.reg,
            self.out,
            self._lines('service login acoustid a1b2c3', 'quit'),
            read_secret=read_secret,
        )
        self.assertEqual('a1b2c3', get_config().setting['acoustid_apikey'])

    def test_no_secret_given_cancels_the_command(self):
        self.set_config_values(setting={'acoustid_apikey': ''})
        run_repl(
            self.session,
            self.reg,
            self.out,
            self._lines('service login acoustid', 'quit'),
            read_secret=lambda question: '',
        )
        self.assertEqual('', get_config().setting['acoustid_apikey'])
        self.assertIn('cancelled', self.buf.getvalue())

    def test_an_answer_of_spaces_is_cancelled(self):
        self.set_config_values(setting={'acoustid_apikey': ''})
        run_repl(
            self.session,
            self.reg,
            self.out,
            self._lines('service login acoustid', 'quit'),
            read_secret=lambda question: '   ',
        )
        self.assertEqual('', get_config().setting['acoustid_apikey'])
        self.assertIn('cancelled', self.buf.getvalue())

    def test_an_empty_answer_leaves_the_key_that_is_set(self):
        for answer in ('', '   ', None):
            with self.subTest(answer=answer):
                self.set_config_values(setting={'acoustid_apikey': 'a1b2c3'})
                run_repl(
                    self.session,
                    self.reg,
                    self.out,
                    self._lines('service login acoustid', 'quit'),
                    read_secret=lambda question, answer=answer: answer,
                )
                self.assertEqual('a1b2c3', get_config().setting['acoustid_apikey'])

    def test_the_failure_is_shown_when_there_is_no_one_to_ask(self):
        self.set_config_values(setting={'acoustid_apikey': ''})
        run_repl(self.session, self.reg, self.out, self._lines('service login acoustid', 'quit'))
        self.assertEqual('', get_config().setting['acoustid_apikey'])
        self.assertIn('service login acoustid <key>', self.buf.getvalue())

    def test_a_command_that_does_not_declare_a_secret_is_not_asked_for_one(self):
        def asks(session, args):
            return EngineResult.failure("needs it", ask_secret="secret? ")

        self.reg.register(EngineCommand(name='asks', run=asks))

        def read_secret(question):
            raise AssertionError("must not ask")

        run_repl(self.session, self.reg, self.out, self._lines('asks', 'quit'), read_secret=read_secret)
        self.assertIn('needs it', self.buf.getvalue())

    def test_needs_confirmation(self):
        cases = (
            # destructive, confirm_key, keys turned off, expected
            (False, '', [], False),
            (False, 'save', [], False),
            (True, 'save', [], True),
            (True, 'save', ['other'], True),
            (True, 'save', ['save'], False),
        )
        for destructive, key, off, expected in cases:
            with self.subTest(destructive=destructive, key=key, off=off):
                self.set_config_values(persist={'shell_confirmations_off': off})
                command = MagicMock(destructive=destructive, confirm_key=key)
                self.assertEqual(expected, _needs_confirmation(command, self.session))

    def test_a_destructive_command_has_a_key_from_its_name_by_default(self):
        command = EngineCommand(name='wipe all', run=lambda session, args: EngineResult(), destructive=True)
        self.assertEqual('wipe_all', command.confirm_key)

    def test_a_destructive_command_is_not_confirmed_when_turned_off_in_the_session(self):
        ran = self._register_destructive()
        self.session.confirmations.set('wipe', False)

        run_repl(self.session, self.reg, self.out, self._lines('wipe x', 'quit'), confirm=_must_not_ask)
        self.assertEqual(1, len(ran))

    def test_ctrl_c_at_confirmation_cancels_the_command_and_continues(self):
        ran = self._register_destructive()

        def confirm(question):
            raise KeyboardInterrupt

        run_repl(self.session, self.reg, self.out, self._lines('wipe x', 'ls', 'quit'), confirm=confirm)
        self.assertEqual([], ran)
        self.assertIn('cancelled', self.buf.getvalue())
        # The loop went on to the next line.
        self.assertIn('a1', self.buf.getvalue())

    def test_non_destructive_command_is_not_confirmed(self):
        run_repl(self.session, self.reg, self.out, self._lines('ls', 'quit'), confirm=_must_not_ask)
        self.assertIn('a1', self.buf.getvalue())

    def test_trash_is_destructive(self):
        self.assertTrue(self.reg.get('trash').destructive)
        self.assertFalse(self.reg.get('remove').destructive)


class RunJsonReplTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())
        wks = workspace()
        wks.albums = {'rel-1': Album('rel-1')}
        self.set_config_values(profiles={'user_profiles': [], 'user_profile_settings': {}})

    def _run(self, *lines, confirm=lambda question: False):
        it = iter(lines)

        def read_line():
            try:
                return next(it)
            except StopIteration:
                raise EOFError from None

        out = io.StringIO()
        run_json_repl(self.session, self.reg, read_line, out, confirm=confirm)
        return out.getvalue()

    def _objects(self, text):
        # One JSON object per line, and nothing else.
        return [json.loads(line) for line in text.splitlines()]

    def test_the_secret_a_line_gives_is_not_given_back(self):
        self.set_config_values(setting={'acoustid_apikey': ''})
        text = self._run('service login acoustid a1b2c3', 'service login acoustid')
        first, second = self._objects(text)
        self.assertEqual('service login acoustid ***', first['line'])
        self.assertEqual('service login acoustid', second['line'])
        self.assertNotIn('a1b2c3', text)
        self.assertEqual('a1b2c3', get_config().setting['acoustid_apikey'])

    def test_a_program_that_does_not_give_the_key_is_told_how(self):
        self.set_config_values(setting={'acoustid_apikey': ''})
        (answer,) = self._objects(self._run('service login acoustid'))
        self.assertFalse(answer['ok'])
        self.assertIn('service login acoustid <key>', answer['error'])
        self.assertNotIn('ask_secret', answer)

    def test_one_object_per_command(self):
        objects = self._objects(self._run('ls', 'ls a1', 'quit'))
        self.assertEqual(['ls', 'ls a1', 'quit'], [obj['line'] for obj in objects])

    def test_object_is_the_result_of_the_engine(self):
        (obj,) = self._objects(self._run('ls'))
        self.assertTrue(obj['ok'])
        self.assertEqual(['a1'], [item['handle'] for item in obj['items']])
        for key in ('resolved', 'unresolved', 'mints', 'message', 'error'):
            self.assertIn(key, obj)

    def test_a_failure_is_an_object(self):
        (obj,) = self._objects(self._run('bogus thing'))
        self.assertFalse(obj['ok'])
        self.assertIn('unknown command', obj['error'])

    def test_handles_live_through_the_session(self):
        first, second = self._objects(self._run('ls', 'metadata show a1', 'quit'))[:2]
        self.assertEqual('a1', first['items'][0]['handle'])
        self.assertTrue(second['ok'])

    def test_blank_lines_write_nothing(self):
        self.assertEqual('', self._run('', '   '))

    def test_quit_is_answered_and_leaves(self):
        for word in ('quit', 'exit'):
            with self.subTest(word=word):
                (obj,) = self._objects(self._run('', word, 'ls'))
                self.assertEqual(word, obj['line'])
                self.assertTrue(obj['ok'])

    def test_eof_leaves(self):
        self.assertEqual('', self._run())

    def test_output_is_ascii_json(self):
        reg_line = 'ls é'
        text = self._run(reg_line)
        text.encode('ascii')
        self.assertEqual(reg_line, self._objects(text)[0]['line'])

    def test_system_lines_are_refused(self):
        (obj,) = self._objects(self._run('!echo hi'))
        self.assertFalse(obj['ok'])
        self.assertIn('--json', obj['error'])

    def test_destructive_command_is_refused_unless_confirmed(self):
        ran = []

        def wipe(session, args):
            ran.append(args)
            return EngineResult()

        self.reg.register(EngineCommand(name='wipe', run=wipe, destructive=True))
        (obj,) = self._objects(self._run('wipe x'))
        self.assertEqual([], ran)
        self.assertFalse(obj['ok'])
        self.assertIn('--yes shell --json', obj['error'])

        (obj,) = self._objects(self._run('wipe x', confirm=lambda question: True))
        self.assertEqual(1, len(ran))
        self.assertTrue(obj['ok'])

    def test_a_command_that_is_interrupted_ends_the_session(self):
        def boom(session, args):
            raise KeyboardInterrupt()

        self.reg.register(EngineCommand(name='hang', run=boom))
        objects = self._objects(self._run('hang', 'ls'))
        self.assertEqual(1, len(objects))
        self.assertFalse(objects[0]['ok'])
        self.assertIn('interrupted', objects[0]['error'])

    def test_a_result_that_is_not_plain_data_is_still_written(self):
        def odd(session, args):
            result = EngineResult()
            result.message = object()
            return result

        self.reg.register(EngineCommand(name='odd', run=odd))
        (obj,) = self._objects(self._run('odd'))
        self.assertTrue(obj['ok'])


class RunJsonShellTest(PicardTestCase):
    """The wiring of ``shell --json``: the streams, the confirmation and the way it ends."""

    def setUp(self):
        super().setUp()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())
        workspace().albums = {'rel-1': Album('rel-1')}
        self.set_config_values(profiles={'user_profiles': [], 'user_profile_settings': {}})
        self.app = MagicMock()
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def _run(self, stdin, yes=False):
        args = SimpleNamespace(yes=yes)
        with (
            patch('sys.stdin', io.StringIO(stdin)),
            patch('sys.stdout', self.stdout),
            patch('sys.stderr', self.stderr),
            patch('picard.cli.shell.set_notifier_sink'),
        ):
            code = _run_json_shell(args, self.app, self.session, self.reg)
        return code

    def _objects(self):
        return [json.loads(line) for line in self.stdout.getvalue().splitlines()]

    def test_the_session_is_read_from_stdin_and_answered_on_stdout(self):
        self.assertEqual(ExitCode.SUCCESS, self._run('ls\nquit\n'))
        self.assertEqual(['ls', 'quit'], [obj['line'] for obj in self._objects()])
        self.app.run_cleanup.assert_called_once()

    def test_a_line_without_newline_at_the_end_is_run(self):
        self._run('ls')
        self.assertEqual(['ls'], [obj['line'] for obj in self._objects()])

    def test_what_a_command_prints_goes_to_stderr(self):
        def noisy(session, args):
            print('noise')
            return EngineResult()

        self.reg.register(EngineCommand(name='noisy', run=noisy))
        self._run('noisy\n')
        self.assertEqual(['noisy'], [obj['line'] for obj in self._objects()])
        self.assertIn('noise', self.stderr.getvalue())

    def test_stdout_is_given_back(self):
        before = sys.stdout
        self._run('quit\n')
        self.assertIs(before, sys.stdout)

    def test_destructive_commands_need_yes(self):
        ran = []

        def wipe(session, args):
            ran.append(args)
            return EngineResult()

        self.reg.register(EngineCommand(name='wipe', run=wipe, destructive=True))
        self._run('wipe\n')
        self.assertEqual([], ran)
        self.assertFalse(self._objects()[0]['ok'])

        self.stdout = io.StringIO()
        self._run('wipe\n', yes=True)
        self.assertEqual(1, len(ran))
        self.assertTrue(self._objects()[0]['ok'])

    def test_ctrl_c_while_waiting_ends_without_a_traceback(self):
        with patch('sys.stdin') as stdin:
            stdin.readline.side_effect = KeyboardInterrupt
            with patch('sys.stdout', self.stdout), patch('picard.cli.shell.set_notifier_sink'):
                code = _run_json_shell(SimpleNamespace(yes=False), self.app, self.session, self.reg)
        self.assertEqual(ExitCode.CANCELLED, code)
        self.app.run_cleanup.assert_called_once()

    def test_a_closed_output_ends_without_a_traceback(self):
        class Closed(io.StringIO):
            def write(self, text):
                raise BrokenPipeError

        self.stdout = Closed()
        self.assertEqual(ExitCode.ERROR, self._run('ls\nls\n'))
        self.app.run_cleanup.assert_called_once()


class SystemCommandTest(PicardTestCase):
    """A line that starts with ! is given as it is to the shell of the system."""

    def setUp(self):
        super().setUp()
        self.out, self.buf = _output()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())
        self.ran = []

    def _run(self, *lines, status=0):
        it = iter(lines)

        def read_line():
            try:
                return next(it)
            except StopIteration:
                raise EOFError from None

        def system(command):
            self.ran.append(command)
            return status

        run_repl(self.session, self.reg, self.out, read_line, run_system=system)
        return self.buf.getvalue()

    def test_the_rest_of_the_line_is_run_as_it_is(self):
        self._run('!ls -l "/tmp/a b" | wc -l')
        self.assertEqual(['ls -l "/tmp/a b" | wc -l'], self.ran)

    def test_spaces_after_the_mark_do_not_matter(self):
        self._run('!   ls')
        self.assertEqual(['ls'], self.ran)

    def test_it_is_not_an_engine_command(self):
        text = self._run('!ls')
        self.assertNotIn('unknown command', text)

    def test_a_failed_command_says_its_exit_status(self):
        self.assertIn('exit status 3', self._run('!false', status=3))

    def test_a_command_that_succeeds_says_nothing(self):
        self.assertEqual('', self._run('!true').strip())

    def test_a_mark_alone_says_how_to_use_it(self):
        text = self._run('!')
        self.assertEqual([], self.ran)
        self.assertIn('!<command>', text)

    def test_ctrl_c_returns_to_the_prompt(self):
        def system(command):
            raise KeyboardInterrupt

        lines = iter(['!sleep 100', 'ls'])

        def read_line():
            try:
                return next(lines)
            except StopIteration:
                raise EOFError from None

        run_repl(self.session, self.reg, self.out, read_line, run_system=system)
        self.assertIn('interrupted', self.buf.getvalue())

    def test_help_mentions_it(self):
        self.assertIn('!<command>', self._run('help'))


class RunSystemCommandTest(PicardTestCase):
    def test_returns_the_exit_status_of_the_command(self):
        # 'exit 3' means the same to sh and to cmd.exe.
        self.assertEqual(3, run_system_command('exit 3'))
        self.assertEqual(0, run_system_command('exit 0'))


class ChangeDirectoryTest(PicardTestCase):
    """!cd changes the directory of the console, which a shell of its own could not."""

    def setUp(self):
        super().setUp()
        self.out, self.buf = _output()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())
        self.ran = []
        self.tmp = os.path.realpath(self.mktmpdir())
        self.sub = os.path.join(self.tmp, 'a b')
        os.mkdir(self.sub)
        self.home = os.path.realpath(self.mktmpdir())
        # Registered after the directories, so that it runs before they are
        # removed (cleanups run last first): Windows cannot remove the current
        # directory.
        cwd = os.getcwd()
        environ = {name: os.environ.get(name) for name in ('PWD', 'OLDPWD')}
        self.addCleanup(self._restore_environ, environ)
        self.addCleanup(os.chdir, cwd)

    @staticmethod
    def _restore_environ(environ):
        for name, value in environ.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def _run(self, *lines):
        it = iter(lines)

        def read_line():
            try:
                return next(it)
            except StopIteration:
                raise EOFError from None

        def system(command):
            self.ran.append(command)
            return 0

        run_repl(self.session, self.reg, self.out, read_line, run_system=system)
        return self.buf.getvalue()

    def test_cd_changes_the_directory_of_the_console(self):
        self._run(f'!cd {self.tmp}')
        self.assertEqual(self.tmp, os.getcwd())
        self.assertEqual([], self.ran)

    def test_the_directory_is_the_one_of_the_next_commands(self):
        self._run(f'!cd {self.tmp}', '!pwd')
        self.assertEqual(['pwd'], self.ran)
        self.assertEqual(self.tmp, os.getcwd())
        self.assertEqual(self.tmp, os.environ['PWD'])

    def test_a_relative_and_a_quoted_directory(self):
        self._run(f'!cd {self.tmp}', '!cd "a b"')
        self.assertEqual(self.sub, os.getcwd())

    def test_cd_alone_goes_home_and_tilde_is_home(self):
        with patch.dict(os.environ, {'HOME': self.home, 'USERPROFILE': self.home}):
            self._run(f'!cd {self.tmp}', '!cd')
            self.assertEqual(self.home, os.path.realpath(os.getcwd()))
            self._run(f'!cd {self.tmp}', '!cd ~')
            self.assertEqual(self.home, os.path.realpath(os.getcwd()))

    def test_cd_dash_goes_back_and_says_where(self):
        start = os.getcwd()
        text = self._run(f'!cd {self.tmp}', '!cd -')
        self.assertEqual(start, os.getcwd())
        self.assertIn(start, text)

    def test_a_directory_that_does_not_exist_is_reported(self):
        start = os.getcwd()
        text = self._run(f'!cd {os.path.join(self.tmp, "nope")}')
        self.assertEqual(start, os.getcwd())
        self.assertIn('nope', text)

    def test_more_than_a_cd_goes_to_the_shell(self):
        # A cd in a list of commands is the shell's: it cannot change the console's directory.
        start = os.getcwd()
        self._run(f'!cd {self.tmp} && ls')
        self.assertEqual([f'cd {self.tmp} && ls'], self.ran)
        self.assertEqual(start, os.getcwd())


class PromptTest(PicardTestCase):
    def test_prompt_escapes_are_zero_width_for_readline(self):
        prompt = _prompt(CliOutput(stdout=io.StringIO(), color=True))
        self.assertTrue(prompt.startswith('\001'))
        self.assertIn('\002picard> \001', prompt)

    def test_prompt_is_plain_without_color(self):
        self.assertEqual('picard> ', _prompt(CliOutput(stdout=io.StringIO(), color=False)))


class BusyMessageTest(PicardTestCase):
    """What the busy indicator says while a command runs."""

    def setUp(self):
        super().setUp()
        self.out, self.buf = _output()
        self.reg = EngineCommandRegistry()
        self.session = LocalEngineSession(MagicMock())
        self.status = ShellStatus()
        self.messages = []
        # What the command reports while it runs.
        self.reported = None

    def _run(self, status):
        def run(session, args):
            if self.reported:
                self.status.set_statusbar_message(self.reported, echo=None)
            self.messages.append(indicator.call_args.kwargs['message']())
            return EngineResult()

        self.reg.register(EngineCommand(name='slow', run=run))
        lines = iter(['slow'])

        def read_line():
            try:
                return next(lines)
            except StopIteration:
                raise EOFError from None

        with patch('picard.cli.shell.BusyIndicator') as indicator:
            run_repl(self.session, self.reg, self.out, read_line, status=status)

    def test_default_message(self):
        self._run(None)
        self.assertEqual(['working…'], self.messages)

    def test_message_is_what_the_command_declared(self):
        self.session.activity = 'loading release x'
        self._run(None)
        self.assertEqual(['loading release x'], self.messages)

    def test_message_is_the_latest_status_of_the_core(self):
        self.session.activity = 'loading release x'
        self.reported = 'Loading album x …'
        self._run(self.status)
        self.assertEqual(['Loading album x …'], self.messages)

    def test_status_of_the_previous_command_is_forgotten(self):
        self.status.latest = 'from the previous command'
        self.session.activity = 'loading release x'
        self._run(self.status)
        self.assertEqual(['loading release x'], self.messages)


class _FakeReadline:
    """The part of the readline module the history uses."""

    def __init__(self, lines=()):
        self.lines = list(lines)
        self.auto = True

    def set_auto_history(self, enabled):
        self.auto = enabled

    def add_history(self, line):
        self.lines.append(line)

    def get_current_history_length(self):
        return len(self.lines)

    def get_history_item(self, index):
        return self.lines[index - 1]

    def clear_history(self):
        self.lines = []

    def remove_history_item(self, index):
        del self.lines[index]


class WithoutSecretTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)

    def test_the_secret_is_replaced(self):
        cases = {
            'service login acoustid a1b2c3': 'service login acoustid ***',
            "service  login  acoustid 'a b c'": 'service login acoustid ***',
            'service login musicbrainz http://127.0.0.1/auth?code=abc&state=x': 'service login musicbrainz ***',
            'service "login" musicbrainz http://127.0.0.1/auth?code=abc': 'service login musicbrainz ***',
            'service login acoustid "a1b2': 'service login acoustid ***',
            'service login acoustid \'a1b2': 'service login acoustid ***',
            '"service" login acoustid "a1b2': 'service login acoustid ***',
            "'service' 'login' acoustid 'a1b2 c3": 'service login acoustid ***',
            # An escape at the end keeps the closing quote from closing.
            '"service" login acoustid "a b\\': 'service login acoustid ***',
            'service login acoustid "a1b2\\': 'service login acoustid ***',
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                self.assertEqual(expected, _without_secret(line, self.reg))

    def test_a_line_without_a_secret_is_left_as_it_is(self):
        for line in ('service login acoustid', 'service ls', 'login', 'ls  f*', 'bogus'):
            with self.subTest(line=line):
                self.assertEqual(line, _without_secret(line, self.reg))
        self.assertEqual('service login x abc', _without_secret('service login x abc', None))


class AskSecretTest(PicardTestCase):
    def test_the_secret_is_read_without_echo(self):
        with patch('picard.cli.shell.getpass.getpass', return_value='a1b2c3') as getpass:
            self.assertEqual('a1b2c3', _ask_secret('Key: '))
        getpass.assert_called_once_with('Key: ')

    def test_no_secret_at_eof_or_ctrl_c(self):
        for error in (EOFError, KeyboardInterrupt):
            with self.subTest(error=error.__name__), patch('picard.cli.shell.getpass.getpass', side_effect=error):
                self.assertEqual('', _ask_secret('Key: '))


class HistoryTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.mktmpdir(), 'shell_history')
        self.readline = _FakeReadline()
        registry = EngineCommandRegistry()
        register_builtins(registry)
        self.history = History(self.readline, self.path, length=50, registry=registry)

    def test_the_lines_are_added_by_the_history(self):
        self.assertFalse(self.readline.auto)

    def test_the_lines_of_the_file_are_loaded(self):
        with open(self.path, 'wb') as f:
            f.write(b'old\nolder\n')
        self.assertEqual(['old', 'older'], History(_FakeReadline(), self.path).lines())

    def test_lines_that_end_with_crlf_are_loaded(self):
        with open(self.path, 'wb') as f:
            f.write(b'old\r\nolder\r\n')
        self.assertEqual(['old', 'older'], History(_FakeReadline(), self.path).lines())

    def test_only_the_last_lines_are_loaded(self):
        with open(self.path, 'wb') as f:
            f.write(b'a\nb\nc\n')
        for length, lines in ((2, ['b', 'c']), (0, []), (-1, ['a', 'b', 'c'])):
            with self.subTest(length=length):
                self.assertEqual(lines, History(_FakeReadline(), self.path, length).lines())

    def test_a_file_written_by_libedit_is_loaded(self):
        # libedit starts the file with a header and escapes spaces and backslashes (octal).
        with open(self.path, 'wb') as f:
            f.write(b'_HiStOrY_V2_\nhelp\\040selectors\na\\134b\ncaf\\303\\251\n')
        self.assertEqual(['help selectors', 'a\\b', 'caf\u00e9'], History(_FakeReadline(), self.path).lines())

    def test_a_file_written_by_libedit_is_saved_in_the_plain_format(self):
        with open(self.path, 'wb') as f:
            f.write(b'_HiStOrY_V2_\nhelp\\040selectors\n')
        history = History(_FakeReadline(), self.path)
        history.remember('ls')
        history.save()
        self.assertEqual(['help selectors', 'ls'], self._file_lines())

    def test_a_line_with_a_backslash_or_a_unicode_separator_is_kept_as_it_is(self):
        lines = ['echo a\\040b', 'echo \u2028 \x0b x']
        for line in lines:
            self.history.remember(line)
        self.history.save()
        self.assertEqual(lines, History(_FakeReadline(), self.path).lines())

    def test_bytes_that_are_not_utf8_are_written_back_unchanged(self):
        with open(self.path, 'wb') as f:
            f.write(b'echo caf\xe9\n')
        history = History(_FakeReadline(), self.path)
        history.remember('ls')
        history.save()
        with open(self.path, 'rb') as f:
            self.assertEqual(b'echo caf\xe9\nls\n', f.read())

    def test_the_lines_kept(self):
        for line in ('ls', 'ls', '', '   ', ' login secret', 'tree', 'ls'):
            self.history.remember(line)
        self.assertEqual(['ls', 'tree', 'ls'], self.readline.lines)

    def test_a_login_with_the_address_of_the_browser_is_not_kept(self):
        # The address holds the code the browser got from MusicBrainz.
        for line in (
            "service login musicbrainz 'http://127.0.0.1:8000/auth?code=abc&state=xyz'",
            'service login musicbrainz http://127.0.0.1/auth?code=abc',
        ):
            self.history.remember(line)
        self.history.remember('service login musicbrainz')
        self.assertEqual(['service login musicbrainz'], self.readline.lines)

    def test_a_key_given_to_a_service_is_not_kept(self):
        for line in (
            'service login acoustid abc123',
            "service login acoustid 'abc 123'",
            'service login acoustid "abc',
        ):
            self.history.remember(line)
        for line in ('service login acoustid', 'service login', 'service ls'):
            self.history.remember(line)
        self.assertEqual(['service login acoustid', 'service login', 'service ls'], self.readline.lines)

    def test_a_quoted_command_word_is_the_same_command(self):
        # The dispatcher takes the quotes off: this runs as 'service login <service> <secret>'.
        for line in (
            'service "login" musicbrainz http://127.0.0.1/auth?code=abc',
            "'service' login acoustid abc123",
            'service "login" acoustid abc',
        ):
            self.history.remember(line)
        self.assertEqual([], self.readline.lines)

    def test_without_a_registry_no_line_holds_a_secret(self):
        history = History(_FakeReadline(), self.path, registry=None)
        history.remember('service login musicbrainz http://127.0.0.1/auth?code=abc')
        self.assertEqual(['service login musicbrainz http://127.0.0.1/auth?code=abc'], history.lines())

    def _file_lines(self):
        with open(self.path, encoding='utf-8', newline='\n') as f:
            return f.read().split('\n')[:-1]

    def test_consoles_at_the_same_time_keep_the_lines_of_each_other(self):
        # Both start from the same file; as with histappend, each adds its own lines when it ends.
        with open(self.path, 'wb') as f:
            f.write(b'old\n')
        first = History(_FakeReadline(), self.path, length=50)
        second = History(_FakeReadline(), self.path, length=50)
        first.remember('ls')
        second.remember('tree')
        second.save()
        first.save()
        self.assertEqual(['old', 'tree', 'ls'], self._file_lines())

    def test_the_file_is_cut_to_the_length_oldest_first(self):
        history = History(self.readline, self.path, length=2)
        for line in ('a', 'b', 'c'):
            history.remember(line)
        history.save()
        self.assertEqual(['b', 'c'], self._file_lines())

    def test_the_lines_of_the_file_are_cut_with_those_of_the_session(self):
        with open(self.path, 'wb') as f:
            f.write(b'a\nb\n')
        history = History(_FakeReadline(), self.path, length=3)
        for line in ('c', 'd'):
            history.remember(line)
        history.save()
        self.assertEqual(['b', 'c', 'd'], self._file_lines())

    def test_a_failed_write_keeps_the_file_as_it_was(self):
        with open(self.path, 'wb') as f:
            f.write(b'old\n')
        self.history.remember('ls')
        with patch('picard.cli.shell.atomic_write', side_effect=OSError('disk full')):
            with self.assertLogs(log.main_logger, level='WARNING'):
                self.history.save()
        self.assertEqual(['old'], self._file_lines())

    def test_a_session_with_no_line_kept_leaves_the_file_alone(self):
        self.history.save()
        self.assertFalse(os.path.exists(self.path))

    def test_saving_twice_does_not_add_the_lines_twice(self):
        self.history.remember('ls')
        self.history.save()
        self.history.save()
        self.assertEqual(['ls'], self._file_lines())

    def test_the_lines_are_listed_oldest_first(self):
        for line in ('ls', 'tree'):
            self.history.remember(line)
        self.assertEqual(['ls', 'tree'], self.history.lines())

    def test_clear_forgets_the_lines_here_and_in_the_file(self):
        self.history.remember('file add /music/private')
        self.history.save()
        self.history.remember('ls')
        self.history.clear()
        self.assertEqual([], self.history.lines())
        self.assertEqual([], self._file_lines())
        # What this session typed before is not added back when it ends.
        self.history.save()
        self.assertEqual([], self._file_lines())
        self.history.remember('ls')
        self.history.save()
        self.assertEqual(['ls'], self._file_lines())

    def test_clear_without_clear_history_in_readline(self):
        self.readline.clear_history = None
        for line in ('a', 'b', 'c'):
            self.history.remember(line)
        self.history.clear()
        self.assertEqual([], self.history.lines())

    def test_clear_with_no_file_yet(self):
        self.history.remember('ls')
        self.history.clear()
        self.assertFalse(os.path.exists(self.path))

    def test_save_writes_a_file_for_the_user_only(self):
        self.history.remember('ls')
        self.history.save()
        if not IS_WIN:
            self.assertEqual(0o600, os.stat(self.path).st_mode & 0o777)

    def test_a_file_that_cannot_be_written_is_logged_not_raised(self):
        # A folder cannot be made under a file.
        open(self.path, 'w').close()
        history = History(self.readline, os.path.join(self.path, 'sub', 'shell_history'))
        history.remember('ls')
        with self.assertLogs(log.main_logger, level='WARNING'):
            history.save()

    def test_a_file_that_cannot_be_read_is_logged_not_raised(self):
        # A folder cannot be read as a file.
        os.mkdir(self.path)
        with self.assertLogs(log.main_logger, level='WARNING'):
            History(self.readline, self.path)

    def test_save_makes_the_folder(self):
        history = History(self.readline, os.path.join(self.path + '.d', 'sub', 'shell_history'))
        history.remember('ls')
        history.save()
        self.assertTrue(os.path.isfile(os.path.join(self.path + '.d', 'sub', 'shell_history')))


class HistorySizeTest(PicardTestCase):
    def test_the_size_comes_from_the_environment(self):
        for value, size in (('', 1000), ('50', 50), (' 0 ', 0), ('-1', -1)):
            with self.subTest(value=value), patch.dict(os.environ, {'PICARD_SHELL_HISTORY_SIZE': value}):
                self.assertEqual(size, _history_size())

    def test_a_size_that_is_not_a_number_is_the_default(self):
        with patch.dict(os.environ, {'PICARD_SHELL_HISTORY_SIZE': 'many'}):
            with self.assertLogs(log.main_logger, level='WARNING'):
                self.assertEqual(1000, _history_size())


class ShellHistoryCommandTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.reg = EngineCommandRegistry()
        register_builtins(self.reg)
        self.session = LocalEngineSession(MagicMock())
        self.readline = _FakeReadline()
        self.session.history = History(self.readline, os.path.join(self.mktmpdir(), 'shell_history'))
        for line in ('file add a.flac', 'cluster', 'cluster lookup'):
            self.session.history.remember(line)

    def _run(self, line):
        return dispatch(self.session, self.reg, line)

    def test_the_lines_are_listed_numbered(self):
        result = self._run('shell history')
        self.assertTrue(result.ok, result.error)
        self.assertEqual(
            [('1', 'file add a.flac'), ('2', 'cluster'), ('3', 'cluster lookup')],
            [(item.handle, item.data['line']) for item in result.items],
        )

    def test_a_line_with_a_byte_that_is_not_utf8_can_be_printed(self):
        self.session.history.remember(b'echo caf\xe9'.decode('utf-8', 'surrogateescape'))
        line = self._run('shell history 1').items[0].data['line']
        self.assertEqual('echo caf\ufffd', line)
        line.encode('utf-8')  # does not raise

    def test_only_the_last_ones(self):
        self.assertEqual(['2', '3'], [item.handle for item in self._run('shell history 2').items])
        self.assertEqual('the history is empty', self._run('shell history 0').message)

    def test_clear(self):
        result = self._run('shell history clear')
        self.assertTrue(result.ok, result.error)
        self.assertEqual('the history is cleared', result.message)
        self.assertEqual([], self.readline.lines)
        self.assertEqual('the history is empty', self._run('shell history').message)

    def test_a_console_without_history(self):
        self.session.history = None
        result = self._run('shell history')
        self.assertFalse(result.ok)
        self.assertIn('keeps no history', result.error)

    def test_usage(self):
        self.assertIn('usage', self._run('shell history many').error)

    def test_rendered_as_a_shell_lists_its_history(self):
        for line in [f'line {n}' for n in range(4, 11)]:
            self.session.history.remember(line)
        out, buf = _output()
        render_result(self._run('shell history 3'), out)
        self.assertEqual([' 8  line 8', ' 9  line 9', '10  line 10'], buf.getvalue().splitlines())


class ShellPluginsTest(PicardTestCase):
    """The shell loads the plugins supporting the headless interface, unless told not to."""

    def _parse(self, *argv):
        parser = ArgumentParser()
        ShellSubcommand().setup_parser(parser)
        return parser.parse_args(argv)

    def test_plugins_are_loaded_by_default(self):
        self.assertFalse(self._parse().no_plugins)

    def test_no_plugins_option(self):
        self.assertTrue(self._parse('-P').no_plugins)
        self.assertTrue(self._parse('--no-plugins').no_plugins)

    def _run(self, load_report=([], []), **args):
        """Run the shell with everything but the loading of the plugins replaced."""
        events = MagicMock()
        app = events.app
        app.load_plugins.return_value = load_report
        events.session_class.side_effect = lambda _app: SimpleNamespace(history=None)
        args = SimpleNamespace(debug=False, debug_opts=None, no_color=True, yes=True, config_file=None, **args)
        with (
            patch('picard.cli.headless.HeadlessTagger', return_value=app),
            patch('picard.cli.engine.session.LocalEngineSession', events.session_class),
            patch('picard.cli._bootstrap.init_logging', events.init_logging),
            patch('picard.cli.shell.run_repl'),
            patch('picard.cli.shell._setup_readline', return_value=None),
            patch('picard.cli.shell.pyqtRemoveInputHook'),
            patch('picard.cli.shell.set_notifier_sink'),
            patch('picard.cli.output.CliOutput', events.output_class),
        ):
            _run_shell(args)
        return events

    def test_plugins_not_loaded_are_reported(self):
        events = self._run(load_report=([('bad', 'malware')], [('broken', 'boom')]), no_plugins=False)

        warnings = [call.args[0] for call in events.output_class.return_value.warning.call_args_list]
        self.assertIn('Plugin bad is blacklisted, it was disabled: malware', warnings)
        self.assertIn('Plugin broken failed to load: boom', warnings)

    def test_plugins_loaded_once_logging_is_set_up_before_the_session(self):
        events = self._run(no_plugins=False)

        names = [
            call[0] for call in events.mock_calls if call[0] in {'init_logging', 'app.load_plugins', 'session_class'}
        ]
        self.assertEqual(names, ['init_logging', 'app.load_plugins', 'session_class'])

    def test_plugins_not_loaded_with_no_plugins(self):
        events = self._run(no_plugins=True)

        events.app.load_plugins.assert_not_called()
