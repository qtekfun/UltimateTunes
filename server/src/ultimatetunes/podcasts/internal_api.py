# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`registerEpisode` (contracts/openapi/internal-worker.yaml). The logic is in `register.py`; the
worker token is checked before (`internal_api.py`)."""

from fastapi import APIRouter, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from ultimatetunes.core.services import services
from ultimatetunes.errors import InvalidParameter
from ultimatetunes.podcasts.register import EpisodeRegistrar, RegisterEpisodeBody

router = APIRouter()


@router.post("/internal/v1/library/episodes")
async def register_episode(request: Request) -> Response:
    # Validated only after the token check (same 401 for every caller without it).
    try:
        body = RegisterEpisodeBody.model_validate_json(await request.body() or b"null")
    except ValidationError as exc:
        raise InvalidParameter("Invalid: body") from exc
    svc = services(request)
    registrar = EpisodeRegistrar(svc.db, svc.clock, svc.library, svc.staging)
    path = await run_in_threadpool(registrar.register, body)
    return JSONResponse({"episodeId": body.episode_id, "libraryPath": path})
