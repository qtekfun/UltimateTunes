# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenSubsonic: podcast channels and episode lists. Owner: PLAN T42.

`createPodcastChannel` only takes the show id out of the address and never fetches it.
"""

from starlette.concurrency import run_in_threadpool

from ultimatetunes.errors import InvalidId, InvalidParameter, NotFound
from ultimatetunes.podcasts import views
from ultimatetunes.podcasts.addresses import show_id_from_url
from ultimatetunes.podcasts.ids import parse_show_id, show_virtual_id
from ultimatetunes.podcasts.service import PodcastService
from ultimatetunes.subsonic.router import Payload, SubsonicRequest, SubsonicRouter

router = SubsonicRouter()
EPISODES_PER_CHANNEL = 100
DEFAULT_NEWEST = 20
MAX_NEWEST = 100


def _row_id(raw_id: str) -> str:
    """A show or channel id of these endpoints: a UUID (a `ytpodcast:` id is not accepted)."""
    ref = parse_show_id(raw_id)
    if ref.virtual:
        raise InvalidId()
    return ref.value


@router.endpoint("getPodcasts")
async def get_podcasts(req: SubsonicRequest) -> Payload:
    service = PodcastService(req.services)
    user_id = req.user.user_id
    wanted = req.get("id")
    include = req.get("includeEpisodes") != "false"
    if wanted:
        # Never a `ytpodcast:` id here, so the catalog is not asked.
        shows = [await service.show(user_id, _row_id(wanted))]
    else:
        shows = await run_in_threadpool(service.followed, user_id)

    def channels() -> list[views.Obj]:
        return [
            views.subsonic_channel(
                show,
                service.episodes_of(user_id, show.id, EPISODES_PER_CHANNEL) if include else None,
            )
            for show in shows
        ]

    return {"podcasts": {"channel": await run_in_threadpool(channels)}}


@router.endpoint("getNewestPodcasts")
def get_newest_podcasts(req: SubsonicRequest) -> Payload:
    count = req.get_int("count", DEFAULT_NEWEST)
    if count is None or not 1 <= count <= MAX_NEWEST:
        raise InvalidParameter(f"count must be between 1 and {MAX_NEWEST}")
    episodes = PodcastService(req.services).newest(req.user.user_id, count)
    return {"newestPodcasts": {"episode": [views.subsonic_episode(e) for e in episodes]}}


@router.endpoint("getPodcastEpisode")
async def get_podcast_episode(req: SubsonicRequest) -> Payload:
    episode = await PodcastService(req.services).episode(req.user.user_id, req.require("id"))
    return {"podcastEpisode": views.subsonic_episode(episode)}


@router.endpoint("createPodcastChannel")
async def create_podcast_channel(req: SubsonicRequest) -> Payload:
    playlist_id = show_id_from_url(req.require("url"))
    await PodcastService(req.services).follow(req.user.user_id, show_virtual_id(playlist_id))
    return {}


@router.endpoint("deletePodcastChannel")
def delete_podcast_channel(req: SubsonicRequest) -> Payload:
    try:
        show_id = _row_id(req.require("id"))
    except InvalidId:
        raise NotFound("Show not found") from None
    PodcastService(req.services).unfollow(req.user.user_id, show_id)
    return {}


@router.endpoint("refreshPodcasts")
def refresh_podcasts(req: SubsonicRequest) -> Payload:
    PodcastService(req.services).request_refresh(req.user.user_id)
    return {}
