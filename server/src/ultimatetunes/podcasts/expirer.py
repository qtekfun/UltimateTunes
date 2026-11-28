# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Applies the expiry rules (`expiry`) every `UT_PODCAST_EXPIRY_INTERVAL_S`.

Freeing keeps the episode: its row goes back to `remote` without a file, so progress stays and
it can be downloaded again. Its job row is dropped, so that download is a new one. Each episode
is freed in its own transaction that reads it again, so a "keep", a mark or a download landing
meanwhile wins. The row is committed before the file is deleted; a file that cannot be removed is
logged and left on disk. The numbers are in the `settings` table.
"""

import logging
from datetime import datetime

import anyio
from starlette.concurrency import run_in_threadpool

from ultimatetunes.core.clock import Clock, format_ts, parse_ts
from ultimatetunes.core.storage import LibraryStore
from ultimatetunes.db.database import Database
from ultimatetunes.db.driver import Connection, Row
from ultimatetunes.errors import PathRejected
from ultimatetunes.podcasts.expiry import MAX_DAYS, Downloaded, Expired, Policy, plan

log = logging.getLogger(__name__)

KEY_PLAYED_DAYS = "podcast_played_days"
KEY_MAX_AGE_DAYS = "podcast_max_age_days"
KEY_MAX_BYTES = "podcast_max_bytes"

# Every downloaded episode; `{one}` narrows it to a single one. Constants only.
_DOWNLOADED = (
    "SELECT e.id, e.path, e.size_bytes, e.downloaded_at,"
    " (SELECT COUNT(*) FROM podcast_progress k WHERE k.episode_id = e.id AND k.keep_file = 1)"
    " AS keepers,"
    " (SELECT COUNT(*) FROM podcast_follows f WHERE f.show_id = e.show_id) AS followers,"
    " (SELECT COUNT(*) FROM podcast_follows f JOIN podcast_progress p ON p.user_id = f.user_id"
    " AND p.episode_id = e.id WHERE f.show_id = e.show_id AND p.played = 1) AS played_by,"
    " (SELECT MAX(p.changed_at) FROM podcast_follows f JOIN podcast_progress p"
    " ON p.user_id = f.user_id AND p.episode_id = e.id"
    " WHERE f.show_id = e.show_id AND p.played = 1) AS last_played"
    " FROM podcast_episodes e"
    " WHERE e.state = 'ready' AND e.path IS NOT NULL AND e.downloaded_at IS NOT NULL"
)


def _number(conn: Connection, key: str) -> int | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    try:
        return None if row is None else int(str(row["value"]))
    except ValueError:
        return None


def read_policy(conn: Connection) -> Policy:
    """The stored numbers; a missing or unreadable one is its default (no size limit)."""
    default = Policy()
    played = _number(conn, KEY_PLAYED_DAYS)
    age = _number(conn, KEY_MAX_AGE_DAYS)
    size = _number(conn, KEY_MAX_BYTES)
    return Policy(
        default.played_days if played is None else min(max(played, 0), MAX_DAYS),
        default.max_age_days if age is None or age < 1 else min(age, MAX_DAYS),
        size if size is not None and size > 0 else None,
    )


def _put(conn: Connection, key: str, value: int, now: str) -> None:
    if conn.execute(
        "UPDATE settings SET value = ?, updated_at = ? WHERE key = ?", (str(value), now, key)
    ).rowcount:
        return
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)", (key, str(value), now)
    )


def save_policy(conn: Connection, policy: Policy, now: str) -> None:
    """The admin's numbers; no size limit is stored as no row."""
    _put(conn, KEY_PLAYED_DAYS, policy.played_days, now)
    _put(conn, KEY_MAX_AGE_DAYS, policy.max_age_days, now)
    if policy.max_bytes is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (KEY_MAX_BYTES,))
    else:
        _put(conn, KEY_MAX_BYTES, policy.max_bytes, now)


def _episode(row: Row) -> Downloaded:
    last = row["last_played"]
    return Downloaded(
        episode_id=str(row["id"]),
        path=str(row["path"]),
        size_bytes=int(str(row["size_bytes"] or 0)),
        downloaded_at=parse_ts(str(row["downloaded_at"])),
        kept=int(str(row["keepers"])) > 0,
        followers=int(str(row["followers"])),
        played_by=int(str(row["played_by"])),
        last_played=None if last is None else parse_ts(str(last)),
    )


class Expirer:
    def __init__(self, db: Database, library: LibraryStore, clock: Clock) -> None:
        self._db = db
        self._library = library
        self._clock = clock

    def run_once(self) -> list[Expired]:
        """Frees what is due; the episodes freed."""
        now = self._clock.now()
        with self._db.read() as conn:
            policy = read_policy(conn)
            episodes = [_episode(row) for row in conn.execute(_DOWNLOADED).fetchall()]
        freed: list[Expired] = []
        for expired in plan(episodes, policy, now):
            if not self._free(expired, policy, now):
                continue
            freed.append(expired)
            try:
                self._library.delete(expired.path)
            except (OSError, PathRejected) as exc:
                log.warning(
                    "podcast expiry: the file of episode %s was left on disk (%s)",
                    expired.episode_id,
                    type(exc).__name__,
                )
        if freed:
            log.info(
                "podcast expiry: freed %d episodes (%d bytes)",
                len(freed),
                sum(e.size_bytes for e in freed),
            )
        return freed

    def _still_due(self, conn: Connection, expired: Expired, policy: Policy, now: datetime) -> bool:
        row = conn.execute(_DOWNLOADED + " AND e.id = ?", (expired.episode_id,)).fetchone()
        if row is None:
            return False
        episode = _episode(row)
        if episode.path != expired.path:
            return False
        # For the size rule the total was already counted: only a new "keep" stops it.
        if expired.reason == "size":
            return not episode.kept
        return bool(plan([episode], Policy(policy.played_days, policy.max_age_days), now))

    def _free(self, expired: Expired, policy: Policy, now: datetime) -> bool:
        with self._db.transaction() as conn:
            if not self._still_due(conn, expired, policy, now):
                return False
            return self._reset(conn, expired.episode_id, expired.path, now)

    def free_now(self, episode_id: str) -> bool:
        """Frees a downloaded episode whatever the rules say (an admin's delete)."""
        with self._db.read() as conn:
            row = conn.execute(_DOWNLOADED + " AND e.id = ?", (episode_id,)).fetchone()
        if row is None:
            return False
        episode = _episode(row)
        with self._db.transaction() as conn:
            changed = self._reset(conn, episode_id, episode.path, self._clock.now())
        if changed:
            try:
                self._library.delete(episode.path)
            except (OSError, PathRejected) as exc:
                log.warning(
                    "the file of episode %s was left on disk (%s)", episode_id, type(exc).__name__
                )
        return changed

    @staticmethod
    def _reset(conn: Connection, episode_id: str, path: str, now: datetime) -> bool:
        """Back to `remote`; False when its file is not `path` any more."""
        changed = conn.execute(
            "UPDATE podcast_episodes SET state = 'remote', path = NULL, content_type = NULL,"
            " size_bytes = NULL, error_code = NULL, downloaded_at = NULL, updated_at = ?"
            " WHERE id = ? AND state = 'ready' AND path = ?",
            (format_ts(now), episode_id, path),
        ).rowcount
        if changed != 1:
            return False
        # A `ready` job row would make the next play reuse it instead of downloading.
        conn.execute(
            "DELETE FROM jobs WHERE kind = 'episode' AND episode_id = ?"
            " AND state NOT IN ('downloading', 'tagging')",
            (episode_id,),
        )
        return True

    async def run_forever(self, interval_s: float) -> None:
        while True:
            await anyio.sleep(interval_s)
            try:
                await run_in_threadpool(self.run_once)
            except Exception:
                log.exception("podcast expiry failed")
