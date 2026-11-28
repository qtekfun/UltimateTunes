# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`stream` and `download` of an episode (contracts/openapi/opensubsonic-subset.yaml).

A downloaded episode is its file. Otherwise the first `GET` asks for the download at the
priority of an episode being played and sends it while it grows (`streaming.service`, as a
song). A `HEAD` never starts anything. The downloaded bytes are the archived file, so ranges
stay valid across the end of the download.
"""

from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ultimatetunes.errors import NotFound, PathRejected, StreamFailed
from ultimatetunes.jobs.queue import PRIORITY_EPISODE_PLAY
from ultimatetunes.library.stream import attachment, file_response
from ultimatetunes.podcasts.downloads import enqueue, ensure_row
from ultimatetunes.podcasts.ids import PodcastId
from ultimatetunes.podcasts.repository import EpisodeRow, PodcastRepository

if TYPE_CHECKING:
    from ultimatetunes.core.services import Services
    from ultimatetunes.streaming.service import StreamingWhileDownloading
    from ultimatetunes.subsonic.router import SubsonicRequest


def _look(services: "Services", ref: PodcastId) -> tuple[EpisodeRow | None, str | None, str | None]:
    """The row, its file's path and its job id."""
    with services.db.read() as conn:
        row = PodcastRepository(conn).episode(ref)
        if row is None:
            return None, None, None
        path = conn.execute("SELECT path FROM podcast_episodes WHERE id = ?", (row.id,)).scalar()
        job = conn.execute("SELECT id FROM jobs WHERE episode_id = ?", (row.id,)).scalar()
    return (
        row,
        None if path is None else str(path),
        None if job is None else str(job),
    )


async def _file(req: "SubsonicRequest", ref: PodcastId, *, download: bool) -> Response:
    row, path, _ = await run_in_threadpool(_look, req.services, ref)
    if row is None or path is None:
        raise NotFound("Episode file is missing")
    store = req.services.library
    try:
        size = await run_in_threadpool(store.size, path)
    except (OSError, PathRejected):
        raise NotFound("Episode file is missing") from None
    extra = {"Content-Disposition": attachment(PurePosixPath(path).name)} if download else {}
    return file_response(
        store,
        path,
        size=size,
        content_type=row.content_type or "application/octet-stream",
        range_header=req.request.headers.get("range"),
        extra_headers=extra,
    )


async def serve(req: "SubsonicRequest", ref: PodcastId, *, download: bool, head: bool) -> Response:
    services = req.services
    streams: StreamingWhileDownloading = req.request.app.state.pending_streams
    if head:
        row, _, job_id = await run_in_threadpool(_look, services, ref)
        if row is None:
            if not ref.virtual:
                raise NotFound("Episode not found")
            await services.podcasts.episode_info(ref.value)  # unknown ids are not found
        elif row.state == "ready":
            return await _file(req, ref, download=download)
        elif row.state == "failed":
            raise StreamFailed()
        return await streams.head_job(req, job_id, download=download)
    row = await ensure_row(services, ref)
    stored = PodcastId("episode", row.id, virtual=False)
    if row.state == "failed":
        raise StreamFailed()
    _, job_id = await run_in_threadpool(
        enqueue, services, row.id, req.user.user_id, PRIORITY_EPISODE_PLAY
    )
    if job_id is not None:
        response = await streams.follow_job(req, job_id, download=download)
        if response is not None:
            return response
    return await _file(req, stored, download=download)
