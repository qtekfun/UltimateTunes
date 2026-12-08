# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Devices: registration, settings, listing and deletion, per user."""

import pytest
from fastapi.testclient import TestClient

from tests.ipod.conftest import (
    ALBUM,
    BEN_HEADERS,
    HEADERS,
    KEY_A,
    KEY_B,
    MINE,
    SHARED,
    THEIRS,
    register,
    set_sources,
)
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services

DEVICE = "0199d6a2-4c1e-7b3a-9f10-2a6c8e017001"
GONE = "0199d6a2-4c1e-7b3a-9f10-2a6c8e017999"
BASE = "/ut/v1/ipod"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/devices"),
        ("POST", "/devices"),
        ("PUT", f"/devices/{DEVICE}"),
        ("DELETE", f"/devices/{DEVICE}"),
        ("GET", f"/devices/{DEVICE}/manifest"),
        ("POST", f"/devices/{DEVICE}/reports"),
        ("GET", f"/tracks/{DEVICE}/derived"),
    ],
)
def test_every_route_needs_a_key(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, BASE + path, json={})
    assert response.status_code == 401
    assert response.json()["code"] == "authentication_required"


def test_register_is_idempotent_and_never_returns_the_key(client: TestClient) -> None:
    body = {"name": "Ana's nano", "model": "nano7", "deviceKey": KEY_A}
    first = client.post(f"{BASE}/devices", json=body, headers=HEADERS)
    assert first.status_code == 201
    device = first.json()
    assert device["name"] == "Ana's nano"
    assert device["model"] == "nano7"
    assert (device["sources"], device["maxBytes"], device["lastSync"]) == ([], None, None)
    assert device["createdAt"] == "2026-10-12T08:00:00.000Z"
    renamed = {**body, "name": "Another name", "model": "nano6"}
    again = client.post(f"{BASE}/devices", json=renamed, headers=HEADERS)
    assert again.status_code == 200
    assert again.json() == device  # nothing changed
    assert KEY_A not in first.text + again.text
    assert KEY_A not in client.get(f"{BASE}/devices", headers=HEADERS).text


def test_the_same_key_is_another_device_for_another_user(client: TestClient) -> None:
    mine = register(client, KEY_A)
    theirs = register(client, KEY_A, BEN_HEADERS)
    assert mine["id"] != theirs["id"]


def test_at_most_twenty_devices(client: TestClient) -> None:
    for n in range(20):
        register(client, f"{n:064x}")
    response = client.post(
        f"{BASE}/devices",
        json={"name": "One too many", "model": "nano6", "deviceKey": KEY_B},
        headers=HEADERS,
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_parameter"
    assert len(client.get(f"{BASE}/devices", headers=HEADERS).json()["devices"]) == 20
    register(client, f"{3:064x}")  # an existing one is still answered
    register(client, KEY_B, BEN_HEADERS)  # and the limit is per user


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "model": "nano5", "deviceKey": KEY_A},
        {"name": "x", "model": "nano7", "deviceKey": "A" * 64},
        {"name": "x", "model": "nano7", "deviceKey": "a" * 63},
        {"name": "", "model": "nano7", "deviceKey": KEY_A},
        {"name": "   ", "model": "nano7", "deviceKey": KEY_A},
        {"name": "x" * 81, "model": "nano7", "deviceKey": KEY_A},
        {"name": "x", "model": "nano7"},
        {"name": "x", "model": "nano7", "deviceKey": KEY_A, "extra": "ABC123"},
    ],
)
def test_a_bad_registration_is_refused_without_echo(
    client: TestClient, body: dict[str, str]
) -> None:
    response = client.post(f"{BASE}/devices", json=body, headers=HEADERS)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_parameter"
    assert "ABC123" not in response.text
    assert KEY_A not in response.text
    assert client.get(f"{BASE}/devices", headers=HEADERS).json() == {"devices": []}


def test_a_body_that_is_not_json_is_refused(client: TestClient) -> None:
    response = client.post(f"{BASE}/devices", content=b"{nope", headers=HEADERS)
    assert response.status_code == 400


def test_list_is_oldest_first_and_only_the_callers(client: TestClient, clock: FakeClock) -> None:
    first = register(client, KEY_A)
    clock.advance(60)
    second = register(client, KEY_B)
    register(client, KEY_A, BEN_HEADERS)
    devices = client.get(f"{BASE}/devices", headers=HEADERS).json()["devices"]
    assert [d["id"] for d in devices] == [first["id"], second["id"]]
    assert len(client.get(f"{BASE}/devices", headers=BEN_HEADERS).json()["devices"]) == 1


def test_update_replaces_name_sources_and_cap(client: TestClient) -> None:
    device = register(client)
    sources = [
        {"kind": "starred", "id": "starred"},
        {"kind": "playlist", "id": MINE},
        {"kind": "playlist", "id": SHARED},  # someone else's public playlist
        {"kind": "album", "id": ALBUM},
    ]
    response = client.put(
        f"{BASE}/devices/{device['id']}",
        json={"name": "  Kitchen  ", "sources": sources, "maxBytes": 4_000_000_000},
        headers=HEADERS,
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["name"] == "Kitchen"
    assert updated["sources"] == sources  # in the order sent
    assert updated["maxBytes"] == 4_000_000_000
    assert updated["id"] == device["id"]
    assert updated["model"] == "nano7"
    cleared = set_sources(client, device["id"], [{"kind": "album", "id": ALBUM}], None)
    assert cleared["sources"] == [{"kind": "album", "id": ALBUM}]
    assert cleared["maxBytes"] is None
    listed = client.get(f"{BASE}/devices", headers=HEADERS).json()["devices"][0]
    assert listed == cleared


@pytest.mark.parametrize(
    "source",
    [
        {"kind": "starred", "id": "mine"},
        {"kind": "library", "id": "all"},
        {"kind": "playlist", "id": GONE},
        {"kind": "playlist", "id": THEIRS},  # private to Ben
        {"kind": "album", "id": GONE},
        {"kind": "radio", "id": "x"},
        {"kind": "album", "id": ""},
    ],
)
def test_update_refuses_a_source_that_is_not_there(
    client: TestClient, source: dict[str, str]
) -> None:
    device = register(client)
    keep = set_sources(client, device["id"], [{"kind": "album", "id": ALBUM}])
    response = client.put(
        f"{BASE}/devices/{device['id']}",
        json={"name": "New", "sources": [source], "maxBytes": 1},
        headers=HEADERS,
    )
    assert response.status_code == 400
    assert client.get(f"{BASE}/devices", headers=HEADERS).json()["devices"] == [keep]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "sources": []},  # all three are sent
        {"name": "x", "sources": [], "maxBytes": -1},
        {"name": "x", "sources": [], "maxBytes": "big"},
        {"name": "x", "sources": [{"kind": "album", "id": ALBUM}] * 2001, "maxBytes": None},
        {"name": " ", "sources": [], "maxBytes": None},
    ],
)
def test_update_refuses_a_bad_body(client: TestClient, body: dict[str, object]) -> None:
    device = register(client)
    response = client.put(f"{BASE}/devices/{device['id']}", json=body, headers=HEADERS)
    assert response.status_code == 400


def test_another_users_device_is_not_found(client: TestClient) -> None:
    device = register(client)
    path = f"{BASE}/devices/{device['id']}"
    body: dict[str, object] = {"name": "Mine now", "sources": [], "maxBytes": None}
    assert client.put(path, json=body, headers=BEN_HEADERS).status_code == 404
    assert client.delete(path, headers=BEN_HEADERS).status_code == 404
    assert client.get(f"{path}/manifest", headers=BEN_HEADERS).status_code == 404
    assert client.post(f"{path}/reports", json=REPORT, headers=BEN_HEADERS).status_code == 404
    unknown = f"{BASE}/devices/{GONE}"
    assert client.put(unknown, json=body, headers=HEADERS).status_code == 404
    assert client.delete(unknown, headers=HEADERS).json()["code"] == "not_found"
    assert client.get(f"{path}/manifest", headers=HEADERS).status_code == 200
    assert (
        client.get(f"{BASE}/devices", headers=HEADERS).json()["devices"][0]["name"] == "Ana's nano"
    )


def test_delete_forgets_the_device_with_sources_and_history(
    client: TestClient, services: Services
) -> None:
    device = register(client)
    set_sources(client, device["id"], [{"kind": "starred", "id": "starred"}])
    path = f"{BASE}/devices/{device['id']}"
    assert client.post(f"{path}/reports", json=REPORT, headers=HEADERS).status_code == 204
    assert client.delete(path, headers=HEADERS).status_code == 204
    assert client.get(f"{BASE}/devices", headers=HEADERS).json() == {"devices": []}
    with services.db.read() as conn:
        for table in ("ipod_devices", "ipod_device_sources", "ipod_sync_reports"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").scalar() == 0  # noqa: S608
    assert client.delete(path, headers=HEADERS).status_code == 404
    assert register(client)["id"] != device["id"]  # the key can be registered again


REPORT = {
    "startedAt": "2026-12-06T18:20:00.000Z",
    "finishedAt": "2026-12-06T18:30:00.000Z",
    "status": "ok",
    "added": 12,
    "removed": 3,
    "errors": [],
}
