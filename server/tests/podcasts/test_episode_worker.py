# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The worker downloads an episode against the real api (fake downloader)."""

from collections.abc import AsyncIterator
from typing import cast

import anyio
import httpx
import pytest
from pydantic import SecretStr

from ultimatetunes.app import create_app
from ultimatetunes.core.limits import DownloadLimits
from ultimatetunes.core.services import Services
from ultimatetunes.errors import WorkerErrorCode
from ultimatetunes.worker.archiver import PendingArchiver
from ultimatetunes.worker.client import ClaimedJob, HttpWorkerApi, JobHints, WorkerApi
from ultimatetunes.worker.downloader import DownloadError, DownloadResult
from ultimatetunes.worker.episodes import archive_episode, episode_limits
from ultimatetunes.worker.fake import FakeDownloader, silence_opus
from ultimatetunes.worker.loop import Worker
from ultimatetunes.worker.settings import WorkerSettings

from .test_episode_jobs import EPISODE, PATH, TOKEN, enqueue, episode, worker  # noqa: F401

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def api(services: Services, worker: object) -> AsyncIterator[HttpWorkerApi]:  # noqa: F811
    services.settings = services.settings.model_copy(update={"worker_token": SecretStr(TOKEN)})
    transport = httpx.ASGITransport(app=create_app(services=services))
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
        yield HttpWorkerApi(client, TOKEN)


def build(services: Services, api: HttpWorkerApi, downloader: FakeDownloader) -> Worker:
    return Worker(
        api=api,
        downloader=downloader,
        archiver=PendingArchiver(),  # episodes never reach it
        staging=services.staging,
        library=services.library,
        settings=WorkerSettings(),
        worker_id="w",
    )


async def test_an_episode_is_downloaded_copied_and_kept_in_staging(
    services: Services, api: HttpWorkerApi
) -> None:
    job = enqueue(services)
    await build(services, api, FakeDownloader(services.staging, delay_s=0)).run_once()
    stored = episode(services)
    assert stored["state"] == "ready"
    assert stored["path"] == PATH
    assert stored["size_bytes"] == len(silence_opus())
    assert services.library.local_path(PATH).read_bytes() == silence_opus()
    done = services.jobs.get(job.id)
    assert done is not None
    assert done.state == "ready"


async def test_an_episode_over_its_limit_fails(
    services: Services, api: HttpWorkerApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UT_MAX_EPISODE_BYTES", str(1024 * 1024))
    enqueue(services)
    downloader = FakeDownloader(services.staging, delay_s=0)
    downloader._audio = b"x" * (2 * 1024 * 1024)
    await build(services, api, downloader).run_once()
    assert episode(services)["state"] == "failed"
    assert episode(services)["error_code"] == "episode_over_limit"


def claimed(**changes: object) -> ClaimedJob:
    return ClaimedJob(
        "job",
        "",
        "vid00000001",
        1,
        3,
        "job/1",
        JobHints("", ""),
        "lease",
        20,
        **changes,  # type: ignore[arg-type]
    )


def test_limits_of_a_job() -> None:
    assert episode_limits(claimed()) is None
    limits = episode_limits(claimed(kind="episode", max_duration_s=100, max_bytes=200))
    assert limits is not None
    assert (limits.max_track_duration_s, limits.max_download_bytes) == (100, 200)
    default = episode_limits(claimed(kind="episode"))
    assert default is not None
    assert default.max_download_bytes == DownloadLimits().max_download_bytes


class Reserve:
    async def register_episode(self, _body: dict[str, object]) -> str:
        return PATH


async def archive(services: Services, content_type: str = "audio/webm") -> str:
    final = "job/1/a.webm"
    target = services.staging.local_path(final)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"new")
    result = DownloadResult(final, "251", "webm", content_type, 3, None)
    job = claimed(kind="episode", episode_id=EPISODE)
    api = cast("WorkerApi", Reserve())
    return await archive_episode(
        job,
        result,
        api,
        services.staging,
        services.library,
    )


@pytest.mark.parametrize("there", [None, b"new", b"old attempt"])
async def test_the_copy_replaces_only_other_bytes(services: Services, there: bytes | None) -> None:
    target = services.library.local_path(PATH)
    if there is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(there)
    assert await archive(services) == PATH
    assert target.read_bytes() == b"new"
    assert services.staging.exists("job/1/a.webm")


async def test_another_container_is_refused(services: Services) -> None:
    with pytest.raises(DownloadError) as error:
        await archive(services, "audio/ogg")
    assert error.value.code == WorkerErrorCode.FORMAT_UNAVAILABLE


async def test_a_disk_error_is_a_storage_error(
    services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object) -> None:
        raise OSError(28, "No space left")

    monkeypatch.setattr(services.library, "import_file", refuse)
    with anyio.fail_after(5), pytest.raises(DownloadError) as error:
        await archive(services)
    assert error.value.code == WorkerErrorCode.STORAGE_ERROR
