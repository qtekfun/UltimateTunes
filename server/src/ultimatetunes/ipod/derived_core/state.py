# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The life of one derived copy: pending -> ready | failed, as pure functions (no clock, no IO).

    pending --claim--> pending (leased) --complete--> ready
                                       \\--fail-----> failed --claim after retry_after--> pending

- A **claim** takes a lease for a worker and counts an attempt. Two workers never hold one
  copy at the same time: a second claim fails while the lease is active; the holder renews its
  own lease with another claim (no new attempt). A lease that ran out (the worker died) can be
  taken over.
- A **failure** sets `retry_after` with an exponential backoff. After `MAX_ATTEMPTS` attempts
  (or a failure the caller marks permanent) there is no retry: the copy stays failed until its
  source changes (a new source hash is a new row).
- A ready copy can be **pinned** (a lease on it) so eviction skips it while a download runs.
- **Completion is idempotent**: completing a ready copy changes nothing (the first result
  wins); the one that completes must be the lease holder.
- The table has no columns for lease, attempts or retry time (migration 0705 is frozen), so
  they live as JSON in `failure` (`encode_meta`/`decode_meta`); a ready copy has none.
"""

import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from ultimatetunes.core.clock import format_ts, parse_ts

MAX_ATTEMPTS = 5
BACKOFF_BASE = timedelta(minutes=1)
BACKOFF_CAP = timedelta(hours=6)
_MAX_REASON = 300


class CopyState(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class StateError(Exception):
    """A transition the state machine refuses."""


class NotClaimableError(StateError):
    """The copy is ready, still backing off or out of attempts."""


class LeaseHeldError(StateError):
    """Another worker holds an active lease."""


class LeaseLostError(StateError):
    """The caller is not the lease holder (it expired and someone else took over)."""


@dataclass(frozen=True)
class Copy:
    state: CopyState
    attempts: int = 0
    lease_owner: str | None = None
    lease_until: datetime | None = None
    retry_after: datetime | None = None
    reason: str | None = None
    path: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None


def new_pending() -> Copy:
    return Copy(CopyState.PENDING)


def backoff(attempts: int) -> timedelta:
    """Wait before attempt `attempts + 1`: one minute, doubling, at most six hours."""
    if attempts < 1:
        raise ValueError("attempts counts from 1")
    # The exponent is capped first so a huge count never builds a huge integer.
    return min(BACKOFF_CAP, BACKOFF_BASE * (1 << min(attempts - 1, 20)))


def lease_active(copy: Copy, now: datetime) -> bool:
    return copy.lease_until is not None and now < copy.lease_until


def clean_reason(text: str) -> str:
    """One short line: control characters (newlines, NUL) become spaces, the length is capped."""
    flat = " ".join("".join(" " if not ch.isprintable() else ch for ch in text).split())
    return flat[:_MAX_REASON]


def can_claim(copy: Copy, now: datetime) -> bool:
    if copy.state is CopyState.READY:
        return False
    if copy.state is CopyState.PENDING:
        return not lease_active(copy, now) and copy.attempts < MAX_ATTEMPTS
    return copy.retry_after is not None and now >= copy.retry_after


def claim(copy: Copy, owner: str, now: datetime, lease: timedelta) -> Copy:
    """Takes (or renews) the lease for `owner`. See the module doc."""
    if not owner or lease <= timedelta(0):
        raise ValueError("a claim needs an owner and a positive lease")
    if copy.state is CopyState.READY:
        raise NotClaimableError("the copy is ready")
    if copy.state is CopyState.PENDING and lease_active(copy, now):
        if copy.lease_owner != owner:
            raise LeaseHeldError("another worker holds the lease")
        return replace(copy, lease_until=now + lease)
    if not can_claim(copy, now):
        raise NotClaimableError("backing off or out of attempts")
    return Copy(
        CopyState.PENDING,
        attempts=copy.attempts + 1,
        lease_owner=owner,
        lease_until=now + lease,
    )


def complete(
    copy: Copy, owner: str, *, path: str, size_bytes: int, sha256: str
) -> tuple[Copy, bool]:
    """Marks the copy ready. Returns `(copy, applied)`; `applied` is False when it was ready
    already (idempotent: the first result wins and the caller discards its own file)."""
    if copy.state is CopyState.READY:
        return copy, False
    if copy.state is CopyState.FAILED or copy.lease_owner != owner:
        raise LeaseLostError("the caller does not hold the lease")
    if size_bytes <= 0 or len(sha256) != 64:  # noqa: PLR2004 - hex SHA-256
        raise ValueError("a ready copy needs a size and a SHA-256")
    ready = Copy(
        CopyState.READY, attempts=copy.attempts, path=path, size_bytes=size_bytes, sha256=sha256
    )
    return ready, True


def fail(
    copy: Copy, owner: str, reason: str, now: datetime, *, permanent: bool = False
) -> tuple[Copy, bool]:
    """Marks the attempt failed. Returns `(copy, applied)`; failing a failed copy is a no-op."""
    if copy.state is CopyState.READY:
        raise NotClaimableError("a ready copy cannot fail")
    if copy.state is CopyState.FAILED:
        return copy, False
    if copy.lease_owner != owner:
        raise LeaseLostError("the caller does not hold the lease")
    exhausted = permanent or copy.attempts >= MAX_ATTEMPTS
    return (
        Copy(
            CopyState.FAILED,
            attempts=copy.attempts,
            retry_after=None if exhausted else now + backoff(copy.attempts),
            reason=clean_reason(reason),
        ),
        True,
    )


def pin(copy: Copy, owner: str, now: datetime, lease: timedelta) -> Copy:
    """A lease on a **ready** copy (a download in flight): eviction skips it while it lasts.
    Another owner's active lease refuses (`LeaseHeldError`); the same owner renews."""
    if copy.state is not CopyState.READY:
        raise NotClaimableError("only a ready copy can be pinned")
    if not owner or lease <= timedelta(0):
        raise ValueError("a pin needs an owner and a positive lease")
    if lease_active(copy, now) and copy.lease_owner != owner:
        raise LeaseHeldError("another caller pinned the copy")
    return replace(copy, lease_owner=owner, lease_until=now + lease)


def unpin(copy: Copy, owner: str) -> Copy:
    """Drops the pin of `owner` (a no-op when the copy is not pinned by it)."""
    if copy.state is CopyState.READY and copy.lease_owner == owner:
        return replace(copy, lease_owner=None, lease_until=None)
    return copy


def reap(copy: Copy, now: datetime) -> Copy | None:
    """A pending copy whose lease ran out with no attempt left (workers keep dying on it)
    becomes failed for good; anything else stays as it is (None)."""
    if (
        copy.state is CopyState.PENDING
        and copy.lease_until is not None
        and not lease_active(copy, now)
        and copy.attempts >= MAX_ATTEMPTS
    ):
        return Copy(CopyState.FAILED, attempts=copy.attempts, reason="lease expired too many times")
    return None


def encode_meta(copy: Copy) -> str | None:
    """What goes in the `failure` column: JSON for pending and failed, and for a ready copy
    only while it is pinned; NULL otherwise."""
    if copy.state is CopyState.READY and copy.lease_owner is None:
        return None
    meta: dict[str, object] = {"attempts": copy.attempts}
    if copy.lease_owner is not None and copy.lease_until is not None:
        meta["lease_owner"] = copy.lease_owner
        meta["lease_until"] = format_ts(copy.lease_until)
    if copy.retry_after is not None:
        meta["retry_after"] = format_ts(copy.retry_after)
    if copy.reason is not None:
        meta["reason"] = copy.reason
    return json.dumps(meta, sort_keys=True, separators=(",", ":"))


def decode_meta(state: CopyState, text: str | None) -> Copy:
    """Inverse of `encode_meta` for the state and meta columns (the ready fields are filled by
    the repository). Text that is not our JSON becomes the reason of a copy with no history."""
    if text is None:
        return Copy(state)
    try:
        data = json.loads(text)
        attempts = int(data.get("attempts", 0))
        owner = data.get("lease_owner")
        lease_until = data.get("lease_until")
        retry_after = data.get("retry_after")
        reason = data.get("reason")
        return Copy(
            state,
            attempts=max(0, attempts),
            lease_owner=None if owner is None else str(owner),
            lease_until=None if lease_until is None else parse_ts(str(lease_until)),
            retry_after=None if retry_after is None else parse_ts(str(retry_after)),
            reason=None if reason is None else clean_reason(str(reason)),
        )
    except (ValueError, TypeError, AttributeError):
        return Copy(state, reason=clean_reason(text))
