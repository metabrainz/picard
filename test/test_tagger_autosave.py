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

"""Tests for Tagger._autosave_session guards and error handling."""

from types import SimpleNamespace
from unittest.mock import (
    Mock,
    patch,
)

from picard.session.session_loader import SessionOperationCancelled
from picard.tagger import Tagger


def _make_config() -> SimpleNamespace:
    return SimpleNamespace(
        persist={
            'session_autosave_path': '/tmp/autosave.mbps.gz',
            'last_session_path': '',
        }
    )


def _make_mock_tagger() -> Mock:
    tagger = Mock(spec=Tagger)
    tagger._session_autosave_in_progress = False
    tagger.stopping = False
    tagger.window = Mock()
    tagger.window._session_op_in_progress = False
    tagger._workspace = Mock()
    tagger._workspace.restoring_session = False
    tagger._workspace.pending_files_count = 0
    tagger._autosave_done = Tagger._autosave_done.__get__(tagger, Tagger)
    return tagger


def test_autosave_skips_when_session_op_in_progress(monkeypatch) -> None:
    monkeypatch.setattr('picard.tagger.get_config', _make_config)
    tagger = _make_mock_tagger()
    tagger.window._session_op_in_progress = True

    with patch('picard.tagger.save_session_to_path_async') as mock_save:
        Tagger._autosave_session(tagger)

    mock_save.assert_not_called()


def test_autosave_skips_when_pending_files_present(monkeypatch) -> None:
    monkeypatch.setattr('picard.tagger.get_config', _make_config)
    tagger = _make_mock_tagger()
    tagger._workspace.pending_files_count = 5

    with patch('picard.tagger.save_session_to_path_async') as mock_save:
        Tagger._autosave_session(tagger)

    mock_save.assert_not_called()


def test_autosave_skips_when_restoring_session(monkeypatch) -> None:
    monkeypatch.setattr('picard.tagger.get_config', _make_config)
    tagger = _make_mock_tagger()
    tagger._workspace.restoring_session = True

    with patch('picard.tagger.save_session_to_path_async') as mock_save:
        Tagger._autosave_session(tagger)

    mock_save.assert_not_called()


def test_autosave_skips_when_stopping_or_already_in_progress(monkeypatch) -> None:
    monkeypatch.setattr('picard.tagger.get_config', _make_config)
    tagger = _make_mock_tagger()
    tagger.stopping = True

    with patch('picard.tagger.save_session_to_path_async') as mock_save:
        Tagger._autosave_session(tagger)
    mock_save.assert_not_called()

    tagger.stopping = False
    tagger._session_autosave_in_progress = True
    with patch('picard.tagger.save_session_to_path_async') as mock_save:
        Tagger._autosave_session(tagger)
    mock_save.assert_not_called()


def test_autosave_resets_flag_on_unexpected_exception(monkeypatch) -> None:
    monkeypatch.setattr('picard.tagger.get_config', _make_config)
    tagger = _make_mock_tagger()

    with patch('picard.tagger.save_session_to_path_async', side_effect=RuntimeError("unexpected")):
        Tagger._autosave_session(tagger)

    assert tagger._session_autosave_in_progress is False


def test_autosave_runs_async_and_clears_flag_on_done(monkeypatch) -> None:
    monkeypatch.setattr('picard.tagger.get_config', _make_config)
    tagger = _make_mock_tagger()

    with patch('picard.tagger.save_session_to_path_async') as mock_save:
        Tagger._autosave_session(tagger)
        assert tagger._session_autosave_in_progress is True
        callback = mock_save.call_args.kwargs['on_complete']
        callback(result='/tmp/autosave.mbps.gz', error=None)

    assert tagger._session_autosave_in_progress is False


def test_autosave_done_logs_cancelled_at_debug() -> None:
    tagger = _make_mock_tagger()
    tagger._session_autosave_in_progress = True

    with patch('picard.tagger.log.debug') as mock_debug, patch('picard.tagger.log.warning') as mock_warning:
        Tagger._autosave_done(tagger, error=SessionOperationCancelled("Superseded by a newer save"))

    assert tagger._session_autosave_in_progress is False
    mock_debug.assert_called_once()
    mock_warning.assert_not_called()


def test_autosave_done_logs_real_error_at_warning() -> None:
    tagger = _make_mock_tagger()
    tagger._session_autosave_in_progress = True

    with patch('picard.tagger.log.debug') as mock_debug, patch('picard.tagger.log.warning') as mock_warning:
        Tagger._autosave_done(tagger, error=OSError("No space left on device"))

    assert tagger._session_autosave_in_progress is False
    mock_warning.assert_called_once()
    mock_debug.assert_not_called()
