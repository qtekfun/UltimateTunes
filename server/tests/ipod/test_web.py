# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The eviction loop the iPod area adds to the app's lifespan."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi import FastAPI

from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services
from ultimatetunes.ipod import web
from ultimatetunes.ipod.settings import IpodSettings


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[int, timedelta]] = []
        self.fail_once = False

    def evict(self, budget: int, min_age: timedelta) -> int:
        self.calls.append((budget, min_age))
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("disk on fire")
        return 0


@pytest.mark.anyio
async def test_the_loop_evicts_with_the_configured_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = Recorder()
    settings = IpodSettings(
        ipod_derived_budget_bytes=5, ipod_derived_min_age_s=7, ipod_evict_interval_s=1
    )
    sleeps = 0

    async def sleep(_seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps > 3:
            raise asyncio.CancelledError
        jobs.fail_once = sleeps == 1  # the first pass fails: the loop goes on

    monkeypatch.setattr(anyio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await web._run_forever(jobs, settings)  # type: ignore[arg-type]
    assert jobs.calls == [(5, timedelta(seconds=7))] * 3


@pytest.mark.anyio
async def test_the_lifespan_runs_and_stops_the_loop() -> None:
    entered: list[str] = []

    @asynccontextmanager
    async def inner(_app: Any) -> Any:
        entered.append("inner")
        yield "state"

    settings = IpodSettings(ipod_evict_interval_s=3600)
    jobs = Recorder()
    wrapped = web.with_eviction(inner, jobs, settings)  # type: ignore[arg-type]
    async with wrapped(None) as state:
        assert state == "state"
        await asyncio.sleep(0)
    assert entered == ["inner"]
    assert jobs.calls == []  # an hour never passed


def test_install_hooks_the_lifespan_only_when_enabled(
    services: Services, clock: FakeClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UT_IPOD_DERIVED_DIR", str(tmp_path / "derived"))
    app = FastAPI()
    before = app.router.lifespan_context
    monkeypatch.setenv("UT_IPOD_EVICT_INTERVAL_S", "0")
    web.install(app, services)
    assert app.router.lifespan_context is before
    monkeypatch.setenv("UT_IPOD_EVICT_INTERVAL_S", "600")
    web.install(app, services)
    assert app.router.lifespan_context is not before
