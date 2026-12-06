# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The seam between the manifest (PLAN T62) and the derived AAC copies (PLAN T61).

The manifest only asks `DerivedCopies` two things: what is the state of the copy of a track
and, for a track whose copy is not ready, to make it. How copies are made, cached and evicted
is T61's. `DbDerivedCopies` is the stand-in that reads the `ipod_derived` table and only
records that a copy was asked for; T61 replaces it (`app.state.ipod_derived`, see
`derived_copies`).
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from starlette.requests import HTTPConnection

from ultimatetunes.core.clock import Clock, format_ts
from ultimatetunes.core.services import services
from ultimatetunes.db.database import Database
from ultimatetunes.ipod.repository import DerivedRow, IpodRepository

DerivedState = Literal["pending", "ready", "failed"]
FORMAT = "m4a-aac"
DEFAULT_BITRATE_KBPS = 256
# `source_sha256` of a row written before any worker looked at the library file (the column is
# part of the key and cannot be NULL). The copy job replaces it by the real hash.
UNKNOWN_SOURCE = ""


@dataclass(frozen=True)
class DerivedStatus:
    """The derived copy of one track. `size_bytes` and `sha256` are set when `ready`."""

    state: DerivedState
    size_bytes: int | None = None
    sha256: str | None = None
    bitrate_kbps: int | None = None


class DerivedCopies(Protocol):
    """Called from worker threads (never the event loop) and never while the caller holds a
    database transaction: implementations may open their own."""

    def status(self, track_id: str) -> DerivedStatus:
        """The state of the copy for the current version of the track. A track nobody asked
        for yet is `pending`. Never raises for a track that exists."""
        ...

    def request(self, track_id: str) -> None:
        """Makes sure a copy gets made. Idempotent: asking again while one is `pending` or
        `ready` changes nothing. May be called for every `pending` track on every manifest."""
        ...


def _status(rows: list[DerivedRow]) -> DerivedStatus:
    """The newest ready copy; else a pending one; else failed; no row at all is pending."""
    for row in rows:  # newest first
        if row.state == "ready" and row.size_bytes is not None and row.sha256 and row.path:
            return DerivedStatus("ready", row.size_bytes, row.sha256, row.bitrate_kbps)
    if rows and all(row.state == "failed" for row in rows):
        return DerivedStatus("failed", bitrate_kbps=rows[0].bitrate_kbps)
    return DerivedStatus("pending", bitrate_kbps=rows[0].bitrate_kbps if rows else None)


class DbDerivedCopies:
    """Reads `ipod_derived`; `request` only records a `pending` row (nothing makes the copy
    until T61 lands). A `failed` copy stays failed: retrying is the copy job's rule."""

    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    def status(self, track_id: str) -> DerivedStatus:
        with self._db.read() as conn:
            return _status(IpodRepository(conn).derived_rows(track_id))

    def request(self, track_id: str) -> None:
        now = format_ts(self._clock.now())
        with self._db.transaction() as conn:
            repo = IpodRepository(conn)
            if not repo.derived_rows(track_id):
                repo.insert_pending(track_id, UNKNOWN_SOURCE, FORMAT, DEFAULT_BITRATE_KBPS, now)


def derived_copies(conn: HTTPConnection) -> DerivedCopies:
    """The copies of this app: `app.state.ipod_derived` when something installed one (the copy
    job, tests), else the database stand-in."""
    installed: DerivedCopies | None = getattr(conn.app.state, "ipod_derived", None)
    if installed is not None:
        return installed
    svc = services(conn)
    return DbDerivedCopies(svc.db, svc.clock)
