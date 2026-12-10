# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2026 Philipp Wolfer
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


from http.client import HTTPMessage
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
import shutil
import stat
import threading
import time
from unittest.mock import (
    MagicMock,
    patch,
)
import urllib.error
import urllib.request

from PyQt6 import QtCore

from test.picardtestcase import (
    PicardTestCase,
    get_test_data_path,
    set_hidden_attribute,
    subtest_cases,
)

from picard import set_tagger_provider
from picard.browser import api as browser_api
from picard.browser.server import (
    BrowserIntegration,
    RequestHandler,
)
from picard.file import File
from picard.util import normpath
from picard.util.thread import ProxyToMainEvent
from picard.workspace import (
    OpenedFiles,
    workspace,
)


class _ProxyEventRunner(QtCore.QObject):
    def eventFilter(self, obj, event):
        if isinstance(event, ProxyToMainEvent):
            event.run()
            return True
        return False


def _pump_until(condition, timeout=5.0):
    app = QtCore.QCoreApplication.instance()
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            raise TimeoutError("Timed out waiting for condition while pumping Qt events")
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def _http_request(url, method='GET', body=None, headers=None):
    req_headers = dict(headers or {})
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else body.encode('utf-8')
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


class ApiSecurityUnitTest(PicardTestCase):
    @subtest_cases(
        'host,expected',
        [
            ('127.0.0.1', True),
            ('127.0.1.1', True),
            ('::1', True),
            ('::ffff:127.0.0.1', True),
            ('192.168.1.10', False),
            ('10.0.0.1', False),
            ('8.8.8.8', False),
            ('', False),
            ('not-an-ip', False),
            ('fe80::1%eth0', False),
        ],
    )
    def test_is_loopback_address(self, host, expected):
        self.assertEqual(browser_api.is_loopback_address(host), expected)

    @subtest_cases(
        'host_header,expected',
        [
            (None, False),
            ('', False),
            ('   ', False),
            ('localhost', True),
            ('localhost:8000', True),
            ('127.0.0.1', True),
            ('127.0.0.1:8000', True),
            ('[::1]', True),
            ('[::1]:8000', True),
            ('::1', False),
            ('evil.example:8000', False),
            ('192.168.1.50:8000', False),
            ('user@localhost:8000', False),
            ('localhost/evil', False),
            ('localhost?a=1', False),
            ('127.0.0.1:abc', False),
            ('localhost:99999', False),
        ],
    )
    def test_is_valid_loopback_host_header(self, host_header, expected):
        self.assertEqual(browser_api.is_valid_loopback_host_header(host_header), expected)

    def test_authorize_loopback_without_token(self):
        result = browser_api.authorize_api_request(('127.0.0.1', 50000), {'Host': '127.0.0.1:8000'}, '')
        self.assertIsNone(result)

    @subtest_cases('host_header', [None, '', '   ', '::1', 'localhost/evil', 'user@localhost:8000', 'localhost:99999'])
    def test_authorize_rejects_missing_or_malformed_host_with_and_without_token(self, host_header):
        for token in ('', 'secret-token'):
            headers = {} if host_header is None else {'Host': host_header}
            if token:
                headers['Authorization'] = f'Bearer {token}'
            result = browser_api.authorize_api_request(('127.0.0.1', 50000), headers, token)
            self.assertEqual(result[0], 400)
            self.assertEqual(result[1], 'invalid_host')

    def test_authorize_allows_valid_non_loopback_host_only_with_valid_token(self):
        unauth = browser_api.authorize_api_request(('127.0.0.1', 50000), {'Host': 'picard.local:8000'}, '')
        self.assertEqual(unauth[0], 403)
        auth = browser_api.authorize_api_request(
            ('127.0.0.1', 50000),
            {'Host': 'picard.local:8000', 'Authorization': 'Bearer secret-token'},
            'secret-token',
        )
        self.assertIsNone(auth)

    def test_authorize_rejects_any_origin_header(self):
        for origin in ('https://musicbrainz.org', 'https://evil.example', ''):
            result = browser_api.authorize_api_request(
                ('127.0.0.1', 50000),
                {'Host': '127.0.0.1:8000', 'Origin': origin},
                '',
            )
            self.assertEqual(result[0], 403)

    def test_authorize_rejects_duplicate_security_headers(self):
        headers = HTTPMessage()
        headers.add_header('Host', '127.0.0.1:8000')
        headers.add_header('Host', 'evil.example:8000')
        result = browser_api.authorize_api_request(('127.0.0.1', 50000), headers, '')
        self.assertEqual(result[0], 400)

    def test_authorize_rejects_dns_rebinding_host_on_loopback(self):
        result = browser_api.authorize_api_request(('127.0.0.1', 50000), {'Host': 'evil.example:8000'}, '')
        self.assertEqual(result[0], 403)

    def test_authorize_rejects_proxied_loopback_without_token(self):
        for header in ('X-Forwarded-For', 'Forwarded', 'X-Real-IP'):
            result = browser_api.authorize_api_request(
                ('127.0.0.1', 50000),
                {'Host': '127.0.0.1:8000', header: '203.0.113.10'},
                '',
            )
            self.assertEqual(result[0], 401)

    def test_authorize_non_loopback_requires_configured_token(self):
        result = browser_api.authorize_api_request(('192.168.1.50', 50000), {'Host': '192.168.1.10:8000'}, '')
        self.assertEqual(result[0], 401)

    def test_authorize_non_loopback_with_token(self):
        token = 'secret-token-value'
        headers_ok_bearer = {'Host': 'picard.local:8000', 'Authorization': f'Bearer {token}'}
        self.assertIsNone(browser_api.authorize_api_request(('192.168.1.50', 50000), headers_ok_bearer, token))

        headers_ok_key = {'Host': 'picard.local:8000', 'X-Api-Key': token}
        self.assertIsNone(browser_api.authorize_api_request(('192.168.1.50', 50000), headers_ok_key, token))

        headers_wrong = {'Host': 'picard.local:8000', 'Authorization': 'Bearer wrong'}
        self.assertEqual(browser_api.authorize_api_request(('192.168.1.50', 50000), headers_wrong, token)[0], 401)

        headers_missing = {'Host': 'picard.local:8000'}
        self.assertEqual(browser_api.authorize_api_request(('192.168.1.50', 50000), headers_missing, token)[0], 401)

    def test_authorize_loopback_enforces_token_when_configured(self):
        token = 'local-secret'
        self.assertEqual(
            browser_api.authorize_api_request(('127.0.0.1', 50000), {'Host': '127.0.0.1:8000'}, token)[0],
            401,
        )
        self.assertIsNone(
            browser_api.authorize_api_request(
                ('127.0.0.1', 50000),
                {'Host': '127.0.0.1:8000', 'Authorization': f'bearer {token}'},
                token,
            )
        )

    @subtest_cases('header_name', ['Authorization', 'X-Api-Key'])
    def test_authorize_rejects_duplicate_auth_headers(self, header_name):
        headers = HTTPMessage()
        headers['Host'] = '127.0.0.1:8000'
        headers.add_header(header_name, 'Bearer token1')
        headers.add_header(header_name, 'Bearer token2')
        result = browser_api.authorize_api_request(('127.0.0.1', 50000), headers, 'token1')
        self.assertEqual(result[0], 400)
        self.assertEqual(result[1], 'invalid_headers')

    @subtest_cases(
        'auth_headers,configured_token',
        [
            ({'Authorization': ''}, 'secret'),
            ({'Authorization': 'Bearer '}, 'secret'),
            ({'Authorization': 'Bearer    '}, 'secret'),
            ({'Authorization': 'Bearer '}, ''),
            ({'X-Api-Key': ''}, 'secret'),
            ({'X-Api-Key': '   '}, 'secret'),
            ({'Authorization': 'Bearer    ', 'X-Api-Key': '   '}, '   '),
        ],
    )
    def test_authorize_rejects_empty_and_whitespace_tokens(self, auth_headers, configured_token):
        headers = {'Host': '127.0.0.1:8000'}
        headers.update(auth_headers)
        result = browser_api.authorize_api_request(('192.168.1.50', 50000), headers, configured_token)
        self.assertEqual(result[0], 401)

    @subtest_cases('proxy_header', ['Forwarded', 'X-Forwarded-For', 'X-Real-IP'])
    def test_authorize_allows_valid_token_with_proxy_headers(self, proxy_header):
        token = 'proxy-secret'
        headers = {
            'Host': 'picard.internal:8000',
            proxy_header: '203.0.113.10',
            'Authorization': f'Bearer {token}',
        }
        result = browser_api.authorize_api_request(('127.0.0.1', 50000), headers, token)
        self.assertIsNone(result)


class ApiValidationUnitTest(PicardTestCase):
    def test_parse_valid_request(self):
        req = browser_api.parse_paths_request(b'{"paths": ["/music/a.flac"], "bring_to_front": true}')
        self.assertEqual(req.paths, ['/music/a.flac'])
        self.assertTrue(req.bring_to_front)

    @subtest_cases(
        'body,expected_status',
        [
            (b'', 400),
            (b'{invalid', 400),
            (b'\xff\xfe', 400),
            (b'[]', 400),
            (b'"/music"', 400),
            (b'{}', 400),
            (b'{"paths": []}', 400),
            (b'{"paths": "/music/a.flac"}', 400),
            (b'{"paths": [123]}', 400),
            (b'{"paths": [null]}', 400),
            (b'{"paths": [{"path": "/music"}]}', 400),
            (b'{"paths": ["/music"], "bring_to_front": "yes"}', 400),
        ],
    )
    def test_parse_invalid_payloads(self, body, expected_status):
        with self.assertRaises(browser_api.ApiRequestError) as ctx:
            browser_api.parse_paths_request(body)
        self.assertEqual(ctx.exception.status_code, expected_status)

    def test_parse_too_many_paths_returns_413(self):
        paths = [f'/music/{i}.flac' for i in range(browser_api.MAX_PATHS_PER_REQUEST + 1)]
        body = json.dumps({'paths': paths}).encode('utf-8')
        with self.assertRaises(browser_api.ApiRequestError) as ctx:
            browser_api.parse_paths_request(body)
        self.assertEqual(ctx.exception.status_code, 413)


class ApiPrepareAndResponseTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.root = normpath(self.mktmpdir())
        self.audio_file = os.path.join(self.root, 'track.flac')
        shutil.copy(get_test_data_path('test.flac'), self.audio_file)
        self.text_file = os.path.join(self.root, 'notes.txt')
        with open(self.text_file, 'w', encoding='utf-8') as f:
            f.write('notes')
        self.sub_dir = os.path.join(self.root, 'sub')
        os.mkdir(self.sub_dir)
        self.sub_audio = os.path.join(self.sub_dir, 'track2.mp3')
        shutil.copy(get_test_data_path('test.mp3'), self.sub_audio)

    def test_prepare_paths_classifies_invalid_missing_permission_and_valid(self):
        missing = os.path.join(self.root, 'does_not_exist.flac')
        unreadable = os.path.join(self.root, 'locked.flac')
        shutil.copy(get_test_data_path('test.flac'), unreadable)

        real_open = open

        def fake_open(path, mode='r', *args, **kwargs):
            if normpath(str(path)) == normpath(unreadable):
                raise PermissionError('denied')
            return real_open(path, mode, *args, **kwargs)

        with patch('builtins.open', side_effect=fake_open):
            entries, candidates = browser_api.prepare_paths(
                ['relative/path.flac', '', '/bad\x00path', missing, unreadable, self.audio_file, self.sub_dir],
                recursive=True,
                ignore_hidden=True,
            )

        self.assertEqual(
            [e.error_status for e in entries[:5]],
            [
                'invalid_path',
                'invalid_path',
                'invalid_path',
                'not_found',
                'permission_denied',
            ],
        )
        self.assertEqual(entries[5].kind, 'file')
        self.assertEqual(entries[6].kind, 'directory')
        self.assertEqual(candidates, [normpath(self.audio_file), normpath(self.sub_audio)])

    def test_prepare_paths_directory_permission_error(self):
        with patch('picard.browser.api.os.scandir', side_effect=PermissionError('denied')):
            entries, candidates = browser_api.prepare_paths([self.sub_dir], recursive=True, ignore_hidden=True)
        self.assertEqual(entries[0].error_status, 'permission_denied')
        self.assertEqual(entries[0].error_message, 'Permission denied.')
        self.assertEqual(candidates, [])

    def test_prepare_paths_enforces_max_discovered_files(self):
        with self.assertRaises(browser_api.ApiRequestError) as ctx:
            browser_api.prepare_paths(
                [self.root],
                recursive=True,
                ignore_hidden=True,
                max_discovered_files=2,
            )
        self.assertEqual(ctx.exception.status_code, 413)
        self.assertEqual(ctx.exception.error_code, 'too_many_files')

    def test_prepare_paths_non_regular_file_rejected(self):
        fake_stat = MagicMock(st_mode=stat.S_IFIFO | 0o600)
        with patch('picard.browser.api.os.stat', return_value=fake_stat):
            entries, candidates = browser_api.prepare_paths([self.audio_file], recursive=True, ignore_hidden=True)
        self.assertEqual(entries[0].error_status, 'unsupported')
        self.assertEqual(candidates, [])

    def test_build_paths_response_does_not_leak_directory_filenames(self):
        secret_child = os.path.join(self.sub_dir, 'secret_internal_name.flac')
        entry = browser_api.PreparedPathEntry(
            raw_path=self.sub_dir,
            kind='directory',
            resolved_path=self.sub_dir,
            discovered_files=[secret_child],
        )
        opened = OpenedFiles(opened=[File(secret_child)])
        status_code, payload = browser_api.build_paths_response([entry], opened)
        self.assertEqual(status_code, 202)
        self.assertNotIn('secret_internal_name.flac', json.dumps(payload))
        self.assertEqual(payload['results'][0]['queued'], 1)

    def test_build_paths_response_partial_and_error_codes(self):
        valid_entry = browser_api.PreparedPathEntry(
            raw_path=self.audio_file,
            kind='file',
            resolved_path=normpath(self.audio_file),
            discovered_files=[normpath(self.audio_file)],
        )
        missing_entry = browser_api.PreparedPathEntry(
            raw_path='/missing.flac',
            error_status='not_found',
            error_message='Path does not exist.',
        )
        unsupported_entry = browser_api.PreparedPathEntry(
            raw_path=self.text_file,
            kind='file',
            resolved_path=normpath(self.text_file),
            discovered_files=[normpath(self.text_file)],
        )
        opened = OpenedFiles(opened=[File(normpath(self.audio_file))], unsupported=[normpath(self.text_file)])

        code, body = browser_api.build_paths_response([valid_entry, missing_entry, unsupported_entry], opened)
        self.assertEqual(code, 207)
        self.assertEqual(body['status'], 'partial')
        self.assertEqual(body['summary']['queued'], 1)
        self.assertEqual(body['summary']['failed'], 2)

        code_404, _ = browser_api.build_paths_response([missing_entry], OpenedFiles())
        self.assertEqual(code_404, 404)

        code_422, _ = browser_api.build_paths_response([unsupported_entry], opened)
        self.assertEqual(code_422, 422)


class BrowserApiServerIntegrationTest(PicardTestCase):
    def setUp(self):
        super().setUp()
        self.setup_test_format_registry()
        self.set_config_values(
            {
                'browser_integration': True,
                'browser_integration_localhost_only': True,
                'browser_integration_api_token': '',
                'recursively_add_files': True,
                'ignore_hidden_files': True,
                'ignore_regex': '',
                'ignore_file_mbids': True,
                'cluster_new_files': False,
                'analyze_new_files': False,
                'guess_tracknumber_and_title': False,
                'ignore_existing_acoustid_fingerprints': True,
                'server_host': 'musicbrainz.org',
            }
        )
        wks = workspace()
        self.tagger.add_files = wks.add_files
        self.tagger.add_paths = wks.add_paths
        self.tagger.stopping = False
        self.tagger.load_mbid = MagicMock()
        self.tagger.acoustid_client = MagicMock()
        self.tagger.acoustid_manager = MagicMock()
        self.tagger.isrc_submit_manager = MagicMock()
        set_tagger_provider(self.tagger)
        self.addCleanup(set_tagger_provider, None)

        self.event_runner = _ProxyEventRunner()
        app = QtCore.QCoreApplication.instance()
        app.installEventFilter(self.event_runner)
        self.addCleanup(app.removeEventFilter, self.event_runner)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), RequestHandler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.addCleanup(self._stop_server)
        self.base_url = f'http://127.0.0.1:{self.server.server_address[1]}'

        self.tmpdir = normpath(self.mktmpdir())

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=2.0)

    def _post_json(self, path, payload_dict=None, raw_body=None, headers=None):
        req_headers = {'Content-Type': 'application/json'}
        if headers:
            req_headers.update(headers)
        body = raw_body if raw_body is not None else json.dumps(payload_dict).encode('utf-8')
        return self._run_http_with_qt_pump(f'{self.base_url}{path}', method='POST', body=body, headers=req_headers)

    def _run_http_with_qt_pump(self, url, method='GET', body=None, headers=None):
        result = {}
        done = threading.Event()

        def worker():
            try:
                result['response'] = _http_request(url, method=method, body=body, headers=headers)
            except BaseException as err:
                result['error'] = err
            finally:
                done.set()

        t = threading.Thread(target=worker)
        t.start()
        _pump_until(done.is_set)
        t.join(timeout=2.0)
        if 'error' in result:
            raise result['error']
        status, resp_headers, resp_bytes = result['response']
        return status, resp_headers, resp_bytes

    def _copy_media(self, src_name, rel_dest):
        dest = os.path.join(self.tmpdir, rel_dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy(get_test_data_path(src_name), dest)
        return normpath(dest)

    def test_add_single_file(self):
        f1 = self._copy_media('test.flac', 'single.flac')
        status, _, raw = self._post_json('/api/v1/paths', {'paths': [f1]})
        data = json.loads(raw)

        self.assertEqual(status, 202)
        self.assertEqual(data['status'], 'accepted')
        self.assertEqual(data['summary'], {'requested': 1, 'queued': 1, 'already_loaded': 0, 'ignored': 0, 'failed': 0})
        self.assertIn(f1, workspace().files)
        self.assertEqual(workspace().files[f1].state, File.State.NORMAL)

    def test_add_multiple_files_and_duplicate_request(self):
        f1 = self._copy_media('test.flac', 'one.flac')
        f2 = self._copy_media('test.mp3', 'two.mp3')

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [f1, f2]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary']['queued'], 2)
        self.assertEqual(len(workspace().files), 2)

        status2, _, raw2 = self._post_json('/api/v1/paths', {'paths': [f1, f2]})
        data2 = json.loads(raw2)
        self.assertEqual(status2, 202)
        self.assertEqual(data2['summary']['queued'], 0)
        self.assertEqual(data2['summary']['already_loaded'], 2)
        self.assertEqual([r['status'] for r in data2['results']], ['already_loaded', 'already_loaded'])

    def test_duplicate_file_in_single_request(self):
        f1 = self._copy_media('test.flac', 'dup.flac')
        status, _, raw = self._post_json('/api/v1/paths', {'paths': [f1, f1]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary'], {'requested': 2, 'queued': 1, 'already_loaded': 0, 'ignored': 0, 'failed': 0})
        self.assertEqual([r['status'] for r in data['results']], ['accepted', 'accepted'])
        self.assertEqual(len(workspace().files), 1)

    def test_overlapping_parent_child_directories_and_direct_file(self):
        parent = os.path.join(self.tmpdir, 'parent_album')
        child = os.path.join(parent, 'disc1')
        f_top = self._copy_media('test.flac', os.path.join('parent_album', 'top.flac'))
        self._copy_media('test.mp3', os.path.join('parent_album', 'disc1', 'inner.mp3'))

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [parent, child, f_top]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary'], {'requested': 3, 'queued': 2, 'already_loaded': 0, 'ignored': 0, 'failed': 0})
        self.assertEqual(data['results'][0]['queued'], 2)
        self.assertEqual(data['results'][1]['queued'], 1)
        self.assertEqual(data['results'][2]['status'], 'accepted')
        self.assertEqual(len(workspace().files), 2)

    def test_symlink_loop_over_http_terminates_cleanly(self):
        loop_dir = os.path.join(self.tmpdir, 'loop_dir')
        os.mkdir(loop_dir)
        f1 = self._copy_media('test.flac', os.path.join('loop_dir', 'track.flac'))
        loop_link = os.path.join(loop_dir, 'self_link')
        try:
            os.symlink(loop_dir, loop_link)
        except OSError as err:
            self.skipTest(f'Symlinks unsupported: {err}')

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [loop_dir]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary']['queued'], 1)
        self.assertIn(f1, workspace().files)

    def test_empty_and_unsupported_and_ignored_only_directories(self):
        empty_dir = os.path.join(self.tmpdir, 'empty_dir')
        os.mkdir(empty_dir)
        text_only_dir = os.path.join(self.tmpdir, 'text_only_dir')
        os.mkdir(text_only_dir)
        with open(os.path.join(text_only_dir, 'readme.txt'), 'w', encoding='utf-8') as f:
            f.write('text')
        ignored_dir = os.path.join(self.tmpdir, 'ignored_dir')
        os.mkdir(ignored_dir)
        self._copy_media('test.flac', os.path.join('ignored_dir', 'skip_only.flac'))
        self.set_config_values({'ignore_regex': r'skip_only'})

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [empty_dir, text_only_dir, ignored_dir]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary'], {'requested': 3, 'queued': 0, 'already_loaded': 0, 'ignored': 1, 'failed': 0})
        self.assertEqual(
            [r['status'] for r in data['results']], ['no_supported_files', 'no_supported_files', 'ignored']
        )

    def test_explicit_permission_denied_file_returns_403(self):
        locked_file = self._copy_media('test.flac', 'locked_http.flac')
        real_open = open

        def deny_open(path, mode='r', *args, **kwargs):
            if normpath(str(path)) == normpath(locked_file):
                raise PermissionError('denied')
            return real_open(path, mode, *args, **kwargs)

        with patch('builtins.open', side_effect=deny_open):
            status, _, raw = self._post_json('/api/v1/paths', {'paths': [locked_file]})
        data = json.loads(raw)
        self.assertEqual(status, 403)
        self.assertEqual(data['results'][0]['status'], 'permission_denied')

    def test_add_directory_respects_recursive_and_hidden_settings(self):
        album_dir = os.path.join(self.tmpdir, 'album1')
        f1 = self._copy_media('test.flac', os.path.join('album1', '01.flac'))
        f2 = self._copy_media('test.mp3', os.path.join('album1', 'sub', '02.mp3'))
        hidden = self._copy_media('test.flac', os.path.join('album1', '.hidden.flac'))
        set_hidden_attribute(hidden)
        self._copy_media('mb.jpg', os.path.join('album1', 'cover.jpg'))

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [album_dir]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary']['queued'], 2)
        self.assertIn(f1, workspace().files)
        self.assertIn(f2, workspace().files)
        self.assertNotIn(hidden, workspace().files)

        self.set_config_values({'recursively_add_files': False})
        album_dir2 = os.path.join(self.tmpdir, 'album2')
        f3 = self._copy_media('test.flac', os.path.join('album2', '01.flac'))
        f4 = self._copy_media('test.mp3', os.path.join('album2', 'sub', '02.mp3'))
        status2, _, raw2 = self._post_json('/api/v1/paths', {'paths': [album_dir2]})
        data2 = json.loads(raw2)
        self.assertEqual(status2, 202)
        self.assertEqual(data2['summary']['queued'], 1)
        self.assertIn(f3, workspace().files)
        self.assertNotIn(f4, workspace().files)

    def test_add_multiple_directories_and_mixed_batch(self):
        dir1 = os.path.join(self.tmpdir, 'dir1')
        dir2 = os.path.join(self.tmpdir, 'dir2')
        f1 = self._copy_media('test.flac', os.path.join('dir1', 'a.flac'))
        f2 = self._copy_media('test.mp3', os.path.join('dir2', 'b.mp3'))
        f3 = self._copy_media('test.ogg', 'standalone.ogg')
        missing = os.path.join(self.tmpdir, 'missing.flac')

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [dir1, dir2, f3, missing]})
        data = json.loads(raw)
        self.assertEqual(status, 207)
        self.assertEqual(data['status'], 'partial')
        self.assertEqual(data['summary']['queued'], 3)
        self.assertEqual(data['summary']['failed'], 1)
        self.assertEqual(set(workspace().files.keys()), {f1, f2, f3})

    def test_large_batch_of_files(self):
        large_dir = os.path.join(self.tmpdir, 'large_album')
        for i in range(200):
            self._copy_media('test.flac', os.path.join('large_album', f'track_{i:03d}.flac'))

        status, _, raw = self._post_json('/api/v1/paths', {'paths': [large_dir]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary']['queued'], 200)
        self.assertEqual(len(workspace().files), 200)

    def test_runs_add_files_on_main_thread(self):
        f1 = self._copy_media('test.flac', 'thread_check.flac')
        caller_threads = []
        orig_add_files = self.tagger.add_files

        def spy_add_files(filenames, target=None):
            caller_threads.append(QtCore.QThread.currentThread())
            return orig_add_files(filenames, target=target)

        self.tagger.add_files = spy_add_files
        status, _, _ = self._post_json('/api/v1/paths', {'paths': [f1]})
        self.assertEqual(status, 202)
        self.assertEqual(caller_threads, [QtCore.QCoreApplication.instance().thread()])

    def test_unsupported_missing_and_invalid_requests(self):
        txt = self._copy_media('test.ini', 'readme.ini')
        status, _, raw = self._post_json('/api/v1/paths', {'paths': [txt]})
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(raw)['results'][0]['status'], 'unsupported')

        status_missing, _, _ = self._post_json('/api/v1/paths', {'paths': [os.path.join(self.tmpdir, 'nope.flac')]})
        self.assertEqual(status_missing, 404)

        status_relative, _, raw_rel = self._post_json('/api/v1/paths', {'paths': ['relative/album']})
        self.assertEqual(status_relative, 400)
        self.assertEqual(json.loads(raw_rel)['results'][0]['status'], 'invalid_path')

        status_missing_field, _, _ = self._post_json('/api/v1/paths', {})
        self.assertEqual(status_missing_field, 400)

        status_empty, _, _ = self._post_json('/api/v1/paths', {'paths': []})
        self.assertEqual(status_empty, 400)

        status_bad_json, _, _ = self._post_json('/api/v1/paths', raw_body=b'{not-json')
        self.assertEqual(status_bad_json, 400)

        status_bad_type, _, _ = self._post_json('/api/v1/paths', {'paths': [123]})
        self.assertEqual(status_bad_type, 400)

        too_many = [f'/music/{i}.flac' for i in range(browser_api.MAX_PATHS_PER_REQUEST + 1)]
        status_too_many, _, _ = self._post_json('/api/v1/paths', {'paths': too_many})
        self.assertEqual(status_too_many, 413)

    def test_directory_scan_permission_error_returns_403(self):
        album_dir = os.path.join(self.tmpdir, 'locked_dir')
        os.mkdir(album_dir)
        with patch('picard.browser.api.os.scandir', side_effect=PermissionError('denied')):
            status, _, raw = self._post_json('/api/v1/paths', {'paths': [album_dir]})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)['results'][0]['status'], 'permission_denied')

    def test_protocol_and_security_headers(self):
        f1 = self._copy_media('test.flac', 'sec.flac')

        status, _, _ = self._post_json(
            '/api/v1/paths',
            {'paths': [f1]},
            headers={'Content-Type': 'text/plain'},
        )
        self.assertEqual(status, 415)

        status_big, _, _ = self._post_json(
            '/api/v1/paths',
            raw_body=b'{}',
            headers={'Content-Length': str(browser_api.MAX_REQUEST_BODY_BYTES + 1)},
        )
        self.assertEqual(status_big, 413)

        for origin in ('https://evil.example', 'https://musicbrainz.org'):
            status_origin, resp_headers, _ = self._post_json(
                '/api/v1/paths',
                {'paths': [f1]},
                headers={'Origin': origin},
            )
            self.assertEqual(status_origin, 403)
            self.assertNotIn('Access-Control-Allow-Origin', resp_headers)

        status_opt, _, _ = self._run_http_with_qt_pump(
            f'{self.base_url}/api/v1/paths',
            method='OPTIONS',
            headers={'Origin': 'https://musicbrainz.org'},
        )
        self.assertEqual(status_opt, 403)

        status_get, get_headers, _ = self._run_http_with_qt_pump(f'{self.base_url}/api/v1/paths', method='GET')
        self.assertEqual(status_get, 405)
        self.assertEqual(get_headers.get('Allow'), 'POST')

        status_put, _, _ = self._run_http_with_qt_pump(f'{self.base_url}/api/v1/paths', method='PUT')
        self.assertEqual(status_put, 501)

        status_host, _, _ = self._post_json(
            '/api/v1/paths',
            {'paths': [f1]},
            headers={'Host': 'evil.example:8000'},
        )
        self.assertEqual(status_host, 403)

        status_proxy, _, _ = self._post_json(
            '/api/v1/paths',
            {'paths': [f1]},
            headers={'X-Forwarded-For': '192.168.1.99'},
        )
        self.assertEqual(status_proxy, 401)

    def test_token_authentication_over_http(self):
        f1 = self._copy_media('test.flac', 'auth.flac')
        self.set_config_values({'browser_integration_api_token': 'my-secret-token'})

        status_no_auth, headers_no_auth, _ = self._post_json('/api/v1/paths', {'paths': [f1]})
        self.assertEqual(status_no_auth, 401)
        self.assertEqual(headers_no_auth.get('WWW-Authenticate'), 'Bearer')

        status_wrong, _, _ = self._post_json(
            '/api/v1/paths',
            {'paths': [f1]},
            headers={'Authorization': 'Bearer wrong'},
        )
        self.assertEqual(status_wrong, 401)

        status_ok, _, _ = self._post_json(
            '/api/v1/paths',
            {'paths': [f1]},
            headers={'Authorization': 'Bearer my-secret-token'},
        )
        self.assertEqual(status_ok, 202)
        self.assertIn(f1, workspace().files)

        status_api_key, _, raw_api_key = self._post_json(
            '/api/v1/paths',
            {'paths': [f1]},
            headers={'X-Api-Key': 'my-secret-token'},
        )
        self.assertEqual(status_api_key, 202)
        self.assertEqual(json.loads(raw_api_key)['summary']['already_loaded'], 1)

    def test_ignore_regex_and_bring_to_front_behavior(self):
        self.set_config_values({'ignore_regex': r'skip_me'})
        skipped = self._copy_media('test.flac', 'skip_me.flac')
        kept = self._copy_media('test.flac', 'keep_me.flac')

        with patch('picard.browser.api.view_presentation') as mock_vp:
            status, _, raw = self._post_json('/api/v1/paths', {'paths': [skipped, kept]})
        data = json.loads(raw)
        self.assertEqual(status, 202)
        self.assertEqual(data['summary']['ignored'], 1)
        self.assertEqual(data['summary']['queued'], 1)
        self.assertNotIn(skipped, workspace().files)
        self.assertIn(kept, workspace().files)
        mock_vp.return_value.bring_to_front.assert_not_called()

        with patch('picard.browser.api.view_presentation') as mock_vp:
            status2, _, _ = self._post_json(
                '/api/v1/paths',
                {'paths': [kept], 'bring_to_front': True},
            )
        self.assertEqual(status2, 202)
        mock_vp.return_value.bring_to_front.assert_called_once_with()

    def test_existing_browser_integration_routes_unchanged(self):
        status_root, headers_root, body_root = self._run_http_with_qt_pump(f'{self.base_url}/')
        self.assertEqual(status_root, 200)
        self.assertTrue(headers_root['Content-Type'].startswith('text/plain'))
        self.assertIn(b'MusicBrainz-Picard/', body_root)

        mbid = '60dbf818-3058-41b9-bb53-25dbdb9d9bad'
        status_album, _, body_album = self._run_http_with_qt_pump(
            f'{self.base_url}/openalbum?id={mbid}',
            headers={'Origin': 'https://musicbrainz.org'},
        )
        self.assertEqual(status_album, 200)
        self.assertIn(mbid.encode(), body_album)
        self.tagger.load_mbid.assert_called_once_with('album', mbid)

    def test_stopping_tagger_returns_503(self):
        f1 = self._copy_media('test.flac', 'stopping.flac')
        self.tagger.stopping = True
        status, _, _ = self._post_json('/api/v1/paths', {'paths': [f1]})
        self.assertEqual(status, 503)

    def test_dispatch_timeout_does_not_execute_later_on_main_thread(self):
        f1 = self._copy_media('test.flac', 'late.flac')
        real_add_files = self.tagger.add_files
        add_files_spy = MagicMock(side_effect=real_add_files)
        self.tagger.add_files = add_files_spy

        captured = {}
        done = threading.Event()

        def worker():
            try:
                browser_api.dispatch_add_files(self.tagger, [f1], timeout=0.05)
            except BaseException as err:
                captured['error'] = err
            finally:
                done.set()

        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=2.0)
        self.assertTrue(done.is_set())
        self.assertIsInstance(captured.get('error'), browser_api.ApiRequestError)
        self.assertEqual(captured['error'].status_code, 503)
        self.assertEqual(captured['error'].error_code, 'timeout')

        app = QtCore.QCoreApplication.instance()
        for _ in range(10):
            app.processEvents()
        add_files_spy.assert_not_called()
        self.assertEqual(len(workspace().files), 0)


class RequestHandlerDirectApiTest(PicardTestCase):
    def _make_post_handler(self, headers, body_bytes, client_address=('127.0.0.1', 12345)):
        handler = RequestHandler.__new__(RequestHandler)
        handler.server_version = 'Test'
        handler.sys_version = ''
        handler.path = '/api/v1/paths'
        handler.headers = headers
        handler.rfile = BytesIO(body_bytes)
        handler.wfile = BytesIO()
        handler.requestline = 'POST /api/v1/paths HTTP/1.1'
        handler.command = 'POST'
        handler.request_version = 'HTTP/1.1'
        handler.responses = {}
        handler.client_address = client_address
        return handler

    def test_missing_content_length_returns_411(self):
        self.set_config_values({'browser_integration_api_token': ''})
        handler = self._make_post_handler({'Content-Type': 'application/json', 'Host': '127.0.0.1:8000'}, b'{}')
        handler.do_POST()
        self.assertIn(b'411', handler.wfile.getvalue())

    @subtest_cases('bad_length', ['+2', '1_0', '-1', 'abc', '10px'])
    def test_invalid_content_length_returns_400(self, bad_length):
        self.set_config_values({'browser_integration_api_token': ''})
        handler = self._make_post_handler(
            {'Content-Type': 'application/json', 'Content-Length': bad_length, 'Host': '127.0.0.1:8000'},
            b'{}',
        )
        handler.do_POST()
        self.assertIn(b'400', handler.wfile.getvalue())

    @subtest_cases(
        'extra_headers',
        [
            {'Transfer-Encoding': 'chunked'},
            {'Transfer-Encoding': 'chunked', 'Content-Length': '2'},
        ],
    )
    def test_transfer_encoding_returns_501(self, extra_headers):
        self.set_config_values({'browser_integration_api_token': ''})
        headers = {'Content-Type': 'application/json', 'Host': '127.0.0.1:8000'}
        headers.update(extra_headers)
        handler = self._make_post_handler(headers, b'{}')
        handler.do_POST()
        self.assertIn(b'501', handler.wfile.getvalue())

    def test_missing_host_returns_400(self):
        self.set_config_values({'browser_integration_api_token': 'secret'})
        handler = self._make_post_handler(
            {'Content-Type': 'application/json', 'Content-Length': '2', 'Authorization': 'Bearer secret'},
            b'{}',
        )
        handler.do_POST()
        self.assertIn(b'400', handler.wfile.getvalue())

    def test_excessive_content_length_returns_413(self):
        self.set_config_values({'browser_integration_api_token': ''})
        handler = self._make_post_handler(
            {
                'Content-Type': 'application/json',
                'Content-Length': str(browser_api.MAX_REQUEST_BODY_BYTES + 1),
                'Host': '127.0.0.1:8000',
            },
            b'',
        )
        handler.do_POST()
        self.assertIn(b'413', handler.wfile.getvalue())

    def test_non_loopback_client_requires_token_and_accepts_valid_key(self):
        self.set_config_values({'browser_integration_api_token': ''})
        handler = self._make_post_handler(
            {'Content-Type': 'application/json', 'Content-Length': '2', 'Host': 'picard:8000'},
            b'{}',
            client_address=('192.168.1.50', 12345),
        )
        handler.do_POST()
        response = handler.wfile.getvalue()
        self.assertIn(b'401', response)
        self.assertIn(b'WWW-Authenticate: Bearer', response)

        self.set_config_values({'browser_integration_api_token': 'remote-secret'})
        tmpdir = normpath(self.mktmpdir())
        audio_path = normpath(os.path.join(tmpdir, 'track.flac'))
        shutil.copy(get_test_data_path('test.flac'), audio_path)
        body = json.dumps({'paths': [audio_path]}).encode('utf-8')

        self.set_config_values(
            {
                'recursively_add_files': True,
                'ignore_hidden_files': True,
            }
        )
        self.patch_tagger_instance('picard.browser.api')
        self.tagger.stopping = False
        with patch('picard.browser.api.dispatch_add_files', return_value=OpenedFiles(opened=[File(audio_path)])):
            handler_ok = self._make_post_handler(
                {
                    'Content-Type': 'application/json',
                    'Content-Length': str(len(body)),
                    'Host': 'picard:8000',
                    'X-Api-Key': 'remote-secret',
                },
                body,
                client_address=('192.168.1.50', 12345),
            )
            handler_ok.do_POST()
        self.assertIn(b'202', handler_ok.wfile.getvalue())


class BrowserIntegrationWarningTest(PicardTestCase):
    def test_non_localhost_without_token_logs_warning(self):
        self.set_config_values(
            {
                'browser_integration_localhost_only': False,
                'browser_integration_api_token': '',
            }
        )
        integration = BrowserIntegration()
        fake_server = MagicMock()
        fake_server.server_address = ('0.0.0.0', 8000)
        with (
            patch('picard.browser.server.create_listening_server', return_value=fake_server),
            patch('picard.browser.server.threading.Thread'),
            self.assertLogs('main', level='WARNING') as cm,
        ):
            integration.start()
        self.assertIn('without an API token', '\n'.join(cm.output))
        integration.server = None
