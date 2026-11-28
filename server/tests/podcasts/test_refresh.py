# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The scheduled refresh of followed shows."""

import asyncio
from datetime import timedelta
from typing import cast

import pytest
from fastapi.testclient import TestClient

from tests.podcasts.conftest import ANA, numbered, publish
from ultimatetunes.core.clock import FakeClock, format_ts
from ultimatetunes.core.services import Services
from ultimatetunes.errors import TunesError
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeInfo, ShowEpisode
from ultimatetunes.podcasts.fake import SHOW_ID, FakePodcastCatalog
from ultimatetunes.podcasts.refresh import Refresher
from ultimatetunes.podcasts.service import PodcastService
from ultimatetunes.podcasts.settings import PodcastSettings
from ultimatetunes.podcasts.web import with_refresh
from ultimatetunes.search.catalog import CatalogThrottled, CatalogUnavailable

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


HOUR = 3600
SETTINGS = PodcastSettings(
    podcast_refresh_interval_s=4 * HOUR, podcast_refresh_backoff_max_s=24 * HOUR
)
NEW = ShowEpisode("Nw000000001", "A new one", None, 600)


def refresher(services: Services, jitter: float = 0.0) -> Refresher:
    return Refresher(
        services.db, services.clock, services.podcasts, SETTINGS, jitter=lambda: jitter
    )


async def follow(services: Services) -> None:
    await PodcastService(services, SETTINGS).follow(ANA, f"ytpodcast:{SHOW_ID}")


def advance(services: Services, hours: float) -> None:
    cast("FakeClock", services.clock).advance(hours * HOUR)


def column(services: Services, sql: str) -> list[object]:
    with services.db.read() as conn:
        return [row["v"] for row in conn.execute(sql).fetchall()]


def state(services: Services) -> tuple[object, object]:
    return (
        column(services, "SELECT next_refresh_at AS v FROM podcast_shows")[0],
        column(services, "SELECT refresh_failures AS v FROM podcast_shows")[0],
    )


def ahead(services: Services, hours: float) -> str:
    return format_ts(services.clock.now() + timedelta(hours=hours))


async def test_only_due_followed_shows_are_checked(
    services: Services, fake: FakePodcastCatalog
) -> None:
    await follow(services)
    fake.calls.clear()
    assert await refresher(services).run_once() == 0
    advance(services, 6)
    assert await refresher(services).run_once() == 1
    assert fake.calls == ["show"]
    assert state(services) == (ahead(services, 4), 0)
    advance(services, 6)
    PodcastService(services).unfollow(ANA, f"ytpodcast:{SHOW_ID}")
    assert await refresher(services).run_once() == 0


def test_the_checks_are_spread(services: Services) -> None:
    assert refresher(services, 1.0).next_check() == ahead(services, 5)
    default = Refresher(services.db, services.clock, services.podcasts, SETTINGS)
    assert ahead(services, 4) <= default.next_check() <= ahead(services, 5)


def test_backoff(services: Services) -> None:
    waits = [refresher(services).backoff(n) / HOUR for n in (1, 2, 3, 4, 100)]
    assert waits == [4, 8, 16, 24, 24]


async def test_new_episodes_get_their_date(
    services: Services, fake: FakePodcastCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    await follow(services)
    published = services.clock.now() + timedelta(hours=7)

    async def info(video_id: str) -> EpisodeInfo:
        if video_id == "vid00000000":
            raise CatalogUnavailable()
        return EpisodeInfo(video_id, SHOW_ID, "A new one", None, 601, published)

    monkeypatch.setattr(fake, "episode_info", info)
    publish(fake, NEW, *numbered(1))
    advance(services, 6)
    await refresher(services).run_once()
    newest = PodcastService(services).newest(ANA, 5)
    assert [e.title for e in newest][:3] == ["A new one", "Number 0", "Slack water"]
    assert (newest[0].published_at, newest[0].duration_ms) == (format_ts(published), 601_000)
    assert newest[0].added_at == format_ts(services.clock.now())
    assert newest[1].published_at is None
    # A second check changes nothing and asks for no dates.
    advance(services, 6)
    await refresher(services).run_once()
    assert len(PodcastService(services).newest(ANA, 50)) == 5


async def test_a_page_update_keeps_the_exact_length(
    services: Services, fake: FakePodcastCatalog
) -> None:
    await follow(services)
    show = fake.shows[SHOW_ID]
    first, second, third = show.episodes
    fake.shows[SHOW_ID] = CatalogShow(
        SHOW_ID,
        "Tides",
        None,
        None,
        None,
        (
            ShowEpisode(first.video_id, "Renamed", None, 60),
            second,
            ShowEpisode(third.video_id, third.title, "Now described", 120),
        ),
    )
    advance(services, 6)
    await refresher(services).run_once()
    views = PodcastService(services).newest(ANA, 5)
    assert [(e.title, e.duration_ms) for e in views] == [
        ("Renamed", 4_380_000),
        ("The night pilot", 1_620_000),
        ("Fog signals", 120_000),
    ]
    assert (views[0].show_title, views[0].show_author) == ("Tides", "Harbour Radio Club")


async def test_failures_wait_longer(services: Services, fake: FakePodcastCatalog) -> None:
    await follow(services)
    fake.fail_with = CatalogUnavailable()
    for failures, wait in ((1, 4), (2, 8)):
        advance(services, 30)
        await refresher(services).run_once()
        assert state(services) == (ahead(services, wait), failures)
    fake.fail_with = None
    advance(services, 30)
    await refresher(services).run_once()
    assert state(services)[1] == 0


@pytest.mark.parametrize("where", ["show", "episode_info"])
async def test_throttling_stops_the_tick(
    services: Services, fake: FakePodcastCatalog, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    await follow(services)
    publish(fake, NEW)

    async def throttled(*_: object) -> None:
        raise CatalogThrottled()

    monkeypatch.setattr(fake, where, throttled)
    advance(services, 6)
    assert await refresher(services).run_once() == 0
    due, failures = state(services)
    assert failures == 0
    assert due == format_ts(services.clock.now() + timedelta(minutes=10))


async def test_refresh_on_request(services: Services, client: TestClient) -> None:
    await follow(services)
    before = state(services)[0]
    assert client.get("/rest/refreshPodcasts", params={"f": "json"}).status_code == 200
    assert state(services)[0] == before  # checked less than an hour ago
    advance(services, 2)
    r = client.get("/rest/refreshPodcasts", params={"f": "json"})
    assert r.json()["subsonic-response"]["status"] == "ok"
    assert state(services)[0] == format_ts(services.clock.now())


async def test_the_loop_runs_with_the_app_and_survives_errors(
    services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import asynccontextmanager  # noqa: PLC0415

    target = refresher(services)
    calls: list[int] = []
    twice = asyncio.Event()

    async def failing() -> int:
        calls.append(1)
        if len(calls) > 1:
            twice.set()
        raise TunesError("boom")

    monkeypatch.setattr(target, "run_once", failing)

    @asynccontextmanager
    async def inner(_app: object):  # type: ignore[no-untyped-def]
        yield None

    async with with_refresh(inner, target, 0.001)(None):
        await asyncio.wait_for(twice.wait(), 5)
    assert len(calls) >= 2
