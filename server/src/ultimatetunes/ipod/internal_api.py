# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Internal worker API of the derived iPod copies (`/internal/v1/ipod/derived`). Contract:
contracts/openapi/internal-worker.yaml. The worker token is checked before (`internal_api.py`).
The rules are `derived_jobs.py` and `derived_core.state`; handlers only translate."""

from typing import Annotated

from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from ultimatetunes.core.services import services
from ultimatetunes.errors import InvalidParameter
from ultimatetunes.ipod.derived_jobs import DerivedJobs
from ultimatetunes.ipod.settings import IpodSettings

router = APIRouter(prefix="/internal/v1/ipod/derived")

TrackId = Annotated[str, Path(alias="trackId", max_length=80)]
Sha = Field(pattern=r"^[0-9a-f]{64}$")
Worker = Field(min_length=1, max_length=100)
Lease = Field(ge=15, le=600)


class _Body(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, frozen=True, extra="forbid"
    )


class ClaimBody(_Body):
    worker_id: str = Worker
    lease_seconds: int = Field(default=120, ge=15, le=600)


class LeaseBody(_Body):
    worker_id: str = Worker
    source_sha256: str = Sha
    lease_seconds: int = Field(default=120, ge=15, le=600)


class CompleteBody(_Body):
    worker_id: str = Worker
    source_sha256: str = Sha
    size_bytes: int = Field(ge=1)
    sha256: str = Sha


class FailBody(_Body):
    worker_id: str = Worker
    source_sha256: str = Sha
    reason: str = Field(max_length=2000)
    permanent: bool


def _jobs(request: Request) -> DerivedJobs:
    svc = services(request)
    return DerivedJobs(svc.db, svc.clock, svc.settings.music_dir, IpodSettings().ipod_derived_dir)


async def _body[T: BaseModel](request: Request, model: type[T]) -> T:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError as exc:
        fields = ", ".join(sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()}))
        raise InvalidParameter(f"Invalid: {fields or 'body'}") from exc


@router.post("/claim")
async def claim(request: Request) -> Response:
    body = await _body(request, ClaimBody)
    job = await run_in_threadpool(_jobs(request).claim_next, body.worker_id, body.lease_seconds)
    if job is None:
        return Response(status_code=204)
    return JSONResponse(
        {
            "trackId": job.track_id,
            "sourceSha256": job.source_sha256,
            "sourcePath": job.source_path,
            "coverPath": job.cover_path,
            "leaseSeconds": job.lease_seconds,
            "tags": job.tags,
        }
    )


@router.post("/{trackId}/heartbeat")
async def heartbeat(request: Request, track_id: TrackId) -> Response:
    body = await _body(request, LeaseBody)
    await run_in_threadpool(
        _jobs(request).heartbeat, track_id, body.source_sha256, body.worker_id, body.lease_seconds
    )
    return Response(status_code=204)


@router.post("/{trackId}/complete")
async def complete(request: Request, track_id: TrackId) -> Response:
    body = await _body(request, CompleteBody)

    def run() -> None:
        _jobs(request).complete(
            track_id,
            body.source_sha256,
            body.worker_id,
            size_bytes=body.size_bytes,
            sha256=body.sha256,
        )

    await run_in_threadpool(run)
    return Response(status_code=204)


@router.post("/{trackId}/fail")
async def fail(request: Request, track_id: TrackId) -> Response:
    body = await _body(request, FailBody)

    def run() -> None:
        _jobs(request).fail(
            track_id, body.source_sha256, body.worker_id, body.reason, permanent=body.permanent
        )

    await run_in_threadpool(run)
    return Response(status_code=204)
