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

from types import SimpleNamespace

from picard.ui.mainwindow import (
    MainWindow,
    SuspendWhileLoadingFuncs,
)


def _make_stub_window(events: list[str]) -> SimpleNamespace:
    return SimpleNamespace(
        _suspend_while_loading_depth=0,
        _suspend_while_loading_funcs=[
            SuspendWhileLoadingFuncs(
                on_enter=lambda: events.append('enter'),
                on_exit=lambda: events.append('exit'),
            )
        ],
    )


def test_suspend_while_loading_refcounts_nested_calls() -> None:
    events: list[str] = []
    window = _make_stub_window(events)

    MainWindow.suspend_while_loading_enter(window)  # type: ignore[arg-type]
    MainWindow.suspend_while_loading_enter(window)  # type: ignore[arg-type]
    assert events == ['enter']
    assert window._suspend_while_loading_depth == 2

    MainWindow.suspend_while_loading_exit(window)  # type: ignore[arg-type]
    assert events == ['enter']
    assert window._suspend_while_loading_depth == 1

    MainWindow.suspend_while_loading_exit(window)  # type: ignore[arg-type]
    assert events == ['enter', 'exit']
    assert window._suspend_while_loading_depth == 0


def test_suspend_while_loading_exit_at_zero_is_noop() -> None:
    events: list[str] = []
    window = _make_stub_window(events)

    MainWindow.suspend_while_loading_exit(window)  # type: ignore[arg-type]

    assert events == []
    assert window._suspend_while_loading_depth == 0
