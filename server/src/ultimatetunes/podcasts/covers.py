# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the image of a podcast cover id is (`getCoverArt`, contracts/ids.md): the YouTube
thumbnail kept with the row or seen in a catalog answer, never a URL built from the client's
input. `library.covers` fetches and caches it under its rules.
"""

from typing import TYPE_CHECKING

from starlette.concurrency import run_in_threadpool

from ultimatetunes.podcasts.ids import PodcastId, parse_cover_id
from ultimatetunes.podcasts.refresh import NEWEST
from ultimatetunes.podcasts.repository import PodcastRepository
from ultimatetunes.podcasts.service import thumbnail_key

if TYPE_CHECKING:
    from ultimatetunes.core.services import Services


def _stored(services: "Services", ref: PodcastId) -> str | None:
    with services.db.read() as conn:
        repo = PodcastRepository(conn)
        if ref.kind == "show":
            show = repo.show(ref)
            return None if show is None else show.yt_thumbnail_url
        episode = repo.episode(ref)
        if episode is None:
            return None
        if episode.yt_thumbnail_url:
            return episode.yt_thumbnail_url
        parent = repo.show(PodcastId("show", episode.show_id, virtual=False))
        return None if parent is None else parent.yt_thumbnail_url


async def thumbnail_url(services: "Services", raw_id: str) -> str | None:
    ref = parse_cover_id(raw_id)
    url = await run_in_threadpool(_stored, services, ref)
    if url is not None or not ref.virtual:
        return url
    cached = await run_in_threadpool(services.cache.get, thumbnail_key(raw_id))
    if cached is not None:
        return cached
    if ref.kind == "show":
        thumb = (await services.podcasts.show(ref.value, NEWEST)).thumbnail
    else:
        thumb = (await services.podcasts.episode_info(ref.value)).thumbnail
    return None if thumb is None else thumb.url
