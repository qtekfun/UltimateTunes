# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A server with every migration, two users and the fake podcast catalog."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ultimatetunes.app import create_app
from ultimatetunes.core.authn import Principal
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services, build_services
from ultimatetunes.db import migrate
from ultimatetunes.podcasts.catalog import ShowEpisode
from ultimatetunes.podcasts.fake import SHOW_ID, FakePodcastCatalog
from ultimatetunes.settings import Settings

MIGRATIONS = Path(__file__).resolve().parents[3] / "contracts" / "db" / "migrations"
ANA = "0199d6a2-4c1e-7b3a-9f10-2a6c8e01e001"
BEN = "0199d6a2-4c1e-7b3a-9f10-2a6c8e01e002"
NOW = "2026-10-12T08:00:00.000Z"


class Keys:
    """The API key is the user's name."""

    def authenticate_subsonic(
        self, params: Mapping[str, Sequence[str]], ip: str | None
    ) -> Principal:
        return self._user((params.get("apiKey") or ["ana"])[0])

    def authenticate_api_key(
        self, header: str | None, query: str | None, ip: str | None
    ) -> Principal:
        return self._user(header or query or "ana")

    @staticmethod
    def _user(name: str) -> Principal:
        return Principal(BEN if name == "ben" else ANA, name, "user")


@pytest.fixture
def fake() -> FakePodcastCatalog:
    return FakePodcastCatalog()


@pytest.fixture
def services(settings: Settings, fake: FakePodcastCatalog) -> Iterator[Services]:
    clock = FakeClock()
    conn = migrate.connect(settings.database_file)
    migrate.migrate(conn, MIGRATIONS, clock)
    conn.close()
    built = build_services(settings, clock)
    built.podcasts = fake
    built.authenticator = Keys()
    with built.db.transaction() as tx:
        for user_id, name in ((ANA, "ana"), (BEN, "ben")):
            tx.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at, updated_at)"
                " VALUES (?, ?, 'x', 'user', ?, ?)",
                (user_id, name, NOW, NOW),
            )
    yield built
    built.db.close()


@pytest.fixture
def client(services: Services) -> Iterator[TestClient]:
    with TestClient(create_app(services=services)) as test_client:
        yield test_client


def publish(fake: FakePodcastCatalog, *episodes: ShowEpisode) -> None:
    """Puts `episodes` (newest first) on top of the fake show."""
    show = fake.shows[SHOW_ID]
    fake.shows[SHOW_ID] = replace(show, episodes=(*episodes, *show.episodes))


def numbered(count: int, start: int = 0) -> tuple[ShowEpisode, ...]:
    return tuple(ShowEpisode(f"vid{n:08d}", f"Number {n}") for n in range(start, start + count))
