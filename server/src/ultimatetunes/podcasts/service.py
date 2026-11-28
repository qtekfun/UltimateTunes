# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Podcast shows for a caller: search, show and episode pages, follows (docs/podcasts.md).

Searching and viewing create no rows (contracts/ids.md): an item the server has no row for is
answered from the catalog with its `ytpodcast:` / `ytepisode:` id. Following creates the show
and its newest page; a followed show's back catalogue is fetched when a page asks past what is
known, up to `UT_PODCAST_BACK_CATALOG_MAX` episodes.
"""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

from starlette.concurrency import run_in_threadpool

from ultimatetunes.core.clock import format_ts
from ultimatetunes.core.ratelimit import Limit
from ultimatetunes.db.driver import Connection
from ultimatetunes.errors import FeatureDisabled, NotFound, RateLimited, TunesError
from ultimatetunes.jobs.queue import _Jobs
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeHit, ShowEpisode, ShowHit
from ultimatetunes.podcasts.ids import (
    PodcastId,
    episode_virtual_id,
    parse_episode_id,
    parse_show_id,
    show_virtual_id,
)
from ultimatetunes.podcasts.pages import store_page
from ultimatetunes.podcasts.refresh import NEWEST, Refresher
from ultimatetunes.podcasts.repository import EpisodeRow, PodcastRepository, ShowRow
from ultimatetunes.podcasts.settings import PodcastSettings
from ultimatetunes.podcasts.views import (
    Download,
    EpisodeView,
    ShowView,
    episode_cover,
    row_show,
    show_cover,
)
from ultimatetunes.search.catalog import Thumbnail
from ultimatetunes.search.service import USER_BUCKET, search_settings
from ultimatetunes.streaming.state import Start, plan_start
from ultimatetunes.streaming.watch import view_of

if TYPE_CHECKING:
    from ultimatetunes.core.services import Services

# A show checked within this time is not checked again by `refreshPodcasts`.
RECENT_S = 3600.0
# How long thumbnails of items without a row are kept for `getCoverArt`.
THUMBNAIL_TTL_S = 7 * 24 * 3600.0
# How long a back catalogue found complete is not asked for again.
COMPLETE_TTL_S = 24 * 3600.0


@lru_cache(maxsize=1)
def podcast_settings() -> PodcastSettings:
    return PodcastSettings()


def thumbnail_key(virtual_id: str) -> str:
    return f"podcast:thumb:{virtual_id}"


@dataclass(frozen=True)
class ShowHitView:
    id: str
    title: str
    author: str | None
    cover_art: str
    following: bool


@dataclass(frozen=True)
class EpisodeHitView:
    id: str
    show_id: str
    show_title: str
    title: str
    cover_art: str
    published_date: str | None


@dataclass(frozen=True)
class EpisodePage:
    episodes: list[EpisodeView]
    next_offset: int | None


class PodcastService:
    def __init__(self, services: "Services", settings: PodcastSettings | None = None) -> None:
        self._services = services
        self._db = services.db
        self._clock = services.clock
        self._catalog = services.podcasts
        self._settings = settings or podcast_settings()

    # ------------------------------------------------------------------ search

    async def search(
        self, user_id: str, query: str, limit: int
    ) -> tuple[list[ShowHitView], list[EpisodeHitView]]:
        config = search_settings()
        if not config.external_search:
            raise FeatureDisabled("Searching YouTube Music is turned off")
        decision = await run_in_threadpool(
            self._services.rate_limiter.hit,
            USER_BUCKET + user_id,
            Limit(config.search_user_rate_per_s, config.search_user_burst),
        )
        if not decision.allowed:
            raise RateLimited(decision.retry_after_s, "Too many searches, try again later")
        shows, episodes = await asyncio.gather(
            self._catalog.search_shows(query, limit),
            self._catalog.search_episodes(query, limit),
        )
        return await run_in_threadpool(self._hits, user_id, shows, episodes)

    def _hits(
        self, user_id: str, shows: list[ShowHit], episodes: list[EpisodeHit]
    ) -> tuple[list[ShowHitView], list[EpisodeHitView]]:
        with self._db.read() as conn:
            repo = PodcastRepository(conn)
            follows = repo.follows(user_id)
            wanted = {s.playlist_id for s in shows} | {e.show_id for e in episodes}
            rows = {
                playlist_id: row
                for playlist_id in sorted(wanted)
                if (row := repo.show(PodcastId("show", playlist_id, virtual=True))) is not None
            }
            known = repo.episodes_by_video([e.video_id for e in episodes])
        show_hits: list[ShowHitView] = []
        for hit in shows:
            row = rows.get(hit.playlist_id)
            virtual = show_virtual_id(hit.playlist_id)
            self._remember(virtual, hit.thumbnail)
            show_hits.append(
                ShowHitView(
                    row.id if row else virtual,
                    hit.title,
                    hit.author or (row.author if row else None),
                    show_cover(row.id) if row else virtual,
                    row is not None and row.id in follows,
                )
            )
        episode_hits: list[EpisodeHitView] = []
        for item in episodes:
            show = rows.get(item.show_id)
            episode = known.get(item.video_id)
            virtual = episode_virtual_id(item.video_id)
            self._remember(virtual, item.thumbnail)
            episode_hits.append(
                EpisodeHitView(
                    episode.id if episode else virtual,
                    show.id if show else show_virtual_id(item.show_id),
                    item.show_title,
                    item.title,
                    episode_cover(episode.id) if episode else virtual,
                    None if item.published_on is None else item.published_on.isoformat(),
                )
            )
        return show_hits, episode_hits

    def _remember(self, virtual_id: str, thumbnail: Thumbnail | None) -> None:
        if thumbnail is not None:
            self._services.cache.set(thumbnail_key(virtual_id), thumbnail.url, THUMBNAIL_TTL_S)

    # ------------------------------------------------------------------ shows

    def _row(self, user_id: str, ref: PodcastId) -> tuple[ShowRow | None, ShowView | None]:
        with self._db.read() as conn:
            repo = PodcastRepository(conn)
            row = repo.show(ref)
            if row is None:
                return None, None
            return row, row_show(row, repo.follows(user_id).get(row.id))

    async def _page(self, playlist_id: str, limit: int) -> CatalogShow:
        page = await self._catalog.show(playlist_id, limit)
        await run_in_threadpool(self._remember, show_virtual_id(page.playlist_id), page.thumbnail)
        return page

    async def show(self, user_id: str, raw_id: str) -> ShowView:
        ref = parse_show_id(raw_id)
        _, view = await run_in_threadpool(self._row, user_id, ref)
        if view is not None:
            return view
        if not ref.virtual:
            raise NotFound("Show not found")
        page = await self._page(ref.value, NEWEST)
        virtual = show_virtual_id(page.playlist_id)
        return ShowView(
            virtual,
            "youtube",
            page.title,
            page.author,
            page.description,
            virtual,
            playlist_id=page.playlist_id,
        )

    def followed(self, user_id: str) -> list[ShowView]:
        with self._db.read() as conn:
            repo = PodcastRepository(conn)
            follows = repo.follows(user_id)
            return [row_show(row, follows.get(row.id)) for row in repo.followed_shows(user_id)]

    async def follow(
        self, user_id: str, raw_id: str, speed: float | None = None, auto: bool | None = None
    ) -> ShowView:
        ref = parse_show_id(raw_id)
        row, _ = await run_in_threadpool(self._row, user_id, ref)
        page: CatalogShow | None = None
        if row is None or row.refreshed_at is None:
            playlist_id = row.yt_playlist_id if row else (ref.value if ref.virtual else None)
            if playlist_id is None:
                raise NotFound("Show not found")
            page = await self._page(playlist_id, NEWEST)
        return await run_in_threadpool(self._follow, user_id, ref, page, speed, auto)

    def _follow(
        self,
        user_id: str,
        ref: PodcastId,
        page: CatalogShow | None,
        speed: float | None,
        auto: bool | None,
    ) -> ShowView:
        refresher = Refresher(self._db, self._clock, self._catalog, self._settings)
        now = format_ts(self._clock.now())
        with self._db.transaction() as conn:
            repo = PodcastRepository(conn)
            if page is not None:
                saved, _ = store_page(conn, self._clock, page)
                repo.refreshed(saved.id, now, refresher.next_check())
                row = repo.show(PodcastId("show", saved.id, virtual=False))
            else:
                row = repo.show(ref)
            if row is None:  # pragma: no cover - shows are never deleted
                raise NotFound("Show not found")
            if row.next_refresh_at is None:
                repo.schedule(row.id, now)
            repo.follow(user_id, row.id, speed, auto, now)
            found = repo.show(PodcastId("show", row.id, virtual=False)) or row
            view = row_show(found, repo.follows(user_id).get(row.id))
        # The cache writes to the database too: never inside the transaction.
        if page is not None:
            self._mark_complete(view.id, page, NEWEST)
        return view

    def unfollow(self, user_id: str, raw_id: str) -> None:
        ref = parse_show_id(raw_id)
        with self._db.transaction() as conn:
            repo = PodcastRepository(conn)
            row = repo.show(ref)
            if row is not None:
                repo.unfollow(user_id, row.id)
            elif not ref.virtual:
                raise NotFound("Show not found")

    def request_refresh(self, user_id: str) -> None:
        """`refreshPodcasts`: the followed shows not checked in the last hour become due."""
        now = self._clock.now()
        with self._db.transaction() as conn:
            PodcastRepository(conn).schedule_followed(
                user_id, format_ts(now - timedelta(seconds=RECENT_S)), format_ts(now)
            )

    # ------------------------------------------------------------------ episodes

    def _views(
        self, repo: PodcastRepository, user_id: str, rows: list[EpisodeRow]
    ) -> list[EpisodeView]:
        progress = repo.progress(user_id, [row.id for row in rows])
        return [
            EpisodeView(
                row.id,
                row.show_id,
                row.show_title,
                row.title,
                episode_cover(row.id),
                row.show_author,
                row.description,
                row.published_at,
                row.duration_ms,
                row.discovered_at,
                row.state,
                row.size_bytes,
                row.content_type,
                progress.get(row.id),
                _download(repo.conn, row),
            )
            for row in rows
        ]

    def episodes_of(self, user_id: str, show_id: str, limit: int) -> list[EpisodeView]:
        with self._db.read() as conn:
            repo = PodcastRepository(conn)
            return self._views(repo, user_id, repo.episodes(show_id, 0, limit))

    def newest(self, user_id: str, limit: int) -> list[EpisodeView]:
        with self._db.read() as conn:
            repo = PodcastRepository(conn)
            return self._views(repo, user_id, repo.newest(user_id, limit))

    async def episodes(self, user_id: str, raw_id: str, offset: int, limit: int) -> EpisodePage:
        ref = parse_show_id(raw_id)
        row, view = await run_in_threadpool(self._row, user_id, ref)
        if row is None or row.refreshed_at is None:
            playlist_id = row.yt_playlist_id if row else (ref.value if ref.virtual else None)
            if playlist_id is None:
                raise NotFound("Show not found")
            return await self._catalog_episodes(user_id, row, playlist_id, offset, limit)
        followed = view is not None and view.follow is not None
        count = await run_in_threadpool(self._count, row.id)
        more_upstream = followed and await run_in_threadpool(self._may_have_more, row.id, count)
        if more_upstream and offset + limit > count:
            count = await self._back_catalogue(row, offset + limit, count, offset)
        views = await run_in_threadpool(self._stored_page, user_id, row.id, offset, limit)
        end = offset + len(views)
        more = end < count or (
            followed and bool(views) and await run_in_threadpool(self._may_have_more, row.id, count)
        )
        return EpisodePage(views, end if more else None)

    def _count(self, show_id: str) -> int:
        with self._db.read() as conn:
            return PodcastRepository(conn).episode_count(show_id)

    def _stored_page(
        self, user_id: str, show_id: str, offset: int, limit: int
    ) -> list[EpisodeView]:
        with self._db.read() as conn:
            repo = PodcastRepository(conn)
            return self._views(repo, user_id, repo.episodes(show_id, offset, limit))

    def _may_have_more(self, show_id: str, count: int) -> bool:
        if count >= self._settings.podcast_back_catalog_max:
            return False
        return self._services.cache.get(f"podcast:complete:{show_id}") is None

    def _mark_complete(self, show_id: str, page: CatalogShow, asked: int) -> None:
        if len(page.episodes) < asked:
            self._services.cache.set(f"podcast:complete:{show_id}", "1", COMPLETE_TTL_S)

    async def _back_catalogue(self, row: ShowRow, end: int, count: int, offset: int) -> int:
        """Fetches the show up to `end` episodes and stores them; the episodes known after."""
        if row.yt_playlist_id is None:  # pragma: no cover - feeds come in phase 2
            return count
        asked = min(end, self._settings.podcast_back_catalog_max)
        try:
            page = await self._page(row.yt_playlist_id, asked)
        except TunesError:
            if offset < count:  # what is known still answers
                return count
            raise
        # A page is a minimum upstream: never keep more than the cap.
        kept = CatalogShow(
            page.playlist_id,
            page.title,
            page.author,
            page.description,
            page.thumbnail,
            page.episodes[: self._settings.podcast_back_catalog_max],
        )

        def store() -> int:
            with self._db.transaction() as conn:
                store_page(conn, self._clock, kept, older_only=True)
                total = PodcastRepository(conn).episode_count(row.id)
            self._mark_complete(row.id, page, asked)
            return total

        return await run_in_threadpool(store)

    async def _catalog_episodes(
        self, user_id: str, row: ShowRow | None, playlist_id: str, offset: int, limit: int
    ) -> EpisodePage:
        """A show the server does not keep up to date: only its newest page, from the catalog."""
        page = await self._page(playlist_id, NEWEST)
        items = page.episodes[:NEWEST]
        shown = list(items[offset : offset + limit])

        def known() -> list[EpisodeView]:
            with self._db.read() as conn:
                repo = PodcastRepository(conn)
                rows = repo.episodes_by_video([e.video_id for e in shown])
                views = self._views(repo, user_id, list(rows.values()))
            by_id = {view.id: view for view in views}
            show_id = row.id if row else show_virtual_id(playlist_id)
            result: list[EpisodeView] = []
            for item in shown:
                found = rows.get(item.video_id)
                if found is not None:
                    result.append(by_id[found.id])
                else:
                    result.append(self._unstored(item, show_id, page))
            return result

        end = offset + len(shown)
        return EpisodePage(
            await run_in_threadpool(known), end if shown and end < len(items) else None
        )

    def _unstored(self, item: ShowEpisode, show_id: str, page: CatalogShow) -> EpisodeView:
        virtual = episode_virtual_id(item.video_id)
        self._remember(virtual, item.thumbnail or page.thumbnail)
        return EpisodeView(
            virtual,
            show_id,
            page.title,
            item.title,
            virtual,
            page.author,
            item.description,
            duration_ms=None if item.duration_s is None else item.duration_s * 1000,
        )

    async def episode(self, user_id: str, raw_id: str) -> EpisodeView:
        """One episode. Creates nothing and starts no download."""
        ref = parse_episode_id(raw_id)

        def stored() -> EpisodeView | None:
            with self._db.read() as conn:
                repo = PodcastRepository(conn)
                row = repo.episode(ref)
                return None if row is None else self._views(repo, user_id, [row])[0]

        found = await run_in_threadpool(stored)
        if found is not None:
            return found
        if not ref.virtual:
            raise NotFound("Episode not found")
        info = await self._catalog.episode_info(ref.value)
        show_ref = PodcastId("show", info.show_id, virtual=True)
        row, _ = await run_in_threadpool(self._row, user_id, show_ref)
        if row is not None:
            show_id, title, author = row.id, row.title, row.author
        else:
            page = await self._page(info.show_id, NEWEST)
            show_id, title, author = show_virtual_id(info.show_id), page.title, page.author
        virtual = episode_virtual_id(ref.value)
        await run_in_threadpool(self._remember, virtual, info.thumbnail)
        return EpisodeView(
            virtual,
            show_id,
            title,
            info.title,
            virtual,
            author,
            info.description,
            None if info.published_at is None else format_ts(info.published_at),
            None if info.duration_s is None else info.duration_s * 1000,
        )


def _download(conn: Connection, row: EpisodeRow) -> Download | None:
    """The download of an episode: its job's progress while it runs, or why it failed."""
    if row.state == "failed":
        return Download(error_code=row.error_code or "download_failed")
    if row.state != "downloading":
        return None
    found = conn.execute("SELECT id FROM jobs WHERE episode_id = ?", (row.id,)).scalar()
    job = None if found is None else _Jobs(conn).by_id(str(found))
    if job is None:
        return Download()
    return Download(
        progress=min(max(job.progress, 0.0), 1.0),
        bytes_downloaded=job.bytes_downloaded,
        size_bytes=job.expected_size,
        streamable=isinstance(plan_start(view_of(job)), Start),
    )
