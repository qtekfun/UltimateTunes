# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`registerEpisode` (contracts/openapi/internal-worker.yaml): checks the downloaded file in
staging and reserves its place, `.podcasts/<showId>/<episodeId>.<webm|m4a>`.

The api hashes the staging file itself and, before adopting or replacing a file already at that
path, that file too: a compromised worker cannot make it take another one. Idempotent. A file
already there is adopted when it is the same bytes, or replaced when this job put it there and
it is unchanged; anything else is `conflict`.
"""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from ultimatetunes.core.clock import Clock, format_ts
from ultimatetunes.core.storage import LibraryStore, StagingStore, check_relative
from ultimatetunes.db.database import Database
from ultimatetunes.db.driver import Connection, Row
from ultimatetunes.errors import (
    Conflict,
    InvalidStateTransition,
    LeaseLost,
    NotFound,
    PathRejected,
)
from ultimatetunes.library.register import file_sha256

EXTENSIONS = {"audio/webm": "webm", "audio/mp4": "m4a"}


class _Body(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class EpisodeFile(_Body):
    content_type: str = Field(pattern=r"^audio/(webm|mp4)$")
    format_id: str = Field(min_length=1, max_length=32)
    size_bytes: int = Field(ge=1)
    duration_ms: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class RegisterEpisodeBody(_Body):
    job_id: str = Field(min_length=1, max_length=64)
    lease_id: str = Field(min_length=1, max_length=64)
    episode_id: str = Field(min_length=1, max_length=64)
    staging_path: str = Field(min_length=1, max_length=1024)
    file: EpisodeFile
    published_at: datetime | None


class EpisodeRegistrar:
    def __init__(
        self, db: Database, clock: Clock, library: LibraryStore, staging: StagingStore
    ) -> None:
        self._db = db
        self._clock = clock
        self._library = library
        self._staging = staging

    def _job(self, conn: Connection, body: RegisterEpisodeBody, now: str) -> Row:
        row = conn.execute(
            "SELECT j.kind, j.episode_id, j.state, j.lease_id, j.lease_expires_at, j.final_path,"
            " j.finished, j.placed_path, j.placed_sha256, e.show_id FROM jobs j"
            " LEFT JOIN podcast_episodes e ON e.id = j.episode_id WHERE j.id = ?",
            (body.job_id,),
        ).fetchone()
        if row is None:
            raise NotFound("No such job")
        expires = row["lease_expires_at"]
        if (
            row["lease_id"] != body.lease_id
            or row["state"] not in ("downloading", "tagging")
            or expires is None
            or str(expires) <= now
        ):
            raise LeaseLost()
        if row["kind"] != "episode" or row["episode_id"] != body.episode_id:
            raise Conflict("not this job's episode")
        if check_relative(body.staging_path) != row["final_path"]:
            raise PathRejected("stagingPath is not the job's finalPath")
        if not int(str(row["finished"])):
            raise InvalidStateTransition("the download is not finished")
        path = str(row["final_path"])
        if not self._staging.exists(path) or self._staging.size(path) != body.file.size_bytes:
            raise Conflict("the staging file is missing or has another size")
        return row

    def register(self, body: RegisterEpisodeBody) -> str:
        """The reserved library path."""
        now = format_ts(self._clock.now())
        # Read-only checks first, then the hashing, outside the write transaction.
        with self._db.read() as conn:
            row = self._job(conn, body, now)
        try:
            staged = file_sha256(self._staging, str(row["final_path"]))
        except OSError as exc:
            raise Conflict("the staging file is not readable") from exc
        if staged != body.file.sha256:
            raise Conflict("the staging file does not match sha256")
        path = self._library.check(
            f".podcasts/{row['show_id']}/{body.episode_id}.{EXTENSIONS[body.file.content_type]}"
        )
        there = file_sha256(self._library, path) if self._library.exists(path) else None
        published = body.published_at
        if published is not None and published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        with self._db.transaction() as conn:
            # Again under the write lock: the lease may have been lost meanwhile.
            row = self._job(conn, body, now)
            own = row["placed_path"] == path and row["placed_sha256"] == there
            if there is not None and there != staged and not own:
                raise Conflict("another file is at libraryPath")
            conn.execute(
                "UPDATE jobs SET library_path = ?, placed_path = ?, placed_sha256 = ?,"
                " updated_at = ? WHERE id = ?",
                (path, path, staged, now, body.job_id),
            )
            conn.execute(
                "UPDATE podcast_episodes SET size_bytes = ?, content_type = ?,"
                " duration_ms = COALESCE(NULLIF(?, 0), duration_ms),"
                " published_at = COALESCE(published_at, ?), updated_at = ?"
                " WHERE id = ?",
                (
                    body.file.size_bytes,
                    body.file.content_type,
                    body.file.duration_ms,
                    None if published is None else format_ts(published),
                    now,
                    body.episode_id,
                ),
            )
        return path
