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

"""Tests for MainWindow.suspend_while_loading_enter / exit refcounting."""

from unittest.mock import (
    Mock,
    patch,
)

from picard.util import IgnoreUpdatesContext

import pytest

from picard.ui.mainwindow import (
    MainWindow,
    SuspendWhileLoadingFuncs,
)


def _make_window(events: list[str], on_enter=None) -> Mock:
    window = Mock(spec=MainWindow)
    window._suspend_while_loading_depth = 0
    window._suspend_while_loading_funcs = [
        SuspendWhileLoadingFuncs(
            on_enter=on_enter if on_enter is not None else (lambda: events.append('enter')),
            on_exit=lambda: events.append('exit'),
        )
    ]
    window.suspend_while_loading_enter = MainWindow.suspend_while_loading_enter.__get__(window, MainWindow)
    window.suspend_while_loading_exit = MainWindow.suspend_while_loading_exit.__get__(window, MainWindow)
    window.suspend_while_loading = IgnoreUpdatesContext(
        on_first_enter=window.suspend_while_loading_enter,
        on_last_exit=window.suspend_while_loading_exit,
    )
    return window


def test_suspend_while_loading_nested_context_and_direct_enter() -> None:
    events: list[str] = []
    window = _make_window(events)

    with window.suspend_while_loading:
        assert events == ['enter']
        assert window._suspend_while_loading_depth == 1
        window.suspend_while_loading_enter()
        assert events == ['enter']
        assert window._suspend_while_loading_depth == 2

    # Context exited, but the direct enter is still active.
    assert events == ['enter']
    assert window._suspend_while_loading_depth == 1

    window.suspend_while_loading_exit()
    assert events == ['enter', 'exit']
    assert window._suspend_while_loading_depth == 0


def test_suspend_while_loading_increments_depth_before_on_enter() -> None:
    events: list[str] = []

    def failing_enter() -> None:
        events.append('enter')
        raise RuntimeError("callback failed")

    window = _make_window(events, on_enter=failing_enter)

    with pytest.raises(RuntimeError, match="callback failed"):
        window.suspend_while_loading_enter()

    assert window._suspend_while_loading_depth == 1
    window.suspend_while_loading_exit()
    assert events == ['enter', 'exit']
    assert window._suspend_while_loading_depth == 0


def test_suspend_while_loading_exit_at_zero_logs_warning() -> None:
    events: list[str] = []
    window = _make_window(events)

    with patch('picard.ui.mainwindow.log.warning') as mock_warning:
        window.suspend_while_loading_exit()

    assert events == []
    assert window._suspend_while_loading_depth == 0
    mock_warning.assert_called_once()
    assert "depth already 0" in mock_warning.call_args.args[0]
