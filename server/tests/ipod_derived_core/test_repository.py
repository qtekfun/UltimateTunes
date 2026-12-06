# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`DerivedRepository` on the real migrated schema (SQLite): every method and the races."""

from collections.abc import Iterator
from datetime import timedelta

import pytest

from ultimatetunes.core.clock import FakeClock, format_ts
from ultimatetunes.db import Database
from ultimatetunes.ipod.derived_core import state
from ultimatetunes.ipod.derived_core.layout import derived_rel_path
from ultimatetunes.ipod.derived_core.repository import BITRATE_KBPS, DerivedRepository
from ultimatetunes.ipod.derived_core.state import CopyState

SHA = "ab" * 32
OTHER = "cd" * 32
OUT = "ef" * 32
LEASE = timedelta(minutes=10)


@pytest.fixture
def repo(db: Database, clock: FakeClock) -> Iterator[DerivedRepository]:
    now = format_ts(clock.now())
    with db.transaction() as conn:
        for track in ("t1", "t2"):
            conn.execute(
                "INSERT INTO tracks (id, status, title, title_norm, artist_name, created_at,"
                " updated_at) VALUES (?, 'ready', 'T', 't', 'A', ?, ?)",
                (track, now, now),
            )
        yield DerivedRepository(conn, clock)


def test_missing_row_is_none_and_unknown_operations_raise(repo: DerivedRepository) -> None:
    assert repo.get("t1", SHA) is None
    with pytest.raises(KeyError):
        repo.claim("t1", SHA, "w1", LEASE)
    with pytest.raises(ValueError, match="SHA-256"):
        repo.get("t1", "nope")


def test_upsert_pending_creates_then_returns_the_same_row(
    repo: DerivedRepository, clock: FakeClock
) -> None:
    first = repo.upsert_pending("t1", SHA)
    assert first.copy == state.new_pending()
    assert (first.format, first.bitrate_kbps) == ("m4a", BITRATE_KBPS)
    assert first.created_at == first.last_used_at == clock.now().replace(microsecond=0)
    clock.advance(60)
    again = repo.upsert_pending("t1", SHA)
    assert again.created_at == first.created_at
    assert again.last_used_at == first.created_at + timedelta(seconds=60)


def test_a_new_source_hash_is_a_new_row(repo: DerivedRepository) -> None:
    repo.upsert_pending("t1", SHA)
    repo.upsert_pending("t1", OTHER)
    assert repo.get("t1", OTHER) is not None
    assert repo.get("t1", SHA) is not None


def test_claim_complete_cycle(repo: DerivedRepository) -> None:
    repo.upsert_pending("t1", SHA)
    claimed = repo.claim("t1", SHA, "w1", LEASE)
    assert (claimed.copy.lease_owner, claimed.copy.attempts) == ("w1", 1)
    done, applied = repo.complete("t1", SHA, "w1", size_bytes=1234, sha256=OUT)
    assert applied
    assert done.copy.state is CopyState.READY
    assert done.copy.path == derived_rel_path("t1", SHA)
    assert (done.copy.size_bytes, done.copy.sha256) == (1234, OUT)
    stored = repo.get("t1", SHA)
    assert stored == done
    # Idempotent.
    again, applied = repo.complete("t1", SHA, "w2", size_bytes=1, sha256=OTHER)
    assert (applied, again) == (False, done)


def test_a_second_worker_cannot_claim_a_leased_copy(repo: DerivedRepository) -> None:
    repo.upsert_pending("t1", SHA)
    repo.claim("t1", SHA, "w1", LEASE)
    with pytest.raises(state.LeaseHeldError):
        repo.claim("t1", SHA, "w2", LEASE)


def test_a_lost_compare_and_swap_raises(repo: DerivedRepository) -> None:
    repo.upsert_pending("t1", SHA)
    stale = repo.get("t1", SHA)
    assert stale is not None
    repo.claim("t1", SHA, "w1", LEASE)  # the row changes under the stale reader
    with pytest.raises(state.LeaseHeldError, match="changed under"):
        repo._swap(stale, state.claim(stale.copy, "w2", repo.clock.now(), LEASE))


def test_fail_then_retry_after_the_backoff(repo: DerivedRepository, clock: FakeClock) -> None:
    repo.upsert_pending("t1", SHA)
    repo.claim("t1", SHA, "w1", LEASE)
    failed, applied = repo.fail("t1", SHA, "w1", "ffmpeg exited 1\nboom")
    assert applied
    assert failed.copy.state is CopyState.FAILED
    assert failed.copy.reason == "ffmpeg exited 1 boom"
    assert failed.copy.retry_after == clock.now() + timedelta(minutes=1)
    again, applied = repo.fail("t1", SHA, "w2", "x")
    assert (applied, again) == (False, failed)
    with pytest.raises(state.NotClaimableError):
        repo.claim("t1", SHA, "w2", LEASE)
    clock.advance(61)
    assert repo.claim("t1", SHA, "w2", LEASE).copy.attempts == 2


def test_a_permanent_failure_is_final(repo: DerivedRepository, clock: FakeClock) -> None:
    repo.upsert_pending("t1", SHA)
    repo.claim("t1", SHA, "w1", LEASE)
    failed, _ = repo.fail("t1", SHA, "w1", "source gone", permanent=True)
    assert failed.copy.retry_after is None
    clock.advance(10**7)
    with pytest.raises(state.NotClaimableError):
        repo.claim("t1", SHA, "w2", LEASE)


def test_reap_a_dead_worker_loop(repo: DerivedRepository, clock: FakeClock) -> None:
    repo.upsert_pending("t1", SHA)
    for attempt in range(state.MAX_ATTEMPTS):
        repo.claim("t1", SHA, f"w{attempt}", LEASE)
        assert repo.reap("t1", SHA) is None  # lease still active
        clock.advance(LEASE.total_seconds())
    reaped = repo.reap("t1", SHA)
    assert reaped is not None
    assert reaped.copy.state is CopyState.FAILED


def test_touch_moves_last_used_forward_only(repo: DerivedRepository, clock: FakeClock) -> None:
    created = repo.upsert_pending("t1", SHA).last_used_at
    clock.advance(100)
    repo.touch("t1", SHA)
    touched = repo.get("t1", SHA)
    assert touched is not None
    assert touched.last_used_at == created + timedelta(seconds=100)
    repo.touch("t1", SHA)  # same instant: unchanged
    repo.touch("t1", OTHER)  # no such row: nothing happens
    assert repo.get("t1", OTHER) is None


def make_ready(repo: DerivedRepository, track: str, sha: str, size: int) -> None:
    repo.upsert_pending(track, sha)
    repo.claim(track, sha, "w", LEASE)
    repo.complete(track, sha, "w", size_bytes=size, sha256=OUT)


def test_candidates_list_only_ready_copies_oldest_first(
    repo: DerivedRepository, clock: FakeClock
) -> None:
    repo.upsert_pending("t2", SHA)  # pending: not listed
    make_ready(repo, "t1", SHA, 100)
    clock.advance(60)
    make_ready(repo, "t1", OTHER, 200)
    sizes = [(c.track_id, c.source_sha256, c.size_bytes, c.leased) for c in repo.candidates()]
    assert sizes == [("t1", SHA, 100, False), ("t1", OTHER, 200, False)]


def test_a_pinned_copy_is_leased_until_the_pin_ends(
    repo: DerivedRepository, clock: FakeClock
) -> None:
    make_ready(repo, "t1", SHA, 100)
    pinned = repo.pin("t1", SHA, "dl", LEASE)
    assert pinned.copy.state is CopyState.READY
    assert pinned.copy.path == derived_rel_path("t1", SHA)
    assert repo.candidates()[0].leased
    with pytest.raises(state.LeaseHeldError):
        repo.pin("t1", SHA, "other", LEASE)
    assert repo.unpin("t1", SHA, "other") == pinned  # not the owner: unchanged
    unpinned = repo.unpin("t1", SHA, "dl")
    assert unpinned.copy.lease_owner is None
    assert not repo.candidates()[0].leased
    repo.pin("t1", SHA, "dl", LEASE)
    clock.advance(LEASE.total_seconds())
    assert not repo.candidates()[0].leased  # expired pin


def test_delete_removes_the_row(repo: DerivedRepository) -> None:
    make_ready(repo, "t1", SHA, 100)
    assert repo.delete("t1", SHA)
    assert repo.get("t1", SHA) is None
    assert not repo.delete("t1", SHA)


def test_delete_only_if_not_used_since_the_plan(repo: DerivedRepository, clock: FakeClock) -> None:
    make_ready(repo, "t1", SHA, 100)
    planned = repo.candidates()[0].last_used_at
    clock.advance(30)
    repo.touch("t1", SHA)  # a request used it after the plan
    assert not repo.delete("t1", SHA, last_used_at=planned)
    assert repo.get("t1", SHA) is not None
    used = repo.candidates()[0].last_used_at
    assert repo.delete("t1", SHA, last_used_at=used)


def test_a_track_delete_cascades(repo: DerivedRepository) -> None:
    make_ready(repo, "t1", SHA, 100)
    repo.run("DELETE FROM tracks WHERE id = ?", ("t1",))
    assert repo.get("t1", SHA) is None
