# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The worker's derived iPod copy pass: the loop of claim, make, heartbeat and report, against
a scripted api and against the real api in process (PLAN T61). `derive` itself is covered by
`tests/ipod_derived_core`; here it is replaced by a function that writes the file."""

import hashlib
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from pydantic import SecretStr

from tests.ipod.conftest import ARTIST, NOW, track
from ultimatetunes.app import create_app
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services, build_services
from ultimatetunes.db import migrate
from ultimatetunes.errors import LeaseLost, PathRejected, TunesError
from ultimatetunes.ipod.derived import DbDerivedCopies
from ultimatetunes.ipod.derived_core.derive import DeriveError, DeriveJob, DeriveResult, Runner
from ultimatetunes.ipod.derived_core.layout import derived_rel_path
from ultimatetunes.settings import Settings
from ultimatetunes.tagging.ffmpeg import FfmpegError
from ultimatetunes.worker.client import ApiUnavailableError, HttpWorkerApi
from ultimatetunes.worker.derived import (
    DerivedClaim,
    DerivedWorker,
    HttpDerivedApi,
    default_settings,
)

pytestmark = pytest.mark.anyio
TOKEN = "w" * 40
AUDIO = b"opus-ish bytes"
SHA = hashlib.sha256(AUDIO).hexdigest()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def claim(**changes: Any) -> DerivedClaim:
    base = DerivedClaim(
        track_id=track(1),
        source_sha256=SHA,
        source_path="a/1.opus",
        cover_path="a/cover.jpg",
        lease_s=60,
        tags={"title": "One", "artist": "A", "track": 2, "year": True, "album": ""},
    )
    return DerivedClaim(**{**base.__dict__, **changes})


class Api:
    """A scripted `DerivedApi` that records what the worker reports."""

    def __init__(self, job: DerivedClaim | None = None) -> None:
        self.job = job
        self.calls: list[tuple[str, Any]] = []
        self.claim_error: Exception | None = None
        self.beat_error: Exception | None = None
        self.report_error: Exception | None = None

    async def claim(self, worker_id: str, lease_s: int) -> DerivedClaim | None:
        if self.claim_error:
            raise self.claim_error
        return self.job

    async def heartbeat(self, worker_id: str, job: DerivedClaim) -> None:
        self.calls.append(("heartbeat", None))
        if self.beat_error:
            raise self.beat_error

    async def complete(self, worker_id: str, job: DerivedClaim, result: DeriveResult) -> None:
        self.calls.append(("complete", result))
        if self.report_error:
            raise self.report_error

    async def fail(
        self, worker_id: str, job: DerivedClaim, reason: str, *, permanent: bool
    ) -> None:
        self.calls.append(("fail", (reason, permanent)))
        if self.report_error:
            raise self.report_error


RESULT = DeriveResult("x/y.m4a", 9, "d" * 64, 1000, datetime(2026, 10, 12, tzinfo=UTC))


def worker(api: Api, make: Callable[..., Any], tmp_path: Path, lease_s: int = 120) -> DerivedWorker:
    async def runner(args: Any, limit: float, /) -> Any:  # never called: `make` replaces derive
        raise AssertionError

    return DerivedWorker(
        api=api,
        runner=runner,
        clock=FakeClock(),
        settings=default_settings(tmp_path / "music", tmp_path / "staging", tmp_path / "derived"),
        worker_id="w1",
        lease_s=lease_s,
        make=make,
    )


async def ok(job: DeriveJob, runner: Runner, clock: Any, settings: Any) -> DeriveResult:
    return RESULT


def failing(error: Exception) -> Callable[..., Any]:
    async def make(*_args: Any) -> DeriveResult:
        raise error

    return make


async def test_no_job_means_nothing_done(tmp_path: Path) -> None:
    assert await worker(Api(None), ok, tmp_path).run_once() is False


@pytest.mark.parametrize("error", [ApiUnavailableError("down"), TunesError("no")])
async def test_a_failed_claim_is_not_a_job(tmp_path: Path, error: Exception) -> None:
    api = Api(claim())
    api.claim_error = error
    assert await worker(api, ok, tmp_path).run_once() is False


async def test_a_made_copy_is_reported_complete(tmp_path: Path) -> None:
    seen: list[DeriveJob] = []

    async def make(job: DeriveJob, *_rest: Any) -> DeriveResult:
        seen.append(job)
        return RESULT

    api = Api(claim())
    assert await worker(api, make, tmp_path).run_once() is True
    assert api.calls == [("complete", RESULT)]
    made = seen[0]
    assert made.src == tmp_path / "music" / "a/1.opus"
    assert made.cover == tmp_path / "music" / "a/cover.jpg"
    assert (made.tags.title, made.tags.artist, made.tags.track) == ("One", "A", 2)
    assert made.tags.album is None  # an empty tag is no tag
    assert made.tags.year is None  # a bool is not a number


async def test_without_a_cover_there_is_no_cover_path(tmp_path: Path) -> None:
    seen: list[DeriveJob] = []

    async def make(job: DeriveJob, *_rest: Any) -> DeriveResult:
        seen.append(job)
        return RESULT

    await worker(Api(claim(cover_path=None)), make, tmp_path).run_once()
    assert seen[0].cover is None


@pytest.mark.parametrize(
    ("error", "permanent"),
    [
        (DeriveError("the source changed", permanent=True), True),
        (DeriveError("ffmpeg exited 1"), False),
        (
            PathRejected(
                "..",
            ),
            True,
        ),
        (FfmpegError("unexpected input"), True),
        (ValueError("bad"), True),
        (RuntimeError("boom"), False),
    ],
)
async def test_failures_are_reported_with_their_kind(
    tmp_path: Path, error: Exception, permanent: bool
) -> None:
    api = Api(claim())
    assert await worker(api, failing(error), tmp_path).run_once() is True
    [(kind, (reason, flag))] = api.calls
    assert (kind, flag) == ("fail", permanent)
    assert "boom" not in reason  # an unexpected error never leaks its text


async def test_a_lost_lease_drops_the_work_without_reporting(tmp_path: Path) -> None:
    api = Api(claim(lease_s=3))
    api.beat_error = LeaseLost("another worker")

    async def slow(*_args: Any) -> DeriveResult:
        await anyio.sleep(30)  # cancelled by the lost lease long before
        return RESULT

    assert await worker(api, slow, tmp_path).run_once() is True
    assert [kind for kind, _ in api.calls] == ["heartbeat"]


async def test_a_heartbeat_hiccup_does_not_stop_the_work(tmp_path: Path) -> None:
    api = Api(claim(lease_s=3))
    api.beat_error = ApiUnavailableError("blip")

    async def slow(*_args: Any) -> DeriveResult:
        await anyio.sleep(1.3)  # at least one heartbeat (every second) fails and is skipped
        return RESULT

    assert await worker(api, slow, tmp_path).run_once() is True
    kinds = [kind for kind, _ in api.calls]
    assert kinds[0] == "heartbeat"
    assert kinds[-1] == "complete"


@pytest.mark.parametrize("error", [LeaseLost("late"), ApiUnavailableError("down"), TunesError("x")])
async def test_a_report_that_cannot_be_delivered_is_only_logged(
    tmp_path: Path, error: Exception
) -> None:
    api = Api(claim())
    api.report_error = error
    assert await worker(api, ok, tmp_path).run_once() is True
    api2 = Api(claim())
    api2.report_error = error
    assert await worker(api2, failing(DeriveError("x")), tmp_path).run_once() is True


async def test_a_task_neither_done_nor_failed_reports_nothing(tmp_path: Path) -> None:
    api = Api(claim())
    w = worker(api, ok, tmp_path)
    await w._report(claim(), None, None)
    assert api.calls == []


def test_default_settings_roots(tmp_path: Path) -> None:
    roots = default_settings(tmp_path / "m", tmp_path / "s", tmp_path / "d").roots
    assert (roots.library, roots.staging, roots.derived) == (
        tmp_path / "m",
        tmp_path / "s",
        tmp_path / "d",
    )


# -- against the real api, in process ---------------------------------------------------


@pytest.fixture
async def real(
    settings: Settings, clock: FakeClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Services, httpx.AsyncClient, Path, Path]]:
    from tests.conftest import CONTRACTS  # noqa: PLC0415
    from tests.ipod.conftest import _seed  # noqa: PLC0415

    derived = tmp_path / "derived"
    derived.mkdir()
    monkeypatch.setenv("UT_IPOD_DERIVED_DIR", str(derived))
    configured = settings.model_copy(
        update={"migrations_dir": CONTRACTS / "db" / "migrations", "worker_token": SecretStr(TOKEN)}
    )
    conn = migrate.connect(configured.database_file)
    migrate.migrate(conn, configured.migrations_dir, clock)
    conn.close()
    services = build_services(configured, clock)
    _seed(services)
    music = services.settings.music_dir / "a"
    music.mkdir(parents=True)
    (music / "1.opus").write_bytes(AUDIO)
    app = create_app(services=services)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as client:
        yield services, client, services.settings.music_dir, derived
    services.db.close()


async def test_a_copy_goes_from_request_to_ready_through_the_http_api(
    real: tuple[Services, httpx.AsyncClient, Path, Path], clock: FakeClock, tmp_path: Path
) -> None:
    services, client, music, derived = real
    DbDerivedCopies(services.db, clock).request(track(1))
    assert DbDerivedCopies(services.db, clock).status(track(1)).state == "pending"

    async def make(job: DeriveJob, runner: Runner, _clock: Any, settings: Any) -> DeriveResult:
        assert job.src == music / "a/1.opus"
        assert job.source_sha256 == SHA
        assert job.tags.title == "One"
        target = derived / derived_rel_path(job.track_id, job.source_sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"m4a!")
        return DeriveResult(str(target), 4, "e" * 64, 1000, datetime(2026, 10, 12, tzinfo=UTC))

    api = HttpDerivedApi(HttpWorkerApi(client, TOKEN, retries=0))
    worker_ = DerivedWorker(
        api=api,
        runner=None,  # type: ignore[arg-type]
        clock=clock,
        settings=default_settings(music, tmp_path / "staging", derived),
        worker_id="w1",
        make=make,
    )
    assert await worker_.run_once() is True
    status = DbDerivedCopies(services.db, clock).status(track(1))
    assert (status.state, status.size_bytes, status.sha256) == ("ready", 4, "e" * 64)
    assert await worker_.run_once() is False  # nothing else waits


async def test_a_failed_copy_over_http_is_recorded_and_backs_off(
    real: tuple[Services, httpx.AsyncClient, Path, Path], clock: FakeClock, tmp_path: Path
) -> None:
    services, client, music, derived = real
    DbDerivedCopies(services.db, clock).request(track(1))
    worker_ = DerivedWorker(
        api=HttpDerivedApi(HttpWorkerApi(client, TOKEN, retries=0)),
        runner=None,  # type: ignore[arg-type]
        clock=clock,
        settings=default_settings(music, tmp_path / "staging", derived),
        worker_id="w1",
        make=failing(DeriveError("ffmpeg exited 1")),
    )
    assert await worker_.run_once() is True
    assert DbDerivedCopies(services.db, clock).status(track(1)).state == "failed"
    assert await worker_.run_once() is False  # backing off


async def test_the_loop_makes_a_copy_when_no_download_waits(
    real: tuple[Services, httpx.AsyncClient, Path, Path], clock: FakeClock, tmp_path: Path
) -> None:
    from ultimatetunes.worker.client import NoJob  # noqa: PLC0415
    from ultimatetunes.worker.loop import Worker  # noqa: PLC0415
    from ultimatetunes.worker.settings import WorkerSettings  # noqa: PLC0415

    services, client, music, derived = real
    made = DerivedWorker(
        api=Api(claim()),
        runner=None,  # type: ignore[arg-type]
        clock=clock,
        settings=default_settings(music, tmp_path / "staging", derived),
        worker_id="w1",
        make=ok,
    )
    loop_worker = Worker(
        api=HttpWorkerApi(client, TOKEN, retries=0),
        downloader=None,  # type: ignore[arg-type]
        archiver=None,  # type: ignore[arg-type]
        staging=services.staging,
        library=services.library,
        settings=WorkerSettings(poll_interval_s=0.5),
        worker_id="w1",
        derived=made,
        clock=clock,
    )
    assert await loop_worker._idle(NoJob(None)) == 0.0
    made.api = Api(None)
    assert await loop_worker._idle(NoJob(None)) == 0.5
    assert await loop_worker._idle(NoJob(7.0)) == 7.0
    # A pause because YouTube blocks the downloads does not stop the copies.
    loop_worker.paused_until = clock.monotonic() + 1800
    made.api = Api(claim())
    assert await loop_worker.run_once() == 0.0
    made.api = Api(None)
    assert await loop_worker.run_once() == 0.5
    loop_worker.derived = None
    assert await loop_worker._idle(NoJob(None)) == 0.5


async def test_a_copies_only_worker_never_asks_for_downloads(
    clock: FakeClock, tmp_path: Path
) -> None:
    from ultimatetunes.worker.loop import Worker  # noqa: PLC0415
    from ultimatetunes.worker.settings import WorkerSettings  # noqa: PLC0415

    made = DerivedWorker(
        api=Api(claim()),
        runner=None,  # type: ignore[arg-type]
        clock=clock,
        settings=default_settings(tmp_path / "music", tmp_path / "staging", tmp_path / "derived"),
        worker_id="w2",
        make=ok,
    )
    only = Worker(
        api=None,  # type: ignore[arg-type]  # any call to the download api would fail
        downloader=None,  # type: ignore[arg-type]
        archiver=None,  # type: ignore[arg-type]
        staging=None,  # type: ignore[arg-type]
        library=None,  # type: ignore[arg-type]
        settings=WorkerSettings(worker_downloads=False, poll_interval_s=0.5),
        worker_id="w2",
        derived=made,
        clock=clock,
    )
    await only.housekeeping()  # no status report, no yt-dlp update
    assert await only.run_once() == 0.0
    made.api = Api(None)
    assert await only.run_once() == 0.5


async def test_build_worker_makes_copies_only_when_enabled(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ultimatetunes.worker.loop import build_worker  # noqa: PLC0415
    from ultimatetunes.worker.settings import WorkerSettings  # noqa: PLC0415

    fake = settings.model_copy(update={"fake_youtube": True, "worker_token": SecretStr(TOKEN)})
    async with httpx.AsyncClient() as client:
        monkeypatch.delenv("UT_IPOD_DERIVE_ENABLED", raising=False)
        assert build_worker(fake, WorkerSettings(), client).derived is None
        monkeypatch.setenv("UT_IPOD_DERIVE_ENABLED", "true")
        monkeypatch.setenv("UT_IPOD_DERIVED_DIR", str(tmp_path / "derived"))
        enabled = build_worker(fake, WorkerSettings(worker_id="w3"), client)
        assert enabled.derived is not None
        assert enabled.derived.worker_id == "w3"
        assert enabled.derived.settings.roots.derived == tmp_path / "derived"


_ = (ARTIST, NOW)


async def test_heartbeat_over_http_extends_the_lease(
    real: tuple[Services, httpx.AsyncClient, Path, Path], clock: FakeClock
) -> None:
    services, client, _music, _derived = real
    DbDerivedCopies(services.db, clock).request(track(1))
    api = HttpDerivedApi(HttpWorkerApi(client, TOKEN, retries=0))
    job = await api.claim("w1", 60)
    assert job is not None
    await api.heartbeat("w1", job)  # no error: the lease is ours
    with pytest.raises(LeaseLost):
        await api.heartbeat("w2", job)
