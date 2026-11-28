# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""New episodes of a followed show download on their own (T43)."""

from datetime import timedelta
from typing import cast

import pytest

from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services
from ultimatetunes.errors import RateLimited
from ultimatetunes.podcasts.auto import AutoDownloader
from ultimatetunes.podcasts.catalog import EpisodeInfo, ShowEpisode
from ultimatetunes.podcasts.fake import SHOW_ID, FakePodcastCatalog
from ultimatetunes.podcasts.refresh import Refresher
from ultimatetunes.podcasts.service import PodcastService
from ultimatetunes.podcasts.settings import PodcastSettings

from .conftest import ANA, BEN, numbered, publish

pytestmark = pytest.mark.anyio

HOUR = 3600
SETTINGS = PodcastSettings(podcast_refresh_interval_s=4 * HOUR)
NEW = ShowEpisode("Nw000000001", "A new one", None, 600)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def clock(services: Services) -> FakeClock:
    return cast("FakeClock", services.clock)


async def follow(services: Services, user: str = ANA, *, auto: bool = True) -> None:
    await PodcastService(services, SETTINGS).follow(user, f"ytpodcast:{SHOW_ID}", auto=auto)


async def refresh(services: Services, hours: float = 6) -> None:
    clock(services).advance(hours * HOUR)
    auto = AutoDownloader(services.db, services.jobs)
    await Refresher(
        services.db, services.clock, services.podcasts, SETTINGS, jitter=lambda: 0, auto=auto
    ).run_once()


def jobs(services: Services) -> list[tuple[str, str, int]]:
    with services.db.read() as conn:
        rows = conn.execute(
            "SELECT e.title, j.requested_by, j.priority FROM jobs j"
            " JOIN podcast_episodes e ON e.id = j.episode_id ORDER BY e.title"
        ).fetchall()
    return [(str(r["title"]), str(r["requested_by"]), int(str(r["priority"]))) for r in rows]


def marked(services: Services) -> int:
    with services.db.read() as conn:
        sql = "SELECT COUNT(*) FROM podcast_episodes WHERE auto_from IS NOT NULL"
        return int(str(conn.execute(sql).scalar()))


async def test_a_new_episode_is_queued_once(services: Services, fake: FakePodcastCatalog) -> None:
    await follow(services)
    await refresh(services)
    assert (jobs(services), marked(services)) == ([], 0)  # the first page is not new
    publish(fake, NEW)
    await refresh(services)
    assert jobs(services) == [("A new one", ANA, 1)]
    assert marked(services) == 0
    # Freed (or cancelled): it does not come back on its own.
    with services.db.transaction() as conn:
        conn.execute("DELETE FROM jobs")
        conn.execute("UPDATE podcast_episodes SET state = 'remote'")
    await refresh(services)
    assert jobs(services) == []


async def test_without_automatic_download_nothing_is_queued(
    services: Services, fake: FakePodcastCatalog
) -> None:
    await follow(services, auto=False)
    publish(fake, NEW)
    await refresh(services)
    assert (jobs(services), marked(services)) == ([], 0)


async def test_turned_on_later_takes_only_what_is_published_after(
    services: Services, fake: FakePodcastCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    await follow(services, auto=False)
    old = services.clock.now() + timedelta(hours=1)
    clock(services).advance(2 * HOUR)
    await follow(services)
    later = services.clock.now() + timedelta(hours=1)
    dates = {"vid00000000": later, "vid00000001": old}

    async def info(video_id: str) -> EpisodeInfo:
        return EpisodeInfo(video_id, SHOW_ID, "x", None, 60, dates[video_id])

    monkeypatch.setattr(fake, "episode_info", info)
    publish(fake, *numbered(2))
    await refresh(services)
    assert [title for title, _, _ in jobs(services)] == ["Number 0"]
    assert marked(services) == 0


async def test_an_episode_stored_by_another_follow_is_still_queued(
    services: Services, fake: FakePodcastCatalog
) -> None:
    await follow(services)
    publish(fake, NEW)
    clock(services).advance(48 * HOUR)
    await follow(services, BEN, auto=False)  # may store the page before the refresh does
    await refresh(services)
    assert jobs(services) == [("A new one", ANA, 1)]


async def test_a_refusal_by_the_limits_is_tried_again(
    services: Services, fake: FakePodcastCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    await follow(services)
    publish(fake, NEW)
    enqueue = services.jobs.enqueue_episode_in

    def refuse(*args: object, **kwargs: object) -> None:
        raise RateLimited(60, "no allowance")

    monkeypatch.setattr(services.jobs, "enqueue_episode_in", refuse)
    await refresh(services)
    assert (jobs(services), marked(services)) == ([], 1)
    monkeypatch.setattr(services.jobs, "enqueue_episode_in", enqueue)
    await refresh(services)
    assert (len(jobs(services)), marked(services)) == (1, 0)


async def test_an_episode_over_the_limit_is_dropped(
    services: Services, fake: FakePodcastCatalog
) -> None:
    await follow(services)
    publish(fake, ShowEpisode("Lg000000001", "Endless", None, 100 * HOUR))
    await refresh(services)
    assert (jobs(services), marked(services)) == ([], 0)
