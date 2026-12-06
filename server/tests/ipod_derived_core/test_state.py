# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The state machine: claim, lease, backoff, completion, failure, reaping, meta encoding."""

from datetime import UTC, datetime, timedelta

import pytest

from ultimatetunes.ipod.derived_core import state
from ultimatetunes.ipod.derived_core.state import Copy, CopyState

T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
LEASE = timedelta(minutes=10)
SHA = "a" * 64


def leased(owner: str = "w1", attempts: int = 1, now: datetime = T0) -> Copy:
    return state.claim(Copy(CopyState.PENDING, attempts=attempts - 1), owner, now, LEASE)


def ready() -> Copy:
    done, applied = state.complete(leased(), "w1", path="ab/x.m4a", size_bytes=10, sha256=SHA)
    assert applied
    return done


def test_first_claim_counts_an_attempt_and_takes_the_lease() -> None:
    claimed = state.claim(state.new_pending(), "w1", T0, LEASE)
    assert (claimed.state, claimed.attempts, claimed.lease_owner) == (CopyState.PENDING, 1, "w1")
    assert claimed.lease_until == T0 + LEASE


def test_two_workers_never_hold_one_copy() -> None:
    claimed = leased("w1")
    with pytest.raises(state.LeaseHeldError):
        state.claim(claimed, "w2", T0 + timedelta(minutes=5), LEASE)
    assert not state.can_claim(claimed, T0 + timedelta(minutes=5))


def test_the_holder_renews_without_a_new_attempt() -> None:
    renewed = state.claim(leased("w1"), "w1", T0 + timedelta(minutes=5), LEASE)
    assert renewed.attempts == 1
    assert renewed.lease_until == T0 + timedelta(minutes=15)


def test_an_expired_lease_can_be_taken_over() -> None:
    later = T0 + LEASE
    assert state.can_claim(leased("w1"), later)
    taken = state.claim(leased("w1"), "w2", later, LEASE)
    assert (taken.lease_owner, taken.attempts) == ("w2", 2)


def test_a_pending_copy_out_of_attempts_is_not_claimable() -> None:
    stuck = leased("w1", attempts=state.MAX_ATTEMPTS)
    later = T0 + LEASE
    assert not state.can_claim(stuck, later)
    with pytest.raises(state.NotClaimableError):
        state.claim(stuck, "w2", later, LEASE)


def test_a_ready_copy_cannot_be_claimed() -> None:
    assert not state.can_claim(ready(), T0)
    with pytest.raises(state.NotClaimableError):
        state.claim(ready(), "w2", T0, LEASE)


@pytest.mark.parametrize(("owner", "lease"), [("", LEASE), ("w", timedelta(0)), ("w", -LEASE)])
def test_a_claim_needs_an_owner_and_a_lease(owner: str, lease: timedelta) -> None:
    with pytest.raises(ValueError, match="owner"):
        state.claim(state.new_pending(), owner, T0, lease)


def test_complete_makes_the_copy_ready() -> None:
    done = ready()
    assert (done.state, done.path, done.size_bytes, done.sha256) == (
        CopyState.READY,
        "ab/x.m4a",
        10,
        SHA,
    )
    assert done.lease_owner is None


def test_complete_is_idempotent_and_the_first_result_wins() -> None:
    again, applied = state.complete(ready(), "w9", path="ab/y.m4a", size_bytes=99, sha256="b" * 64)
    assert not applied
    assert again == ready()


def test_only_the_lease_holder_completes() -> None:
    with pytest.raises(state.LeaseLostError):
        state.complete(leased("w1"), "w2", path="p", size_bytes=1, sha256=SHA)


def test_a_failed_copy_cannot_be_completed() -> None:
    failed, _ = state.fail(leased(), "w1", "boom", T0)
    with pytest.raises(state.LeaseLostError):
        state.complete(failed, "w1", path="p", size_bytes=1, sha256=SHA)


@pytest.mark.parametrize(("size", "sha"), [(0, SHA), (-1, SHA), (1, "abc")])
def test_complete_needs_a_size_and_a_hash(size: int, sha: str) -> None:
    with pytest.raises(ValueError, match="size"):
        state.complete(leased(), "w1", path="p", size_bytes=size, sha256=sha)


def test_fail_sets_a_backoff() -> None:
    failed, applied = state.fail(leased(), "w1", "boom", T0)
    assert applied
    assert failed.state is CopyState.FAILED
    assert failed.retry_after == T0 + timedelta(minutes=1)
    assert failed.reason == "boom"
    assert failed.lease_owner is None


def test_backoff_doubles_up_to_the_cap() -> None:
    minutes = [state.backoff(n) // timedelta(minutes=1) for n in range(1, 11)]
    assert minutes == [1, 2, 4, 8, 16, 32, 64, 128, 256, 360]
    assert state.backoff(10**9) == state.BACKOFF_CAP
    with pytest.raises(ValueError, match="attempts"):
        state.backoff(0)


def test_a_failed_copy_is_claimable_only_after_the_backoff() -> None:
    failed, _ = state.fail(leased(), "w1", "boom", T0)
    assert not state.can_claim(failed, T0 + timedelta(seconds=59))
    with pytest.raises(state.NotClaimableError):
        state.claim(failed, "w2", T0 + timedelta(seconds=59), LEASE)
    again = state.claim(failed, "w2", T0 + timedelta(minutes=1), LEASE)
    assert (again.state, again.attempts, again.lease_owner) == (CopyState.PENDING, 2, "w2")
    assert again.retry_after is None


def test_the_last_attempt_fails_for_good() -> None:
    failed, _ = state.fail(leased(attempts=state.MAX_ATTEMPTS), "w1", "boom", T0)
    assert failed.retry_after is None
    assert not state.can_claim(failed, T0 + timedelta(days=365))


def test_a_permanent_failure_never_retries() -> None:
    failed, _ = state.fail(leased(), "w1", "gone", T0, permanent=True)
    assert failed.retry_after is None


def test_fail_is_idempotent_and_refused_on_ready() -> None:
    failed, _ = state.fail(leased(), "w1", "boom", T0)
    again, applied = state.fail(failed, "w2", "other", T0 + LEASE)
    assert (again, applied) == (failed, False)
    with pytest.raises(state.NotClaimableError):
        state.fail(ready(), "w1", "x", T0)


def test_only_the_lease_holder_fails_it() -> None:
    with pytest.raises(state.LeaseLostError):
        state.fail(leased("w1"), "w2", "x", T0)


def test_reasons_are_one_short_line() -> None:
    reason = state.clean_reason("line one\nline\ttwo\x00" + "x" * 1000)
    assert "\n" not in reason
    assert "\x00" not in reason
    assert reason.startswith("line one line two ")
    assert len(reason) == 300


def test_reap_fails_a_dead_worker_loop_for_good() -> None:
    stuck = leased("w1", attempts=state.MAX_ATTEMPTS)
    reaped = state.reap(stuck, T0 + LEASE)
    assert reaped is not None
    assert (reaped.state, reaped.retry_after) == (CopyState.FAILED, None)
    assert reaped.reason == "lease expired too many times"


@pytest.mark.parametrize(
    "copy",
    [
        state.new_pending(),  # never leased
        leased("w1", attempts=state.MAX_ATTEMPTS),  # lease still active (checked at T0)
        leased("w1", attempts=2),  # attempts left
        Copy(CopyState.FAILED, attempts=9),
    ],
)
def test_reap_leaves_everything_else_alone(copy: Copy) -> None:
    assert state.reap(copy, T0) is None


def test_pin_and_unpin_a_ready_copy() -> None:
    pinned = state.pin(ready(), "dl", T0, LEASE)
    assert state.lease_active(pinned, T0)
    assert state.pin(pinned, "dl", T0 + timedelta(minutes=1), LEASE).lease_until == T0 + timedelta(
        minutes=11
    )
    with pytest.raises(state.LeaseHeldError):
        state.pin(pinned, "other", T0, LEASE)
    # An expired pin can be taken by another caller.
    assert state.pin(pinned, "other", T0 + LEASE, LEASE).lease_owner == "other"
    assert state.unpin(pinned, "other") is pinned
    assert state.unpin(pinned, "dl") == ready()
    pending = state.new_pending()
    assert state.unpin(pending, "dl") is pending


def test_pin_needs_a_ready_copy_an_owner_and_a_lease() -> None:
    with pytest.raises(state.NotClaimableError):
        state.pin(state.new_pending(), "dl", T0, LEASE)
    with pytest.raises(ValueError, match="owner"):
        state.pin(ready(), "", T0, LEASE)
    with pytest.raises(ValueError, match="owner"):
        state.pin(ready(), "dl", T0, timedelta(0))


def test_meta_round_trips_for_every_state() -> None:
    failed, _ = state.fail(leased(), "w1", "boom", T0)
    for copy in (state.new_pending(), leased(), failed, state.pin(ready(), "dl", T0, LEASE)):
        text = state.encode_meta(copy)
        assert text is not None
        decoded = state.decode_meta(copy.state, text)
        assert (
            decoded.attempts,
            decoded.lease_owner,
            decoded.lease_until,
            decoded.retry_after,
            decoded.reason,
        ) == (
            copy.attempts,
            copy.lease_owner,
            copy.lease_until,
            copy.retry_after,
            copy.reason,
        )


def test_a_plain_ready_copy_has_no_meta() -> None:
    assert state.encode_meta(ready()) is None
    assert state.decode_meta(CopyState.READY, None) == Copy(CopyState.READY)


@pytest.mark.parametrize(
    "text",
    ["not json", "[1, 2]", "3", "null", '{"attempts": "x"}', '{"lease_until": "yesterday"}'],
)
def test_foreign_meta_becomes_a_reason_with_no_history(text: str) -> None:
    decoded = state.decode_meta(CopyState.FAILED, text)
    assert decoded.state is CopyState.FAILED
    assert (decoded.attempts, decoded.lease_owner, decoded.retry_after) == (0, None, None)
    assert decoded.reason == text


def test_negative_attempts_in_meta_are_clamped() -> None:
    assert state.decode_meta(CopyState.PENDING, '{"attempts": -4}').attempts == 0
