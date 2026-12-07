# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sync reports: stored as the device's last sync, plays validated."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.ipod.conftest import ANA, BEN_HEADERS, HEADERS, KEY_B, NOW, register, track
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services

BASE = "/ut/v1/ipod/devices"


def report(**changes: Any) -> dict[str, Any]:
    return {
        "startedAt": "2026-12-06T18:20:00.000Z",
        "finishedAt": "2026-12-06T18:30:00.000Z",
        "status": "ok",
        "added": 12,
        "removed": 3,
        "errors": [],
        **changes,
    }


def send(client: TestClient, device_id: str, body: object, headers: Any = HEADERS) -> Any:
    return client.post(f"{BASE}/{device_id}/reports", json=body, headers=headers)


def last_sync(client: TestClient) -> Any:
    return client.get("/ut/v1/ipod/devices", headers=HEADERS).json()["devices"][0]["lastSync"]


def test_a_report_becomes_the_last_sync(client: TestClient, clock: FakeClock) -> None:
    device = register(client)
    assert last_sync(client) is None
    response = send(client, device["id"], report())
    assert response.status_code == 204
    assert response.content == b""
    assert last_sync(client) == {
        "at": "2026-12-06T18:30:00.000Z",
        "status": "ok",
        "added": 12,
        "removed": 3,
    }
    clock.advance(30)
    send(client, device["id"], report(status="partial", added=1, removed=0, errors=["disk full"]))
    assert last_sync(client)["status"] == "partial"
    assert last_sync(client)["added"] == 1


def test_replaying_a_report_is_harmless(client: TestClient, services: Services) -> None:
    device = register(client)
    for _ in range(2):
        assert send(client, device["id"], report()).status_code == 204
    with services.db.read() as conn:
        rows = conn.execute("SELECT status, errors FROM ipod_sync_reports").fetchall()
    assert len(rows) == 2
    assert json.loads(str(rows[0]["errors"])) == []
    assert last_sync(client)["status"] == "ok"


def test_errors_are_stored_as_sent(client: TestClient, services: Services) -> None:
    device = register(client)
    send(client, device["id"], report(status="failed", errors=["could not sign", "ñ ok"]))
    with services.db.read() as conn:
        stored = conn.execute("SELECT errors FROM ipod_sync_reports").scalar()
    assert json.loads(str(stored)) == ["could not sign", "ñ ok"]
    assert last_sync(client)["status"] == "failed"


def stats(services: Services) -> dict[str, tuple[int, str | None]]:
    with services.db.read() as conn:
        rows = conn.execute(
            "SELECT track_id, play_count, last_played_at FROM user_track_stats WHERE user_id = ?",
            (ANA,),
        ).fetchall()
    return {
        str(r["track_id"]): (
            int(str(r["play_count"])),
            None if r["last_played_at"] is None else str(r["last_played_at"]),
        )
        for r in rows
    }


def test_plays_are_merged_into_the_users_stats(client: TestClient, services: Services) -> None:
    device = register(client)
    plays = [
        {"trackId": track(1), "count": 2, "lastPlayedAt": "2026-10-05T20:00:00.000Z"},
        {"trackId": "unknown-track", "count": 1},  # not in the library: skipped, not an error
    ]
    assert send(client, device["id"], report(plays=plays)).status_code == 204
    assert stats(services) == {track(1): (2, "2026-10-05T20:00:00.000Z")}
    with services.db.read() as conn:
        row = conn.execute("SELECT submission, client FROM play_history").fetchone()
    assert row is not None
    assert (row["submission"], row["client"]) == (1, f"ipod:{device['id']}")


def test_plays_add_to_those_of_the_apps_and_keep_the_latest_time(
    client: TestClient, services: Services
) -> None:
    device = register(client)
    first = {"trackId": track(1), "count": 2, "lastPlayedAt": "2026-10-05T20:00:00.000Z"}
    older = {"trackId": track(1), "count": 1, "lastPlayedAt": "2026-10-01T10:00:00.000Z"}
    send(client, device["id"], report(plays=[first]))
    send(client, device["id"], report(plays=[older]))
    assert stats(services) == {track(1): (3, "2026-10-05T20:00:00.000Z")}


def test_a_replayed_report_counts_once(client: TestClient, services: Services) -> None:
    device = register(client)
    plays = [{"trackId": track(1), "count": 2, "lastPlayedAt": "2026-10-05T20:00:00.000Z"}]
    send(client, device["id"], report(plays=plays))
    send(client, device["id"], report(plays=plays))
    assert stats(services) == {track(1): (2, "2026-10-05T20:00:00.000Z")}


def test_a_play_with_no_time_or_one_in_the_future_counts_as_now(
    client: TestClient, services: Services
) -> None:
    device = register(client)
    plays = [
        {"trackId": track(1), "count": 1},
        {"trackId": track(2), "count": 1, "lastPlayedAt": "2099-01-01T00:00:00.000Z"},
    ]
    send(client, device["id"], report(plays=plays))
    assert stats(services) == {track(1): (1, NOW), track(2): (1, NOW)}


def test_another_users_report_never_touches_this_ones_stats(
    client: TestClient, services: Services
) -> None:
    ben = register(client, KEY_B, BEN_HEADERS)
    plays = [{"trackId": track(1), "count": 4, "lastPlayedAt": "2026-10-05T20:00:00.000Z"}]
    assert send(client, ben["id"], report(plays=plays), BEN_HEADERS).status_code == 204
    assert stats(services) == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "done"},
        {"added": -1},
        {"removed": 1.5},
        {"errors": ["x"] * 51},
        {"errors": ["x" * 301]},
        {"errors": "none"},
        {"startedAt": "yesterday"},
        {"startedAt": "2026-12-06T18:20:00"},  # no time zone
        {"finishedAt": "2026-12-06T18:10:00.000Z"},  # before it started
        {"plays": [{"trackId": track(1), "count": 0}]},
        {"plays": [{"trackId": track(1), "count": 100_001}]},
        {"plays": [{"trackId": track(1), "count": 1, "lastPlayedAt": "soon"}]},
        {"plays": [{"count": 1}]},
        {"plays": [{"trackId": track(1), "count": 1}] * 5001},
        {"extra": True},
    ],
)
def test_a_bad_report_is_refused_and_stores_nothing(
    client: TestClient, changes: dict[str, Any]
) -> None:
    device = register(client)
    response = send(client, device["id"], report(**changes))
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_parameter"
    assert last_sync(client) is None


def test_a_missing_field_or_a_list_is_refused(client: TestClient) -> None:
    device = register(client)
    body = report()
    del body["errors"]
    assert send(client, device["id"], body).status_code == 400
    assert send(client, device["id"], []).status_code == 400


def test_only_the_owner_reports(client: TestClient) -> None:
    device = register(client)
    assert send(client, device["id"], report(), BEN_HEADERS).status_code == 404
    assert last_sync(client) is None
