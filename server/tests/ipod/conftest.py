# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A server with every migration, two users and a small invented library."""

from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.conftest import CONTRACTS
from ultimatetunes.app import create_app
from ultimatetunes.core.authn import Principal
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services, build_services
from ultimatetunes.db import migrate
from ultimatetunes.errors import AuthenticationRequired
from ultimatetunes.ipod.derived import DerivedStatus
from ultimatetunes.ipod.fake import FakeDerivedCopies
from ultimatetunes.settings import Settings

ANA = "0199d6a2-4c1e-7b3a-9f10-2a6c8e01e001"
BEN = "0199d6a2-4c1e-7b3a-9f10-2a6c8e01e002"
ARTIST = "0199d6a2-4c1e-7b3a-9f10-2a6c8e021001"
ALBUM = "0199d6a2-4c1e-7b3a-9f10-2a6c8e012001"
OTHER_ALBUM = "0199d6a2-4c1e-7b3a-9f10-2a6c8e012002"
MINE = "0199d6a2-4c1e-7b3a-9f10-2a6c8e013001"  # Ana's private playlist
THEIRS = "0199d6a2-4c1e-7b3a-9f10-2a6c8e013002"  # Ben's private playlist
SHARED = "0199d6a2-4c1e-7b3a-9f10-2a6c8e013003"  # Ben's public playlist
WORKER_TOKEN = "w" * 40
WORKER = {"Authorization": f"Bearer {WORKER_TOKEN}"}
KEY_A = "a1" * 32
KEY_B = "b2" * 32
NOW = "2026-10-12T08:00:00.000Z"
HEADERS = {"X-Api-Key": "ana"}
BEN_HEADERS = {"X-Api-Key": "ben"}


def track(n: int) -> str:
    return f"0199d6a2-4c1e-7b3a-9f10-2a6c8e011{n:03d}"


class Keys:
    """The API key is the user's name; no key is a 401."""

    def authenticate_subsonic(
        self, params: Mapping[str, Sequence[str]], ip: str | None
    ) -> Principal:
        raise AssertionError

    def authenticate_api_key(
        self, header: str | None, query: str | None, ip: str | None
    ) -> Principal:
        key = header or query
        if key is None:
            raise AuthenticationRequired()
        return Principal(BEN if key == "ben" else ANA, key, "user")


def _seed(services: Services) -> None:
    with services.db.transaction() as tx:
        for user_id, name in ((ANA, "ana"), (BEN, "ben")):
            tx.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at, updated_at)"
                " VALUES (?, ?, 'x', 'user', ?, ?)",
                (user_id, name, NOW, NOW),
            )
        tx.execute(
            "INSERT INTO artists (id, name, name_norm, created_at, updated_at)"
            " VALUES (?, 'The Tide Tables', 'the tide tables', ?, ?)",
            (ARTIST, NOW, NOW),
        )
        for album, name in ((ALBUM, "Slack Water"), (OTHER_ALBUM, "Neap")):
            tx.execute(
                "INSERT INTO albums (id, artist_id, name, name_norm, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (album, ARTIST, name, name.lower(), NOW, NOW),
            )
        # 1..3 on the album in disc/track order (inserted shuffled), 4 on another album,
        # 5 without album, 6 not ready (pending), 7 merged.
        rows = [
            (1, "ready", ALBUM, 1, 2, "One"),
            (2, "ready", ALBUM, 1, 1, "Two"),
            (3, "ready", ALBUM, 2, 1, "Three"),
            (4, "ready", OTHER_ALBUM, 1, 1, "Four"),
            (5, "ready", None, None, None, "Five"),
            (6, "pending", ALBUM, 1, 3, "Six"),
            (7, "merged", ALBUM, 1, 4, "Seven"),
        ]
        for n, status, album_of, disc, number, title in rows:
            tx.execute(
                "INSERT INTO tracks (id, status, title, title_norm, artist_id, album_id,"
                " artist_name, album_name, track_number, disc_number, year, genre, duration_ms,"
                " path, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'The Tide Tables',"
                " ?, ?, ?, 2024, 'Pop', 214000, ?, ?, ?)",
                (
                    track(n),
                    status,
                    title,
                    title.lower(),
                    ARTIST,
                    album_of,
                    None if album_of is None else "Slack Water",
                    number,
                    disc,
                    f"a/{n}.opus" if status == "ready" else None,
                    NOW,
                    NOW,
                ),
            )
        for pid, owner, public, tracks in (
            (MINE, ANA, 0, (5, 4)),
            (THEIRS, BEN, 0, (3,)),
            (SHARED, BEN, 1, (2, 4)),
        ):
            tx.execute(
                "INSERT INTO playlists (id, owner_id, name, is_public, created_at, updated_at)"
                " VALUES (?, ?, 'List', ?, ?, ?)",
                (pid, owner, public, NOW, NOW),
            )
            for position, n in enumerate(tracks):
                tx.execute(
                    "INSERT INTO playlist_tracks (playlist_id, position, track_id, added_at)"
                    " VALUES (?, ?, ?, ?)",
                    (pid, position, track(n), NOW),
                )
        for user, n, at in ((ANA, 1, "2026-10-01"), (ANA, 5, "2026-10-02"), (BEN, 3, "2026-10-03")):
            tx.execute(
                "INSERT INTO starred_tracks (user_id, track_id, starred_at) VALUES (?, ?, ?)",
                (user, track(n), at),
            )


@pytest.fixture
def services(settings: Settings, clock: FakeClock) -> Iterator[Services]:
    configured = settings.model_copy(
        update={
            "migrations_dir": CONTRACTS / "db" / "migrations",
            "worker_token": SecretStr(WORKER_TOKEN),
        }
    )
    conn = migrate.connect(configured.database_file)
    migrate.migrate(conn, configured.migrations_dir, clock)
    conn.close()
    built = build_services(configured, clock)
    built.authenticator = Keys()
    _seed(built)
    yield built
    built.db.close()


@pytest.fixture
def derived_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "derived"
    root.mkdir()
    monkeypatch.setenv("UT_IPOD_DERIVED_DIR", str(root))
    return root


@pytest.fixture
def client(services: Services, derived_dir: Path) -> Iterator[TestClient]:
    with TestClient(create_app(services=services)) as test_client:
        yield test_client


@pytest.fixture
def fake(client: TestClient) -> FakeDerivedCopies:
    """Installs fake derived copies in the app (the seam T61 uses)."""
    copies = FakeDerivedCopies()
    client.app.state.ipod_derived = copies  # type: ignore[attr-defined]
    return copies


def ready(size: int = 1000, sha: str = "c" * 64) -> DerivedStatus:
    return DerivedStatus("ready", size, sha, 256)


def register(client: TestClient, key: str = KEY_A, headers: Mapping[str, str] = HEADERS) -> Any:
    response = client.post(
        "/ut/v1/ipod/devices",
        json={"name": "Ana's nano", "model": "nano7", "deviceKey": key},
        headers=headers,
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


def set_sources(
    client: TestClient,
    device_id: str,
    sources: list[dict[str, str]],
    max_bytes: int | None = None,
    headers: Mapping[str, str] = HEADERS,
) -> Any:
    response = client.put(
        f"/ut/v1/ipod/devices/{device_id}",
        json={"name": "Ana's nano", "sources": sources, "maxBytes": max_bytes},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()
