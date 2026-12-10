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

"""HTTP automation API exposed on the browser-integration server."""

from collections.abc import (
    Callable,
    Mapping,
)
from dataclasses import (
    dataclass,
    field,
)
import hmac
import ipaddress
import json
import os
from pathlib import Path
import stat
import threading
import time
from typing import Any
from urllib.parse import urlparse

from PyQt6 import QtCore

from picard import (
    log,
    tagger_instance,
)
from picard.config import get_config
from picard.i18n import N_
from picard.notification import notifier
from picard.util import (
    normpath,
    resolve_fs_path,
    scan_paths_recursive,
)
from picard.util.thread import to_main
from picard.view_presentation import view_presentation
from picard.workspace import OpenedFiles


API_V1_PREFIX = '/api/v1'
API_V1_PATHS_ENDPOINT = '/api/v1/paths'

MAX_REQUEST_BODY_BYTES = 1_048_576
MAX_PATHS_PER_REQUEST = 1000
MAX_DISCOVERED_FILES = 10_000
MAIN_THREAD_TIMEOUT_SECONDS = 30.0

_PROXY_FORWARDING_HEADERS = {'forwarded', 'x-forwarded-for', 'x-real-ip'}
_LOOPBACK_HOSTS = {'localhost', '127.0.0.1', '::1'}
_SINGLETON_SECURITY_HEADERS = {
    'host',
    'content-length',
    'content-type',
    'transfer-encoding',
    'authorization',
    'x-api-key',
    'origin',
}


class ApiRequestError(Exception):
    """Error raised when validating or dispatching an automation API request."""

    def __init__(self, status_code: int, error_code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message


@dataclass
class PathsRequest:
    """Validated payload for ``POST /api/v1/paths``."""

    paths: list[str]
    bring_to_front: bool = False


@dataclass
class PreparedPathEntry:
    """Result of filesystem pre-validation and scanning for one input path."""

    raw_path: str
    kind: str = ''
    resolved_path: str = ''
    discovered_files: list[str] = field(default_factory=list)
    error_status: str | None = None
    error_message: str | None = None


def _get_header(headers: Mapping[str, Any], name: str) -> str | None:
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return None


def _has_duplicate_headers(headers: Mapping[str, Any], names: set[str]) -> bool:
    seen: set[str] = set()
    for key in headers.keys():
        lowered = key.lower()
        if lowered in names:
            if lowered in seen:
                return True
            seen.add(lowered)
    return False


def is_loopback_address(host: str) -> bool:
    """Return True if ``host`` is a loopback IP address."""
    if not host:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_loopback


def has_proxy_forwarding_headers(headers: Mapping[str, Any]) -> bool:
    """Return True if standard reverse-proxy forwarding headers are present."""
    return any(key.lower() in _PROXY_FORWARDING_HEADERS for key in headers.keys())


def _parse_host_header(host_header: str | None) -> tuple[str, int | None] | None:
    if host_header is None:
        return None
    stripped = host_header.strip()
    if not stripped or any(ch.isspace() for ch in stripped):
        return None
    try:
        parsed = urlparse(f'//{stripped}')
        port = parsed.port
    except ValueError:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    if parsed.username or parsed.password or not parsed.hostname:
        return None
    if parsed.path or parsed.params or parsed.query or parsed.fragment:
        return None
    return parsed.hostname.lower(), port


def is_valid_loopback_host_header(host_header: str | None) -> bool:
    """Validate that ``Host`` names a loopback address."""
    parsed = _parse_host_header(host_header)
    if parsed is None:
        return False
    hostname, _port = parsed
    return hostname in _LOOPBACK_HOSTS or is_loopback_address(hostname)


def extract_auth_token(headers: Mapping[str, Any]) -> str | None:
    """Extract a bearer or API key token from request headers."""
    auth_header = _get_header(headers, 'authorization')
    if auth_header:
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == 'bearer':
            token = parts[1].strip()
            return token or None
        return None
    api_key = _get_header(headers, 'x-api-key')
    if api_key:
        token = api_key.strip()
        return token or None
    return None


def authorize_api_request(
    client_address: tuple[Any, ...] | None,
    headers: Mapping[str, Any],
    configured_token: str,
) -> tuple[int, str, str] | None:
    """Check Origin, Host, loopback locality, and token authentication."""
    if _has_duplicate_headers(headers, _SINGLETON_SECURITY_HEADERS):
        return (400, 'invalid_headers', 'Duplicate security-sensitive headers are not allowed.')

    if _get_header(headers, 'origin') is not None:
        return (403, 'forbidden', 'Cross-origin requests are not allowed for this endpoint.')

    host_header = _get_header(headers, 'host')
    if _parse_host_header(host_header) is None:
        return (400, 'invalid_host', 'Missing or invalid Host header.')

    token = (configured_token or '').strip()
    client_ip = str(client_address[0]) if client_address else ''
    is_local = is_loopback_address(client_ip) and not has_proxy_forwarding_headers(headers)

    if token:
        provided = extract_auth_token(headers)
        if not provided or not hmac.compare_digest(provided.encode('utf-8'), token.encode('utf-8')):
            return (401, 'unauthorized', 'Authentication required.')
        return None

    if not is_local:
        return (
            401,
            'unauthorized',
            'API authentication token must be configured for non-loopback requests.',
        )

    if not is_valid_loopback_host_header(host_header):
        return (403, 'forbidden', 'Invalid Host header for loopback request.')

    return None


def _is_json_content_type(headers: Mapping[str, Any]) -> bool:
    content_type = _get_header(headers, 'content-type')
    if not content_type:
        return False
    media_type = content_type.split(';', 1)[0].strip().lower()
    return media_type == 'application/json'


def parse_paths_request(body_bytes: bytes) -> PathsRequest:
    """Decode and validate the JSON payload for ``POST /api/v1/paths``."""
    try:
        payload = json.loads(body_bytes.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise ApiRequestError(400, 'invalid_json', 'Request body must be valid UTF-8 JSON.') from err

    if not isinstance(payload, dict):
        raise ApiRequestError(400, 'invalid_request', 'Request body must be a JSON object.')

    if 'paths' not in payload:
        raise ApiRequestError(400, 'missing_paths', 'Missing required field "paths".')

    paths = payload['paths']
    if not isinstance(paths, list) or not paths:
        raise ApiRequestError(400, 'invalid_paths', 'Field "paths" must be a non-empty list of path strings.')

    if len(paths) > MAX_PATHS_PER_REQUEST:
        raise ApiRequestError(
            413,
            'too_many_paths',
            f'At most {MAX_PATHS_PER_REQUEST} paths may be submitted per request.',
        )

    for index, item in enumerate(paths):
        if not isinstance(item, str):
            raise ApiRequestError(400, 'invalid_path_type', f'paths[{index}] must be a string.')

    bring_to_front = payload.get('bring_to_front', False)
    if not isinstance(bring_to_front, bool):
        raise ApiRequestError(400, 'invalid_field', 'Field "bring_to_front" must be a boolean.')

    return PathsRequest(paths=paths, bring_to_front=bring_to_front)


def _is_valid_input_path(raw_path: str) -> bool:
    if not raw_path or not raw_path.strip() or '\x00' in raw_path:
        return False
    try:
        return Path(raw_path).is_absolute()
    except (OSError, ValueError):
        return False


def _error_entry_from_exception(
    raw_path: str,
    err: BaseException,
    kind: str = '',
    generic_message: str = 'Path is not accessible.',
) -> PreparedPathEntry:
    if isinstance(err, (FileNotFoundError, NotADirectoryError)):
        return PreparedPathEntry(
            raw_path=raw_path,
            kind=kind,
            error_status='not_found',
            error_message='Path does not exist.',
        )
    if isinstance(err, PermissionError):
        return PreparedPathEntry(
            raw_path=raw_path,
            kind=kind,
            error_status='permission_denied',
            error_message='Permission denied.',
        )
    return PreparedPathEntry(
        raw_path=raw_path,
        kind=kind,
        error_status='error',
        error_message=generic_message,
    )


def prepare_paths(
    raw_paths: list[str],
    recursive: bool,
    ignore_hidden: bool,
    stopping_check: Callable[[], bool] | None = None,
    max_discovered_files: int = MAX_DISCOVERED_FILES,
) -> tuple[list[PreparedPathEntry], list[str]]:
    """Pre-validate submitted paths and expand directories off the GUI thread."""
    entries: list[PreparedPathEntry] = []
    candidates: list[str] = []
    seen_candidates: set[str] = set()

    for raw_path in raw_paths:
        if stopping_check is not None and stopping_check():
            raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')

        if not _is_valid_input_path(raw_path):
            entries.append(
                PreparedPathEntry(
                    raw_path=raw_path,
                    error_status='invalid_path',
                    error_message='Path must be a non-empty absolute path.',
                )
            )
            continue

        try:
            resolved = normpath(resolve_fs_path(raw_path))
            st = os.stat(resolved)
        except (FileNotFoundError, NotADirectoryError, PermissionError, OSError, ValueError) as err:
            entries.append(_error_entry_from_exception(raw_path, err))
            continue

        if stat.S_ISDIR(st.st_mode):
            try:
                with os.scandir(resolved):
                    pass
            except (PermissionError, OSError) as err:
                entries.append(
                    _error_entry_from_exception(
                        raw_path,
                        err,
                        kind='directory',
                        generic_message='Directory is not accessible.',
                    )
                )
                continue

            discovered: list[str] = []
            for file_path in scan_paths_recursive([resolved], recursive, ignore_hidden):
                if stopping_check is not None and stopping_check():
                    raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')
                normalized_file = normpath(file_path)
                discovered.append(normalized_file)
                if normalized_file not in seen_candidates:
                    seen_candidates.add(normalized_file)
                    if len(seen_candidates) > max_discovered_files:
                        raise ApiRequestError(
                            413,
                            'too_many_files',
                            f'Batch exceeds maximum of {max_discovered_files} discovered files.',
                        )
                    candidates.append(normalized_file)
            discovered = list(dict.fromkeys(discovered))
            entries.append(
                PreparedPathEntry(
                    raw_path=raw_path,
                    kind='directory',
                    resolved_path=resolved,
                    discovered_files=discovered,
                )
            )
        elif stat.S_ISREG(st.st_mode):
            try:
                with open(resolved, 'rb'):
                    pass
            except (PermissionError, FileNotFoundError, OSError) as err:
                entries.append(
                    _error_entry_from_exception(
                        raw_path,
                        err,
                        kind='file',
                        generic_message='File is not accessible.',
                    )
                )
                continue

            if resolved not in seen_candidates:
                seen_candidates.add(resolved)
                if len(seen_candidates) > max_discovered_files:
                    raise ApiRequestError(
                        413,
                        'too_many_files',
                        f'Batch exceeds maximum of {max_discovered_files} discovered files.',
                    )
                candidates.append(resolved)
            entries.append(
                PreparedPathEntry(
                    raw_path=raw_path,
                    kind='file',
                    resolved_path=resolved,
                    discovered_files=[resolved],
                )
            )
        else:
            entries.append(
                PreparedPathEntry(
                    raw_path=raw_path,
                    error_status='unsupported',
                    error_message='Path is not a regular file or directory.',
                )
            )

    return entries, candidates


def dispatch_add_files(
    tagger,
    candidate_files: list[str],
    bring_to_front: bool = False,
    timeout: float = MAIN_THREAD_TIMEOUT_SECONDS,
) -> OpenedFiles:
    """Execute ``tagger.add_files`` on the Qt main thread and wait for scheduling."""
    if not candidate_files:
        return OpenedFiles()

    if getattr(tagger, 'stopping', False) or QtCore.QCoreApplication.instance() is None:
        raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')

    done = threading.Event()
    state_lock = threading.Lock()
    state = 'pending'
    result_holder: dict[str, Any] = {}

    def _run_on_main():
        nonlocal state
        with state_lock:
            if state != 'pending':
                return
            state = 'running'
        try:
            if getattr(tagger, 'stopping', False):
                result_holder['stopping'] = True
                return
            opened = tagger.add_files(candidate_files)
            if opened.opened:
                notifier().status_message(
                    N_("Adding %(count)d file(s) …"),
                    {'count': len(opened.opened)},
                )
            if bring_to_front and (opened.opened or opened.already_loaded):
                view_presentation().bring_to_front()
            result_holder['opened'] = opened
        except BaseException as err:
            result_holder['error'] = err
        finally:
            with state_lock:
                state = 'completed'
            done.set()

    to_main(_run_on_main)

    deadline = time.monotonic() + timeout
    while not done.wait(0.1):
        stopping = bool(getattr(tagger, 'stopping', False))
        timed_out = time.monotonic() >= deadline
        if not stopping and not timed_out:
            continue
        with state_lock:
            if state == 'pending':
                state = 'aborted'
                if stopping:
                    raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')
                raise ApiRequestError(503, 'timeout', 'Timed out waiting for application main thread.')
        if stopping:
            raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')
        if timed_out:
            raise ApiRequestError(503, 'timeout', 'Timed out waiting for application main thread.')

    if result_holder.get('stopping'):
        raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')
    if 'error' in result_holder:
        raise result_holder['error']
    return result_holder['opened']


def build_paths_response(entries: list[PreparedPathEntry], opened: OpenedFiles) -> tuple[int, dict[str, Any]]:
    """Build HTTP status code and JSON body from prepared entries and ``OpenedFiles``."""
    opened_set = {f.filename for f in opened.opened}
    already_loaded_set = {f.filename for f in opened.already_loaded}
    ignored_set = set(opened.ignored)
    unsupported_set = set(opened.unsupported)

    results: list[dict[str, Any]] = []
    error_statuses: list[str] = []

    for entry in entries:
        if entry.error_status is not None:
            error_statuses.append(entry.error_status)
            item: dict[str, Any] = {
                'path': entry.raw_path,
                'status': entry.error_status,
                'error': entry.error_message,
            }
            if entry.kind:
                item['type'] = entry.kind
            results.append(item)
            continue

        if entry.kind == 'file':
            resolved = entry.resolved_path
            if resolved in opened_set:
                results.append({'path': entry.raw_path, 'type': 'file', 'status': 'accepted', 'queued': 1})
            elif resolved in already_loaded_set:
                results.append(
                    {'path': entry.raw_path, 'type': 'file', 'status': 'already_loaded', 'already_loaded': 1}
                )
            elif resolved in ignored_set:
                results.append({'path': entry.raw_path, 'type': 'file', 'status': 'ignored', 'ignored': 1})
            elif resolved in unsupported_set:
                error_statuses.append('unsupported')
                results.append(
                    {
                        'path': entry.raw_path,
                        'type': 'file',
                        'status': 'unsupported',
                        'error': 'Unsupported file format.',
                    }
                )
            else:
                error_statuses.append('error')
                results.append(
                    {
                        'path': entry.raw_path,
                        'type': 'file',
                        'status': 'error',
                        'error': 'File could not be queued.',
                    }
                )
            continue

        dir_queued = sum(1 for p in entry.discovered_files if p in opened_set)
        dir_already = sum(1 for p in entry.discovered_files if p in already_loaded_set)
        dir_ignored = sum(1 for p in entry.discovered_files if p in ignored_set)

        if dir_queued > 0 or dir_already > 0:
            dir_status = 'accepted'
        elif dir_ignored > 0:
            dir_status = 'ignored'
        else:
            dir_status = 'no_supported_files'

        results.append(
            {
                'path': entry.raw_path,
                'type': 'directory',
                'status': dir_status,
                'queued': dir_queued,
                'already_loaded': dir_already,
                'ignored': dir_ignored,
            }
        )

    failed_count = len(error_statuses)
    requested_count = len(entries)
    summary = {
        'requested': requested_count,
        'queued': len(opened_set),
        'already_loaded': len(already_loaded_set),
        'ignored': len(ignored_set),
        'failed': failed_count,
    }

    if failed_count == 0:
        status_code = 202
        top_status = 'accepted'
    elif failed_count < requested_count:
        status_code = 207
        top_status = 'partial'
    else:
        top_status = 'error'
        unique_errors = set(error_statuses)
        if unique_errors == {'not_found'}:
            status_code = 404
        elif unique_errors == {'permission_denied'}:
            status_code = 403
        elif unique_errors == {'invalid_path'}:
            status_code = 400
        else:
            status_code = 422

    return status_code, {
        'status': top_status,
        'summary': summary,
        'results': results,
    }


def _read_request_body(handler) -> bytes:
    if _get_header(handler.headers, 'transfer-encoding') is not None:
        raise ApiRequestError(
            501,
            'unsupported_transfer_encoding',
            'Transfer-Encoding is not supported; provide Content-Length.',
        )
    raw_length = _get_header(handler.headers, 'content-length')
    if raw_length is None:
        raise ApiRequestError(411, 'length_required', 'Content-Length header is required.')
    stripped_length = raw_length.strip()
    if not stripped_length or not stripped_length.isascii() or not stripped_length.isdigit():
        raise ApiRequestError(400, 'invalid_content_length', 'Invalid Content-Length header.')
    content_length = int(stripped_length)
    if content_length > MAX_REQUEST_BODY_BYTES:
        raise ApiRequestError(
            413,
            'payload_too_large',
            f'Request body exceeds maximum size of {MAX_REQUEST_BODY_BYTES} bytes.',
        )
    body = handler.rfile.read(content_length) if content_length > 0 else b''
    if len(body) < content_length:
        raise ApiRequestError(400, 'incomplete_body', 'Request body was truncated.')
    return body


def handle_post_paths(handler) -> None:
    """Handle ``POST /api/v1/paths`` on a ``RequestHandler`` instance."""
    config = get_config()
    configured_token = config.setting['browser_integration_api_token']
    auth_error = authorize_api_request(handler.client_address, handler.headers, configured_token)
    if auth_error is not None:
        status_code, error_code, message = auth_error
        extra_headers = {'WWW-Authenticate': 'Bearer'} if status_code == 401 else None
        handler._json_response(status_code, {'error': error_code, 'message': message}, extra_headers=extra_headers)
        return

    if not _is_json_content_type(handler.headers):
        handler._json_response(
            415,
            {'error': 'unsupported_media_type', 'message': 'Content-Type must be application/json.'},
        )
        return

    try:
        body_bytes = _read_request_body(handler)
        request = parse_paths_request(body_bytes)
        tagger = tagger_instance()
        if getattr(tagger, 'stopping', False):
            raise ApiRequestError(503, 'shutting_down', 'Application is shutting down.')

        recursive = bool(config.setting['recursively_add_files'])
        ignore_hidden = bool(config.setting['ignore_hidden_files'])
        entries, candidates = prepare_paths(
            request.paths,
            recursive=recursive,
            ignore_hidden=ignore_hidden,
            stopping_check=lambda: bool(getattr(tagger, 'stopping', False)),
        )
        opened = dispatch_add_files(
            tagger,
            candidates,
            bring_to_front=request.bring_to_front,
        )
        status_code, payload = build_paths_response(entries, opened)
        log.info(
            "Browser Integration API: POST %s -> %d (requested=%d, queued=%d, already_loaded=%d, failed=%d)",
            API_V1_PATHS_ENDPOINT,
            status_code,
            payload['summary']['requested'],
            payload['summary']['queued'],
            payload['summary']['already_loaded'],
            payload['summary']['failed'],
        )
        handler._json_response(status_code, payload)
    except ApiRequestError as err:
        handler._json_response(err.status_code, {'error': err.error_code, 'message': err.message})
