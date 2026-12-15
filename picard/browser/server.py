# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2006-2007, 2011 Lukáš Lalinský
# Copyright (C) 2011-2013 Michael Wiencek
# Copyright (C) 2012 Chad Wilson
# Copyright (C) 2012-2013, 2018, 2021-2022, 2024-2026 Philipp Wolfer
# Copyright (C) 2013, 2018, 2020-2021, 2024-2026 Laurent Monin
# Copyright (C) 2016 Suhas
# Copyright (C) 2016-2017 Sambhav Kothari
# Copyright (C) 2018 Vishal Choudhary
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


from http.server import (
    BaseHTTPRequestHandler,
    ThreadingHTTPServer,
)
from itertools import chain
import json
import re
import threading
from urllib.parse import (
    parse_qs,
    urlparse,
)

from PyQt6 import QtCore

from picard import (
    PICARD_APP_NAME,
    PICARD_ORG_NAME,
    PICARD_VERSION_STR,
    log,
    tagger_instance,
)
from picard.browser import (
    addrelease,
    api as browser_api,
    auth_responses,
)
from picard.browser.ports import (
    create_listening_server,
    port_range,
)
from picard.config import get_config
from picard.const import BROWSER_INTEGRATION_LOCALIP
from picard.debug_opts import DebugOpt
from picard.oauth_redirect import receive_login_redirect
from picard.util import mbid_validate
from picard.util.thread import to_main


SERVER_VERSION = '%s-%s/%s' % (PICARD_ORG_NAME, PICARD_APP_NAME, PICARD_VERSION_STR)
RE_VALID_ORIGINS = re.compile(r'^(?:[^\.]+\.)*musicbrainz\.org$')
LOG_PREFIX = "Browser Integration"


def _is_valid_origin(origin):
    try:
        url = urlparse(origin)
    except ValueError:
        return False
    hostname = url.hostname
    if not hostname:
        return False
    if RE_VALID_ORIGINS.match(hostname):
        return True
    config = get_config()
    return config.setting['server_host'] == hostname


class BrowserIntegration(QtCore.QObject):
    listen_port_changed = QtCore.pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = None

    @property
    def host_address(self):
        if not self.server:
            return ''
        return self.server.server_address[0]

    @property
    def port(self):
        if not self.server:
            return 0
        return self.server.server_address[1]

    @property
    def is_running(self):
        return self.server is not None

    def start(self):
        if self.server:
            self.stop()

        config = get_config()

        LISTEN_ALL = '0.0.0.0'

        if config.setting["browser_integration_localhost_only"]:
            host_address = BROWSER_INTEGRATION_LOCALIP
        else:
            host_address = LISTEN_ALL

        try:
            self.server = create_listening_server(ThreadingHTTPServer, host_address, RequestHandler)
            if self.server:
                port = self.port
                log.info("%s: Starting, listening on address %s and port %d", LOG_PREFIX, host_address, port)
                if (
                    not config.setting["browser_integration_localhost_only"]
                    and not (config.setting["browser_integration_api_token"] or "").strip()
                ):
                    log.warning(
                        "%s: Listening on all interfaces without an API token; "
                        "non-loopback automation API requests will be rejected",
                        LOG_PREFIX,
                    )
                self.listen_port_changed.emit(port)
                threading.Thread(target=self.server.serve_forever).start()
            else:
                log.error(
                    "%s: Failed to find an available port in range %s-%s on address %s",
                    LOG_PREFIX,
                    *port_range(),
                    host_address,
                )
                self.stop()
        except Exception:
            log.error("%s: Failed to start listening on %s", LOG_PREFIX, host_address, exc_info=True)

    def stop(self):
        if self.server:
            try:
                log.info("%s: Stopping", LOG_PREFIX)
                self.server.shutdown()
                self.server.server_close()
                self.server = None
                self.listen_port_changed.emit(self.port)
            except Exception:
                log.error("%s: Failed to stop", LOG_PREFIX, exc_info=True)
        else:
            log.debug("%s: inactive, no need to stop", LOG_PREFIX)


# From https://github.com/python/cpython/blob/f474264b1e3cd225b45cf2c0a91226d2a9d3ee9b/Lib/http/server.py#L570C1-L573C43
# https://en.wikipedia.org/wiki/List_of_Unicode_characters#Control_codes
CONTROL_CHAR_TABLE = str.maketrans({c: rf'\x{c:02x}' for c in chain(range(0x20), range(0x7F, 0xA0))})
CONTROL_CHAR_TABLE[ord('\\')] = r'\\'


def safe_message(message):
    return message.translate(CONTROL_CHAR_TABLE)


class RequestHandler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        parsed_path = urlparse(self.path).path
        if parsed_path == browser_api.API_V1_PREFIX or parsed_path.startswith(browser_api.API_V1_PREFIX + '/'):
            self._json_response(
                403,
                {'error': 'forbidden', 'message': 'Cross-origin requests are not allowed for this endpoint.'},
            )
            return

        origin = self.headers.get('origin')
        if _is_valid_origin(origin):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', clean_header(origin))
            self.send_header('Access-Control-Allow-Methods', 'GET')
            self.send_header('Access-Control-Allow-Credentials', 'false')
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Access-Control-Max-Age', '3600')
            self.send_header('Vary', 'Origin')
        else:
            log.warning('%s: Invalid CORS origin', self.path)
            self.send_response(401)
        self.end_headers()

    def _authorize_api(self) -> bool:
        config = get_config()
        configured_token = config.setting['browser_integration_api_token']
        auth_error = browser_api.authorize_api_request(self.client_address, self.headers, configured_token)
        if auth_error is not None:
            status_code, error_code, message = auth_error
            extra_headers = {'WWW-Authenticate': 'Bearer'} if status_code == 401 else None
            self._json_response(status_code, {'error': error_code, 'message': message}, extra_headers=extra_headers)
            return False
        return True

    def do_GET(self):
        parsed_path = urlparse(self.path).path
        if parsed_path == browser_api.API_V1_PREFIX or parsed_path.startswith(browser_api.API_V1_PREFIX + '/'):
            if not self._authorize_api():
                return
            if parsed_path == browser_api.API_V1_PATHS_ENDPOINT:
                self._json_response(
                    405,
                    {'error': 'method_not_allowed', 'message': 'Use POST for this endpoint.'},
                    extra_headers={'Allow': 'POST'},
                )
            else:
                self._json_response(404, {'error': 'not_found', 'message': 'Unknown API endpoint.'})
            return

        # if origin is set, but invalid, this is a CORS request that must not be served
        origin = self.headers.get('origin')
        if origin and not _is_valid_origin(origin):
            log.warning('%s: Invalid CORS origin', self.path)
            self.send_response(401)
            self.end_headers()
            return

        try:
            self._handle_get()
        except Exception:
            log.error('%s: failed handling request', LOG_PREFIX, exc_info=True)
            self._response(500, 'Unexpected request error')

    def do_POST(self):
        parsed_path = urlparse(self.path).path
        if parsed_path == browser_api.API_V1_PATHS_ENDPOINT:
            try:
                browser_api.handle_post_paths(self)
            except Exception:
                log.error('%s: failed handling API request', LOG_PREFIX, exc_info=True)
                self._json_response(500, {'error': 'internal_error', 'message': 'Unexpected request error.'})
            return

        if parsed_path == browser_api.API_V1_PREFIX or parsed_path.startswith(browser_api.API_V1_PREFIX + '/'):
            if not self._authorize_api():
                return
            self._json_response(404, {'error': 'not_found', 'message': 'Unknown API endpoint.'})
            return

        if parsed_path in {'/', '/openalbum', '/opennat', '/add', '/auth', '/favicon.ico'}:
            self._response(405, 'Method not allowed.', extra_headers={'Allow': 'GET, OPTIONS'})
            return

        self._response(404, 'Unknown action.')

    def _log(self, log_func, fmt, args):
        log_func(
            "%s: %s %s",
            LOG_PREFIX,
            self.address_string(),
            safe_message(fmt % args),
        )

    def log_error(self, format, *args):
        self._log(log.error, format, args)

    def log_message(self, format, *args):
        # The access log emits the full request line, including the query
        # string. For the /auth OAuth callback that query carries the raw
        # authorization code and state, so this is gated behind an explicit,
        # dev-facing debug option and stays silent on a normal --debug run.
        if DebugOpt.BROWSER.enabled:
            self._log(log.info, format, args)

    def _handle_get(self):
        parsed = urlparse(self.path)
        args = parse_qs(parsed.query)
        action = parsed.path

        if action == '/':
            self._response(200, SERVER_VERSION)
        elif action == '/openalbum':
            self._load_mbid('album', args)
        elif action == '/opennat':
            self._load_mbid('nat', args)
        elif action == '/add' and addrelease.is_available():
            self._add_release(args)
        elif action == '/auth':
            self._auth(parsed.query)
        elif action == '/favicon.ico':
            self._response(200, auth_responses.logo_svg(), 'image/svg+xml')
        else:
            self._response(404, 'Unknown action.')

    def _load_mbid(self, type, args):
        if 'id' in args and args['id']:
            mbid = args['id'][0]
            if not mbid_validate(mbid):
                self._response(400, '"id" is not a valid MBID.')
            else:
                tagger = tagger_instance()
                to_main(tagger.load_mbid, type, mbid)
                self._response(200, 'MBID "%s" loaded' % mbid)
        else:
            self._response(400, 'Missing parameter "id".')

    def _add_release(self, args):
        if 'token' in args and args['token']:
            try:
                content = addrelease.serve_form(args['token'][0])
                self._response(200, content, 'text/html')
            except addrelease.NotFoundError as err:
                self._response(404, str(err))
            except addrelease.InvalidTokenError:
                self._response(400, 'Invalid token')
        else:
            self._response(400, 'Missing parameter "token".')

    def _auth(self, query):
        # The redirect of the browser at the end of a login (see picard.oauth_redirect).
        status, page = receive_login_redirect(query)
        self._response(status, page, 'text/html')

    def _response(self, code, content='', content_type='text/plain', extra_headers=None):
        self.server_version = SERVER_VERSION
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'max-age=0')
        origin = self.headers.get('origin')
        if _is_valid_origin(origin):
            self.send_header('Access-Control-Allow-Origin', clean_header(origin))
            self.send_header('Vary', 'Origin')
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, clean_header(str(value)))
        self.end_headers()
        self.wfile.write(content.encode())

    def _json_response(self, code, payload, extra_headers=None):
        self.server_version = SERVER_VERSION
        body = json.dumps(payload).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, clean_header(str(value)))
        self.end_headers()
        self.wfile.write(body)


def clean_header(header):
    return re.sub("[\r\n:]", "", header)
