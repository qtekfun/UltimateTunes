# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The manifest: what the sources resolve to, the cap, the copies and the ETag."""

from typing import Any

from fastapi.testclient import TestClient

from tests.ipod.conftest import (
    ALBUM,
    BEN_HEADERS,
    HEADERS,
    MINE,
    OTHER_ALBUM,
    SHARED,
    THEIRS,
    ready,
    register,
    set_sources,
    track,
)
from ultimatetunes.core.services import Services
from ultimatetunes.ipod.derived import DerivedStatus
from ultimatetunes.ipod.fake import FakeDerivedCopies

BASE = "/ut/v1/ipod/devices"
STARRED = {"kind": "starred", "id": "starred"}


def manifest(client: TestClient, device_id: str, **headers: str) -> Any:
    response = client.get(f"{BASE}/{device_id}/manifest", headers={**HEADERS, **headers})
    assert response.status_code == 200, response.text
    return response


def ids(response: Any) -> list[str]:
    return [t["id"] for t in response.json()["tracks"]]


def test_a_device_without_sources_has_an_empty_manifest(
    client: TestClient, fake: FakeDerivedCopies
) -> None:
    device = register(client)
    response = manifest(client, device["id"])
    body = response.json()
    assert body["tracks"] == []
    assert (body["deviceId"], body["totalBytes"]) == (device["id"], 0)
    assert body["generatedAt"] == "2026-10-12T08:00:00.000Z"
    assert response.headers["etag"] == body["etag"]
    assert fake.requested == []


def test_sources_resolve_in_order_without_duplicates(
    client: TestClient, fake: FakeDerivedCopies
) -> None:
    device = register(client)
    set_sources(
        client,
        device["id"],
        [
            {"kind": "playlist", "id": MINE},  # 5, 4
            {"kind": "album", "id": ALBUM},  # 2, 1, 3 (6 pending and 7 merged are skipped)
            STARRED,  # 5 (again), 1 (again): nothing new
            {"kind": "album", "id": OTHER_ALBUM},  # 4 (again)
        ],
    )
    assert ids(manifest(client, device["id"])) == [track(n) for n in (5, 4, 2, 1, 3)]


def test_the_library_source_is_every_ready_song_once(client: TestClient) -> None:
    device = register(client)
    everything = {"kind": "library", "id": "library"}
    set_sources(client, device["id"], [everything])
    whole = ids(manifest(client, device["id"]))
    assert sorted(whole) == [track(n) for n in range(1, 6)]  # 6 pending, 7 merged
    set_sources(client, device["id"], [STARRED, everything])
    picked_first = ids(manifest(client, device["id"]))
    assert picked_first[:2] == [track(5), track(1)]
    assert sorted(picked_first) == sorted(whole)


def test_starred_are_the_callers_own_newest_first(client: TestClient) -> None:
    ana = register(client)
    set_sources(client, ana["id"], [STARRED])
    assert ids(manifest(client, ana["id"])) == [track(5), track(1)]
    ben = register(client, "b" * 64, BEN_HEADERS)
    set_sources(client, ben["id"], [STARRED], headers=BEN_HEADERS)
    assert ids(manifest(client, ben["id"], **BEN_HEADERS)) == [track(3)]


def test_a_playlist_of_another_user_is_only_followed_while_public(
    client: TestClient, services: Services
) -> None:
    device = register(client)
    set_sources(client, device["id"], [{"kind": "playlist", "id": SHARED}])
    assert ids(manifest(client, device["id"])) == [track(2), track(4)]
    with services.db.transaction() as tx:
        tx.execute("UPDATE playlists SET is_public = 0 WHERE id = ?", (SHARED,))
    assert ids(manifest(client, device["id"])) == []
    with services.db.transaction() as tx:  # a vanished source adds nothing either
        tx.execute("DELETE FROM playlists WHERE id = ?", (SHARED,))
    assert ids(manifest(client, device["id"])) == []
    assert THEIRS not in client.get(f"{BASE}/{device['id']}", headers=HEADERS).text


def test_a_track_carries_the_tags_to_write(client: TestClient) -> None:
    device = register(client)
    set_sources(client, device["id"], [{"kind": "album", "id": ALBUM}])
    first, *_ = manifest(client, device["id"]).json()["tracks"]
    assert first == {
        "id": track(2),
        "title": "Two",
        "artist": "The Tide Tables",
        "album": "Slack Water",
        "albumArtist": "The Tide Tables",
        "genre": "Pop",
        "trackNumber": 1,
        "discNumber": 1,
        "year": 2024,
        "durationMs": 214000,
        "coverArt": f"al-{ALBUM}",
        "derived": {"state": "pending"},
    }


def test_a_track_without_an_album_or_tags_keeps_the_required_fields(
    client: TestClient, services: Services
) -> None:
    with services.db.transaction() as tx:
        tx.execute(
            "UPDATE tracks SET genre = NULL, year = NULL, duration_ms = NULL WHERE id = ?",
            (track(5),),
        )
    device = register(client)
    set_sources(client, device["id"], [{"kind": "playlist", "id": MINE}])
    loose = manifest(client, device["id"]).json()["tracks"][0]
    assert loose["album"] == ""
    assert loose["durationMs"] == 0
    for absent in ("albumArtist", "genre", "year", "coverArt", "trackNumber", "discNumber"):
        assert absent not in loose


def test_copies_are_reported_and_only_pending_ones_are_requested(
    client: TestClient, fake: FakeDerivedCopies
) -> None:
    fake.copies |= {
        track(5): ready(1500, "a" * 64),
        track(4): DerivedStatus("failed"),
        track(2): ready(2500, "b" * 64),
    }
    device = register(client)
    set_sources(
        client, device["id"], [{"kind": "playlist", "id": MINE}, {"kind": "album", "id": ALBUM}]
    )
    body = manifest(client, device["id"]).json()
    states = {t["id"]: t["derived"] for t in body["tracks"]}
    assert states[track(5)] == {
        "state": "ready",
        "format": "m4a-aac",
        "bitrateKbps": 256,
        "sizeBytes": 1500,
        "sha256": "a" * 64,
    }
    assert states[track(4)] == {"state": "failed"}
    assert states[track(1)] == {"state": "pending"}
    assert body["totalBytes"] == 4000  # ready copies only
    assert sorted(fake.requested) == sorted([track(1), track(3)])


def test_the_cap_stops_adding_at_the_first_copy_that_does_not_fit(
    client: TestClient, fake: FakeDerivedCopies
) -> None:
    fake.copies |= {track(2): ready(400), track(1): ready(700), track(3): ready(100)}
    device = register(client)
    sources = [{"kind": "album", "id": ALBUM}]  # 2, 1, 3
    set_sources(client, device["id"], sources, max_bytes=1000)
    body = manifest(client, device["id"]).json()
    assert [t["id"] for t in body["tracks"]] == [track(2)]  # 400 + 700 > 1000; 3 is not skipped to
    assert body["totalBytes"] == 400
    assert fake.requested == []  # nothing past the cap is asked for
    set_sources(client, device["id"], sources, max_bytes=1100)  # exactly full is fine
    exact = manifest(client, device["id"]).json()
    assert ([t["id"] for t in exact["tracks"]], exact["totalBytes"]) == ([track(2), track(1)], 1100)
    set_sources(client, device["id"], sources, max_bytes=1200)
    full = manifest(client, device["id"]).json()
    assert [t["id"] for t in full["tracks"]] == [track(2), track(1), track(3)]
    set_sources(client, device["id"], sources, max_bytes=0)
    assert manifest(client, device["id"]).json()["tracks"] == []


def test_the_etag_follows_the_content_and_gets_304(
    client: TestClient, fake: FakeDerivedCopies
) -> None:
    device = register(client)
    set_sources(client, device["id"], [{"kind": "album", "id": ALBUM}])
    first = manifest(client, device["id"])
    etag = first.headers["etag"]
    assert etag.startswith('"m-')
    same = client.get(f"{BASE}/{device['id']}/manifest", headers={**HEADERS, "If-None-Match": etag})
    assert same.status_code == 304
    assert same.content == b""
    assert same.headers["etag"] == etag
    for header in (f"W/{etag}", f'"other", {etag}', "*"):
        again = client.get(
            f"{BASE}/{device['id']}/manifest", headers={**HEADERS, "If-None-Match": header}
        )
        assert again.status_code == 304
    stale = manifest(client, device["id"], **{"If-None-Match": '"m-0000"'})
    assert stale.json()["etag"] == etag
    # The same content is the same tag, a later time or not.
    assert manifest(client, device["id"]).headers["etag"] == etag
    fake.copies[track(2)] = ready(10)  # a copy became ready: the manifest changed
    changed = client.get(
        f"{BASE}/{device['id']}/manifest", headers={**HEADERS, "If-None-Match": etag}
    )
    assert changed.status_code == 200
    assert changed.headers["etag"] != etag


def test_without_t61_the_database_stand_in_records_what_was_asked(
    client: TestClient, services: Services
) -> None:
    device = register(client)
    set_sources(client, device["id"], [{"kind": "playlist", "id": MINE}])
    first = manifest(client, device["id"]).json()
    assert [t["derived"]["state"] for t in first["tracks"]] == ["pending", "pending"]
    manifest(client, device["id"])  # again: still one row each
    with services.db.read() as conn:
        rows = conn.execute(
            "SELECT track_id, state, format, bitrate_kbps FROM ipod_derived ORDER BY track_id"
        ).fetchall()
    assert [(r["track_id"], r["state"], r["format"], r["bitrate_kbps"]) for r in rows] == [
        (track(4), "pending", "m4a-aac", 256),
        (track(5), "pending", "m4a-aac", 256),
    ]


def test_the_database_stand_in_reads_ready_and_failed_rows(
    client: TestClient, services: Services
) -> None:
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
            " path, size_bytes, sha256, created_at, last_used_at)"
            " VALUES (?, 's', 'ready', 'm4a-aac', 192, 'x/5.m4a', 1234, ?, 'now', 'now')",
            (track(5), "d" * 64),
        )
        tx.execute(
            "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
            " failure, created_at, last_used_at)"
            " VALUES (?, 's', 'failed', 'm4a-aac', 256, 'encoder', 'now', 'now')",
            (track(4),),
        )
    device = register(client)
    set_sources(client, device["id"], [{"kind": "playlist", "id": MINE}])
    body = manifest(client, device["id"]).json()
    derived = {t["id"]: t["derived"] for t in body["tracks"]}
    assert derived[track(5)] == {
        "state": "ready",
        "bitrateKbps": 192,
        "format": "m4a-aac",
        "sizeBytes": 1234,
        "sha256": "d" * 64,
    }
    assert derived[track(4)] == {"state": "failed", "bitrateKbps": 256}
    assert body["totalBytes"] == 1234
