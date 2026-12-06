# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The `ipod_derived` table (migration 0705): portable SQL, `?` placeholders only.

Every transition is computed by the pure state machine (`state`) and written with a
compare-and-swap on the `state` and `failure` columns it was computed from, so two writers
racing for the same copy cannot both win: the loser's update touches no row and the call
raises `LeaseHeld`. Timestamps come from the injected clock.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from ultimatetunes.core.clock import Clock, format_ts, parse_ts
from ultimatetunes.db.driver import Connection
from ultimatetunes.db.repository import Repository
from ultimatetunes.ipod.derived_core import state
from ultimatetunes.ipod.derived_core.eviction import Candidate
from ultimatetunes.ipod.derived_core.layout import FORMAT, check_sha256, derived_rel_path
from ultimatetunes.ipod.derived_core.state import Copy, CopyState

BITRATE_KBPS = 256
_COLUMNS = (
    "track_id, source_sha256, state, format, bitrate_kbps, path, size_bytes, sha256, failure,"
    " created_at, last_used_at"
)


@dataclass(frozen=True)
class _Row:
    track_id: str
    source_sha256: str
    state: str
    format: str
    bitrate_kbps: int
    path: str | None
    size_bytes: int | None
    sha256: str | None
    failure: str | None
    created_at: str
    last_used_at: str


@dataclass(frozen=True)
class DerivedRow:
    track_id: str
    source_sha256: str
    copy: Copy
    format: str
    bitrate_kbps: int
    created_at: datetime
    last_used_at: datetime


def _to_row(raw: _Row) -> DerivedRow:
    copy_state = CopyState(raw.state)
    copy = state.decode_meta(copy_state, raw.failure)
    if copy_state is CopyState.READY:
        copy = replace(copy, path=raw.path, size_bytes=raw.size_bytes, sha256=raw.sha256)
    return DerivedRow(
        raw.track_id,
        raw.source_sha256,
        copy,
        raw.format,
        raw.bitrate_kbps,
        parse_ts(raw.created_at),
        parse_ts(raw.last_used_at),
    )


class DerivedRepository(Repository):
    def __init__(self, conn: Connection, clock: Clock) -> None:
        super().__init__(conn)
        self.clock = clock

    def get(self, track_id: str, source_sha256: str) -> DerivedRow | None:
        raw = self.one(
            _Row,
            f"SELECT {_COLUMNS} FROM ipod_derived WHERE track_id = ? AND source_sha256 = ?",  # noqa: S608  # nosec B608
            (track_id, check_sha256(source_sha256)),
        )
        return None if raw is None else _to_row(raw)

    def upsert_pending(self, track_id: str, source_sha256: str) -> DerivedRow:
        """The row for this track and source: created pending when missing. Asking again for a
        row that exists counts as a use (`last_used_at`), so it is not evicted from under the
        request."""
        now = format_ts(self.clock.now())
        self.run(
            f"INSERT INTO ipod_derived ({_COLUMNS}) VALUES (?, ?, 'pending', ?, ?, NULL, NULL,"  # noqa: S608  # nosec B608
            " NULL, ?, ?, ?) ON CONFLICT (track_id, source_sha256) DO NOTHING",
            (
                track_id,
                check_sha256(source_sha256),
                FORMAT,
                BITRATE_KBPS,
                state.encode_meta(state.new_pending()),
                now,
                now,
            ),
        )
        self.touch(track_id, source_sha256)
        return self._require(track_id, source_sha256)

    def touch(self, track_id: str, source_sha256: str) -> None:
        """Records a use now (never backwards)."""
        now = format_ts(self.clock.now())
        self.run(
            "UPDATE ipod_derived SET last_used_at = ? WHERE track_id = ? AND source_sha256 = ?"
            " AND last_used_at < ?",
            (now, track_id, check_sha256(source_sha256), now),
        )

    def claim(self, track_id: str, source_sha256: str, owner: str, lease: timedelta) -> DerivedRow:
        row = self._require(track_id, source_sha256)
        new = state.claim(row.copy, owner, self.clock.now(), lease)
        return self._swap(row, new)

    def complete(
        self,
        track_id: str,
        source_sha256: str,
        owner: str,
        *,
        size_bytes: int,
        sha256: str,
    ) -> tuple[DerivedRow, bool]:
        """Marks the copy ready at its layout path. `(row, applied)`: False when it was ready."""
        row = self._require(track_id, source_sha256)
        path = derived_rel_path(track_id, source_sha256)
        new, applied = state.complete(
            row.copy, owner, path=path, size_bytes=size_bytes, sha256=check_sha256(sha256)
        )
        return (self._swap(row, new) if applied else row), applied

    def fail(
        self,
        track_id: str,
        source_sha256: str,
        owner: str,
        reason: str,
        *,
        permanent: bool = False,
    ) -> tuple[DerivedRow, bool]:
        row = self._require(track_id, source_sha256)
        new, applied = state.fail(row.copy, owner, reason, self.clock.now(), permanent=permanent)
        return (self._swap(row, new) if applied else row), applied

    def pin(self, track_id: str, source_sha256: str, owner: str, lease: timedelta) -> DerivedRow:
        """Pins a ready copy against eviction until the lease ends (`state.pin`)."""
        row = self._require(track_id, source_sha256)
        return self._swap(row, state.pin(row.copy, owner, self.clock.now(), lease))

    def unpin(self, track_id: str, source_sha256: str, owner: str) -> DerivedRow:
        row = self._require(track_id, source_sha256)
        new = state.unpin(row.copy, owner)
        return row if new == row.copy else self._swap(row, new)

    def reap(self, track_id: str, source_sha256: str) -> DerivedRow | None:
        """Fails for good a pending copy whose workers keep dying (`state.reap`)."""
        row = self._require(track_id, source_sha256)
        new = state.reap(row.copy, self.clock.now())
        return None if new is None else self._swap(row, new)

    def candidates(self) -> list[Candidate]:
        """Every ready copy as an eviction candidate (pinned ones are marked leased)."""
        now = self.clock.now()
        rows = self.all(
            _Row,
            f"SELECT {_COLUMNS} FROM ipod_derived WHERE state = 'ready'"  # noqa: S608  # nosec B608
            " ORDER BY last_used_at, track_id",
        )
        out: list[Candidate] = []
        for raw in rows:
            row = _to_row(raw)
            out.append(
                Candidate(
                    row.track_id,
                    row.source_sha256,
                    row.copy.size_bytes or 0,
                    row.last_used_at,
                    state.lease_active(row.copy, now),
                )
            )
        return out

    def delete(
        self, track_id: str, source_sha256: str, *, last_used_at: datetime | None = None
    ) -> bool:
        """Deletes the row. With `last_used_at`, only if nobody used it since (the plan was made
        from that value), so a copy a request just touched survives."""
        sha = check_sha256(source_sha256)
        if last_used_at is None:
            count = self.run(
                "DELETE FROM ipod_derived WHERE track_id = ? AND source_sha256 = ?",
                (track_id, sha),
            )
        else:
            count = self.run(
                "DELETE FROM ipod_derived WHERE track_id = ? AND source_sha256 = ?"
                " AND last_used_at = ?",
                (track_id, sha, format_ts(last_used_at)),
            )
        return count == 1

    def _require(self, track_id: str, source_sha256: str) -> DerivedRow:
        row = self.get(track_id, source_sha256)
        if row is None:
            raise KeyError("no such derived copy")
        return row

    def _swap(self, old: DerivedRow, new: Copy) -> DerivedRow:
        """Writes `new` only if the row is still as `old` was read (compare-and-swap)."""
        meta_old = state.encode_meta(old.copy)
        meta_new = state.encode_meta(new)
        sql = (
            "UPDATE ipod_derived SET state = ?, path = ?, size_bytes = ?, sha256 = ?, failure = ?"
            " WHERE track_id = ? AND source_sha256 = ? AND state = ? AND "
        )
        params: list[object] = [
            new.state.value,
            new.path,
            new.size_bytes,
            new.sha256,
            meta_new,
            old.track_id,
            old.source_sha256,
            old.copy.state.value,
        ]
        if meta_old is None:
            sql += "failure IS NULL"
        else:
            sql += "failure = ?"
            params.append(meta_old)
        if self.run(sql, params) != 1:
            raise state.LeaseHeldError("the copy changed under this call")
        return self._require(old.track_id, old.source_sha256)
