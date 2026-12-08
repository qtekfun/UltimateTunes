# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Download of a derived file: only ready copies of the caller's own tracks, with Range."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.ipod.conftest import (
    ALBUM,
    BEN_HEADERS,
    HEADERS,
    MINE,
    SHARED,
    register,
    set_sources,
    track,
)
from ultimatetunes.core.services import Services

DATA = bytes(range(256)) * 4  # 1024 bytes


def url(n: int) -> str:
    return f"/ut/v1/ipod/tracks/{track(n)}/derived"


def put_copy(
    services: Services, derived_dir: Path, n: int, *, path: str | None = None, state: str = "ready"
) -> None:
    rel = path or f"{n}.m4a"
    if path is None:
        (derived_dir / rel).write_bytes(DATA)
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
            " path, size_bytes, sha256, created_at, last_used_at)"
            " VALUES (?, 's', ?, 'm4a-aac', 256, ?, ?, ?, 'then', 'then')",
            (track(n), state, rel, len(DATA), "e" * 64),
        )


@pytest.fixture
def device(client: TestClient) -> str:
    created = register(client)
    set_sources(client, created["id"], [{"kind": "album", "id": ALBUM}])
    return str(created["id"])


def test_the_ready_file_is_sent_whole(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    put_copy(services, derived_dir, 1)
    response = client.get(url(1), headers=HEADERS)
    assert response.status_code == 200
    assert response.content == DATA
    assert response.headers["content-type"] == "audio/mp4"
    assert response.headers["content-length"] == str(len(DATA))
    assert response.headers["accept-ranges"] == "bytes"


def test_a_range_gets_a_part(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    put_copy(services, derived_dir, 1)
    part = client.get(url(1), headers={**HEADERS, "Range": "bytes=10-19"})
    assert part.status_code == 206
    assert part.content == DATA[10:20]
    assert part.headers["content-range"] == f"bytes 10-19/{len(DATA)}"
    tail = client.get(url(1), headers={**HEADERS, "Range": "bytes=-4"})
    assert tail.content == DATA[-4:]
    beyond = client.get(url(1), headers={**HEADERS, "Range": f"bytes={len(DATA)}-"})
    assert beyond.status_code == 416


def test_a_copy_that_is_not_ready_is_not_found(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    assert client.get(url(1), headers=HEADERS).json()["code"] == "not_found"  # no copy at all
    put_copy(services, derived_dir, 2, state="pending", path="2.m4a")
    put_copy(services, derived_dir, 3, state="failed", path="3.m4a")
    for n in (2, 3):
        assert client.get(url(n), headers=HEADERS).status_code == 404


def test_a_track_the_caller_does_not_keep_is_not_found(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    put_copy(services, derived_dir, 4)  # on another album: on none of Ana's devices
    assert client.get(url(4), headers=HEADERS).status_code == 404
    put_copy(services, derived_dir, 1)
    assert client.get(url(1), headers=BEN_HEADERS).status_code == 404  # Ben keeps nothing
    ben = register(client, "b" * 64, BEN_HEADERS)
    set_sources(client, ben["id"], [{"kind": "album", "id": ALBUM}], headers=BEN_HEADERS)
    assert client.get(url(1), headers=BEN_HEADERS).status_code == 200  # now he does


def test_every_kind_of_source_makes_the_track_reachable(
    client: TestClient, services: Services, derived_dir: Path
) -> None:
    put_copy(services, derived_dir, 5)
    put_copy(services, derived_dir, 2)
    created = register(client)
    assert client.get(url(5), headers=HEADERS).status_code == 404
    set_sources(client, created["id"], [{"kind": "track", "id": track(5)}])
    assert client.get(url(5), headers=HEADERS).status_code == 200
    assert client.get(url(2), headers=HEADERS).status_code == 404
    set_sources(client, created["id"], [{"kind": "starred", "id": "starred"}])
    assert client.get(url(5), headers=HEADERS).status_code == 200
    set_sources(client, created["id"], [{"kind": "playlist", "id": MINE}])
    assert client.get(url(5), headers=HEADERS).status_code == 200
    assert client.get(url(2), headers=HEADERS).status_code == 404
    set_sources(client, created["id"], [{"kind": "playlist", "id": SHARED}])
    assert client.get(url(2), headers=HEADERS).status_code == 200
    with services.db.transaction() as tx:  # no longer public: no longer reachable
        tx.execute("UPDATE playlists SET is_public = 0 WHERE id = ?", (SHARED,))
    assert client.get(url(2), headers=HEADERS).status_code == 404
    set_sources(client, created["id"], [{"kind": "library", "id": "library"}])
    assert client.get(url(2), headers=HEADERS).status_code == 200


@pytest.mark.parametrize("bad", ["../../etc/passwd", "/etc/passwd", "a//b.m4a", "a\\b.m4a"])
def test_a_path_outside_the_derived_root_is_never_read(
    client: TestClient, services: Services, derived_dir: Path, device: str, bad: str
) -> None:
    put_copy(services, derived_dir, 1, path=bad)
    (derived_dir.parent / "passwd").write_bytes(b"secret")
    assert client.get(url(1), headers=HEADERS).status_code == 404


def test_a_symlink_out_of_the_root_is_never_followed(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    outside = derived_dir.parent / "outside.m4a"
    outside.write_bytes(b"secret")
    (derived_dir / "link.m4a").symlink_to(outside)
    put_copy(services, derived_dir, 1, path="link.m4a")
    assert client.get(url(1), headers=HEADERS).status_code == 404


def test_a_file_that_is_gone_is_not_found(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    put_copy(services, derived_dir, 1, path="missing.m4a")
    assert client.get(url(1), headers=HEADERS).status_code == 404


def test_a_download_counts_as_a_use(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    put_copy(services, derived_dir, 1)
    assert client.get(url(1), headers=HEADERS).status_code == 200
    with services.db.read() as conn:
        used = conn.execute("SELECT last_used_at FROM ipod_derived").scalar()
    assert used == "2026-10-12T08:00:00.000Z"


def test_the_newest_ready_copy_is_the_one_sent(
    client: TestClient, services: Services, derived_dir: Path, device: str
) -> None:
    (derived_dir / "old.m4a").write_bytes(b"old")
    (derived_dir / "new.m4a").write_bytes(b"new!")
    copies = (("s1", "2026-01-01", "old.m4a", 3), ("s2", "2026-02-01", "new.m4a", 4))
    with services.db.transaction() as tx:
        for sha, created, rel, size in copies:
            tx.execute(
                "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
                " path, size_bytes, sha256, created_at, last_used_at)"
                " VALUES (?, ?, 'ready', 'm4a-aac', 256, ?, ?, ?, ?, ?)",
                (track(1), sha, rel, size, "f" * 64, created, created),
            )
    assert client.get(url(1), headers=HEADERS).content == b"new!"
