# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Asking for, playing and deleting episodes, with the worker on the fake downloader."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any

import anyio
import httpx
import pytest
from pydantic import SecretStr

from ultimatetunes.app import create_app
from ultimatetunes.core.services import Services
from ultimatetunes.jobs.queue import PRIORITY_EPISODE_PLAY, PRIORITY_EPISODE_REQUEST
from ultimatetunes.podcasts.fake import SHOW_ID, FakePodcastCatalog
from ultimatetunes.worker.archiver import PendingArchiver
from ultimatetunes.worker.client import HttpWorkerApi
from ultimatetunes.worker.fake import FakeDownloader, silence_opus
from ultimatetunes.worker.loop import Worker
from ultimatetunes.worker.settings import WorkerSettings

pytestmark = pytest.mark.anyio
TOKEN = "worker-secret"
BASE = "/ut/v1/podcasts"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Stack:
    services: Services
    client: httpx.AsyncClient
    worker: Worker
    video: str

    @property
    def virtual(self) -> str:
        return f"ytepisode:{self.video}"

    async def rest(self, name: str, user: str = "ana", **params: str) -> httpx.Response:
        return await self.client.get(
            f"/rest/{name}", params={"apiKey": user, "f": "json", "v": "1.16.1", "c": "t", **params}
        )

    async def ask(self, episode: str | None = None) -> httpx.Response:
        return await self.client.post(
            f"{BASE}/episodes/{episode or self.virtual}/request", headers={"X-Api-Key": "ana"}
        )

    def one(self, sql: str) -> Any:
        with self.services.db.read() as conn:
            return conn.execute(sql).scalar()


@pytest.fixture
async def stack(services: Services, fake: FakePodcastCatalog) -> AsyncIterator[Stack]:
    services.settings = services.settings.model_copy(update={"worker_token": SecretStr(TOKEN)})
    transport = httpx.ASGITransport(app=create_app(services=services))
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
        worker = Worker(
            api=HttpWorkerApi(client, TOKEN),
            downloader=FakeDownloader(services.staging, delay_s=0),
            archiver=PendingArchiver(),
            staging=services.staging,
            library=services.library,
            settings=WorkerSettings(),
            worker_id="w",
        )
        yield Stack(services, client, worker, fake.shows[SHOW_ID].episodes[0].video_id)


async def test_asking_creates_the_episode_and_its_show_only(stack: Stack) -> None:
    r = await stack.ask()
    assert r.status_code == 202, r.text
    body = r.json()
    assert not body["id"].startswith("ytepisode:")
    assert body["download"]["progress"] == 0
    assert body["download"]["error"] is None
    assert stack.one("SELECT COUNT(*) FROM podcast_shows") == 1
    assert stack.one("SELECT COUNT(*) FROM podcast_episodes") == 1
    assert stack.one("SELECT COUNT(*) FROM podcast_follows") == 0
    assert stack.one("SELECT priority FROM jobs") == PRIORITY_EPISODE_REQUEST
    # Again, by either id.
    assert (await stack.ask(body["id"])).status_code == 202
    assert stack.one("SELECT COUNT(*) FROM jobs") == 1

    await stack.worker.run_once()
    done = await stack.ask()
    assert done.status_code == 200
    assert done.json()["download"] is None


async def test_playing_downloads_and_streams(stack: Stack) -> None:
    got: list[httpx.Response] = []

    async def listen() -> None:
        got.append(await stack.rest("stream", id=stack.virtual))

    with anyio.fail_after(30):
        async with anyio.create_task_group() as group:
            group.start_soon(listen)
            while stack.one("SELECT COUNT(*) FROM jobs") == 0:  # noqa: ASYNC110
                await anyio.sleep(0.01)
            assert stack.one("SELECT priority FROM jobs") == PRIORITY_EPISODE_PLAY
            await stack.worker.run_once()
    assert got[0].status_code == 200
    assert got[0].content == silence_opus()

    # Now from the library, with ranges, by its row id too.
    row_id = stack.one("SELECT id FROM podcast_episodes")
    whole = await stack.rest("download", id=row_id)
    assert whole.content == silence_opus()
    assert "attachment" in whole.headers["content-disposition"]
    part = await stack.client.get(
        "/rest/stream", params={"apiKey": "ana", "id": row_id}, headers={"Range": "bytes=0-3"}
    )
    assert (part.status_code, part.content) == (206, silence_opus()[:4])
    head = await stack.client.head("/rest/stream", params={"apiKey": "ana", "id": row_id})
    assert head.headers["content-length"] == str(len(silence_opus()))


async def test_a_head_never_starts_anything(stack: Stack) -> None:
    params = {"apiKey": "ana", "id": stack.virtual}
    r = await stack.client.head("/rest/stream", params=params)
    assert (r.status_code, r.headers["accept-ranges"]) == (200, "none")
    assert stack.one("SELECT COUNT(*) FROM podcast_episodes") == 0
    await stack.ask()
    r = await stack.client.head("/rest/stream", params=params)
    assert (r.status_code, r.headers["accept-ranges"]) == (200, "none")


async def test_a_failed_episode_does_not_play_until_asked_again(stack: Stack) -> None:
    await stack.ask()
    with stack.services.db.transaction() as tx:
        tx.execute("UPDATE jobs SET state = 'failed'")
        tx.execute("UPDATE podcast_episodes SET state = 'failed', error_code = 'x'")
    assert (await stack.rest("stream", id=stack.virtual)).status_code == 404
    params = {"apiKey": "ana", "id": stack.virtual}
    assert (await stack.client.head("/rest/stream", params=params)).status_code == 404
    assert (await stack.ask()).status_code == 202
    assert stack.one("SELECT state FROM jobs") == "queued"


async def test_unknown_episodes(stack: Stack) -> None:
    unknown = "0199d6a2-4c1e-7b3a-9f10-2a6c8e01ffff"
    assert (await stack.ask(unknown)).status_code == 404
    assert (await stack.ask("nonsense")).status_code == 400
    assert (await stack.rest("downloadPodcastEpisode", id=unknown)).json()["subsonic-response"][
        "error"
    ]["code"] == 70
    assert (await stack.rest("deletePodcastEpisode", id=unknown)).json()["subsonic-response"][
        "error"
    ]["code"] == 70


async def test_deleting_unkeeps_for_a_user_and_frees_for_an_admin(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok = await stack.rest("downloadPodcastEpisode", id=stack.virtual)
    assert ok.json()["subsonic-response"]["status"] == "ok"
    await stack.worker.run_once()
    row_id = stack.one("SELECT id FROM podcast_episodes")
    path = str(stack.one("SELECT path FROM podcast_episodes"))
    r = await stack.client.put(
        f"{BASE}/progress",
        headers={"X-Api-Key": "ana"},
        json={
            "items": [
                {
                    "episodeId": row_id,
                    "positionMs": 1,
                    "played": False,
                    "keep": True,
                    "changedAt": "2026-01-01T00:00:00.000Z",
                }
            ]
        },
    )
    assert r.status_code == 200, r.text

    await stack.rest("deletePodcastEpisode", id=row_id)
    assert stack.one("SELECT keep_file FROM podcast_progress") == 0
    assert stack.services.library.exists(path)

    keys = stack.services.authenticator
    real = keys.authenticate_subsonic

    def as_admin(params: Any, ip: str | None) -> Any:
        return replace(real(params, ip), role="admin")

    monkeypatch.setattr(keys, "authenticate_subsonic", as_admin)
    await stack.rest("deletePodcastEpisode", id=row_id)
    assert stack.one("SELECT state FROM podcast_episodes") == "remote"
    assert not stack.services.library.exists(path)
    assert stack.one("SELECT COUNT(*) FROM jobs") == 0
    # Nothing left: nothing happens. Asking again downloads it anew.
    await stack.rest("deletePodcastEpisode", id=row_id)
    assert (await stack.ask(row_id)).status_code == 202
    # An admin's delete of a queued download cancels it.
    await stack.rest("deletePodcastEpisode", id=row_id)
    assert stack.one("SELECT state FROM jobs") == "cancelled"
