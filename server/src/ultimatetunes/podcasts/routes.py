# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`/ut/v1/podcasts` (contracts/openapi/ut-v1.yaml). Shows are in `show_routes`; the rest
are in `progress_routes` (T44); asking for an episode is here."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from starlette.responses import JSONResponse

from ultimatetunes.core.authn import Principal, current_principal
from ultimatetunes.core.services import services
from ultimatetunes.jobs.queue import PRIORITY_EPISODE_REQUEST
from ultimatetunes.podcasts import downloads, progress_routes, show_routes, views
from ultimatetunes.podcasts.service import PodcastService

router = APIRouter(prefix="/ut/v1/podcasts")
router.include_router(show_routes.router)  # T42
router.include_router(progress_routes.router)  # T44


@router.post("/episodes/{episode_id}/request")
async def request_episode(
    request: Request,
    principal: Annotated[Principal, Depends(current_principal)],
    episode_id: Annotated[str, Path(max_length=80)],
) -> JSONResponse:
    svc = services(request)
    row_id, queued = await downloads.request(
        svc, episode_id, principal.user_id, PRIORITY_EPISODE_REQUEST
    )
    view = await PodcastService(svc).episode(principal.user_id, row_id)
    return JSONResponse(views.episode_detail(view), status_code=202 if queued else 200)
