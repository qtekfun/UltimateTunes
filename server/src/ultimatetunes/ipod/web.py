# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""App hook of the iPod area (`app.AREAS`): every `UT_IPOD_EVICT_INTERVAL_S` (default 10 min;
0 turns it off) the lifespan evicts derived copies above the disk budget
(`UT_IPOD_DERIVED_BUDGET_BYTES`), oldest use first, never one used within
`UT_IPOD_DERIVED_MIN_AGE_S` or pinned by a download."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from datetime import timedelta
from typing import Any

import anyio
from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from ultimatetunes.core.services import Services
from ultimatetunes.ipod.derived_jobs import DerivedJobs
from ultimatetunes.ipod.settings import IpodSettings

log = logging.getLogger(__name__)
Lifespan = Callable[[Any], AbstractAsyncContextManager[Any]]


async def _run_forever(jobs: DerivedJobs, settings: IpodSettings) -> None:
    while True:
        await anyio.sleep(settings.ipod_evict_interval_s)
        try:
            await run_in_threadpool(
                jobs.evict,
                settings.ipod_derived_budget_bytes,
                timedelta(seconds=settings.ipod_derived_min_age_s),
            )
        except Exception:
            log.exception("derived copy eviction failed")


def with_eviction(inner: Lifespan, jobs: DerivedJobs, settings: IpodSettings) -> Lifespan:
    @asynccontextmanager
    async def lifespan(app: Any) -> AsyncIterator[Any]:
        async with inner(app) as state:
            task = asyncio.ensure_future(_run_forever(jobs, settings))
            try:
                yield state
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return lifespan


def install(app: FastAPI, services: Services) -> None:
    settings = IpodSettings()
    if settings.ipod_evict_interval_s > 0:
        jobs = DerivedJobs(
            services.db, services.clock, services.settings.music_dir, settings.ipod_derived_dir
        )
        app.router.lifespan_context = with_eviction(app.router.lifespan_context, jobs, settings)
