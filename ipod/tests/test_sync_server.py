# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The helper's client of the server, with a fake transport (no network)."""

import hashlib
import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from ultimatetunes_ipod.sync.server import Server, ServerError, parse_track

KEY = "secret-key-value"


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self.status = 200
        self._io = io.BytesIO(body)

    def read(self, amount: int = -1) -> bytes:
        return self._io.read(amount)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class Transport:
    def __init__(self, *answers: bytes | Exception) -> None:
        self.answers = list(answers)
        self.seen: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
        self.seen.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(answer)


def server(*answers: bytes | Exception) -> tuple[Server, Transport]:
    transport = Transport(*answers)
    return Server("https://tunes.example/", KEY, transport), transport


def js(value: Any) -> bytes:
    return json.dumps(value).encode()


def test_bad_addresses_and_empty_keys_are_refused() -> None:
    for url in ("ftp://x", "tunes.example", ""):
        with pytest.raises(ServerError):
            Server(url, KEY)
    with pytest.raises(ServerError):
        Server("https://tunes.example", "")


def test_register_sends_the_key_in_a_header_only() -> None:
    api, transport = server(js({"id": "dev1"}))
    assert api.register("My iPod", "nano6", "k" * 64) == "dev1"
    request = transport.seen[0]
    assert request.get_header("X-api-key") == KEY
    assert KEY not in request.full_url
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {"name": "My iPod", "model": "nano6", "deviceKey": "k" * 64}


def test_register_needs_an_id() -> None:
    api, _ = server(js({}))
    with pytest.raises(ServerError, match="no device id"):
        api.register("n", "nano6", "k")


def test_manifest_is_parsed_and_pending_copies_have_no_hash() -> None:
    ready_copy = {"state": "ready", "sha256": "a" * 64, "sizeBytes": 5, "bitrateKbps": 256}
    raw = {
        "deviceId": "d",
        "etag": "e1",
        "tracks": [
            {
                "id": "t1",
                "title": "One",
                "artist": "A",
                "album": "L",
                "durationMs": 1000,
                "derived": ready_copy,
            },
            {"id": "t2", "title": "Two", "derived": {"state": "pending"}},
            {"id": "t3", "title": "Three", "derived": {"state": "ready"}},
        ],
    }
    api, transport = server(js(raw))
    manifest = api.manifest("d/../x")
    assert manifest.etag == "e1"
    ready, pending, nohash = manifest.tracks
    assert ready.copy_sha256 == "a" * 64
    assert ready.size_bytes == 5
    assert ready.bitrate_kbps == 256
    assert pending.copy_sha256 is None
    assert nohash.copy_sha256 is None
    assert "/d%2F..%2Fx/" in transport.seen[0].full_url


def test_a_malformed_manifest_or_body_is_refused() -> None:
    api, _ = server(js({"tracks": "no"}))
    with pytest.raises(ServerError, match="contract"):
        api.manifest("d")
    api, _ = server(b"not json")
    with pytest.raises(ServerError, match="not JSON"):
        api.manifest("d")


def test_parse_track_ignores_wrong_types() -> None:
    track = parse_track({"id": 5, "title": 3, "durationMs": True, "derived": None})
    assert track.id == "5"
    assert track.title == ""
    assert track.duration_ms == 0


def test_http_and_network_errors_never_carry_the_key() -> None:
    http = urllib.error.HTTPError("https://x", 401, "no", {}, None)  # type: ignore[arg-type]
    api, _ = server(http)
    with pytest.raises(ServerError) as info:
        api.manifest("d")
    assert info.value.status == 401
    assert KEY not in str(info.value)
    http.close()
    api, _ = server(urllib.error.URLError("down"))
    with pytest.raises(ServerError, match="cannot be reached"):
        api.manifest("d")


def test_download_checks_size_and_hash(tmp_path: Path) -> None:
    data = b"audio-bytes"
    good = hashlib.sha256(data).hexdigest()
    api, _ = server(data)
    target = tmp_path / "a.m4a"
    api.download("t1", target, len(data), good)
    assert target.read_bytes() == data
    api, _ = server(data)
    with pytest.raises(ServerError, match="does not match"):
        api.download("t1", target, len(data), "0" * 64)
    assert not target.exists()
    api, _ = server(data)
    with pytest.raises(ServerError, match="does not match"):
        api.download("t1", target, 3, good)


def test_report_posts_json_and_takes_the_empty_answer_of_a_204() -> None:
    api, transport = server(b"")
    api.report("d", {"status": "ok"})
    request = transport.seen[0]
    assert request.get_method() == "POST"
    assert request.full_url.endswith("/devices/d/reports")


def test_a_download_larger_than_the_manifest_is_cut_short(tmp_path: Path) -> None:
    data = b"x" * 3_000_000
    api, _ = server(data)
    target = tmp_path / "a.m4a"
    with pytest.raises(ServerError, match="does not match"):
        api.download("t1", target, 1000, hashlib.sha256(data).hexdigest())
    assert not target.exists()


def test_an_oversized_answer_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ultimatetunes_ipod.sync.server._MAX_JSON", 10)
    api, _ = server(b"[" + b"0," * 20 + b"0]")
    with pytest.raises(ServerError, match="too large"):
        api.manifest("d")


def test_numbers_outside_what_the_device_stores_become_zero() -> None:
    track = parse_track({"id": "a", "durationMs": 2**40, "year": -3, "trackNumber": 7})
    assert (track.duration_ms, track.year, track.track_number) == (0, 0, 7)


def test_redirects_are_refused_so_the_key_never_follows_one() -> None:
    from ultimatetunes_ipod.sync.server import _NoRedirect  # noqa: PLC0415

    request = urllib.request.Request("https://tunes.example/x")
    request.add_header("X-Api-Key", KEY)
    handler = _NoRedirect()
    target = "https://evil.example/"
    assert handler.redirect_request(request, None, 302, "Found", {}, target) is None
    # urllib turns that None into the 302 itself (an HTTPError), which `_request` reports.
    http = urllib.error.HTTPError("https://tunes.example/x", 302, "Found", {}, None)  # type: ignore[arg-type]
    api, _ = server(http)
    with pytest.raises(ServerError) as info:
        api.manifest("d")
    assert info.value.status == 302
    http.close()


def test_a_copy_the_server_gave_up_on_is_told_apart_from_one_still_waiting() -> None:
    assert parse_track({"id": "a", "derived": {"state": "failed"}}).copy_failed
    assert not parse_track({"id": "a", "derived": {"state": "pending"}}).copy_failed
