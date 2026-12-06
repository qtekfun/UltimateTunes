# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`downloadIpodDerived`: the ready derived copy of a track, with Range. The path comes only
from the database, relative to the derived root, and goes through the store's path checks."""

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from ultimatetunes.core.clock import format_ts
from ultimatetunes.core.services import Services
from ultimatetunes.core.storage import LocalLibraryStore
from ultimatetunes.errors import NotFound, PathRejected
from ultimatetunes.ipod.repository import IpodRepository
from ultimatetunes.ipod.settings import IpodSettings
from ultimatetunes.library.stream import file_response

CONTENT_TYPE = "audio/mp4"


def _lookup(svc: Services, user_id: str, track_id: str) -> str | None:
    """The path of the ready copy, only for a track one of the caller's devices keeps. Counts
    as a use of the copy (what eviction looks at)."""
    with svc.db.transaction() as conn:
        repo = IpodRepository(conn)
        if not repo.track_in_sources(user_id, track_id):
            return None
        path = repo.ready_path(track_id)
        if path is not None:
            repo.touch(track_id, path, format_ts(svc.clock.now()))
        return path


async def serve(
    request: Request, svc: Services, user_id: str, track_id: str, root: IpodSettings | None = None
) -> Response:
    path = await run_in_threadpool(_lookup, svc, user_id, track_id)
    if path is None:
        raise NotFound("Derived file not found")
    store = LocalLibraryStore((root or IpodSettings()).ipod_derived_dir)
    try:
        size = await run_in_threadpool(store.size, path)
    except (OSError, PathRejected):
        raise NotFound("Derived file not found") from None
    return file_response(
        store,
        path,
        size=size,
        content_type=CONTENT_TYPE,
        range_header=request.headers.get("range"),
    )
