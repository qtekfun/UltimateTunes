# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Asking for an episode and deleting it (docs/podcasts.md, "Downloads").

An episode asked for or played gets its row, and its show's, if it has none (contracts/ids.md);
searching and viewing create nothing. Only these start a download.
"""

from typing import TYPE_CHECKING

from starlette.concurrency import run_in_threadpool

from ultimatetunes.core.clock import format_ts
from ultimatetunes.errors import NotFound
from ultimatetunes.ids.uuid7 import new_id
from ultimatetunes.ids.virtual import is_uuid
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeInfo, ShowEpisode
from ultimatetunes.podcasts.expirer import Expirer
from ultimatetunes.podcasts.ids import EPISODE_PREFIX, PodcastId, parse_episode_id
from ultimatetunes.podcasts.refresh import NEWEST
from ultimatetunes.podcasts.repository import EpisodeRow, PodcastRepository

if TYPE_CHECKING:
    from ultimatetunes.core.services import Services


def _row(services: "Services", ref: PodcastId) -> EpisodeRow | None:
    with services.db.read() as conn:
        return PodcastRepository(conn).episode(ref)


def episode_ref(services: "Services", raw_id: str) -> PodcastId | None:
    """`raw_id` as an episode, for the endpoints that take songs and episodes: a `ytepisode:`
    id, or the UUID of an episode row. None: not an episode."""
    if raw_id.startswith(EPISODE_PREFIX):
        return parse_episode_id(raw_id)
    if not is_uuid(raw_id.lower()):
        return None
    ref = PodcastId("episode", raw_id.lower(), virtual=False)
    return None if _row(services, ref) is None else ref


def _materialize(
    services: "Services", ref: PodcastId, info: EpisodeInfo, page: CatalogShow
) -> EpisodeRow:
    clock = services.clock
    now = format_ts(clock.now())
    with services.db.transaction() as conn:
        repo = PodcastRepository(conn)
        found = repo.episode(ref)
        if found is not None:
            return found
        show = repo.save_show(page, now, new_id(clock))
        bounds = repo.sequence_bounds(show.id)
        repo.add_episode(
            episode_id=new_id(clock),
            show_id=show.id,
            item=ShowEpisode(
                ref.value, info.title, info.description, info.duration_s, info.thumbnail
            ),
            list_seq=0 if bounds is None else bounds[0] - 1,
            info=info,
            published_at=None if info.published_at is None else format_ts(info.published_at),
            discovered_at=show.created_at,
        )
        row = repo.episode(ref)
    if row is None:  # pragma: no cover - written just above
        raise RuntimeError("the episode was not saved")
    return row


async def ensure_row(services: "Services", ref: PodcastId) -> EpisodeRow:
    """The episode's row, created from the catalog for a `ytepisode:` id that has none."""
    row = await run_in_threadpool(_row, services, ref)
    if row is not None:
        return row
    if not ref.virtual:
        raise NotFound("Episode not found")
    info = await services.podcasts.episode_info(ref.value)
    page = await services.podcasts.show(info.show_id, NEWEST)
    return await run_in_threadpool(_materialize, services, ref, info, page)


def enqueue(
    services: "Services", episode_id: str, user_id: str, priority: int
) -> tuple[EpisodeRow, str | None]:
    """The episode as it is now, and the job that downloads it; no job when it is `ready`."""
    ref = PodcastId("episode", episode_id, virtual=False)
    with services.db.transaction() as conn:
        row = PodcastRepository(conn).episode(ref)
        if row is None:
            raise NotFound("Episode not found")
        if row.state == "ready":
            return row, None
        if row.yt_video_id is None:
            raise NotFound("The episode has no YouTube Music source to download")
        job = services.jobs.enqueue_episode_in(
            conn,
            episode_id=row.id,
            video_id=row.yt_video_id,
            priority=priority,
            requested_by=user_id,
        )
        return row, job.id


async def request(
    services: "Services", raw_id: str, user_id: str, priority: int
) -> tuple[str, bool]:
    """Asks for an episode; its row id, and False when it was already downloaded."""
    row = await ensure_row(services, parse_episode_id(raw_id))
    _, job_id = await run_in_threadpool(enqueue, services, row.id, user_id, priority)
    return row.id, job_id is not None


def delete(services: "Services", raw_id: str, user_id: str, *, admin: bool) -> None:
    """`deletePodcastEpisode`: the caller stops keeping it. An admin also frees the file, or
    cancels its download."""
    ref = parse_episode_id(raw_id)
    now = format_ts(services.clock.now())
    with services.db.transaction() as conn:
        repo = PodcastRepository(conn)
        row = repo.episode(ref)
        if row is None:
            raise NotFound("Episode not found")
        conn.execute(
            "UPDATE podcast_progress SET keep_file = 0, changed_at = ?, updated_at = ?"
            " WHERE user_id = ? AND episode_id = ? AND keep_file = 1",
            (now, now, user_id, row.id),
        )
        job_id = conn.execute(
            "SELECT id FROM jobs WHERE episode_id = ? AND state IN"
            " ('queued', 'downloading', 'tagging')",
            (row.id,),
        ).scalar()
    if not admin:
        return
    if job_id is not None:
        services.jobs.request_cancel(str(job_id))
    Expirer(services.db, services.library, services.clock).free_now(row.id)
