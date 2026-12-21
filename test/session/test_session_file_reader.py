# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Khoa Nguyen
# Copyright (C) 2025 The MusicBrainz Team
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


"""Tests for SessionFileReader."""

import gzip
from pathlib import Path
from unittest.mock import patch

import yaml

from picard.session.session_loader import SessionFileReader

import pytest


def test_session_file_reader_read(tmp_path: Path) -> None:
    """Read a valid YAML session file."""
    session_data = {'version': 1, 'items': []}
    session_file = tmp_path / "test.mbps"
    session_file.write_text(yaml.dump(session_data, default_flow_style=False), encoding="utf-8")

    reader = SessionFileReader()
    data = reader.read(session_file)

    assert data == session_data


def test_session_file_reader_invalid_yaml(tmp_path: Path) -> None:
    """Raise YAMLError on invalid YAML."""
    session_file = tmp_path / "test.mbps"
    session_file.write_text("invalid yaml: [", encoding="utf-8")

    reader = SessionFileReader()
    with pytest.raises(yaml.YAMLError):
        reader.read(session_file)


def test_session_file_reader_not_found() -> None:
    """Raise FileNotFoundError for nonexistent path."""
    reader = SessionFileReader()
    with pytest.raises(FileNotFoundError):
        reader.read(Path("/nonexistent/file.mbps"))


def test_session_file_reader_gzip(tmp_path: Path) -> None:
    """Read a gzipped YAML session file."""
    session_data = {'version': 1, 'items': []}
    text = yaml.dump(session_data, default_flow_style=False)

    gz_path = tmp_path / "test.mbps.gz"
    gz_path.write_bytes(gzip.compress(text.encode("utf-8")))

    reader = SessionFileReader()
    data = reader.read(gz_path)

    assert data == session_data


def test_session_file_reader_empty_file(tmp_path: Path) -> None:
    """Return None for an empty session file."""
    session_file = tmp_path / "empty.mbps"
    session_file.write_bytes(b"")

    reader = SessionFileReader()
    assert reader.read(session_file) is None


def test_session_file_reader_unicode_gzip(tmp_path: Path) -> None:
    """Read UTF-8 Unicode content from a gzipped session file."""
    session_data = {'version': 1, 'items': [{'file_path': '/music/日本語/café.flac'}]}
    text = yaml.dump(session_data, default_flow_style=False, allow_unicode=True)
    gz_path = tmp_path / "unicode.mbps.gz"
    with gzip.GzipFile(gz_path, 'wb') as fh:
        fh.write(text.encode("utf-8"))

    reader = SessionFileReader()
    assert reader.read(gz_path) == session_data


def test_session_file_reader_safe_loader_fallback_for_surrogateescape(tmp_path: Path) -> None:
    """Fall back to SafeLoader when CSafeLoader rejects surrogateescape \\uDCxx sequences."""
    yaml_text = 'version: 1\nitems:\n- file_path: "/music/bad_\\uDCFF.mp3"\n'
    gz_path = tmp_path / "surrogate.mbps.gz"
    with gzip.GzipFile(gz_path, 'wb') as fh:
        fh.write(yaml_text.encode("utf-8"))

    reader = SessionFileReader()
    data = reader.read(gz_path)
    assert data == {'version': 1, 'items': [{'file_path': '/music/bad_\udcff.mp3'}]}


def test_session_file_reader_uses_safe_loader_when_cloader_unavailable(tmp_path: Path) -> None:
    """Use yaml.SafeLoader directly when _YAML_LOADER is SafeLoader."""
    session_data = {'version': 1, 'items': [{'file_path': '/music/test.flac'}]}
    gz_path = tmp_path / "safe.mbps.gz"
    with gzip.GzipFile(gz_path, 'wb') as fh:
        fh.write(yaml.dump(session_data, default_flow_style=False).encode("utf-8"))

    with (
        patch("picard.session.session_loader._YAML_LOADER", yaml.SafeLoader),
        patch("yaml.load", wraps=yaml.load) as mock_load,
    ):
        data = SessionFileReader().read(gz_path)

    assert data == session_data
    mock_load.assert_called_once()
    assert mock_load.call_args.kwargs['Loader'] is yaml.SafeLoader
