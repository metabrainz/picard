# Browser Integration & Automation API

Picard's Browser Integration runs an embedded HTTP server (`picard.browser.server`) on ports `8000`–`8020` (configured in **Options → Network → Browser Integration**). In addition to browser-facing endpoints used by MusicBrainz.org, it provides a versioned JSON automation API under `/api/v1/` so external tools and scripts (such as Lidarr post-import scripts) can load local audio files and folders into a running Picard instance.

## Overview

When files or directories are submitted to `POST /api/v1/paths`, Picard:

1. Authenticates and validates the request and submitted paths.
2. Walks directories off the GUI thread using Picard's configured traversal rules (`recursively_add_files`, `ignore_hidden_files`).
3. Dispatches the discovered files on the Qt main thread through `Tagger.add_files()` (`Workspace.add_files()`), honoring `ignore_regex`, `ignore_file_mbids`, `cluster_new_files`, `analyze_new_files`, format detection, and duplicate prevention.
4. Loads the files into Picard's normal interface so the user can review, adjust, and save tags manually.

> **Note:** Submitting paths through this API **never** automatically saves or modifies files on disk.

---

## Existing Browser-Integration Endpoints

These existing `GET` endpoints remain unchanged:

| Method & Path | Purpose |
| --- | --- |
| `GET /` | Returns Picard server version (`text/plain`). |
| `GET /openalbum?id=<mbid>` | Loads a MusicBrainz release by MBID into Picard. |
| `GET /opennat?id=<mbid>` | Loads a MusicBrainz non-album track recording by MBID. |
| `GET /add?token=<jwt>` | Serves MusicBrainz release/recording seeding forms. |
| `GET /auth?...` | Receives MusicBrainz OAuth2 login redirects. |
| `GET /favicon.ico` | Serves the Picard SVG logo. |

---

## Automation Endpoint: `POST /api/v1/paths`

Adds one or more local files and/or directories to the running Picard workspace.

### Request Headers

- `Host` (required; `400 Bad Request` if missing or malformed; unauthenticated loopback requests must also use `localhost`, `127.0.0.1`, or `[::1]`, otherwise `403 Forbidden`)
- `Content-Type: application/json` (required; `415 Unsupported Media Type` otherwise)
- `Content-Length` (required; `411 Length Required` if missing, `413 Content Too Large` if larger than 1 MiB; `Transfer-Encoding` is not supported and returns `501 Not Implemented`)
- `Authorization: Bearer <token>` or `X-Api-Key: <token>` (required when `browser_integration_api_token` is configured, or whenever the request arrives from a non-loopback address or through reverse-proxy forwarding headers)

### Request Body

```json
{
  "paths": [
    "/music/Artist/Album 1",
    "/music/Artist/Album 2/track01.flac"
  ],
  "bring_to_front": false
}
```

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `paths` | `string[]` | Yes | Non-empty list of absolute local file or directory paths (maximum `1000` entries per request). |
| `bring_to_front` | `boolean` | No | If `true` and at least one file is queued or already loaded, raises Picard's window. Defaults to `false`. |

### Request Examples

Add a single file:

```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/paths" \
  -H "Content-Type: application/json" \
  -d '{"paths": ["/music/Artist/Album/01.flac"]}'
```

Add multiple files and folders in one batch:

```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/paths" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  -d '{
    "paths": [
      "/music/Artist/Album 1",
      "/music/Artist/Album 2",
      "/music/Artist/Single/track01.flac"
    ]
  }'
```

### HTTP Status Codes

| Status | Meaning |
| --- | --- |
| `202 Accepted` | All submitted paths were handled without errors (files queued for asynchronous loading, already loaded, ignored by rules, or readable empty/non-audio directory). |
| `207 Multi-Status` | Partial batch success: at least one path succeeded and at least one path failed. |
| `400 Bad Request` | Missing or malformed `Host` header, malformed JSON, duplicate security headers, invalid `Content-Length`, missing/empty `paths`, invalid field types, or all submitted paths failed syntactic validation (e.g. relative paths). |
| `401 Unauthorized` | Missing or invalid authentication token. |
| `403 Forbidden` | Disallowed `Origin` header, non-loopback `Host` header on an unauthenticated loopback request, or all submitted paths failed with permission denied. |
| `404 Not Found` | Unknown API route, or all submitted paths do not exist. |
| `405 Method Not Allowed` | Unsupported HTTP method for `/api/v1/paths` (returns `Allow: POST`). |
| `411 Length Required` | Missing `Content-Length` header. |
| `413 Content Too Large` | Request body exceeds `1 MiB`, `paths` exceeds `1000` entries, or total discovered files exceed `10,000`. |
| `415 Unsupported Media Type` | `Content-Type` is not `application/json`. |
| `422 Unprocessable Content` | All submitted paths failed (e.g. explicitly submitted unsupported files or mixed failures). |
| `501 Not Implemented` | Unsupported HTTP method (e.g. `PUT`) or unsupported `Transfer-Encoding` header. |
| `503 Service Unavailable` | Picard is shutting down or timed out dispatching to the main thread. |

### Response Examples

Successful batch (`202 Accepted`):

```json
{
  "status": "accepted",
  "summary": {
    "requested": 2,
    "queued": 12,
    "already_loaded": 0,
    "ignored": 0,
    "failed": 0
  },
  "results": [
    {
      "path": "/music/Artist/Album 1",
      "type": "directory",
      "status": "accepted",
      "queued": 11,
      "already_loaded": 0,
      "ignored": 0
    },
    {
      "path": "/music/Artist/Album 2/track01.flac",
      "type": "file",
      "status": "accepted",
      "queued": 1
    }
  ]
}
```

Partial success (`207 Multi-Status`):

```json
{
  "status": "partial",
  "summary": {
    "requested": 2,
    "queued": 1,
    "already_loaded": 0,
    "ignored": 0,
    "failed": 1
  },
  "results": [
    {
      "path": "/music/Artist/Album/01.flac",
      "type": "file",
      "status": "accepted",
      "queued": 1
    },
    {
      "path": "/music/Artist/missing.flac",
      "status": "not_found",
      "error": "Path does not exist."
    }
  ]
}
```

Authentication or validation error (`401 Unauthorized` / `400 Bad Request`):

```json
{
  "error": "unauthorized",
  "message": "Authentication required."
}
```

---

## Configuration & Security Model

Settings are configured in **Options → Network → Browser Integration** (`picard/options.py`):

- **`browser_integration`** (default: `true`): Enables or disables the HTTP server.
- **`browser_integration_port`** (default: `8000`, range `8000`–`8020`): Starting port; Picard binds to the first available port in range.
- **`browser_integration_localhost_only`** (default: `true`): When enabled, Picard listens only on `127.0.0.1`. When disabled, Picard listens on `0.0.0.0`.
- **`browser_integration_api_token`** (default: empty, `shareable=False`): Optional for direct loopback requests, **mandatory** for non-loopback requests. Can be generated in **Options → Network**.

### Security Protections & Warnings

- **Localhost-only by default**: Keep **Listen only on localhost** enabled unless remote hosts (or containers on a bridge network) genuinely need access.
- **Fail-closed remote authentication**: Non-loopback clients (and loopback requests carrying `Forwarded`, `X-Forwarded-For`, or `X-Real-IP` headers) are always rejected with `401 Unauthorized` unless `browser_integration_api_token` is configured and matched using constant-time comparison (`hmac.compare_digest`).
- **Token recommended even on shared local machines**: If you set `browser_integration_api_token`, even localhost requests must present it.
- **CSRF and DNS-rebinding defenses**: Any request to `/api/v1/*` with an `Origin` header (including `OPTIONS` CORS preflights) is rejected with `403 Forbidden`. All `/api/v1/*` requests require a syntactically valid `Host` header (`400 Bad Request` if missing or malformed), and unauthenticated loopback requests require a loopback `Host` header (`localhost`, `127.0.0.1`, or `[::1]`).
- **No plaintext transport encryption**: The built-in HTTP server uses plain HTTP, not HTTPS. If accessing Picard across an untrusted network, tunnel traffic over SSH or a VPN (such as WireGuard/Tailscale) or terminate TLS locally with a reverse proxy that sets `X-Forwarded-For` alongside a strong API token.
- **No directory enumeration or arbitrary file read**: Directory results only report aggregate counts (`queued`, `already_loaded`, `ignored`), never child filenames or file contents. Non-regular files (such as FIFOs or device nodes) and relative paths are rejected.

---

## Lidarr Integration Example

Configure a **Custom Script** in Lidarr (**Settings → Connect → Custom Script**) triggered on **On Import** and **On Upgrade** / **On Track Retag**.

The script below discovers Picard's active port in `8000`–`8020`, optionally loads the MusicBrainz release MBID via `/openalbum`, and submits the imported folder or files to `POST /api/v1/paths`:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Handle Lidarr's Test trigger cleanly
if [ "${lidarr_eventtype:-}" = "Test" ]; then
  exit 0
fi

PICARD_HOST="${PICARD_HOST:-127.0.0.1}"
PICARD_TOKEN="${PICARD_API_TOKEN:-}"
PICARD_PORT="${PICARD_PORT:-}"

# Find the port Picard is listening on if not explicitly set
if [ -z "$PICARD_PORT" ]; then
  for port in $(seq 8000 8020); do
    if curl -sf --max-time 1 "http://${PICARD_HOST}:${port}/" | grep -q "MusicBrainz-Picard"; then
      PICARD_PORT="$port"
      break
    fi
  done
fi

if [ -z "$PICARD_PORT" ]; then
  echo "Picard browser integration not reachable on ${PICARD_HOST}:8000-8020" >&2
  exit 1
fi

BASE_URL="http://${PICARD_HOST}:${PICARD_PORT}"

# Optionally load the MusicBrainz release if provided by Lidarr
RELEASE_MBID="${lidarr_album_release_mbid:-}"
if [ -n "$RELEASE_MBID" ]; then
  curl -sf "${BASE_URL}/openalbum?id=${RELEASE_MBID}" >/dev/null || true
fi

# Determine path(s) to send: album folder or imported track paths
TARGET_PATH="${lidarr_album_path:-${lidarr_artist_path:-}}"
if [ -z "$TARGET_PATH" ]; then
  echo "No Lidarr album path provided" >&2
  exit 0
fi

PAYLOAD="$(python3 -c 'import json, sys; print(json.dumps({"paths": sys.argv[1:]}))' "$TARGET_PATH")"

AUTH_ARGS=()
if [ -n "$PICARD_TOKEN" ]; then
  AUTH_ARGS=(-H "Authorization: Bearer ${PICARD_TOKEN}")
fi

curl -sfS -X POST "${BASE_URL}/api/v1/paths" \
  -H "Content-Type: application/json" \
  "${AUTH_ARGS[@]}" \
  -d "$PAYLOAD"
```

> **Container path mapping note:** The paths sent in `"paths"` must be valid filesystem paths **as seen by the machine running Picard**. If Lidarr runs in Docker with different volume mounts (e.g. `/music` in Lidarr vs `/mnt/nas/music` on the Picard desktop), rewrite the path prefix in your script before posting to Picard.

---

## Compatibility & Limitations

- **Runtime requirements**: Uses only Python standard library modules (`http.server`, `ipaddress`, `hmac`, `json`, `pathlib`) and Picard's supported `Python >=3.10` and `PyQt6 >=6.6.1` baseline without adding third-party dependencies.
- **GUI lifecycle**: Browser Integration runs inside the GUI `Tagger` application when `browser_integration` is enabled. It does not run in `picard-cli` headless commands.
- **Synchronous validation, asynchronous loading**: `POST /api/v1/paths` validates paths, walks directories, and opens supported `File` objects before returning `202` / `207`, while tag parsing, AcoustID fingerprinting, and MusicBrainz lookups proceed asynchronously inside Picard.
- **No target track/album override**: Submitted files follow Picard's standard `place_loaded_file` rules (using embedded MBIDs unless `ignore_file_mbids` is enabled, otherwise going to unclustered files or auto-clustering if `cluster_new_files` is enabled).
