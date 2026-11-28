# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""What `complete` does to a downloaded episode, inside the release transaction: the file must be
at the path `registerEpisode` reserved, with the registered size; the episode becomes `ready`.
"""

from ultimatetunes.core.storage import LibraryStore, check_relative
from ultimatetunes.db.driver import Connection
from ultimatetunes.errors import Conflict, InvalidStateTransition
from ultimatetunes.jobs.queue import Finalizer, Job


def episode_finalizer(
    library: LibraryStore, *, episode_id: str, library_path: str, now: str
) -> Finalizer:
    """The `Finalizer` of one `complete` call of an episode job."""

    def finalize(conn: Connection, job: Job) -> None:
        path = check_relative(library_path)
        if job.library_path is None:
            raise InvalidStateTransition("complete needs a registered libraryPath")
        if path != job.library_path or episode_id != job.episode_id:
            raise Conflict("complete does not match the registration")
        size = conn.execute(
            "SELECT size_bytes FROM podcast_episodes WHERE id = ?", (episode_id,)
        ).scalar()
        if not library.exists(path) or library.size(path) != size:
            raise Conflict("the episode file is missing or has another size")
        conn.execute(
            "UPDATE podcast_episodes SET state = 'ready', path = ?, error_code = NULL,"
            " downloaded_at = ?, updated_at = ? WHERE id = ?",
            (path, now, now, episode_id),
        )

    return finalize
