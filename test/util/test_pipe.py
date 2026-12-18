# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2022 skelly37
# Copyright (C) 2022-2023 Philipp Wolfer
# Copyright (C) 2025 Laurent Monin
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


import concurrent.futures
import contextlib
import os
from platform import python_version
import stat
import threading
import time
import unittest
from unittest.mock import patch
import uuid

from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.const.sys import IS_WIN
from picard.util import pipe


def pipe_listener(pipe_handler):
    while True:
        for message in pipe_handler.read_from_pipe():
            if message and message != pipe.Pipe.NO_RESPONSE_MESSAGE:
                return message


class TestPipe(PicardTestCase):
    # some random name that is different on each run
    NAME = str(uuid.uuid4())
    VERSION = python_version()

    def test_invalid_args(self):
        # Pipe should be able to make args iterable (last argument)
        self.assertRaises(pipe.PipeErrorInvalidArgs, pipe.Pipe, self.NAME, self.VERSION, 1)
        self.assertRaises(pipe.PipeErrorInvalidAppData, pipe.Pipe, 21, self.VERSION, None)
        self.assertRaises(pipe.PipeErrorInvalidAppData, pipe.Pipe, self.NAME, 21, None)

    def test_pipe_protocol(self):
        message = "foo"

        __pool = concurrent.futures.ThreadPoolExecutor()
        pipe_handler = pipe.Pipe(self.NAME, self.VERSION)
        try:
            plistener = __pool.submit(pipe_listener, pipe_handler)
            time.sleep(0.2)
            res = ""

            # handle the write/read processes
            try:
                pipe_handler.send_to_pipe(message)
                res = plistener.result(timeout=6)
            except concurrent.futures._base.TimeoutError:
                pass

            self.assertEqual(res, message, "Data is sent and read correctly")
        finally:
            time.sleep(0.2)
            # `stop()` writes a sentinel to unblock a listener, but this test's
            # listener has already returned, so nothing will ever read it: the
            # write is guaranteed to hit its timeout, after which `send_to_pipe`
            # unblocks the stuck sender itself. Only the length of that dead
            # wait is shortened here (1.5s by default), not the behaviour.
            pipe_handler.TIMEOUT_SECS_WRITE = 0.1
            pipe_handler.stop()
            __pool.shutdown()


@unittest.skipIf(IS_WIN, "Unix FIFO only")
class TestUnixPipeCreateRace(PicardTestCase):
    NAME = str(uuid.uuid4())
    VERSION = python_version()

    def test_fifo_created_by_concurrent_instance(self):
        # PICARD-3091: another instance starting at the same moment creates
        # the FIFO right before this one calls os.mkfifo().
        path = os.path.join(self.mktmpdir(), 'pipe')
        real_mkfifo = os.mkfifo

        def competitor_creates_fifo_first(*args, **kwargs):
            real_mkfifo(path)
            return real_mkfifo(*args, **kwargs)  # path now exists: raises FileExistsError

        with (
            patch.object(pipe.UnixPipe, 'TIMEOUT_SECS_CONCURRENT_WRITE', 0.1),
            patch.object(pipe.os, 'mkfifo', side_effect=competitor_creates_fifo_first),
        ):
            pipe_handler = pipe.Pipe(self.NAME, self.VERSION, forced_path=path)
        # nothing reads the FIFO, so stop()'s sentinel write only times out
        pipe_handler.TIMEOUT_SECS_WRITE = 0.1
        self.addCleanup(pipe_handler.stop)

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertEqual(pipe_handler.path, path)
        self.assertTrue(stat.S_ISFIFO(os.lstat(path).st_mode))

    def _run_concurrent(self, on_mkfifo=None, *, args=('/tmp/song.flac',), timeout=None, assume_fifo=False, patches=()):
        path = os.path.join(self.mktmpdir(), 'pipe')
        real_mkfifo = os.mkfifo

        def mkfifo_side_effect(*mk_args, **mk_kwargs):
            if on_mkfifo is None:
                real_mkfifo(path)
                return real_mkfifo(*mk_args, **mk_kwargs)
            return on_mkfifo(path, real_mkfifo)

        with contextlib.ExitStack() as stack:
            if timeout is not None:
                stack.enter_context(patch.object(pipe.UnixPipe, 'TIMEOUT_SECS_CONCURRENT_WRITE', timeout))
            if assume_fifo:
                stack.enter_context(patch.object(pipe.UnixPipe, '_is_fifo', return_value=True))
            stack.enter_context(patch.object(pipe.os, 'mkfifo', side_effect=mkfifo_side_effect))
            for ctx in patches:
                stack.enter_context(ctx)
            mock_warn = stack.enter_context(patch.object(pipe.log, 'warning'))
            pipe_handler = pipe.Pipe(self.NAME, self.VERSION, args=args, forced_path=path)
        pipe_handler.TIMEOUT_SECS_WRITE = 0.1
        self.addCleanup(pipe_handler.stop)
        warnings = [call.args[0] % call.args[1:] for call in mock_warn.call_args_list]
        return pipe_handler, path, warnings

    def test_concurrent_instance_forwards_args_when_reader_starts_later(self):
        # PICARD-3622: the winning instance created the FIFO right before
        # os.mkfifo() and only starts reading shortly afterwards.
        received = []
        reader_error = []
        reader = None

        def start_delayed_reader(path, real_mkfifo):
            nonlocal reader
            real_mkfifo(path)

            def read():
                try:
                    time.sleep(0.15)
                    with open(path, 'r') as fifo:
                        received.extend(x for x in fifo.read().split(pipe.Pipe.MESSAGE_TO_IGNORE) if x)
                except Exception as exc:
                    reader_error.append(exc)

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            raise FileExistsError(path)

        args = ['/tmp/first.flac', '/tmp/second.flac']
        pipe_handler, _, _ = self._run_concurrent(start_delayed_reader, args=args)
        reader.join(timeout=2.0)

        self.assertFalse(reader.is_alive())
        self.assertEqual(reader_error, [])
        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertEqual(received, args)

    def test_concurrent_instance_timeout_logs_warning_without_reading(self):
        with patch.object(pipe.UnixPipe, 'read_from_pipe') as mock_read:
            pipe_handler, _, warnings = self._run_concurrent(timeout=0.15)

        self.assertFalse(pipe_handler.is_pipe_owner)
        mock_read.assert_not_called()
        self.assertTrue(any('arguments not passed on' in msg for msg in warnings))

    def test_concurrent_instance_skips_regular_file_replacement(self):
        def swap_regular_file(path, _):
            with open(path, 'w') as f:
                f.write('keep')
            raise FileExistsError(path)

        pipe_handler, path, warnings = self._run_concurrent(swap_regular_file, assume_fifo=True)

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertTrue(any('arguments not passed on' in msg for msg in warnings))
        with open(path, 'r') as f:
            self.assertEqual(f.read(), 'keep')

    def test_concurrent_instance_handles_removed_fifo(self):
        def vanish(path, _):
            raise FileExistsError(path)

        pipe_handler, path, warnings = self._run_concurrent(vanish, assume_fifo=True)

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(any('arguments not passed on' in msg for msg in warnings))

    def test_concurrent_instance_handles_unencodable_args(self):
        pipe_handler, _, warnings = self._run_concurrent(
            args=['/tmp/café.flac'],
            patches=(patch.object(pipe.locale, 'getpreferredencoding', return_value='ascii'),),
        )

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertTrue(any("Couldn't encode arguments" in msg for msg in warnings))
        self.assertTrue(any('arguments not passed on' in msg for msg in warnings))

    def test_concurrent_instance_skips_symlink_replacement(self):
        def swap_symlink(path, real_mkfifo):
            target = os.path.join(os.path.dirname(path), 'other_pipe')
            real_mkfifo(target)
            os.symlink(target, path)
            raise FileExistsError(path)

        pipe_handler, _, warnings = self._run_concurrent(swap_symlink, assume_fifo=True)

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertTrue(any("Couldn't open concurrent pipe" in msg for msg in warnings))
        self.assertTrue(any('arguments not passed on' in msg for msg in warnings))

    def test_concurrent_instance_handles_broken_pipe(self):
        def open_closed_pipe(*args, **kwargs):
            rfd, wfd = os.pipe()
            os.close(rfd)
            return wfd

        pipe_handler, _, warnings = self._run_concurrent(
            patches=(patch.object(pipe.os, 'open', side_effect=open_closed_pipe),),
        )

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertTrue(any("Couldn't write to concurrent pipe" in msg for msg in warnings))
        self.assertTrue(any('arguments not passed on' in msg for msg in warnings))

    def _create_with_competitors(self, before_each_mkfifo):
        # Simulates what other instances do right before each os.mkfifo() call:
        # 'regular': another instance's _sender() opens the removed path for writing,
        #            which creates a regular file
        # 'fifo':    another instance creates its FIFO
        # 'vanished': the path exists at mkfifo() but is removed before it can be checked
        path = os.path.join(self.mktmpdir(), 'pipe')
        real_mkfifo = os.mkfifo
        actions = iter(before_each_mkfifo)

        def competitors(*args, **kwargs):
            action = next(actions, None)
            if action == 'regular':
                with open(path, 'w') as f:
                    f.write('SHOW\0')
            elif action == 'fifo':
                real_mkfifo(path)
            elif action == 'vanished':
                raise FileExistsError(path)
            return real_mkfifo(*args, **kwargs)

        with (
            patch.object(pipe.UnixPipe, 'TIMEOUT_SECS_CONCURRENT_WRITE', 0.1),
            patch.object(pipe.os, 'mkfifo', side_effect=competitors),
        ):
            pipe_handler = pipe.Pipe(self.NAME, self.VERSION, forced_path=path)
        # nothing reads the FIFO, so stop()'s sentinel write only times out
        pipe_handler.TIMEOUT_SECS_WRITE = 0.1
        self.addCleanup(pipe_handler.stop)
        return pipe_handler, path

    @subtest_cases(
        'before_each_mkfifo,expected_owner',
        {
            'regular file, then free': (('regular',), True),
            'regular file twice, then free': (('regular', 'regular'), True),
            'regular file, then another instance creates its FIFO': (('regular', 'fifo'), False),
            'path removed before it is checked': (('vanished',), True),
        },
    )
    def test_mkfifo_races(self, before_each_mkfifo, expected_owner):
        pipe_handler, path = self._create_with_competitors(before_each_mkfifo)

        self.assertEqual(expected_owner, pipe_handler.is_pipe_owner)
        self.assertTrue(stat.S_ISFIFO(os.lstat(path).st_mode))

    def test_gives_up_after_repeated_regular_files(self):
        with self.assertRaises(FileExistsError):
            self._create_with_competitors(('regular', 'regular', 'regular'))

    def test_pipe_dir_exists_as_non_directory(self):
        # os.makedirs() raises FileExistsError too, here for a dangling symlink.
        # That is not another instance's pipe, so it must not be handled as one.
        pipe_dir = os.path.join(self.mktmpdir(), 'pipe_dir')
        os.symlink(os.path.join(os.path.dirname(pipe_dir), 'missing'), pipe_dir)

        with self.assertRaises(FileExistsError):
            pipe.Pipe(self.NAME, self.VERSION, forced_path=os.path.join(pipe_dir, 'pipe'))
