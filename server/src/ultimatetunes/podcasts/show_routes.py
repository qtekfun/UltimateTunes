# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`/ut/v1/podcasts`: search, shows, follows and episode pages (PLAN T42). Included in the
router of `podcasts.routes`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from ultimatetunes.core.authn import Principal, current_principal
from ultimatetunes.core.services import services
from ultimatetunes.errors import InvalidParameter
from ultimatetunes.podcasts import views
from ultimatetunes.podcasts.service import PodcastService

router = APIRouter()
Caller = Annotated[Principal, Depends(current_principal)]
PodcastPathId = Annotated[str, Path(max_length=80)]
Limit = Annotated[int, Query(ge=1, le=100)]


class FollowBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speed: float | None = Field(default=None, ge=0.5, le=3.0)
    auto_download: bool | None = Field(default=None, alias="autoDownload")


async def _follow_body(request: Request) -> FollowBody:
    """The required JSON body (`PodcastFollowRequest`), read after the caller is known, so a
    broken body answers as a problem and never ahead of 401. `BodyLimit` caps its size."""
    try:
        return FollowBody.model_validate_json(await request.body())
    except ValidationError as exc:
        raise InvalidParameter("Invalid: body") from exc


def _service(request: Request) -> PodcastService:
    return PodcastService(services(request))


@router.get("/search")
async def search_podcasts(
    request: Request,
    principal: Caller,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict[str, object]:
    shows, episodes = await _service(request).search(principal.user_id, q, limit)
    return {
        "query": q,
        "shows": [
            {
                "id": s.id,
                "title": s.title,
                "author": s.author,
                "coverArt": s.cover_art,
                "following": s.following,
            }
            for s in shows
        ],
        "episodes": [
            {
                "id": e.id,
                "showId": e.show_id,
                "showTitle": e.show_title,
                "title": e.title,
                "coverArt": e.cover_art,
                "publishedDate": e.published_date,
            }
            for e in episodes
        ],
    }


@router.get("/shows")
async def list_shows(request: Request, principal: Caller) -> dict[str, object]:
    shows = await run_in_threadpool(_service(request).followed, principal.user_id)
    return {"shows": [views.show_item(s) for s in shows]}


@router.get("/shows/{show_id}")
async def get_show(
    request: Request, principal: Caller, show_id: PodcastPathId
) -> dict[str, object]:
    return views.show_item(await _service(request).show(principal.user_id, show_id))


@router.get("/shows/{show_id}/episodes")
async def list_show_episodes(
    request: Request,
    principal: Caller,
    show_id: PodcastPathId,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Limit = 30,
) -> dict[str, object]:
    page = await _service(request).episodes(principal.user_id, show_id, offset, limit)
    return {
        "episodes": [views.episode_item(e) for e in page.episodes],
        "nextOffset": page.next_offset,
    }


@router.put("/shows/{show_id}/follow")
async def follow_show(
    request: Request, principal: Caller, show_id: PodcastPathId
) -> dict[str, object]:
    body = await _follow_body(request)
    show = await _service(request).follow(
        principal.user_id, show_id, body.speed, body.auto_download
    )
    return views.show_item(show)


@router.delete("/shows/{show_id}/follow", status_code=204)
async def unfollow_show(request: Request, principal: Caller, show_id: PodcastPathId) -> Response:
    await run_in_threadpool(_service(request).unfollow, principal.user_id, show_id)
    return Response(status_code=204)


@router.get("/new")
async def new_episodes(request: Request, principal: Caller, limit: Limit = 20) -> dict[str, object]:
    episodes = await run_in_threadpool(_service(request).newest, principal.user_id, limit)
    return {"episodes": [views.episode_item(e) for e in episodes]}


@router.get("/episodes/{episode_id}")
async def get_episode(
    request: Request, principal: Caller, episode_id: PodcastPathId
) -> dict[str, object]:
    return views.episode_detail(await _service(request).episode(principal.user_id, episode_id))
