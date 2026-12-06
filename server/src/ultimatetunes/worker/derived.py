# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The worker's side of the derived iPod copies (PLAN T61): claim a copy over the internal API,
make it with `derive`, keep the lease alive meanwhile, then report. No database: the api owns
the rules (`ipod/derived_jobs.py`); the worker only needs `/music` to read and the derived
volume to write. A lost lease (`409`) drops the work without reporting."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import anyio

from ultimatetunes.core.clock import Clock
from ultimatetunes.errors import LeaseLost, NotFound, PathRejected, TunesError
from ultimatetunes.ipod.derived_core.derive import (
    DeriveError,
    DeriveJob,
    DeriveResult,
    DeriveSettings,
    Runner,
    derive,
)
from ultimatetunes.ipod.derived_core.ffmpeg import Roots, Tags
from ultimatetunes.tagging.ffmpeg import FfmpegError
from ultimatetunes.worker.client import ApiUnavailableError, HttpWorkerApi

log = logging.getLogger(__name__)

_BASE = "/internal/v1/ipod/derived"
_REASON = 300


@dataclass(frozen=True)
class DerivedClaim:
    track_id: str
    source_sha256: str
    source_path: str
    cover_path: str | None
    lease_s: int
    tags: dict[str, Any]


class DerivedApi(Protocol):
    async def claim(self, worker_id: str, lease_s: int) -> DerivedClaim | None: ...

    async def heartbeat(self, worker_id: str, job: DerivedClaim) -> None: ...

    async def complete(self, worker_id: str, job: DerivedClaim, result: DeriveResult) -> None: ...

    async def fail(
        self, worker_id: str, job: DerivedClaim, reason: str, *, permanent: bool
    ) -> None: ...


class HttpDerivedApi:
    def __init__(self, api: HttpWorkerApi) -> None:
        self._api = api

    async def claim(self, worker_id: str, lease_s: int) -> DerivedClaim | None:
        response = await self._api.post_json(
            f"{_BASE}/claim", {"workerId": worker_id, "leaseSeconds": lease_s}
        )
        if response.status_code == 204:  # noqa: PLR2004
            return None
        raw = response.json()
        return DerivedClaim(
            track_id=str(raw["trackId"]),
            source_sha256=str(raw["sourceSha256"]),
            source_path=str(raw["sourcePath"]),
            cover_path=raw.get("coverPath"),
            lease_s=int(raw["leaseSeconds"]),
            tags=dict(raw["tags"]),
        )

    async def heartbeat(self, worker_id: str, job: DerivedClaim) -> None:
        await self._api.post_json(
            f"{_BASE}/{job.track_id}/heartbeat",
            {"workerId": worker_id, "sourceSha256": job.source_sha256, "leaseSeconds": job.lease_s},
        )

    async def complete(self, worker_id: str, job: DerivedClaim, result: DeriveResult) -> None:
        await self._api.post_json(
            f"{_BASE}/{job.track_id}/complete",
            {
                "workerId": worker_id,
                "sourceSha256": job.source_sha256,
                "sizeBytes": result.size_bytes,
                "sha256": result.sha256,
            },
        )

    async def fail(
        self, worker_id: str, job: DerivedClaim, reason: str, *, permanent: bool
    ) -> None:
        await self._api.post_json(
            f"{_BASE}/{job.track_id}/fail",
            {
                "workerId": worker_id,
                "sourceSha256": job.source_sha256,
                "reason": reason[:_REASON],
                "permanent": permanent,
            },
        )


def _tags(raw: dict[str, Any]) -> Tags:
    def text(key: str) -> str | None:
        value = raw.get(key)
        return value if isinstance(value, str) and value else None

    def number(key: str) -> int | None:
        value = raw.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return Tags(
        title=text("title"),
        artist=text("artist"),
        album=text("album"),
        album_artist=text("albumArtist"),
        genre=text("genre"),
        track=number("track"),
        disc=number("disc"),
        year=number("year"),
    )


class DerivedWorker:
    def __init__(  # noqa: PLR0913 - the collaborators, all injected
        self,
        *,
        api: DerivedApi,
        runner: Runner,
        clock: Clock,
        settings: DeriveSettings,
        worker_id: str,
        lease_s: int = 120,
        make: Callable[..., Any] = derive,
    ) -> None:
        self.api = api
        self.runner = runner
        self.clock = clock
        self.settings = settings
        self.worker_id = worker_id
        self.lease_s = lease_s
        self._derive = make

    async def run_once(self) -> bool:
        """Claims and makes one copy. True when there was one (whatever came of it)."""
        try:
            job = await self.api.claim(self.worker_id, self.lease_s)
        except (ApiUnavailableError, TunesError) as exc:
            log.warning("derived copy: claim failed: %s", exc)
            return False
        if job is None:
            return False
        await self._make(job)
        return True

    async def _make(self, job: DerivedClaim) -> None:
        lost = False
        result: DeriveResult | None = None
        failure: DeriveError | None = None
        async with anyio.create_task_group() as group:

            async def beat() -> None:
                nonlocal lost
                while True:
                    await anyio.sleep(max(job.lease_s / 3, 1))
                    try:
                        await self.api.heartbeat(self.worker_id, job)
                    except (LeaseLost, NotFound):
                        lost = True
                        group.cancel_scope.cancel()
                        return
                    except (ApiUnavailableError, TunesError) as exc:
                        log.warning("derived copy: heartbeat failed: %s", exc)

            group.start_soon(beat)
            try:
                result = await self._derive(self._job(job), self.runner, self.clock, self.settings)
            except DeriveError as exc:
                failure = exc
            except (PathRejected, FfmpegError, ValueError) as exc:
                failure = DeriveError(f"rejected: {type(exc).__name__}", permanent=True)
            except Exception:
                log.exception("derived copy: unexpected failure")
                failure = DeriveError("internal error")
            group.cancel_scope.cancel()
        if lost:
            log.warning("derived copy: the lease was lost, the work is dropped")
            return
        await self._report(job, result, failure)

    async def _report(
        self, job: DerivedClaim, result: DeriveResult | None, failure: DeriveError | None
    ) -> None:
        try:
            if result is not None:
                await self.api.complete(self.worker_id, job, result)
            elif failure is not None:
                await self.api.fail(self.worker_id, job, str(failure), permanent=failure.permanent)
        except (LeaseLost, NotFound):
            log.warning("derived copy: the answer came too late, the lease is gone")
        except (ApiUnavailableError, TunesError) as exc:
            log.warning("derived copy: could not report: %s", exc)

    def _job(self, job: DerivedClaim) -> DeriveJob:
        roots = self.settings.roots
        cover = None if job.cover_path is None else roots.library / job.cover_path
        return DeriveJob(
            track_id=job.track_id,
            source_sha256=job.source_sha256,
            src=roots.library / job.source_path,
            tags=_tags(job.tags),
            cover=cover,
        )


def default_settings(library: Path, staging: Path, derived: Path) -> DeriveSettings:
    return DeriveSettings(Roots(library, staging, derived))
