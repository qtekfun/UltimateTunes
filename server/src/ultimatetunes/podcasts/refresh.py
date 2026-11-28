# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Scheduled refresh of followed shows (docs/podcasts.md, "Refresh").

Every tick the api takes the followed shows that are due, one at a time. A show is claimed in
the database before it is checked, so several replicas never check it at once. The next check is
one interval away plus up to a quarter of it (shows spread out); a failing show waits twice as
long each time, up to a maximum. While YouTube Music is throttling or the request budget is used
up, the tick stops and nothing is held against the shows. Requests are not charged to any user.
A tick ends by queueing the new episodes that followers want downloaded (`auto`).
"""

import asyncio
import logging
import secrets
from collections.abc import Callable
from datetime import timedelta

from starlette.concurrency import run_in_threadpool

from ultimatetunes.core.caller import unmetered
from ultimatetunes.core.clock import Clock, format_ts
from ultimatetunes.db.database import Database
from ultimatetunes.errors import TunesError
from ultimatetunes.podcasts.auto import AutoDownloader
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeInfo, PodcastCatalog
from ultimatetunes.podcasts.pages import store_page
from ultimatetunes.podcasts.repository import PodcastRepository, ShowRow
from ultimatetunes.podcasts.settings import PodcastSettings
from ultimatetunes.search.catalog import CatalogThrottled

log = logging.getLogger(__name__)

# The newest page: one request (spike T40).
NEWEST = 20
# New episodes per check that get their exact date and length.
MAX_INFOS = 10
SHOWS_PER_TICK = 10
# How long a claimed show is left alone if this process dies while checking it.
CLAIM_S = 600.0
SPREAD = 0.25


def _spread() -> float:
    """0 to 1 (not security relevant; `secrets` keeps bandit quiet)."""
    return secrets.randbelow(1001) / 1000


class Refresher:
    def __init__(  # noqa: PLR0913 - the parts of one refresh
        self,
        db: Database,
        clock: Clock,
        catalog: PodcastCatalog,
        settings: PodcastSettings,
        *,
        auto: AutoDownloader | None = None,
        jitter: Callable[[], float] = _spread,
    ) -> None:
        self._db = db
        self._clock = clock
        self._catalog = catalog
        self._settings = settings
        self._jitter = jitter
        self._auto = auto

    def _later(self, seconds: float) -> str:
        return format_ts(self._clock.now() + timedelta(seconds=seconds))

    def next_check(self) -> str:
        interval = self._settings.podcast_refresh_interval_s
        return self._later(interval * (1 + SPREAD * self._jitter()))

    def backoff(self, failures: int) -> float:
        interval = self._settings.podcast_refresh_interval_s
        longest = max(interval, self._settings.podcast_refresh_backoff_max_s)
        return float(min(interval * 2 ** min(failures - 1, 20), longest))

    def _claim_due(self) -> list[ShowRow]:
        now = format_ts(self._clock.now())
        with self._db.transaction() as conn:
            repo = PodcastRepository(conn)
            return [
                show
                for show in repo.due_shows(now, SHOWS_PER_TICK)
                if repo.claim(show.id, now, self._later(CLAIM_S))
            ]

    def _unseen(self, page: CatalogShow) -> list[str]:
        """The videos above the first one already known: the new episodes."""
        with self._db.read() as conn:
            known = PodcastRepository(conn).episodes_by_video([e.video_id for e in page.episodes])
        unseen: list[str] = []
        for item in page.episodes:
            if item.video_id in known:
                break
            unseen.append(item.video_id)
        return unseen

    async def _infos(self, video_ids: list[str]) -> dict[str, EpisodeInfo]:
        infos: dict[str, EpisodeInfo] = {}
        for video_id in video_ids[:MAX_INFOS]:
            try:
                infos[video_id] = await self._catalog.episode_info(video_id)
            except CatalogThrottled:
                raise
            except TunesError as error:
                log.info("no exact date for a new episode: %s", error.message)
        return infos

    def _store(self, show: ShowRow, page: CatalogShow, infos: dict[str, EpisodeInfo]) -> None:
        with self._db.transaction() as conn:
            store_page(conn, self._clock, page, infos)
            PodcastRepository(conn).refreshed(
                show.id, format_ts(self._clock.now()), self.next_check()
            )

    def _failed(self, show: ShowRow) -> None:
        failures = show.refresh_failures + 1
        with self._db.transaction() as conn:
            PodcastRepository(conn).refresh_failed(
                show.id, failures, self._later(self.backoff(failures))
            )

    def _postpone(self, shows: list[ShowRow]) -> None:
        with self._db.transaction() as conn:
            for show in shows:
                PodcastRepository(conn).schedule(show.id, self._later(CLAIM_S))

    async def refresh(self, show: ShowRow) -> None:
        """Checks one show. Raises `CatalogThrottled`; other failures are recorded."""
        if show.yt_playlist_id is None:  # pragma: no cover - feeds come in phase 2
            return
        try:
            page = await self._catalog.show(show.yt_playlist_id, NEWEST)
            unseen = await run_in_threadpool(self._unseen, page)
            # A show never refreshed has no "new" episodes yet, only its first page.
            infos = await self._infos(unseen) if show.refreshed_at else {}
            await run_in_threadpool(self._store, show, page, infos)
        except CatalogThrottled:
            raise
        except TunesError as error:
            log.warning("refreshing a podcast show failed: %s", error.message)
            await run_in_threadpool(self._failed, show)

    async def run_once(self) -> int:
        """Checks the shows that are due; how many were checked."""
        shows = await run_in_threadpool(self._claim_due)
        done = 0
        with unmetered():
            for show in shows:
                try:
                    await self.refresh(show)
                except CatalogThrottled:
                    log.info("podcast refresh paused: YouTube Music is throttling")
                    await run_in_threadpool(self._postpone, shows[done:])
                    break
                done += 1
        if self._auto is not None:
            await run_in_threadpool(self._auto.run_once)
        return done

    async def run_forever(self, tick_s: float) -> None:
        while True:
            await asyncio.sleep(tick_s)
            try:
                await self.run_once()
            except Exception:
                log.exception("podcast refresh failed")
