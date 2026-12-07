# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The helper's client of the server's `/ut/v1/ipod` API (contracts/openapi/ut-v1.yaml).

Standard library only (principle 5 of docs/ipod-sync.md). The API key goes in one header and is
never printed, logged or put in an error message; an error carries the status and nothing the
server sent back that could echo it.
"""

import hashlib
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

from ultimatetunes_ipod.errors import IpodError

_CHUNK = 1024 * 1024
_TIMEOUT_S = 60.0
_MAX_JSON = 32 * 1024 * 1024  # a manifest of tens of thousands of tracks is a few MiB
_MAX_INT = 2**31 - 1  # every number the device library stores fits a signed 32-bit field


class ServerError(IpodError):
    """The server refused or could not be reached. Never carries the key."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ManifestTrack:
    id: str
    title: str
    artist: str
    album: str
    album_artist: str
    genre: str
    track_number: int
    disc_number: int
    year: int
    duration_ms: int
    size_bytes: int
    copy_sha256: str | None  # None until the copy is ready
    bitrate_kbps: int
    copy_failed: bool = False  # the server gave up on this copy: waiting will not bring it


@dataclass(frozen=True)
class Manifest:
    device_id: str
    etag: str
    tracks: tuple[ManifestTrack, ...]


class Response(Protocol):
    status: int

    def read(self, amount: int = -1) -> bytes: ...

    def __enter__(self) -> "Response": ...

    def __exit__(self, *args: object) -> None: ...


Opener = Callable[[urllib.request.Request, float], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses every redirect: urllib would resend the `X-Api-Key` header to wherever it points
    (another host, or plain http), and the server's API never redirects."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> urllib.request.Request | None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _open(request: urllib.request.Request, timeout: float) -> Response:
    # The scheme is checked in `Server.__init__`; the API key goes only to that server.
    return _OPENER.open(request, timeout=timeout)  # type: ignore[no-any-return]  # nosec B310


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _number(value: Any) -> int:
    ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= _MAX_INT
    return int(value) if ok else 0


def parse_track(raw: dict[str, Any]) -> ManifestTrack:
    derived = raw.get("derived") or {}
    ready = derived.get("state") == "ready" and bool(derived.get("sha256"))
    return ManifestTrack(
        id=str(raw["id"]),
        title=_text(raw.get("title")),
        artist=_text(raw.get("artist")),
        album=_text(raw.get("album")),
        album_artist=_text(raw.get("albumArtist")),
        genre=_text(raw.get("genre")),
        track_number=_number(raw.get("trackNumber")),
        disc_number=_number(raw.get("discNumber")),
        year=_number(raw.get("year")),
        duration_ms=_number(raw.get("durationMs")),
        size_bytes=_number(derived.get("sizeBytes")),
        copy_sha256=str(derived["sha256"]) if ready else None,
        bitrate_kbps=_number(derived.get("bitrateKbps")),
        copy_failed=derived.get("state") == "failed",
    )


def parse_manifest(answer: Any, device_id: str) -> Manifest:
    if not isinstance(answer, dict) or not isinstance(answer.get("tracks"), list):
        raise ServerError("the manifest is not what the contract says")
    return Manifest(
        device_id=str(answer.get("deviceId", device_id)),
        etag=str(answer.get("etag", "")),
        tracks=tuple(parse_track(t) for t in answer["tracks"]),
    )


class Server:
    def __init__(self, base_url: str, api_key: str, opener: Opener = _open) -> None:
        parts = urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ServerError("the server address must be an http or https URL")
        if not api_key:
            raise ServerError("an API key is needed")
        self._base = f"{parts.scheme}://{parts.netloc}"
        self._key = api_key
        self._open = opener

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Response:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310
            self._base + path, data=data, method=method
        )
        request.add_header("X-Api-Key", self._key)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            return self._open(request, _TIMEOUT_S)
        except urllib.error.HTTPError as exc:
            raise ServerError(
                f"the server answered {exc.code} to {method} {path}", exc.code
            ) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise ServerError(f"the server cannot be reached ({type(exc).__name__})") from exc

    def _json(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        with self._request(method, path, body) as response:
            raw = response.read(_MAX_JSON + 1)
        if len(raw) > _MAX_JSON:
            raise ServerError("the server's answer is too large")
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise ServerError("the server sent something that is not JSON") from exc

    def register(self, name: str, model: str, device_key: str) -> str:
        """The server's id of this device (it is created the first time)."""
        answer = self._json(
            "POST", "/ut/v1/ipod/devices", {"name": name, "model": model, "deviceKey": device_key}
        )
        if not isinstance(answer, dict) or not isinstance(answer.get("id"), str):
            raise ServerError("the server answered with no device id")
        return str(answer["id"])

    def manifest(self, device_id: str) -> Manifest:
        answer = self._json("GET", f"/ut/v1/ipod/devices/{quote(device_id, safe='')}/manifest")
        return parse_manifest(answer, device_id)

    def download(self, track_id: str, dest: Path, size: int, sha256: str) -> None:
        """The derived copy of `track_id` at `dest`, checked against its size and hash. A file
        that does not match is deleted and refused."""
        path = f"/ut/v1/ipod/tracks/{quote(track_id, safe='')}/derived"
        digest = hashlib.sha256()
        total = 0
        with self._request("GET", path) as response, dest.open("wb") as out:
            while chunk := response.read(_CHUNK):
                total += len(chunk)
                if total > size:  # more than the manifest promised: stop, do not fill the disk
                    break
                digest.update(chunk)
                out.write(chunk)
        if total != size or digest.hexdigest() != sha256:
            dest.unlink(missing_ok=True)
            raise ServerError("a downloaded file does not match the manifest")

    def report(self, device_id: str, report: dict[str, Any]) -> None:
        path = f"/ut/v1/ipod/devices/{quote(device_id, safe='')}/reports"
        with self._request("POST", path, report):
            pass  # 204 No Content: any 2xx means the server has it
