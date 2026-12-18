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
import os
from platform import python_version
import stat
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

        with patch.object(pipe.os, 'mkfifo', side_effect=competitor_creates_fifo_first):
            pipe_handler = pipe.Pipe(self.NAME, self.VERSION, forced_path=path)
        # nothing reads the FIFO, so stop()'s sentinel write only times out
        pipe_handler.TIMEOUT_SECS_WRITE = 0.1
        self.addCleanup(pipe_handler.stop)

        self.assertFalse(pipe_handler.is_pipe_owner)
        self.assertEqual(pipe_handler.path, path)
        self.assertTrue(stat.S_ISFIFO(os.lstat(path).st_mode))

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

        with patch.object(pipe.os, 'mkfifo', side_effect=competitors):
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
