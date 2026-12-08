# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`/ut/v1/ipod` (contracts/openapi/ut-v1.yaml): the caller's iPods, what goes on them, the
manifest the helper syncs from, its reports and the derived files (PLAN T62). The copies are
made elsewhere (`derived.DerivedCopies`, PLAN T61)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from ultimatetunes.core.authn import Principal, current_principal
from ultimatetunes.core.clock import format_ts
from ultimatetunes.core.services import services
from ultimatetunes.errors import InvalidParameter
from ultimatetunes.ipod import download
from ultimatetunes.ipod.derived import derived_copies
from ultimatetunes.ipod.repository import SourceRow
from ultimatetunes.ipod.service import IpodService, Play, Registration, Report

router = APIRouter(prefix="/ut/v1/ipod")

Caller = Annotated[Principal, Depends(current_principal)]
DeviceId = Annotated[str, Path(max_length=80)]
MAX_PLAY_COUNT = 100_000  # what one device can play between two syncs, with room to spare
Status = Literal["ok", "partial", "failed", "cancelled"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class _Registration(_Body):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    model: Literal["nano6", "nano7"]
    device_key: str = Field(alias="deviceKey", pattern=r"^[0-9a-f]{64}$")


class _Source(_Body):
    kind: Literal["playlist", "album", "starred", "library", "track"]
    id: str = Field(min_length=1, max_length=80)


class _Settings(_Body):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    sources: list[_Source] = Field(max_length=2000)
    max_bytes: int | None = Field(alias="maxBytes", ge=0)


class _Play(_Body):
    track_id: str = Field(alias="trackId", min_length=1, max_length=80)
    count: int = Field(ge=1, le=MAX_PLAY_COUNT)
    last_played_at: AwareDatetime | None = Field(default=None, alias="lastPlayedAt")


class _Report(_Body):
    started_at: AwareDatetime = Field(alias="startedAt")
    finished_at: AwareDatetime = Field(alias="finishedAt")
    status: Status
    added: int = Field(ge=0)
    removed: int = Field(ge=0)
    errors: list[Annotated[str, Field(max_length=300)]] = Field(max_length=50)
    plays: list[_Play] = Field(default_factory=list, max_length=5000)


async def _body[T: BaseModel](request: Request, model: type[T]) -> T:
    """The required JSON body, read after the caller is known so that a broken one never
    answers ahead of 401. The refused input is never echoed (it may hold a device key)."""
    try:
        return model.model_validate_json(await request.body())
    except ValidationError:
        raise InvalidParameter("Invalid: body") from None


def _service(request: Request) -> IpodService:
    return IpodService(services(request), derived_copies(request))


@router.get("/devices")
async def list_devices(request: Request, principal: Caller) -> dict[str, object]:
    devices = await run_in_threadpool(_service(request).list_devices, principal.user_id)
    return {"devices": devices}


async def read_registration(request: Request) -> Registration:
    """The body of a registration, checked; shared with the web page's own route."""
    body = await _body(request, _Registration)
    return Registration(body.name.strip(), body.model, body.device_key)


@router.post("/devices")
async def register_device(request: Request, principal: Caller) -> JSONResponse:
    registration = await read_registration(request)
    device, created = await run_in_threadpool(
        _service(request).register, principal.user_id, registration
    )
    return JSONResponse(device, status_code=201 if created else 200)


@router.put("/devices/{device_id}")
async def update_device(request: Request, principal: Caller, device_id: DeviceId) -> JSONResponse:
    body = await _body(request, _Settings)
    sources = [SourceRow(s.kind, s.id) for s in body.sources]
    device = await run_in_threadpool(
        _service(request).update,
        principal.user_id,
        device_id,
        body.name.strip(),
        sources,
        body.max_bytes,
    )
    return JSONResponse(device)


@router.delete("/devices/{device_id}", status_code=204)
async def delete_device(request: Request, principal: Caller, device_id: DeviceId) -> Response:
    await run_in_threadpool(_service(request).delete, principal.user_id, device_id)
    return Response(status_code=204)


def _matches(header: str | None, etag: str) -> bool:
    """`If-None-Match` (RFC 9110): `*` or any listed tag, weak or strong."""
    if header is None:
        return False
    tags = [part.strip().removeprefix("W/") for part in header.split(",")]
    return "*" in tags or etag in tags


@router.get("/devices/{device_id}/manifest")
async def manifest(request: Request, principal: Caller, device_id: DeviceId) -> Response:
    built = await run_in_threadpool(_service(request).manifest, principal.user_id, device_id)
    headers = {"ETag": built.etag}
    if _matches(request.headers.get("if-none-match"), built.etag):
        return Response(status_code=304, headers=headers)
    return JSONResponse(built.body, headers=headers)


async def read_report(request: Request) -> Report:
    """The body of a sync report, checked; shared with the web page's own route."""
    body = await _body(request, _Report)
    if body.finished_at < body.started_at:
        raise InvalidParameter("Invalid: finishedAt is before startedAt")
    return Report(
        started_at=format_ts(body.started_at),
        finished_at=format_ts(body.finished_at),
        status=body.status,
        added=body.added,
        removed=body.removed,
        errors=tuple(body.errors),
        plays=tuple(
            Play(
                p.track_id,
                p.count,
                None if p.last_played_at is None else format_ts(p.last_played_at),
            )
            for p in body.plays
        ),
    )


@router.post("/devices/{device_id}/reports", status_code=204)
async def report_sync(request: Request, principal: Caller, device_id: DeviceId) -> Response:
    report = await read_report(request)
    await run_in_threadpool(_service(request).report, principal.user_id, device_id, report)
    return Response(status_code=204)


@router.get("/tracks/{track_id}/derived")
async def download_derived(request: Request, principal: Caller, track_id: DeviceId) -> Response:
    return await download.serve(request, services(request), principal.user_id, track_id)
