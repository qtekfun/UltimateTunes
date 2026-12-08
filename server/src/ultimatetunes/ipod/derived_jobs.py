# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The api's side of the derived-copy job (PLAN T61): what the worker claims, extends,
completes or fails (`/internal/v1/ipod/derived`), and the eviction of old copies.

The worker has no database. A copy starts as a row the manifest asked for (`derived.request`,
source hash unknown). Claiming it hashes the library file here, so the row gets its real key
`(track, source_sha256)`, and the worker only checks that the file still has that hash. The
lease, retry and backoff rules are `derived_core.state` (100 % covered); this module only moves
rows through them.
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from ultimatetunes.core.clock import Clock
from ultimatetunes.core.storage import LocalStore
from ultimatetunes.db.database import Database
from ultimatetunes.db.repository import Repository
from ultimatetunes.errors import Conflict, LeaseLost, NotFound
from ultimatetunes.ipod.derived import UNKNOWN_SOURCE
from ultimatetunes.ipod.derived_core import state
from ultimatetunes.ipod.derived_core.eviction import plan_eviction
from ultimatetunes.ipod.derived_core.layout import derived_rel_path, previous_rel_path
from ultimatetunes.ipod.derived_core.repository import DerivedRepository
from ultimatetunes.ipod.derived_core.state import CopyState

log = logging.getLogger(__name__)

_CHUNK = 1024 * 1024
_SCAN = 50  # rows read at a time while looking for one to claim


@dataclass(frozen=True)
class _Waiting:
    track_id: str
    source_sha256: str
    state: str
    failure: str | None


@dataclass(frozen=True)
class _Source:
    path: str | None
    status: str
    title: str
    artist_name: str
    album_name: str | None
    track_number: int | None
    disc_number: int | None
    year: int | None
    genre: str | None
    cover_path: str | None


@dataclass(frozen=True)
class ClaimedCopy:
    track_id: str
    source_sha256: str
    source_path: str
    cover_path: str | None
    lease_seconds: int
    tags: dict[str, str | int | None]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class _Queries(Repository):
    def waiting(self, offset: int) -> list[_Waiting]:
        return self.all(
            _Waiting,
            "SELECT track_id, source_sha256, state, failure FROM ipod_derived"
            " WHERE state IN ('pending', 'failed') ORDER BY created_at, track_id, source_sha256"
            " LIMIT ? OFFSET ?",
            (_SCAN, offset),
        )

    def source(self, track_id: str) -> _Source | None:
        return self.one(
            _Source,
            "SELECT t.path AS path, t.status AS status, t.title AS title,"
            " t.artist_name AS artist_name, t.album_name AS album_name,"
            " t.track_number AS track_number, t.disc_number AS disc_number, t.year AS year,"
            " t.genre AS genre, a.cover_path AS cover_path FROM tracks t"
            " LEFT JOIN albums a ON a.id = t.album_id WHERE t.id = ?",
            (track_id,),
        )

    def drop_placeholder(self, track_id: str) -> None:
        self.run(
            "DELETE FROM ipod_derived WHERE track_id = ? AND source_sha256 = ?",
            (track_id, UNKNOWN_SOURCE),
        )


class DerivedJobs:
    """Synchronous; the routes call it from worker threads."""

    def __init__(self, db: Database, clock: Clock, music: Path, derived: Path) -> None:
        self._db = db
        self._clock = clock
        self._music = LocalStore(music)
        self._derived = LocalStore(derived)

    # -- claim -----------------------------------------------------------------------

    def claim_next(self, worker_id: str, lease_s: int) -> ClaimedCopy | None:
        now = self._clock.now()
        offset = 0
        while True:
            with self._db.read() as conn:
                waiting = _Queries(conn).waiting(offset)
            for row in waiting:
                copy = state.decode_meta(CopyState(row.state), row.failure)
                if not state.can_claim(copy, now):
                    continue
                claimed = self._claim(row, worker_id, lease_s)
                if claimed is not None:
                    return claimed
            # Rows that cannot be claimed (failed for good, backing off, no file yet) stay in
            # the list: look past them, or enough of them would stop every other copy.
            if len(waiting) < _SCAN:
                return None
            offset += _SCAN

    def _claim(self, row: _Waiting, worker_id: str, lease_s: int) -> ClaimedCopy | None:
        with self._db.read() as conn:
            source = _Queries(conn).source(row.track_id)
        if source is None:  # deleted since the listing (its copy rows go with it)
            return None
        if source.status != "ready" or not source.path:
            return None
        sha = row.source_sha256
        if sha == UNKNOWN_SOURCE:
            try:
                sha = _sha256(self._music.local_path(source.path))
            except (OSError, ValueError):
                log.warning("derived copy: the library file of a track cannot be read")
                return None
        lease = timedelta(seconds=lease_s)
        try:
            with self._db.transaction() as conn:
                repo = DerivedRepository(conn, self._clock)
                repo.upsert_pending(row.track_id, sha)
                if row.source_sha256 == UNKNOWN_SOURCE:
                    _Queries(conn).drop_placeholder(row.track_id)
                repo.claim(row.track_id, sha, worker_id, lease)
        except (state.LeaseHeldError, state.NotClaimableError):
            return None
        tags: dict[str, str | int | None] = {
            "title": source.title,
            "artist": source.artist_name,
            "album": source.album_name,
            "albumArtist": None,
            "genre": source.genre,
            "track": source.track_number,
            "disc": source.disc_number,
            "year": source.year,
        }
        return ClaimedCopy(row.track_id, sha, source.path, source.cover_path, lease_s, tags)

    # -- lease -----------------------------------------------------------------------

    def heartbeat(self, track_id: str, sha: str, worker_id: str, lease_s: int) -> None:
        self._write(lambda repo: repo.claim(track_id, sha, worker_id, timedelta(seconds=lease_s)))

    def complete(
        self, track_id: str, sha: str, worker_id: str, *, size_bytes: int, sha256: str
    ) -> None:
        rel = derived_rel_path(track_id, sha)
        local = self._derived.local_path(rel)
        if not local.is_file() or local.stat().st_size != size_bytes:
            raise Conflict("the derived file is not where the copy says, or has another size")
        self._write(
            lambda repo: repo.complete(
                track_id, sha, worker_id, size_bytes=size_bytes, sha256=sha256
            ),
        )
        try:  # the file of an older recipe has no row any more: nothing else would remove it
            self._derived.delete(previous_rel_path(track_id, sha))
        except OSError:
            log.warning("derived copy: an old file could not be removed")

    def fail(
        self, track_id: str, sha: str, worker_id: str, reason: str, *, permanent: bool
    ) -> None:
        self._write(
            lambda repo: repo.fail(track_id, sha, worker_id, reason, permanent=permanent),
        )

    def _write(self, action: Callable[[DerivedRepository], object]) -> None:
        try:
            with self._db.transaction() as conn:
                action(DerivedRepository(conn, self._clock))
        except KeyError as exc:
            raise NotFound("no such derived copy") from exc
        except (state.LeaseHeldError, state.LeaseLostError, state.NotClaimableError) as exc:
            raise LeaseLost(str(exc)) from exc

    # -- eviction --------------------------------------------------------------------

    def evict(self, budget_bytes: int, min_age: timedelta) -> int:
        """Deletes the copies the plan picks (rows first, then files). Returns how many."""
        now = self._clock.now()
        with self._db.read() as conn:
            plan = plan_eviction(
                DerivedRepository(conn, self._clock).candidates(),
                budget_bytes=budget_bytes,
                min_age=min_age,
                now=now,
            )
        removed = 0
        for candidate in plan.evict:
            with self._db.transaction() as conn:
                gone = DerivedRepository(conn, self._clock).delete(
                    candidate.track_id,
                    candidate.source_sha256,
                    last_used_at=candidate.last_used_at,
                )
            if not gone:
                continue  # somebody used it meanwhile
            removed += 1
            try:
                self._derived.delete(derived_rel_path(candidate.track_id, candidate.source_sha256))
            except OSError:
                log.warning("derived copy: a file could not be removed")
        if not plan.within_budget:
            log.warning("derived copies stay over their budget: the rest is in use")
        return removed
