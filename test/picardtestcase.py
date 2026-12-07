# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2018 Wieland Hoffmann
# Copyright (C) 2019-2026 Philipp Wolfer
# Copyright (C) 2020-2026 Laurent Monin
# Copyright (C) 2021 Bob Swift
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


from collections.abc import Mapping
import ctypes
import functools
import json
import logging
import os
from pathlib import Path
import shutil
import stat
import struct
import sys
from tempfile import (
    mkdtemp,
    mkstemp,
)
import unittest
from unittest.mock import (
    MagicMock,
    Mock,
    patch,
)

from PyQt6 import QtCore

from test.fakeconfig import FakeConfigSection

from picard import (
    config,
    log,
)
from picard.const.sys import IS_WIN
from picard.coverart.image import CoverArtImage
from picard.formats import DEFAULT_FORMATS
from picard.formats.registry import FormatRegistry
from picard.i18n import setup_i18n
from picard.releasegroup import ReleaseGroup
from picard.services import set_services_provider
from picard.tagger import Tagger
from picard.workspace import (
    Workspace,
    set_workspace_provider,
)
import picard.workspace_events as workspace_events_module
from picard.workspace_events import WorkspaceEvents


def subtest_cases(argnames, argvalues):
    """Run a test method once per case, each in its own ``subTest``.

    A stand-in for ``@pytest.mark.parametrize`` on ``unittest.TestCase``
    subclasses, where it cannot be used: pytest is unable to inject the
    parameters, so the test errors with a missing-argument ``TypeError``. This
    decorator injects them itself.

    ``argnames`` is a comma-separated string or a sequence of names.
    ``argvalues`` is either

    * an iterable of argument tuples (or plain values for a single argument),
      as with ``parametrize``. Each case is labelled with its arguments::

          @subtest_cases("expression,expected", [
              ("$gt(10,4)", "1"),
              ("$gt(6,6)", ""),
          ])
          def test_gt(self, expression, expected):
              self.assertScriptResultEquals(expression, expected)

    * or a mapping of ``label -> args``, for cases whose arguments do not
      describe themselves::

          @subtest_cases("overrides,expected", {
              'tags want all images': ({'embed_only_front': False}, False),
              'both want only the front': ({}, True),
          })

    Every case is reported separately and a failing case does not stop the
    rest. Unlike ``parametrize`` this stays a single test as far as pytest is
    concerned, so individual cases cannot be selected with ``-k``.
    """
    names = [n.strip() for n in argnames.split(',')] if isinstance(argnames, str) else list(argnames)
    # Materialised, not a generator: a decorated method may run more than once
    # (for instance when inherited by several test classes), and an exhausted
    # generator would make later runs pass without checking anything.
    items = list(argvalues.items()) if isinstance(argvalues, Mapping) else [(None, case) for case in argvalues]

    def decorator(func):
        @functools.wraps(func)
        def wrapper(self):
            for label, case in items:
                args = case if isinstance(case, tuple) else (case,)
                if len(args) != len(names):
                    raise ValueError(f"{func.__name__}: case {case!r} does not match argnames {names}")
                context = {'case': label} if label is not None else dict(zip(names, args, strict=True))
                with self.subTest(**context):
                    func(self, *args)

        return wrapper

    return decorator


class FakeThreadPool(QtCore.QObject):
    def start(self, runnable, priority):
        runnable.run()


def MockTagger():
    tagger = MagicMock(spec=Tagger)
    tagger.thread_pool = FakeThreadPool()
    tagger.priority_thread_pool = FakeThreadPool()
    tagger.get_release_group_by_id = MagicMock(side_effect=lambda rg_id: ReleaseGroup(rg_id))
    tagger.stopping = False
    # A real dict so code reading the file registry off the mock tagger (e.g.
    # browser.addrelease, session code) behaves like a registry. The batch-save
    # bookkeeping and the canonical files registry now live on the Workspace
    # (installed per-test in PicardTestCase.setUp); File reads those via
    # workspace(). This attribute is only for consumers still on self.tagger.
    tagger.files = {}
    tagger.window = MagicMock()
    tagger.webservice = MagicMock()
    tagger.mb_api = MagicMock()
    tagger._no_restore = True
    return tagger


class PicardTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        log.set_verbosity(logging.DEBUG)
        setup_i18n(None, 'C')
        self.tagger = MockTagger()
        # Core service lookups go through picard.services.services(), which by
        # default resolves from app_instance(). In tests the Tagger is a mock
        # that is not the QCoreApplication, so install it as the services
        # provider for the duration of each test (mirroring how the GUI's
        # Tagger backs both app_instance() and the services).
        set_services_provider(self.tagger)
        self.addCleanup(set_services_provider, None)
        # Core reads of the per-run working set (registries + bookkeeping) go
        # through picard.workspace.workspace(). Install a fresh Workspace for
        # the duration of each test so those reads resolve to isolated state
        # (mirroring the services provider above). Reset on cleanup.
        set_workspace_provider(Workspace())
        self.addCleanup(set_workspace_provider, None)
        self.init_config()

    @staticmethod
    def init_config():
        fake_config = Mock()
        fake_config.setting = FakeConfigSection('setting')
        fake_config.persist = FakeConfigSection('persist')
        fake_config.profiles = FakeConfigSection('profiles')
        # Make config object available for legacy use
        config.config = fake_config
        config.setting = fake_config.setting
        config.persist = fake_config.persist
        config.profiles = fake_config.profiles

    @staticmethod
    def set_config_values(setting=None, persist=None, profiles=None):
        if setting:
            for key, value in setting.items():
                config.config.setting[key] = value
        if persist:
            for key, value in persist.items():
                config.config.persist[key] = value
        if profiles:
            for key, value in profiles.items():
                config.config.profiles[key] = value

    def patch_tagger_instance(self, *modules):
        """Patch tagger_instance in the given module(s) to return self.tagger.

        Usage:
            self.patch_tagger_instance('picard.item')
        """
        for module in modules:
            patcher = patch(f'{module}.tagger_instance', return_value=self.tagger)
            patcher.start()
            self.addCleanup(patcher.stop)

    def reset_workspace_events(self):
        """Install a fresh WorkspaceEvents emitter for the duration of the test.

        The process-wide emitter (picard.workspace_events) is an eager
        singleton that production never replaces; tests that connect listeners
        to it need a clean instance so connections do not leak between tests.
        The original emitter is restored on cleanup.
        """
        patcher = patch.object(workspace_events_module, '_workspace_events', WorkspaceEvents())
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch_app_instance(self, *modules):
        """Patch app_instance in the given module(s) to return self.tagger.

        Usage:
            self.patch_app_instance('picard.plugin3.registry')
        """
        for module in modules:
            patcher = patch(f'{module}.app_instance', return_value=self.tagger)
            patcher.start()
            self.addCleanup(patcher.stop)

    def mktmpdir(self, ignore_errors=False):
        tmpdir = mkdtemp(suffix=self.__class__.__name__)
        self.addCleanup(self._rmtmpdir, tmpdir, ignore_errors=ignore_errors)
        return tmpdir

    @staticmethod
    def _rmtmpdir(tmpdir, ignore_errors=False):
        def _remove_readonly(func, path, _exc_info):
            os.chmod(path, stat.S_IWRITE)
            func(path)

        if sys.version_info >= (3, 12):
            shutil.rmtree(tmpdir, ignore_errors=ignore_errors, onexc=_remove_readonly)
        else:
            shutil.rmtree(tmpdir, ignore_errors=ignore_errors, onerror=_remove_readonly)

    def copy_file_tmp(self, filepath, ext, dir=None):
        fd, copy = mkstemp(suffix=ext, dir=dir)
        os.close(fd)
        self.addCleanup(self.remove_file_tmp, copy)
        shutil.copy(filepath, copy)
        return copy

    @staticmethod
    def remove_file_tmp(filepath):
        if os.path.isfile(filepath):
            os.unlink(filepath)

    def setup_test_format_registry(self):
        self.format_registry = FormatRegistry()
        for format in DEFAULT_FORMATS:
            self.format_registry.register(format)
        self.tagger.format_registry = self.format_registry


def set_hidden_attribute(path) -> None:
    """Make the existing file ``path`` hidden, as the platform sees it.

    is_hidden() uses the leading-dot convention only on non-Windows; on Windows
    it checks the FILE_ATTRIBUTE_HIDDEN flag, which creating a file does not
    set. Elsewhere there is nothing to do, a name starting with a dot is enough.
    """
    if IS_WIN:
        FILE_ATTRIBUTE_HIDDEN = 0x02
        if not ctypes.windll.kernel32.SetFileAttributesW(str(path), FILE_ATTRIBUTE_HIDDEN):  # type: ignore[attr-defined]
            raise ctypes.WinError()  # type: ignore[attr-defined]


def get_test_data_path(*paths) -> Path:
    return Path('test', 'data', *paths)


def create_fake_png(extra: bytes = b''):
    """Creates fake PNG data that satisfies Picard's internal image type detection"""
    return b'\x89PNG\x0d\x0a\x1a\x0a' + (b'a' * 4) + b'IHDR' + struct.pack('>LL', 100, 100) + extra


def create_image(
    extra_data,
    types=None,
    support_types=False,
    support_multi_types=False,
    comment='',
    id3_type=None,
    is_front=None,
    url=None,
):
    """Creates a CoverArtImage backed by fake PNG data, for use in tests."""
    return CoverArtImage(
        url=url,
        data=create_fake_png(extra_data),
        types=types,
        comment=comment,
        support_types=support_types,
        support_multi_types=support_multi_types,
        id3_type=id3_type,
        is_front=is_front,
    )


def load_test_json(filename):
    with open(get_test_data_path('ws_data', filename), encoding='utf-8') as f:
        return json.load(f)
