# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the browser's iPod sync asks of the server: session and CSRF only, own devices only,
and the runtime files served from their own folder."""

from importlib import resources
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.web.conftest import People, login, make_client
from ultimatetunes.web import ipod_sync

DEVICES = "/web/ipods/sync/devices"
REGISTRATION = {"name": "iPod", "model": "nano7", "deviceKey": "d" * 64}
REPORT = {
    "startedAt": "2026-12-07T10:00:00Z",
    "finishedAt": "2026-12-07T10:05:00Z",
    "status": "ok",
    "added": 3,
    "removed": 1,
    "errors": [],
    "plays": [],
}


def test_a_signed_in_user_registers_reads_and_reports_only_their_own_ipod(
    app_factory: object, people: People
) -> None:
    with make_client(app_factory) as ana, make_client(app_factory) as bob:
        token = {"X-CSRF-Token": login(ana, people.ana)}
        other = {"X-CSRF-Token": login(bob, people.bob)}

        assert ana.post(DEVICES, json=REGISTRATION).status_code == 403  # no CSRF token
        first = ana.post(DEVICES, json=REGISTRATION, headers=token)
        assert first.status_code == 200, first.text
        device = first.json()["id"]
        again = ana.post(DEVICES, json={**REGISTRATION, "name": "x"}, headers=token)
        assert again.json() == {"id": device, "name": "iPod"}
        assert ana.post(DEVICES, json={"name": "x"}, headers=token).status_code == 400

        listed = ana.get(f"{DEVICES}/{device}/manifest")
        assert listed.status_code == 200
        assert listed.json()["tracks"] == []
        assert bob.get(f"{DEVICES}/{device}/manifest").status_code == 404

        assert ana.post(f"{DEVICES}/{device}/report", json=REPORT).status_code == 403
        assert bob.post(f"{DEVICES}/{device}/report", json=REPORT, headers=other).status_code == 404
        done = ana.post(f"{DEVICES}/{device}/report", json=REPORT, headers=token)
        assert done.status_code == 204
        assert "3" in ana.get("/web/ipods").text

        assert ana.get("/web/ipods/sync/tracks/nope").status_code == 404


def test_a_long_report_fits_where_forms_would_not(app_factory: object, people: People) -> None:
    with make_client(app_factory) as ana:
        token = {"X-CSRF-Token": login(ana, people.ana)}
        device = ana.post(DEVICES, json=REGISTRATION, headers=token).json()["id"]
        plays = [{"trackId": f"track-{n:05d}", "count": 1} for n in range(3000)]
        url = f"{DEVICES}/{device}/report"
        assert ana.post(url, json={**REPORT, "plays": plays}, headers=token).status_code == 204
        big = ana.post(DEVICES, json={**REGISTRATION, "name": "x" * 70_000}, headers=token)
        assert big.status_code == 413


def test_nothing_of_the_sync_answers_a_visitor(client: TestClient) -> None:
    for url in (f"{DEVICES}/x/manifest", "/web/ipods/sync/tracks/x"):
        response = client.get(url, follow_redirects=False)
        assert response.status_code in {303, 401, 403}, url
    assert client.post(DEVICES, json=REGISTRATION, follow_redirects=False).status_code != 200


def test_only_the_runtime_files_are_served(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UT_IPOD_WEB_DIR", str(tmp_path))
    assert not ipod_sync.available()
    assert client.get("/web/ipod-runtime/pyodide.mjs").status_code == 404
    for name in ipod_sync.RUNTIME:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "secret.txt").write_bytes(b"no")
    assert ipod_sync.available()
    wasm = client.get("/web/ipod-runtime/pyodide.asm.wasm")
    assert (wasm.status_code, wasm.headers["content-type"]) == (200, "application/wasm")
    assert client.get("/web/ipod-runtime/secret.txt").status_code == 404


def test_only_the_worker_may_run_webassembly(client: TestClient) -> None:
    worker = client.get("/web/static/ipod-worker.js")
    assert "'wasm-unsafe-eval'" in worker.headers["content-security-policy"]
    for url in ("/web/static/player.js", "/web/static/ipod-sync.js", "/web/login"):
        assert "wasm" not in client.get(url).headers["content-security-policy"], url


def test_no_style_of_the_panel_shows_what_is_hidden() -> None:
    """A rule as specific as `[hidden]` and placed after it would show the summary, with its
    "Sync now" button, when there is nothing to apply."""
    static = Path(str(resources.files("ultimatetunes"))) / "static" / "web"
    rules = [
        line
        for sheet in static.glob("*.css")
        for line in sheet.read_text(encoding="utf-8").splitlines()
        if line.startswith(".ipod-sync [data-") and "display:" in line
    ]
    assert rules
    for line in rules:
        selector = line.split("{")[0].strip()
        assert selector.endswith((":not([hidden])", ":empty")), selector
