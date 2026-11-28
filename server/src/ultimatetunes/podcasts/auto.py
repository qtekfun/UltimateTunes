# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Automatic download of new episodes (docs/podcasts.md, "Downloads").

`store_page` marks an episode that appeared since the show's last check (`auto_from`, migration
0704). Each one is queued once, for the oldest follower who already had automatic download on
then, and charged to that user. One refused by the limits stays marked and is tried again after
the next refresh; anything else clears the mark, so a freed episode never comes back on its own.
"""

import logging

from ultimatetunes.db.database import Database
from ultimatetunes.db.driver import Connection
from ultimatetunes.errors import InvalidParameter, RateLimited
from ultimatetunes.jobs.queue import PRIORITY_EPISODE_AUTO, JobQueue

log = logging.getLogger(__name__)

_MARKED = (
    "SELECT id FROM podcast_episodes WHERE auto_from IS NOT NULL ORDER BY auto_from, list_seq, id"
)
_ONE = "SELECT show_id, yt_video_id, state, auto_from FROM podcast_episodes WHERE id = ?"


def _clear(conn: Connection, episode_id: str) -> None:
    conn.execute("UPDATE podcast_episodes SET auto_from = NULL WHERE id = ?", (episode_id,))


def _follower(conn: Connection, show_id: str, appeared: str) -> str | None:
    user = conn.execute(
        "SELECT f.user_id FROM podcast_follows f JOIN users u ON u.id = f.user_id"
        " WHERE f.show_id = ? AND f.auto_download = 1 AND f.auto_download_since <= ?"
        " AND u.is_disabled = 0 ORDER BY f.created_at, f.user_id LIMIT 1",
        (show_id, appeared),
    ).scalar()
    return None if user is None else str(user)


class AutoDownloader:
    def __init__(self, db: Database, jobs: JobQueue) -> None:
        self._db = db
        self._jobs = jobs

    def _queue(self, episode_id: str) -> bool:
        """Queues one marked episode and clears its mark; True when a job was asked for."""
        with self._db.transaction() as conn:
            found = conn.execute(_ONE, (episode_id,)).fetchone()
            if found is None or found["auto_from"] is None:
                return False
            _clear(conn, episode_id)
            if found["state"] != "remote" or found["yt_video_id"] is None:
                return False
            user = _follower(conn, str(found["show_id"]), str(found["auto_from"]))
            if user is None:
                return False
            self._jobs.enqueue_episode_in(
                conn,
                episode_id=episode_id,
                video_id=str(found["yt_video_id"]),
                priority=PRIORITY_EPISODE_AUTO,
                requested_by=user,
            )
            return True

    def run_once(self) -> int:
        """Queues what is marked; how many downloads were asked for."""
        with self._db.read() as conn:
            marked = [str(row["id"]) for row in conn.execute(_MARKED).fetchall()]
        queued = 0
        for episode_id in marked:
            try:
                queued += self._queue(episode_id)
            except RateLimited:
                # Rolled back, mark included: tried again later.
                continue
            except InvalidParameter as error:
                log.info("a new episode is not downloaded: %s", error.message)
                with self._db.transaction() as conn:
                    _clear(conn, episode_id)
        if queued:
            log.info("podcasts: queued %d new episodes", queued)
        return queued
