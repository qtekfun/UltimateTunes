# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The api's side of the derived-copy job: claim, lease, complete, fail, eviction, and the
internal routes that carry them (PLAN T61)."""

import hashlib
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.ipod.conftest import WORKER, track
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.core.services import Services
from ultimatetunes.core.storage import LocalStore
from ultimatetunes.errors import Conflict, LeaseLost, NotFound
from ultimatetunes.ipod import derived_jobs
from ultimatetunes.ipod.derived import DbDerivedCopies
from ultimatetunes.ipod.derived_core import state
from ultimatetunes.ipod.derived_core.layout import derived_rel_path, previous_rel_path
from ultimatetunes.ipod.derived_core.repository import DerivedRepository
from ultimatetunes.ipod.derived_core.state import MAX_ATTEMPTS
from ultimatetunes.ipod.derived_jobs import DerivedJobs

AUDIO = b"not really opus, but bytes"
SHA = hashlib.sha256(AUDIO).hexdigest()
ME = "worker-1"
LEASE = 120


@pytest.fixture
def music(services: Services) -> Path:
    path = services.settings.music_dir / "a" / "1.opus"
    path.parent.mkdir(parents=True)
    path.write_bytes(AUDIO)
    return services.settings.music_dir


@pytest.fixture
def jobs(services: Services, clock: FakeClock, music: Path, derived_dir: Path) -> DerivedJobs:
    return DerivedJobs(services.db, clock, music, derived_dir)


def request(services: Services, clock: FakeClock, n: int = 1) -> None:
    DbDerivedCopies(services.db, clock).request(track(n))


def rows(services: Services) -> list[tuple[str, str]]:
    with services.db.read() as conn:
        found = conn.execute(
            "SELECT track_id, source_sha256 FROM ipod_derived ORDER BY track_id"
        ).fetchall()
    return [(str(r["track_id"]), str(r["source_sha256"])) for r in found]


def make_file(derived: Path, n: int = 1, sha: str = SHA, data: bytes = b"m4a bytes") -> None:
    target = derived / derived_rel_path(track(n), sha)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def test_nothing_waiting(jobs: DerivedJobs) -> None:
    assert jobs.claim_next(ME, LEASE) is None


def test_claim_hashes_the_library_file_and_rekeys_the_row(
    jobs: DerivedJobs, services: Services, clock: FakeClock
) -> None:
    request(services, clock)
    assert rows(services) == [(track(1), "")]
    job = jobs.claim_next(ME, LEASE)
    assert job is not None
    assert (job.track_id, job.source_sha256, job.source_path) == (track(1), SHA, "a/1.opus")
    assert job.lease_seconds == LEASE
    assert job.tags["title"] == "One"
    assert job.tags["artist"] == "The Tide Tables"
    assert job.tags["album"] == "Slack Water"
    assert (job.tags["track"], job.tags["disc"], job.tags["year"]) == (2, 1, 2024)
    assert job.cover_path is None
    assert rows(services) == [(track(1), SHA)]  # the placeholder is gone


def test_a_leased_copy_is_not_claimed_by_another_worker(
    jobs: DerivedJobs, services: Services, clock: FakeClock
) -> None:
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is not None
    assert jobs.claim_next("worker-2", LEASE) is None
    clock.advance(LEASE + 1)  # the lease ran out: another worker may take it over
    again = jobs.claim_next("worker-2", LEASE)
    assert again is not None
    assert again.source_sha256 == SHA


def test_a_track_that_is_not_ready_waits(
    jobs: DerivedJobs, services: Services, clock: FakeClock
) -> None:
    request(services, clock, 6)  # status pending, no file
    assert jobs.claim_next(ME, LEASE) is None
    assert rows(services) == [(track(6), "")]


def test_copies_that_cannot_be_made_do_not_hold_back_the_rest(
    jobs: DerivedJobs, services: Services, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(derived_jobs, "_SCAN", 1)
    request(services, clock, 6)  # no file yet: it stays at the head of the list
    clock.advance(1)
    request(services, clock, 1)
    job = jobs.claim_next(ME, LEASE)
    assert job is not None
    assert job.track_id == track(1)
    assert jobs.claim_next(ME, LEASE) is None  # and the walk ends


def test_an_unreadable_source_waits(
    jobs: DerivedJobs, services: Services, clock: FakeClock, music: Path
) -> None:
    (music / "a" / "1.opus").unlink()
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is None
    assert rows(services) == [(track(1), "")]


def test_a_track_deleted_after_the_listing_is_skipped(
    jobs: DerivedJobs, services: Services, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    request(services, clock)
    monkeypatch.setattr(derived_jobs._Queries, "source", lambda _self, _track: None)
    assert jobs.claim_next(ME, LEASE) is None


def test_heartbeat_keeps_the_lease_only_for_its_owner(
    jobs: DerivedJobs, services: Services, clock: FakeClock
) -> None:
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is not None
    jobs.heartbeat(track(1), SHA, ME, LEASE)
    with pytest.raises(LeaseLost):
        jobs.heartbeat(track(1), SHA, "worker-2", LEASE)
    with pytest.raises(NotFound):
        jobs.heartbeat(track(2), SHA, ME, LEASE)


def test_complete_needs_the_file_and_marks_the_copy_ready(
    jobs: DerivedJobs, services: Services, clock: FakeClock, derived_dir: Path
) -> None:
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is not None
    with pytest.raises(Conflict):  # the file is not there yet
        jobs.complete(track(1), SHA, ME, size_bytes=9, sha256="d" * 64)
    make_file(derived_dir)
    with pytest.raises(Conflict):  # another size
        jobs.complete(track(1), SHA, ME, size_bytes=10, sha256="d" * 64)
    with pytest.raises(LeaseLost):
        jobs.complete(track(1), SHA, "worker-2", size_bytes=9, sha256="d" * 64)
    jobs.complete(track(1), SHA, ME, size_bytes=9, sha256="d" * 64)
    jobs.complete(track(1), SHA, ME, size_bytes=9, sha256="d" * 64)  # idempotent
    status = DbDerivedCopies(services.db, clock).status(track(1))
    assert (status.state, status.size_bytes, status.sha256) == ("ready", 9, "d" * 64)
    assert jobs.claim_next(ME, LEASE) is None  # nothing left to make


def complete_over_an_old_file(
    jobs: DerivedJobs, services: Services, clock: FakeClock, derived: Path
) -> Path:
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is not None
    make_file(derived)
    old = derived / previous_rel_path(track(1), SHA)
    old.write_bytes(b"old copy")
    jobs.complete(track(1), SHA, ME, size_bytes=len(b"m4a bytes"), sha256="c" * 64)
    return old


def test_completing_a_copy_removes_the_file_of_the_older_recipe(
    jobs: DerivedJobs, services: Services, clock: FakeClock, derived_dir: Path
) -> None:
    assert not complete_over_an_old_file(jobs, services, clock, derived_dir).exists()
    assert (derived_dir / derived_rel_path(track(1), SHA)).exists()


def test_an_old_file_that_cannot_be_removed_does_not_fail_the_copy(
    jobs: DerivedJobs,
    services: Services,
    clock: FakeClock,
    derived_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(self: LocalStore, rel: str) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(LocalStore, "delete", refuse)
    assert complete_over_an_old_file(jobs, services, clock, derived_dir).exists()


def test_a_failure_backs_off_and_then_retries(
    jobs: DerivedJobs, services: Services, clock: FakeClock
) -> None:
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is not None
    jobs.fail(track(1), SHA, ME, "ffmpeg exited 1", permanent=False)
    assert jobs.claim_next(ME, LEASE) is None  # backing off
    clock.advance(61)
    assert jobs.claim_next(ME, LEASE) is not None


def test_a_permanent_failure_is_never_retried(
    jobs: DerivedJobs, services: Services, clock: FakeClock
) -> None:
    request(services, clock)
    assert jobs.claim_next(ME, LEASE) is not None
    jobs.fail(track(1), SHA, ME, "the source changed", permanent=True)
    clock.advance(365 * 24 * 3600)
    assert jobs.claim_next(ME, LEASE) is None
    assert DbDerivedCopies(services.db, clock).status(track(1)).state == "failed"


def test_attempts_run_out(jobs: DerivedJobs, services: Services, clock: FakeClock) -> None:
    request(services, clock)
    for _ in range(MAX_ATTEMPTS):
        assert jobs.claim_next(ME, LEASE) is not None
        jobs.fail(track(1), SHA, ME, "boom", permanent=False)
        clock.advance(24 * 3600)
    assert jobs.claim_next(ME, LEASE) is None


def make_ready(
    jobs: DerivedJobs, services: Services, clock: FakeClock, derived: Path, n: int
) -> str:
    """A ready copy of track `n` with its own file; returns the source hash used."""
    sha = hashlib.sha256(f"source-{n}".encode()).hexdigest()
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
            " path, size_bytes, sha256, created_at, last_used_at)"
            " VALUES (?, ?, 'ready', 'm4a-aac', 256, ?, 100, ?, ?, ?)",
            (
                track(n),
                sha,
                derived_rel_path(track(n), sha),
                "e" * 64,
                "2026-10-12T08:00:00.000Z",
                "2026-10-12T08:00:00.000Z",
            ),
        )
    make_file(derived, n, sha, b"x" * 100)
    return sha


def test_eviction_frees_the_oldest_until_the_budget_holds(
    jobs: DerivedJobs, services: Services, clock: FakeClock, derived_dir: Path
) -> None:
    shas = [make_ready(jobs, services, clock, derived_dir, n) for n in (1, 2, 3)]
    clock.advance(7200)
    removed = jobs.evict(budget_bytes=150, min_age=timedelta(hours=1))
    assert removed == 2
    left = rows(services)
    assert len(left) == 1
    gone = [n for n, sha in zip((1, 2, 3), shas, strict=True) if (track(n), sha) not in left]
    assert len(gone) == 2
    for n in gone:
        assert not (derived_dir / derived_rel_path(track(n), shas[n - 1])).exists()


def test_eviction_spares_recent_copies(
    jobs: DerivedJobs, services: Services, clock: FakeClock, derived_dir: Path
) -> None:
    make_ready(jobs, services, clock, derived_dir, 1)
    clock.advance(60)  # younger than the grace period
    assert jobs.evict(budget_bytes=0, min_age=timedelta(hours=1)) == 0
    assert len(rows(services)) == 1


def test_eviction_leaves_the_row_when_a_copy_was_used_meanwhile(
    jobs: DerivedJobs,
    services: Services,
    clock: FakeClock,
    derived_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sha = make_ready(jobs, services, clock, derived_dir, 1)
    clock.advance(7200)
    real = derived_jobs.plan_eviction  # type: ignore[attr-defined]

    def touched(*args: object, **kwargs: object) -> object:
        plan = real(*args, **kwargs)  # type: ignore[arg-type]
        with services.db.transaction() as tx:  # a request touches the copy after the plan
            tx.execute(
                "UPDATE ipod_derived SET last_used_at = ? WHERE track_id = ?",
                ("2026-10-12T10:00:00.000Z", track(1)),
            )
        return plan

    monkeypatch.setattr(derived_jobs, "plan_eviction", touched, raising=True)
    assert jobs.evict(budget_bytes=0, min_age=timedelta(hours=1)) == 0
    assert (track(1), sha) in rows(services)
    assert (derived_dir / derived_rel_path(track(1), sha)).exists()


def test_eviction_survives_a_file_that_cannot_be_removed(
    jobs: DerivedJobs,
    services: Services,
    clock: FakeClock,
    derived_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_ready(jobs, services, clock, derived_dir, 1)
    clock.advance(7200)

    def broken(_rel: str) -> None:
        raise OSError("read-only")

    monkeypatch.setattr(jobs._derived, "delete", broken)
    assert jobs.evict(budget_bytes=0, min_age=timedelta(hours=1)) == 1
    assert rows(services) == []


def test_losing_the_race_for_a_copy_is_not_an_error(
    jobs: DerivedJobs, services: Services, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    request(services, clock)

    def taken(*_args: object, **_kwargs: object) -> None:
        raise state.LeaseHeldError("another worker holds the lease")

    monkeypatch.setattr(DerivedRepository, "claim", taken)
    assert jobs.claim_next(ME, LEASE) is None


# -- the internal routes ----------------------------------------------------------------


@pytest.fixture
def api(client: TestClient, music: Path) -> TestClient:
    return client


def test_routes_need_the_worker_token(api: TestClient) -> None:
    for path in ("claim", f"{track(1)}/heartbeat", f"{track(1)}/complete", f"{track(1)}/fail"):
        assert api.post(f"/internal/v1/ipod/derived/{path}", json={}).status_code == 401


def test_claim_complete_over_http(
    api: TestClient, services: Services, clock: FakeClock, derived_dir: Path
) -> None:
    url = "/internal/v1/ipod/derived"
    assert api.post(f"{url}/claim", json={"workerId": ME}, headers=WORKER).status_code == 204
    request(services, clock)
    claimed = api.post(f"{url}/claim", json={"workerId": ME, "leaseSeconds": 60}, headers=WORKER)
    assert claimed.status_code == 200
    body = claimed.json()
    assert body["sourceSha256"] == SHA
    assert body["sourcePath"] == "a/1.opus"
    assert body["leaseSeconds"] == 60
    assert body["tags"]["title"] == "One"
    lease = {"workerId": ME, "sourceSha256": SHA, "leaseSeconds": 60}
    beat = api.post(f"{url}/{track(1)}/heartbeat", json=lease, headers=WORKER)
    assert beat.status_code == 204
    other = api.post(f"{url}/{track(1)}/heartbeat", json={**lease, "workerId": "x"}, headers=WORKER)
    assert other.status_code == 409
    assert other.json()["code"] == "lease_lost"
    make_file(derived_dir)
    done = {"workerId": ME, "sourceSha256": SHA, "sizeBytes": 9, "sha256": "d" * 64}
    assert api.post(f"{url}/{track(1)}/complete", json=done, headers=WORKER).status_code == 204
    assert api.post(f"{url}/claim", json={"workerId": ME}, headers=WORKER).status_code == 204


def test_fail_over_http(api: TestClient, services: Services, clock: FakeClock) -> None:
    url = "/internal/v1/ipod/derived"
    request(services, clock)
    assert api.post(f"{url}/claim", json={"workerId": ME}, headers=WORKER).status_code == 200
    body = {"workerId": ME, "sourceSha256": SHA, "reason": "ffmpeg exited 1", "permanent": True}
    assert api.post(f"{url}/{track(1)}/fail", json=body, headers=WORKER).status_code == 204
    missing = api.post(f"{url}/{track(2)}/fail", json=body, headers=WORKER)
    assert missing.status_code == 404


def test_bad_bodies_are_400_and_never_echoed(api: TestClient) -> None:
    url = "/internal/v1/ipod/derived"
    response = api.post(f"{url}/claim", json={"workerId": "", "secret": "hunter2"}, headers=WORKER)
    assert response.status_code == 400
    assert "hunter2" not in response.text
    bad_hash = {"workerId": ME, "sourceSha256": "nope", "sizeBytes": 1, "sha256": "d" * 64}
    assert api.post(f"{url}/{track(1)}/complete", json=bad_hash, headers=WORKER).status_code == 400
