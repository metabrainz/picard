# Picard, the next-generation MusicBrainz tagger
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

"""GitRepository.fetch_tag() replaces a local tag moved or re-created on the remote."""

from pathlib import Path
import shutil
import subprocess
import tempfile

from test.picardtestcase import PicardTestCase

from picard.git.factory import git_backend

import pytest


try:
    from picard.git.factory import has_git_backend

    HAS_GIT_BACKEND = has_git_backend()
except ImportError:
    HAS_GIT_BACKEND = False


@pytest.mark.skipif(not HAS_GIT_BACKEND, reason="git backend not available")
@pytest.mark.skipif(shutil.which('git') is None, reason="git not available")
class TestFetchTag(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origin = self.tmp / 'origin'
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.origin)], check=True, capture_output=True)
        self.git(self.origin, 'config', 'user.name', 'Tester')
        self.git(self.origin, 'config', 'user.email', 'tester@example.com')
        (self.origin / 'file').write_text('1')
        self.git(self.origin, 'add', 'file')
        self.git(self.origin, 'commit', '-q', '-m', 'one')
        self.git(self.origin, 'tag', '-a', 'v1', '-m', 'first')
        self.clone = self.tmp / 'clone'
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.clone)], check=True, capture_output=True)

    @staticmethod
    def git(path, *args):
        return subprocess.run(
            ['git', '-C', str(path), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def fetch_tag(self, name):
        backend = git_backend()
        with backend.create_repository(self.clone) as repo:
            return repo.fetch_tag(repo.get_remote('origin'), name, backend.create_remote_callbacks()._callbacks)

    def test_recreated_tag_replaces_local_one(self):
        self.git(self.origin, 'tag', '-f', '-a', 'v1', '-m', 'second')
        self.assertTrue(self.fetch_tag('v1'))
        self.assertEqual(self.git(self.clone, 'rev-parse', 'refs/tags/v1'), self.git(self.origin, 'rev-parse', 'v1'))

    def test_new_tag_is_fetched(self):
        self.git(self.origin, 'tag', '-a', 'v2', '-m', 'new')
        self.assertTrue(self.fetch_tag('v2'))
        self.assertEqual(self.git(self.clone, 'rev-parse', 'refs/tags/v2'), self.git(self.origin, 'rev-parse', 'v2'))

    def test_missing_tag_keeps_local_refs(self):
        self.assertFalse(self.fetch_tag('v9'))
        self.assertEqual(self.git(self.clone, 'tag', '--list'), 'v1')
