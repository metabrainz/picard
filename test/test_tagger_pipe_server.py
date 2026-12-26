# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Mrityunjay Singh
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

"""Tests for running and stopping the pipe server of Tagger."""

from functools import partial
import os
from queue import SimpleQueue
import threading
import time
from unittest.mock import (
    Mock,
    patch,
)

from PyQt6.QtCore import QThreadPool

from picard.const.sys import IS_WIN
from picard.tagger import Tagger
from picard.util import pipe

import pytest


def _start_pipe_server(pipe_handler, pipe_server=Tagger.pipe_server) -> Mock:
    tagger = Mock(spec=Tagger, exit_cleanup=[], thread_pool=QThreadPool())
    tagger.pipe_server = partial(pipe_server, tagger)
    tagger.register_cleanup = partial(Tagger.register_cleanup, tagger)
    tagger.run_cleanup = partial(Tagger.run_cleanup, tagger)
    tagger.register_cleanup(tagger.thread_pool.waitForDone)  # as in Tagger._init_threads()
    # A pipe server started with thread.run_task() has to use the thread pool above
    with patch('picard.util.thread.tagger_instance', return_value=tagger):
        Tagger._init_pipe_server(tagger, pipe_handler)
    return tagger


@pytest.mark.skipif(IS_WIN, reason="Unix FIFO only")
def test_exit_after_pipe_file_was_removed(qapp, tmp_path) -> None:
    path = tmp_path / 'pipe'
    pipe_handler = pipe.Pipe('picard-test', '1', forced_path=str(path))
    tagger = _start_pipe_server(pipe_handler)
    readers = SimpleQueue()
    tagger.load_to_picard.side_effect = lambda messages: readers.put(threading.current_thread())
    assert pipe_handler.send_to_pipe('SHOW')
    reader = readers.get(timeout=5)
    time.sleep(0.2)  # let the reader block in open() again

    # For Picard this is the same as removing the file, but the reader can still be reached below
    moved_path = path.rename(tmp_path / 'moved')
    cleanup = threading.Thread(target=tagger.run_cleanup, daemon=True)
    cleanup.start()
    cleanup.join(timeout=5)
    is_stuck = cleanup.is_alive()

    # Release the reader. Without a reader blocked on the removed file, open() fails with ENXIO.
    fd = os.open(moved_path, os.O_WRONLY | os.O_NONBLOCK)
    os.write(fd, pipe.Pipe.MESSAGE_TO_IGNORE.encode())
    os.close(fd)
    cleanup.join(timeout=5)

    tagger.load_to_picard.assert_called_once_with(['SHOW'])
    assert not is_stuck
    assert reader.daemon  # otherwise Python waits for the blocked reader before it exits


def test_exit_waits_for_pipe_server_to_finish(qapp) -> None:
    finished = threading.Event()
    stopped = threading.Event()

    def pipe_server(tagger):
        stopped.wait(timeout=5)
        time.sleep(0.2)
        finished.set()

    pipe_handler = Mock(spec=pipe.Pipe, TIMEOUT_SECS_WRITE=5)
    pipe_handler.stop.side_effect = stopped.set
    tagger = _start_pipe_server(pipe_handler, pipe_server)

    tagger.run_cleanup()

    assert finished.is_set()
