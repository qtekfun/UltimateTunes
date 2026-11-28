# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""ytmusicapi shapes (spike T40), the catalog on them, and the guard."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from typing import Any, cast

import pytest

from ultimatetunes.core.cache import SqliteTtlCache
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.inflight import MemoryInFlight
from ultimatetunes.core.ratelimit import SqliteRateLimiter
from ultimatetunes.db import Database
from ultimatetunes.podcasts import guard, parse
from ultimatetunes.podcasts.fake import SHOW_ID, SLACK_WATER, FakePodcastCatalog
from ultimatetunes.podcasts.ytmusic import YTMusicPodcastCatalog
from ultimatetunes.search.catalog import CatalogNotFound, CatalogParseError
from ultimatetunes.search.guard import GuardedCatalog
from ultimatetunes.search.settings import SearchSettings
from ultimatetunes.search.ytmusic import YTMusicBackend
from ultimatetunes.settings import Settings

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


IMAGE = {"url": "https://i.ytimg.com/vi/x/hqdefault.jpg", "width": 480, "height": 360}
SHOW_HIT = {"title": "Tide Tables", "browseId": "MPSPPLabc", "thumbnails": [IMAGE]}
EPISODE_HIT = {
    "title": "Slack water",
    "videoId": SLACK_WATER,
    "date": "Oct 30, 2024",
    "podcast": {"id": "MPSPPLabc", "name": "Tide Tables"},
    "thumbnails": [IMAGE],
}
PAGE = {
    "title": "Tide Tables",
    "author": {"name": "Harbour Radio Club", "id": "UCabc"},
    "description": "About harbours.",
    "thumbnails": [IMAGE],
    "episodes": [
        {
            "videoId": SLACK_WATER,
            "title": "Slack water",
            "duration": "1 hr 16 min",
            "date": "1.2K views",
            "description": "0:00 Welcome",
        },
        {"videoId": None, "title": "Gone"},
        {"videoId": SLACK_WATER, "title": "Twice"},
    ],
}
EPISODE = {
    "title": "Slack water",
    "playlistId": "MPSPPLabc",
    "description": ["How a harbour ", "keeps time."],
    "duration": "58 min",
    "date": "3 views",
}
SONG = {
    "videoDetails": {"lengthSeconds": "3501"},
    "microformat": {"microformatDataRenderer": {"publishDate": "2026-11-26T06:00:00+01:00"}},
}


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("58 min", 3480), ("1 hr", 3600), ("13 min 32 sec", 812), ("1.2K views", None), (None, None)],
)
def test_durations(text: str | None, seconds: int | None) -> None:
    assert parse.duration_s(text) == seconds


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("4d ago", date(2026, 11, 24)),
        ("3h ago", date(2026, 11, 28)),
        ("Nov 15", date(2026, 11, 15)),
        ("Dec 24", date(2025, 12, 24)),
        ("Oct 30, 2024", date(2024, 10, 30)),
        ("yesterday", None),
        (None, None),
    ],
)
def test_search_dates(text: str | None, day: date | None) -> None:
    assert parse.search_date(text, date(2026, 11, 28)) == day


def test_hits_skip_what_cannot_be_used() -> None:
    shows = parse.search_shows([SHOW_HIT, {"title": "No id"}, {"browseId": "MPSPPLz"}])
    assert [(s.playlist_id, s.author) for s in shows] == [("PLabc", None)]
    episodes = parse.search_episodes(
        [EPISODE_HIT, {**EPISODE_HIT, "isAvailable": False}, {"videoId": "x"}], date(2026, 1, 1)
    )
    assert [(e.show_id, e.published_on) for e in episodes] == [("PLabc", date(2024, 10, 30))]


def test_a_show_page_ignores_the_view_count() -> None:
    show = parse.show(PAGE, "PLabc")
    assert show.author == "Harbour Radio Club"
    assert [(e.title, e.duration_s) for e in show.episodes] == [("Slack water", 4560)]


def test_wrong_shapes_are_parse_errors() -> None:
    with pytest.raises(CatalogParseError):
        parse.show({}, "PLabc")
    with pytest.raises(CatalogParseError):
        parse.search_shows({"not": "a list"})
    with pytest.raises(CatalogNotFound):
        parse.episode_info({"title": "No show"}, {}, SLACK_WATER)


def test_episode_info() -> None:
    info = parse.episode_info(EPISODE, SONG, SLACK_WATER)
    assert (info.show_id, info.duration_s) == ("PLabc", 3501)
    assert info.published_at == datetime(2026, 11, 26, 5, 0, tzinfo=UTC)
    assert info.description == "How a harbour keeps time."
    bare = parse.episode_info(
        {**EPISODE, "playlistId": None, "author": {"id": "MPSPPLz"}},
        {"microformat": {"microformatDataRenderer": {"publishDate": "soon"}}},
        SLACK_WATER,
    )
    assert (bare.show_id, bare.duration_s, bare.published_at) == ("PLz", 3480, None)
    naive = {"microformat": {"microformatDataRenderer": {"publishDate": "2026-11-26"}}}
    assert parse.episode_info(EPISODE, naive, SLACK_WATER).published_at == datetime(
        2026, 11, 26, tzinfo=UTC
    )


class Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def search(self, query: str, *, filter: str, limit: int) -> list[dict[str, Any]]:  # noqa: A002
        self.calls.append(("search", filter))
        return [SHOW_HIT] if filter == "podcasts" else [EPISODE_HIT]

    def get_podcast(self, playlist_id: str, limit: int) -> dict[str, Any]:
        if playlist_id == "PLgone":
            raise KeyError("contents")
        return PAGE

    def get_episode(self, video_id: str) -> dict[str, Any]:
        return EPISODE

    def get_song(self, video_id: str) -> dict[str, Any]:
        return SONG


async def test_the_catalog_on_ytmusicapi() -> None:
    fake_client = Client()
    with ThreadPoolExecutor(1) as executor:
        catalog = YTMusicPodcastCatalog(
            YTMusicBackend(lambda: cast("Any", fake_client)), executor, FakeClock()
        )
        assert (await catalog.search_shows("tide", 20))[0].playlist_id == "PLabc"
        assert (await catalog.search_episodes("tide", 20))[0].video_id == SLACK_WATER
        assert (await catalog.show("PLabc", 20)).title == "Tide Tables"
        assert (await catalog.episode_info(SLACK_WATER)).duration_s == 3501
        for call in (
            catalog.show("PLgone", 20),
            catalog.show("a b", 20),
            catalog.episode_info("short"),
        ):
            with pytest.raises(CatalogNotFound):
                await call
    assert fake_client.calls == [("search", "podcasts"), ("search", "episodes")]


async def test_the_guard_caches_under_the_music_budgets(db: Database, clock: FakeClock) -> None:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.advance(seconds)

    music = GuardedCatalog(
        cast("Any", None),
        cache=SqliteTtlCache(db, clock),
        limiter=SqliteRateLimiter(db, clock),
        inflight=MemoryInFlight(),
        settings=SearchSettings(ytm_rate_per_s=1, ytm_burst=6),
        sleep=sleep,
    )
    inner = FakePodcastCatalog()
    catalog = guard.GuardedPodcastCatalog(inner, music)
    for _ in range(2):
        shows = await catalog.search_shows("tide", 5)
        episodes = await catalog.search_episodes("tide", 5)
        show = await catalog.show(SHOW_ID, 20)
        info = await catalog.episode_info(SLACK_WATER)
    assert inner.calls == ["search_shows", "search_episodes", "show", "episode_info"]
    # Cached records come back as they were.
    assert shows == await inner.search_shows("tide", 5)
    assert episodes == await inner.search_episodes("tide", 5)
    assert show == await inner.show(SHOW_ID, 20)
    assert info == await inner.episode_info(SLACK_WATER)
    assert slept == []
    # Five tokens are gone (two for the episode): a long show page (six more) has to wait.
    await catalog.show(SHOW_ID, 500)
    assert slept


def test_requests_of_a_page() -> None:
    assert [guard.page_requests(n) for n in (1, 20, 21, 120, 500)] == [1, 1, 2, 2, 6]


def test_which_catalog_is_built(settings: Settings, db: Database) -> None:
    clock = FakeClock()
    assert isinstance(
        guard.build_podcast_catalog(settings, cast("Any", None), clock), FakePodcastCatalog
    )
    music = GuardedCatalog(
        cast("Any", None),
        cache=SqliteTtlCache(db, clock),
        limiter=SqliteRateLimiter(db, clock),
        inflight=MemoryInFlight(),
        settings=SearchSettings(),
    )
    real = settings.model_copy(update={"fake_youtube": False})
    assert isinstance(guard.build_podcast_catalog(real, music, clock), guard.GuardedPodcastCatalog)
