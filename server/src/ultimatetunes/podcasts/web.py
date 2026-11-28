# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""App hook of podcasts (`app.AREAS`): the lifespan runs the scheduled refresh of followed
shows (`podcasts.refresh`) every `UT_PODCAST_REFRESH_TICK_S` (0 turns it off). The first tick
comes one tick after start.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI

from ultimatetunes.core.services import Services
from ultimatetunes.podcasts.refresh import Refresher
from ultimatetunes.podcasts.service import podcast_settings

Lifespan = Callable[[Any], AbstractAsyncContextManager[Any]]


def with_refresh(inner: Lifespan, refresher: Refresher, tick_s: float) -> Lifespan:
    @asynccontextmanager
    async def lifespan(app: Any) -> AsyncIterator[Any]:
        async with inner(app) as state:
            task = asyncio.ensure_future(refresher.run_forever(tick_s))
            try:
                yield state
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return lifespan


def install(app: FastAPI, services: Services) -> None:
    settings = podcast_settings()
    if settings.podcast_refresh_tick_s <= 0:
        return
    refresher = Refresher(services.db, services.clock, services.podcasts, settings)
    app.router.lifespan_context = with_refresh(
        app.router.lifespan_context, refresher, settings.podcast_refresh_tick_s
    )
