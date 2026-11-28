# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`PodcastCatalog` on ytmusicapi, anonymous (spike T40). Same session rules as the music
catalog (`search.ytmusic`): only `https://music.youtube.com`, one `YTMusic` per thread.
Caching, budgets and the breaker live in `podcasts.guard`.
"""

import asyncio
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor

from ultimatetunes.core.clock import Clock
from ultimatetunes.ids.virtual import is_browse_id, is_video_id
from ultimatetunes.podcasts import parse
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeHit, EpisodeInfo, ShowHit
from ultimatetunes.search.catalog import CatalogNotFound
from ultimatetunes.search.settings import SearchSettings
from ultimatetunes.search.ytmusic import YTMusicBackend, map_error, ytmusic_factory

# Podcast pages are long; two threads are enough beside the music catalog's own pool.
THREADS = 2


class YTMusicPodcastCatalog:
    def __init__(self, backend: YTMusicBackend, executor: Executor, clock: Clock) -> None:
        self._backend = backend
        self._executor = executor
        self._clock = clock

    @classmethod
    def build(cls, settings: SearchSettings, clock: Clock) -> "YTMusicPodcastCatalog":
        """Nothing is contacted until the first call."""
        executor = ThreadPoolExecutor(THREADS, thread_name_prefix="ytpodcast")
        return cls(YTMusicBackend(ytmusic_factory(settings)), executor, clock)

    async def _run[T](self, work: Callable[[], T], *, lookup: bool) -> T:
        def call() -> T:
            try:
                return work()
            except Exception as error:
                mapped = map_error(error, lookup=lookup)
                if mapped is error:
                    raise
                raise mapped from error

        return await asyncio.get_running_loop().run_in_executor(self._executor, call)

    async def search_shows(self, query: str, limit: int) -> list[ShowHit]:
        b = self._backend
        return await self._run(
            lambda: parse.search_shows(b.client().search(query, filter="podcasts", limit=limit)),
            lookup=False,
        )

    async def search_episodes(self, query: str, limit: int) -> list[EpisodeHit]:
        b = self._backend
        today = self._clock.now().date()
        return await self._run(
            lambda: parse.search_episodes(
                b.client().search(query, filter="episodes", limit=limit), today
            ),
            lookup=False,
        )

    async def show(self, playlist_id: str, limit: int) -> CatalogShow:
        if not is_browse_id(playlist_id):
            raise CatalogNotFound()
        b = self._backend
        return await self._run(
            lambda: parse.show(b.client().get_podcast(playlist_id, limit=limit), playlist_id),
            lookup=True,
        )

    async def episode_info(self, video_id: str) -> EpisodeInfo:
        if not is_video_id(video_id):
            raise CatalogNotFound()
        b = self._backend
        return await self._run(
            lambda: parse.episode_info(
                b.client().get_episode(video_id), b.client().get_song(video_id), video_id
            ),
            lookup=True,
        )
