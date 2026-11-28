# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`GuardedPodcastCatalog`: podcasts under the music catalog's guard (`search.guard`), so they
share its request budget, per-user budget, circuit breaker and single flight.

Show pages are kept only a few minutes: a refresh must see new episodes. Searches are not
charged to the per-user catalog budget here (`podcasts.service` charges the search bucket).
"""

import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime
from math import ceil
from typing import Any, cast

from ultimatetunes.core.clock import Clock
from ultimatetunes.podcasts.catalog import (
    CatalogShow,
    EpisodeHit,
    EpisodeInfo,
    PodcastCatalog,
    ShowEpisode,
    ShowHit,
)
from ultimatetunes.podcasts.fake import FakePodcastCatalog
from ultimatetunes.search.catalog import MusicCatalog, Thumbnail
from ultimatetunes.search.guard import DAY, SEARCH_PAGE, TTL_SEARCH, GuardedCatalog
from ultimatetunes.search.settings import SearchSettings
from ultimatetunes.search.text import normalize
from ultimatetunes.settings import Settings

TTL_SHOW = 600.0
TTL_EPISODE = 7 * DAY
# Episodes of the first request of a show page, then of each further one (T40).
FIRST_PAGE = 20
NEXT_PAGE = 100


def encode(value: object) -> str:
    data: object
    if isinstance(value, list):
        data = [asdict(cast("Any", v)) for v in value]
    else:
        data = asdict(cast("Any", value))
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False, default=_iso)


def _iso(value: date | datetime) -> str:
    return value.isoformat()


def _thumb(data: dict[str, Any] | None) -> Thumbnail | None:
    return None if data is None else Thumbnail(**data)


def _record[T](cls: Callable[..., T], data: dict[str, Any]) -> T:
    return cls(**{**data, "thumbnail": _thumb(data["thumbnail"])})


def decode_show_hits(raw: str) -> list[ShowHit]:
    return [_record(ShowHit, d) for d in json.loads(raw)]


def decode_episode_hits(raw: str) -> list[EpisodeHit]:
    return [
        _record(
            EpisodeHit,
            {
                **d,
                "published_on": date.fromisoformat(d["published_on"])
                if d["published_on"]
                else None,
            },
        )
        for d in json.loads(raw)
    ]


def decode_show(raw: str) -> CatalogShow:
    data = json.loads(raw)
    episodes = tuple(_record(ShowEpisode, e) for e in data["episodes"])
    return _record(CatalogShow, {**data, "episodes": episodes})


def decode_episode_info(raw: str) -> EpisodeInfo:
    data = json.loads(raw)
    published = data["published_at"]
    return _record(
        EpisodeInfo,
        {**data, "published_at": datetime.fromisoformat(published) if published else None},
    )


def page_requests(limit: int) -> int:
    """Requests a show page of `limit` episodes costs."""
    return 1 + ceil(max(0, limit - FIRST_PAGE) / NEXT_PAGE)


class GuardedPodcastCatalog:
    def __init__(self, inner: PodcastCatalog, guard: GuardedCatalog) -> None:
        self._inner = inner
        self._guard = guard

    async def search_shows(self, query: str, limit: int) -> list[ShowHit]:
        found = await self._guard.lookup(
            f"podcast:search:shows:{normalize(query)}",
            TTL_SEARCH,
            lambda: self._inner.search_shows(query, SEARCH_PAGE),
            decode_show_hits,
            encode=encode,
            metered=False,
        )
        return found[:limit]

    async def search_episodes(self, query: str, limit: int) -> list[EpisodeHit]:
        found = await self._guard.lookup(
            f"podcast:search:episodes:{normalize(query)}",
            TTL_SEARCH,
            lambda: self._inner.search_episodes(query, SEARCH_PAGE),
            decode_episode_hits,
            encode=encode,
            metered=False,
        )
        return found[:limit]

    async def show(self, playlist_id: str, limit: int) -> CatalogShow:
        return await self._guard.lookup(
            f"podcast:show:{playlist_id}:{limit}",
            TTL_SHOW,
            lambda: self._inner.show(playlist_id, limit),
            decode_show,
            encode=encode,
            cost=page_requests(limit),
        )

    async def episode_info(self, video_id: str) -> EpisodeInfo:
        return await self._guard.lookup(
            f"podcast:episode:{video_id}",
            TTL_EPISODE,
            lambda: self._inner.episode_info(video_id),
            decode_episode_info,
            encode=encode,
            cost=2,  # the episode page and the player response
        )


def build_podcast_catalog(settings: Settings, music: MusicCatalog, clock: Clock) -> PodcastCatalog:
    """The fake with `UT_FAKE_YOUTUBE=true` (the music catalog is then the fake too), else
    ytmusicapi behind the guard the music catalog already has."""
    if settings.fake_youtube or not isinstance(music, GuardedCatalog):
        return FakePodcastCatalog()
    # Imported here: ytmusicapi is only needed for the real catalog.
    from ultimatetunes.podcasts.ytmusic import YTMusicPodcastCatalog  # noqa: PLC0415

    return GuardedPodcastCatalog(YTMusicPodcastCatalog.build(SearchSettings(), clock), music)
