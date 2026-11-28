# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenSubsonic: asking for a podcast episode and deleting it. The shows are in
`podcast_shows`."""

from starlette.concurrency import run_in_threadpool

from ultimatetunes.jobs.queue import PRIORITY_EPISODE_REQUEST
from ultimatetunes.podcasts import downloads
from ultimatetunes.subsonic.router import Payload, SubsonicRequest, SubsonicRouter

router = SubsonicRouter()


@router.endpoint("downloadPodcastEpisode")
async def download_podcast_episode(req: SubsonicRequest) -> Payload:
    await downloads.request(
        req.services, req.require("id"), req.user.user_id, PRIORITY_EPISODE_REQUEST
    )
    return {}


@router.endpoint("deletePodcastEpisode")
async def delete_podcast_episode(req: SubsonicRequest) -> Payload:
    await run_in_threadpool(
        downloads.delete,
        req.services,
        req.require("id"),
        req.user.user_id,
        admin=req.user.role == "admin",
    )
    return {}
