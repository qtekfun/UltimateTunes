# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The "iPods" page of the web player: the caller's own iPods (registered by the helper), what
each one carries (library, favourites, playlists, albums, songs), size limit and last sync.

Everything goes through `IpodService`, the same code the `/ut/v1/ipod` API uses, so a device of
another user is `not found` here too. The helper registers a device; this page never does.
Confirmations are fixed messages chosen by `?done=<code>`: nothing from the query is echoed.
"""

from typing import cast

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from ultimatetunes.core.services import services
from ultimatetunes.errors import InvalidParameter, TunesError
from ultimatetunes.ipod.derived import derived_copies
from ultimatetunes.ipod.repository import SourceRow
from ultimatetunes.ipod.service import IpodService
from ultimatetunes.web import backend, ipod_sync
from ultimatetunes.web.routes import (
    ItemId,
    Listener,
    ListenerDep,
    PostedDep,
    WebRoute,
    data,
    go,
    page,
)
from ultimatetunes.web.security import PREFIX

router = APIRouter(route_class=WebRoute)
IPODS = PREFIX + "/ipods"
STARRED = "starred"
LIBRARY = "library"
GIB = 1024**3
MAX_GIB = 4096
MAX_SOURCES = 2000  # the same limit as the API (contracts/openapi/ut-v1.yaml)
ALBUM_PAGE = 500  # the most getAlbumList2 returns at once
ALBUM_PAGES = 10
DONE = {"saved": "Saved.", "deleted": "iPod removed."}
ERRORS = {
    "size": "The size limit must be a whole number of GB (or empty).",
    "sources": "Choose at most 2000 songs, playlists and albums.",
}


def _service(request: Request) -> IpodService:
    return IpodService(services(request), derived_copies(request))


async def _library_albums(request: Request, me: Listener) -> list[backend.View]:
    """Every album of the library, by name: what can be put on an iPod."""
    albums: list[backend.View] = []
    for number in range(ALBUM_PAGES):
        found = await data(
            request,
            me,
            "getAlbumList2",
            type="alphabeticalByName",
            size=str(ALBUM_PAGE),
            offset=str(number * ALBUM_PAGE),
        )
        batch = [backend.album(a) for a in backend.items(found["albumList2"], "album")]
        albums += batch
        if len(batch) < ALBUM_PAGE:
            break
    return albums


async def _album_names(request: Request, me: Listener, ids: set[str]) -> dict[str, str]:
    """The names of chosen albums that the library list does not hold."""
    names: dict[str, str] = {}
    for album_id in sorted(ids):
        try:
            found = await data(request, me, "getAlbum", id=album_id)
        except TunesError:
            continue
        album = found.get("album")
        if isinstance(album, dict):
            names[album_id] = str(album.get("name", ""))
    return names


async def _ipods_page(
    request: Request, me: Listener, *, error: str | None = None, status: int = 200
) -> Response:
    devices = await run_in_threadpool(_service(request).list_devices, me.user.id)
    found = await data(request, me, "getPlaylists")
    playlists = [
        backend.playlist(p)
        for p in backend.items(found["playlists"], "playlist")
        if not p.get("readonly")
    ]
    wanted = {
        str(s["id"])
        for d in devices
        for s in cast(list[dict[str, object]], d["sources"])
        if s["kind"] == "album"
    }
    service = _service(request)
    chosen = {
        str(d["id"]): await run_in_threadpool(service.chosen, me.user.id, str(d["id"]))
        for d in devices
    }
    songs = await run_in_threadpool(service.songs) if devices else []
    albums = await _library_albums(request, me)
    listed = {str(a["id"]) for a in albums}
    context = {
        "chosen": chosen,
        "songs": songs,
        "albums": albums,
        "listed": listed,
        "devices": devices,
        "playlists": playlists,
        "album_names": await _album_names(request, me, wanted - listed),
        "notice": DONE.get(request.query_params.get("done", "")),
        "gib": GIB,
        "browser_sync": ipod_sync.available(),
    }
    return page(request, "ipods.html", context, listener=me, status=status, error=error)


@router.get(IPODS, include_in_schema=False)
async def ipods(request: Request, me: ListenerDep) -> Response:
    return await _ipods_page(request, me)


def _size(raw: str) -> int | None:
    if not raw.strip():
        return None
    if not raw.strip().isdecimal() or not 0 < int(raw) <= MAX_GIB:
        raise InvalidParameter("size")
    return int(raw) * GIB


@router.post(IPODS + "/{id}/settings", include_in_schema=False)
async def save(request: Request, post: PostedDep, device_id: ItemId) -> Response:
    me = post.listener
    try:
        limit = _size(post.get("max_gb"))
    except InvalidParameter:
        return await _ipods_page(request, me, error=ERRORS["size"], status=400)
    # What was picked by hand goes first: with a size limit, it is the last to be left out.
    sources = [SourceRow("track", str(v)) for v in post.form.getlist("track")]
    if post.get("starred"):
        sources.append(SourceRow("starred", STARRED))
    sources += [SourceRow("playlist", str(v)) for v in post.form.getlist("playlist")]
    sources += [SourceRow("album", str(v)) for v in post.form.getlist("album")]
    if post.get("library"):  # last: with a size limit, what was picked by hand goes first
        sources.append(SourceRow("library", LIBRARY))
    if len(sources) > MAX_SOURCES:
        return await _ipods_page(request, me, error=ERRORS["sources"], status=400)
    await run_in_threadpool(
        _service(request).update,
        me.user.id,
        device_id,
        post.get("name").strip()[:80] or "iPod",
        sources,
        limit,
    )
    return go(request, IPODS + "?done=saved")


@router.post(IPODS + "/{id}/delete", include_in_schema=False)
async def remove(request: Request, post: PostedDep, device_id: ItemId) -> Response:
    await run_in_threadpool(_service(request).delete, post.listener.user.id, device_id)
    return go(request, IPODS + "?done=deleted")
