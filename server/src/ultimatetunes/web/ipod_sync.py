# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Syncing an iPod from the web page: what the browser fetches and tells the server.

The sync itself runs in the browser (`static/web/ipod-sync.js` and its worker, which runs our
Python sync code with Pyodide) and writes to the iPod through the browser's folder access. These
routes are the session's counterpart of `/ut/v1/ipod`, on the same `IpodService`: register the
device (by a hash; its serial number stays in the browser), read what it should carry, download
the derived copies and report the result. No API key reaches the browser.
"""

from pathlib import Path as FilePath
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, Response

from ultimatetunes.admin.security import csrf_failure, csrf_ok
from ultimatetunes.core.services import services
from ultimatetunes.ipod import download
from ultimatetunes.ipod.derived import derived_copies
from ultimatetunes.ipod.routes import read_registration, read_report
from ultimatetunes.ipod.service import IpodService
from ultimatetunes.ipod.settings import IpodSettings
from ultimatetunes.web.routes import CsrfRejected, ItemId, Listener, ListenerDep, WebRoute
from ultimatetunes.web.security import IPOD_SYNC_PREFIX, PREFIX

router = APIRouter(route_class=WebRoute)
DEVICES = IPOD_SYNC_PREFIX + "devices"
# Exactly the files `server/docker/ipod_web.py` makes, with the type each is served as.
RUNTIME = {
    "pyodide.mjs": "text/javascript",
    "pyodide.asm.mjs": "text/javascript",
    "pyodide.asm.wasm": "application/wasm",
    "python_stdlib.zip": "application/zip",
    "pyodide-lock.json": "application/json",
    "ultimatetunes_ipod.zip": "application/zip",
}


def _service(request: Request) -> IpodService:
    return IpodService(services(request), derived_copies(request))


def runtime_dir() -> FilePath:
    return IpodSettings().ipod_web_dir


def available() -> bool:
    """Whether this server can offer the sync in the browser at all."""
    return all((runtime_dir() / name).is_file() for name in RUNTIME)


def _posting(request: Request, listener: ListenerDep) -> Listener:
    """A state change sent as JSON: the CSRF token comes in its header."""
    if not csrf_ok(request, listener.session.csrf, None):
        csrf_failure(request)
        raise CsrfRejected
    return listener


Poster = Annotated[Listener, Depends(_posting)]


@router.post(DEVICES, include_in_schema=False)
async def register(request: Request, me: Poster) -> Response:
    registration = await read_registration(request)
    device, _ = await run_in_threadpool(_service(request).register, me.user.id, registration)
    return JSONResponse({"id": device["id"], "name": device["name"]})


@router.get(DEVICES + "/{id}/manifest", include_in_schema=False)
async def manifest(request: Request, me: ListenerDep, device_id: ItemId) -> Response:
    built = await run_in_threadpool(_service(request).manifest, me.user.id, device_id)
    return JSONResponse(built.body)


@router.post(DEVICES + "/{id}/report", include_in_schema=False)
async def report(request: Request, me: Poster, device_id: ItemId) -> Response:
    sent = await read_report(request)
    await run_in_threadpool(_service(request).report, me.user.id, device_id, sent)
    return Response(status_code=204)


@router.get(IPOD_SYNC_PREFIX + "tracks/{id}", include_in_schema=False)
async def track(request: Request, me: ListenerDep, item_id: ItemId) -> Response:
    return await download.serve(request, services(request), me.user.id, item_id)


@router.get(PREFIX + "/ipod-runtime/{name}", include_in_schema=False)
def runtime(name: Annotated[str, Path(max_length=80)]) -> Response:
    path = runtime_dir() / name
    if name not in RUNTIME or not path.is_file():
        return Response("Not found", status_code=404, media_type="text/plain")
    return FileResponse(path, media_type=RUNTIME[name], headers={"Cache-Control": "max-age=3600"})
