# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Episode jobs on the API side: queue, claim, `registerEpisode`, `complete` and `fail`."""

import hashlib
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ultimatetunes.app import create_app
from ultimatetunes.core.services import Services
from ultimatetunes.errors import InvalidParameter
from ultimatetunes.jobs.queue import (
    PRIORITY_EPISODE_AUTO,
    PRIORITY_EPISODE_PLAY,
    PRIORITY_EPISODE_REQUEST,
    Job,
)

from .conftest import ANA, NOW

TOKEN = "worker-secret"
EPISODE = "0199d6a2-4c1e-7b3a-9f10-2a6c8e016001"
SHOW = "0199d6a2-4c1e-7b3a-9f10-2a6c8e015001"
VIDEO = "vid00000001"
DATA = b"episode-bytes" * 10
PATH = f".podcasts/{SHOW}/{EPISODE}.webm"


@pytest.fixture
def worker(services: Services) -> Iterator[TestClient]:
    services.settings = services.settings.model_copy(update={"worker_token": SecretStr(TOKEN)})
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO podcast_shows (id, source, title, created_at, updated_at)"
            " VALUES (?, 'youtube', 'S', ?, ?)",
            (SHOW, NOW, NOW),
        )
        tx.execute(
            "INSERT INTO podcast_episodes (id, show_id, yt_video_id, title, list_seq, state,"
            " discovered_at, updated_at) VALUES (?, ?, ?, 'E', 1, 'remote', ?, ?)",
            (EPISODE, SHOW, VIDEO, NOW, NOW),
        )
    app = create_app(services=services)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        yield client


def enqueue(services: Services, priority: int = PRIORITY_EPISODE_REQUEST) -> Job:
    with services.db.transaction() as tx:
        return services.jobs.enqueue_episode_in(
            tx, episode_id=EPISODE, video_id=VIDEO, priority=priority, requested_by=ANA
        )


def episode(services: Services) -> dict[str, Any]:
    with services.db.read() as conn:
        row = conn.execute(
            "SELECT state, path, size_bytes, content_type, duration_ms, published_at,"
            " downloaded_at, error_code FROM podcast_episodes WHERE id = ?",
            (EPISODE,),
        ).fetchone()
    assert row is not None
    return dict(row)


def claim(worker: TestClient) -> dict[str, Any]:
    r = worker.post(
        "/internal/v1/jobs/claim",
        json={"workerId": "w", "kinds": ["download", "episode"], "waitSeconds": 0},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def download(services: Services, worker: TestClient) -> tuple[dict[str, Any], str, str]:
    """Claims, writes the staging file and reports it finished."""
    got = claim(worker)
    job, lease = got["job"], got["lease"]["leaseId"]
    final = f"{job['stagingDir']}/{VIDEO}.webm"
    target = services.staging.local_path(final)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(DATA)
    r = worker.post(
        f"/internal/v1/jobs/{job['id']}/progress",
        json={
            "leaseId": lease,
            "state": "downloading",
            "progress": 1,
            "bytesDownloaded": len(DATA),
            "expectedSize": len(DATA),
            "partPath": f"{final}.part",
            "finalPath": final,
            "finished": True,
            "formatId": "251",
            "contentType": "audio/webm",
            "progressive": True,
        },
    )
    assert r.status_code == 200, r.text
    return job, lease, final


def register_body(job: dict[str, Any], lease: str, final: str, **file: Any) -> dict[str, Any]:
    return {
        "jobId": job["id"],
        "leaseId": lease,
        "episodeId": EPISODE,
        "stagingPath": final,
        "file": {
            "contentType": "audio/webm",
            "formatId": "251",
            "sizeBytes": len(DATA),
            "durationMs": 4000,
            "sha256": hashlib.sha256(DATA).hexdigest(),
            **file,
        },
        "publishedAt": "2026-10-01T05:00:00.000Z",
    }


def register(worker: TestClient, body: dict[str, Any]) -> Any:
    return worker.post("/internal/v1/library/episodes", json=body)


def place(services: Services, data: bytes = DATA) -> None:
    target = services.library.local_path(PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def complete(worker: TestClient, job: dict[str, Any], lease: str, **changes: str) -> Any:
    body = {"leaseId": lease, "episodeId": EPISODE, "libraryPath": PATH, **changes}
    return worker.post(f"/internal/v1/jobs/{job['id']}/complete", json=body)


def test_a_download_from_queue_to_ready(services: Services, worker: TestClient) -> None:
    enqueue(services)
    assert episode(services)["state"] == "downloading"
    job, lease, final = download(services, worker)
    assert job["kind"] == "episode"
    assert job["episodeId"] == EPISODE
    assert job["maxDurationS"] == 4 * 3600
    assert job["maxBytes"] == 300 * 1024 * 1024
    assert "trackId" not in job
    assert "hints" not in job

    r = register(worker, register_body(job, lease, final))
    assert r.status_code == 200, r.text
    assert r.json() == {"episodeId": EPISODE, "libraryPath": PATH}
    # Idempotent.
    assert register(worker, register_body(job, lease, final)).status_code == 200
    place(services)

    done = complete(worker, job, lease)
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "ready"
    stored = episode(services)
    assert stored["state"] == "ready"
    assert stored["path"] == PATH
    assert stored["size_bytes"] == len(DATA)
    assert stored["content_type"] == "audio/webm"
    assert stored["duration_ms"] == 4000
    assert stored["published_at"] == "2026-10-01T05:00:00.000Z"
    assert stored["downloaded_at"] is not None
    assert complete(worker, job, lease).json() == done.json()


def test_priorities_only_go_up(services: Services, worker: TestClient) -> None:
    first = enqueue(services, PRIORITY_EPISODE_AUTO)
    assert enqueue(services, PRIORITY_EPISODE_PLAY).priority == PRIORITY_EPISODE_PLAY
    again = enqueue(services, PRIORITY_EPISODE_REQUEST)
    assert again.id == first.id
    assert again.priority == PRIORITY_EPISODE_PLAY
    # A running job is returned as it is.
    claim(worker)
    assert enqueue(services).state == "downloading"


def test_a_worker_that_does_not_ask_for_episodes_gets_none(
    services: Services, worker: TestClient
) -> None:
    enqueue(services)
    r = worker.post("/internal/v1/jobs/claim", json={"workerId": "w", "waitSeconds": 0})
    assert r.status_code == 204


def test_an_episode_over_the_limit_fails_for_good_and_can_be_asked_again(
    services: Services, worker: TestClient
) -> None:
    enqueue(services)
    got = claim(worker)
    r = worker.post(
        f"/internal/v1/jobs/{got['job']['id']}/fail",
        json={
            "leaseId": got["lease"]["leaseId"],
            "errorCode": "episode_over_limit",
            "retryable": True,
            "message": "too long",
        },
    )
    assert r.json()["state"] == "failed"
    assert episode(services)["state"] == "failed"
    assert episode(services)["error_code"] == "episode_over_limit"
    again = enqueue(services)
    assert again.state == "queued"
    assert again.attempts == 0
    assert episode(services)["state"] == "downloading"
    assert episode(services)["error_code"] is None


def test_cancelling_a_queued_episode_fails_it(services: Services, worker: TestClient) -> None:
    job = enqueue(services)
    services.jobs.request_cancel(job.id)
    assert episode(services)["error_code"] == "cancelled"


def test_a_lease_that_runs_out_for_the_last_time_fails_the_episode(
    services: Services, worker: TestClient
) -> None:
    enqueue(services)
    claim(worker)
    with services.db.transaction() as tx:
        tx.execute("UPDATE jobs SET attempts = max_attempts, lease_expires_at = ?", (NOW,))
    assert services.jobs.expire_leases() == 1
    assert episode(services)["state"] == "failed"
    assert episode(services)["error_code"] == "lease_expired"


def test_an_episode_known_to_be_too_long_is_not_queued(
    services: Services, worker: TestClient
) -> None:
    with services.db.transaction() as tx:
        tx.execute("UPDATE podcast_episodes SET duration_ms = ?", (5 * 3600 * 1000,))
    with pytest.raises(InvalidParameter):
        enqueue(services)
    assert episode(services)["state"] == "remote"


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"jobId": "nope"}, 404, "not_found"),
        ({"leaseId": "nope"}, 409, "lease_lost"),
        ({"episodeId": "other"}, 409, "conflict"),
        ({"stagingPath": "elsewhere/x.webm"}, 422, "path_rejected"),
    ],
)
def test_register_refusals(
    services: Services, worker: TestClient, change: dict[str, str], status: int, code: str
) -> None:
    enqueue(services)
    job, lease, final = download(services, worker)
    r = register(worker, register_body(job, lease, final) | change)
    assert (r.status_code, r.json()["code"]) == (status, code)


@pytest.mark.parametrize("file", [{"sizeBytes": 1}, {"sha256": "0" * 64}])
def test_register_checks_the_staging_file(
    services: Services, worker: TestClient, file: dict[str, Any]
) -> None:
    enqueue(services)
    job, lease, final = download(services, worker)
    assert register(worker, register_body(job, lease, final, **file)).status_code == 409


def test_register_needs_a_body_and_a_finished_download(
    services: Services, worker: TestClient
) -> None:
    assert register(worker, {}).status_code == 400
    enqueue(services)
    job, lease, final = download(services, worker)
    with services.db.transaction() as tx:
        tx.execute("UPDATE jobs SET finished = 0")
    r = register(worker, register_body(job, lease, final))
    assert r.json()["code"] == "invalid_state_transition"


def test_register_never_takes_another_file(services: Services, worker: TestClient) -> None:
    enqueue(services)
    job, lease, final = download(services, worker)
    place(services, b"something else")
    assert register(worker, register_body(job, lease, final)).status_code == 409
    # The same bytes are adopted.
    place(services)
    assert register(worker, register_body(job, lease, final)).status_code == 200


def test_complete_matches_the_registration(services: Services, worker: TestClient) -> None:
    enqueue(services)
    job, lease, final = download(services, worker)
    assert complete(worker, job, lease).json()["code"] == "invalid_state_transition"
    assert register(worker, register_body(job, lease, final)).status_code == 200
    assert complete(worker, job, lease).status_code == 409  # nothing was placed
    place(services)
    assert complete(worker, job, lease, episodeId="other").status_code == 409
    assert complete(worker, job, lease, libraryPath=".podcasts/x.webm").status_code == 409
    assert episode(services)["state"] == "downloading"


def test_a_song_registration_refuses_an_episode_job(services: Services, worker: TestClient) -> None:
    enqueue(services)
    job, lease, _final = download(services, worker)
    r = worker.put(
        "/internal/v1/library/tracks/none/replaygain",
        json={
            "jobId": job["id"],
            "leaseId": lease,
            "replayGain": {
                "trackGainDb": 0,
                "trackPeak": 1,
                "albumGainDb": None,
                "albumPeak": None,
            },
            "file": {"sizeBytes": 1, "sha256": "0" * 64},
        },
    )
    assert r.status_code == 409
