# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shows, episodes and follows in the database (migration 0702), plus a read of the caller's
progress. Portable SQL only.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from ultimatetunes.db.repository import Repository, to_db_bool
from ultimatetunes.podcasts.catalog import CatalogShow, EpisodeInfo, ShowEpisode
from ultimatetunes.podcasts.ids import PodcastId

SOURCE = "youtube"


@dataclass(frozen=True)
class ShowRow:
    id: str
    source: str
    yt_playlist_id: str | None
    title: str
    author: str | None
    description: str | None
    yt_thumbnail_url: str | None
    refreshed_at: str | None
    next_refresh_at: str | None
    refresh_failures: int
    created_at: str


@dataclass(frozen=True)
class EpisodeRow:
    id: str
    show_id: str
    yt_video_id: str | None
    title: str
    description: str | None
    list_seq: int
    published_at: str | None
    duration_ms: int | None
    yt_thumbnail_url: str | None
    state: str
    content_type: str | None
    size_bytes: int | None
    error_code: str | None
    discovered_at: str
    show_title: str
    show_author: str | None


@dataclass(frozen=True)
class FollowRow:
    show_id: str
    speed: float
    auto_download: bool
    auto_download_since: str | None
    created_at: str


@dataclass(frozen=True)
class ProgressRow:
    episode_id: str
    position_ms: int
    played: bool
    keep_file: bool
    changed_at: str


_SHOW = (
    "SELECT s.id, s.source, s.yt_playlist_id, s.title, s.author, s.description,"
    " s.yt_thumbnail_url, s.refreshed_at, s.next_refresh_at, s.refresh_failures, s.created_at"
    " FROM podcast_shows s"
)
_EPISODE = (
    "SELECT e.id, e.show_id, e.yt_video_id, e.title, e.description, e.list_seq, e.published_at,"
    " e.duration_ms, e.yt_thumbnail_url, e.state, e.content_type, e.size_bytes, e.error_code,"
    " e.discovered_at, s.title AS show_title, s.author AS show_author"
    " FROM podcast_episodes e JOIN podcast_shows s ON s.id = e.show_id"
)


class PodcastRepository(Repository):
    # ------------------------------------------------------------------ shows

    def show(self, ref: PodcastId) -> ShowRow | None:
        column = "s.yt_playlist_id" if ref.virtual else "s.id"
        return self.one(ShowRow, f"{_SHOW} WHERE {column} = ?", (ref.value,))

    def save_show(self, page: CatalogShow, now: str, new_id: str) -> ShowRow:
        """Creates the show of a catalog page, or updates what the page says about it."""
        ref = PodcastId("show", page.playlist_id, virtual=True)
        thumb = page.thumbnail.url if page.thumbnail else None
        found = self.show(ref)
        if found is None:
            self.run(
                "INSERT INTO podcast_shows (id, source, yt_playlist_id, title, author,"
                " description, yt_thumbnail_url, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id,
                    SOURCE,
                    page.playlist_id,
                    page.title,
                    page.author,
                    page.description,
                    thumb,
                    now,
                    now,
                ),
            )
        else:
            self.run(
                "UPDATE podcast_shows SET title = ?, author = ?, description = ?,"
                " yt_thumbnail_url = ?, updated_at = ? WHERE id = ?",
                (
                    page.title,
                    page.author or found.author,
                    page.description or found.description,
                    thumb or found.yt_thumbnail_url,
                    now,
                    found.id,
                ),
            )
        saved = self.show(ref)
        if saved is None:  # pragma: no cover - written just above
            raise RuntimeError("the show was not saved")
        return saved

    def refreshed(self, show_id: str, now: str, next_at: str) -> None:
        self.run(
            "UPDATE podcast_shows SET refreshed_at = ?, next_refresh_at = ?,"
            " refresh_failures = 0, updated_at = ? WHERE id = ?",
            (now, next_at, now, show_id),
        )

    def refresh_failed(self, show_id: str, failures: int, next_at: str) -> None:
        self.run(
            "UPDATE podcast_shows SET refresh_failures = ?, next_refresh_at = ? WHERE id = ?",
            (failures, next_at, show_id),
        )

    def schedule(self, show_id: str, next_at: str) -> None:
        self.run("UPDATE podcast_shows SET next_refresh_at = ? WHERE id = ?", (next_at, show_id))

    def due_shows(self, now: str, limit: int) -> list[ShowRow]:
        """Followed shows whose check is due, longest waiting first."""
        return self.all(
            ShowRow,
            f"{_SHOW} WHERE (s.next_refresh_at IS NULL OR s.next_refresh_at <= ?)"  # noqa: S608  # nosec B608
            " AND EXISTS (SELECT 1 FROM podcast_follows f WHERE f.show_id = s.id)"
            " ORDER BY COALESCE(s.next_refresh_at, ''), s.id LIMIT ?",
            (now, limit),
        )

    def claim(self, show_id: str, now: str, until: str) -> bool:
        """Takes a due show for this replica until `until`."""
        return (
            self.run(
                "UPDATE podcast_shows SET next_refresh_at = ? WHERE id = ?"
                " AND (next_refresh_at IS NULL OR next_refresh_at <= ?)",
                (until, show_id, now),
            )
            == 1
        )

    def schedule_followed(self, user_id: str, checked_before: str, now: str) -> int:
        """Makes the caller's followed shows not checked since `checked_before` due now."""
        return self.run(
            "UPDATE podcast_shows SET next_refresh_at = ?"
            " WHERE (refreshed_at IS NULL OR refreshed_at < ?)"
            " AND id IN (SELECT show_id FROM podcast_follows WHERE user_id = ?)",
            (now, checked_before, user_id),
        )

    # ------------------------------------------------------------------ follows

    def follows(self, user_id: str) -> dict[str, FollowRow]:
        rows = self.all(
            FollowRow,
            "SELECT show_id, speed, auto_download, auto_download_since, created_at"
            " FROM podcast_follows WHERE user_id = ?",
            (user_id,),
        )
        return {row.show_id: row for row in rows}

    def followed_shows(self, user_id: str) -> list[ShowRow]:
        return self.all(
            ShowRow,
            f"{_SHOW} JOIN podcast_follows f ON f.show_id = s.id WHERE f.user_id = ?"
            " ORDER BY LOWER(s.title), s.id",
            (user_id,),
        )

    def follow(
        self, user_id: str, show_id: str, speed: float | None, auto: bool | None, now: str
    ) -> None:
        """Follows, or changes the settings given (None keeps the value)."""
        old = self.follows(user_id).get(show_id)
        new_speed = speed if speed is not None else (old.speed if old else 1.0)
        new_auto = auto if auto is not None else bool(old and old.auto_download)
        since = None
        if new_auto:
            since = old.auto_download_since if old and old.auto_download else now
        if old is None:
            self.run(
                "INSERT INTO podcast_follows (user_id, show_id, speed, auto_download,"
                " auto_download_since, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user_id, show_id, new_speed, to_db_bool(new_auto), since, now, now),
            )
        else:
            self.run(
                "UPDATE podcast_follows SET speed = ?, auto_download = ?,"
                " auto_download_since = ?, updated_at = ? WHERE user_id = ? AND show_id = ?",
                (new_speed, to_db_bool(new_auto), since, now, user_id, show_id),
            )

    def unfollow(self, user_id: str, show_id: str) -> None:
        self.run(
            "DELETE FROM podcast_follows WHERE user_id = ? AND show_id = ?", (user_id, show_id)
        )

    # ------------------------------------------------------------------ episodes

    def episode(self, ref: PodcastId) -> EpisodeRow | None:
        column = "e.yt_video_id" if ref.virtual else "e.id"
        return self.one(EpisodeRow, f"{_EPISODE} WHERE {column} = ?", (ref.value,))

    def episodes_by_video(self, video_ids: list[str]) -> dict[str, EpisodeRow]:
        found: dict[str, EpisodeRow] = {}
        for start in range(0, len(video_ids), 500):
            chunk = video_ids[start : start + 500]
            marks = ", ".join("?" for _ in chunk)
            for row in self.all(
                EpisodeRow,
                f"{_EPISODE} WHERE e.yt_video_id IN ({marks})",
                tuple(chunk),
            ):
                found[str(row.yt_video_id)] = row
        return found

    def episodes(self, show_id: str, offset: int, limit: int) -> list[EpisodeRow]:
        return self.all(
            EpisodeRow,
            f"{_EPISODE} WHERE e.show_id = ? ORDER BY e.list_seq DESC, e.id LIMIT ? OFFSET ?",
            (show_id, limit, offset),
        )

    def episode_count(self, show_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n FROM podcast_episodes WHERE show_id = ?", (show_id,)
        ).fetchone()
        return 0 if row is None else int(str(row["n"]))

    def newest(self, user_id: str, limit: int) -> list[EpisodeRow]:
        """Of the followed shows, newest first by publication time, else first seen."""
        return self.all(
            EpisodeRow,
            f"{_EPISODE} JOIN podcast_follows f ON f.show_id = e.show_id"
            " WHERE f.user_id = ?"
            " ORDER BY COALESCE(e.published_at, e.discovered_at) DESC, e.list_seq DESC, e.id"
            " LIMIT ?",
            (user_id, limit),
        )

    def sequence_bounds(self, show_id: str) -> tuple[int, int] | None:
        row = self.conn.execute(
            "SELECT MIN(list_seq) AS low, MAX(list_seq) AS high FROM podcast_episodes"
            " WHERE show_id = ?",
            (show_id,),
        ).fetchone()
        if row is None or row["low"] is None:
            return None
        return int(str(row["low"])), int(str(row["high"]))

    def add_episode(  # noqa: PLR0913 - one row
        self,
        *,
        episode_id: str,
        show_id: str,
        item: ShowEpisode,
        list_seq: int,
        info: EpisodeInfo | None,
        published_at: str | None,
        discovered_at: str,
        auto_from: str | None = None,
    ) -> None:
        duration = (info.duration_s if info else None) or item.duration_s
        self.run(
            "INSERT INTO podcast_episodes (id, show_id, yt_video_id, title, description,"
            " list_seq, published_at, duration_ms, yt_thumbnail_url, state, discovered_at,"
            " updated_at, auto_from) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'remote', ?, ?, ?)",
            (
                episode_id,
                show_id,
                item.video_id,
                item.title,
                item.description,
                list_seq,
                published_at,
                None if duration is None else duration * 1000,
                item.thumbnail.url if item.thumbnail else None,
                discovered_at,
                discovered_at,
                auto_from,
            ),
        )

    def update_episode(self, row: EpisodeRow, item: ShowEpisode, now: str) -> None:
        """What a page says now. A known duration is kept: a page is only precise to the minute."""
        description = item.description or row.description
        duration = row.duration_ms
        if duration is None and item.duration_s is not None:
            duration = item.duration_s * 1000
        thumb = row.yt_thumbnail_url or (item.thumbnail.url if item.thumbnail else None)
        if (item.title, description, duration, thumb) != (
            row.title,
            row.description,
            row.duration_ms,
            row.yt_thumbnail_url,
        ):
            self.run(
                "UPDATE podcast_episodes SET title = ?, description = ?, duration_ms = ?,"
                " yt_thumbnail_url = ?, updated_at = ? WHERE id = ?",
                (item.title, description, duration, thumb, now, row.id),
            )

    # ------------------------------------------------------------------ progress (read only)

    def progress(self, user_id: str, episode_ids: list[str]) -> Mapping[str, ProgressRow]:
        if not episode_ids:
            return {}
        marks = ", ".join("?" for _ in episode_ids)
        rows = self.all(
            ProgressRow,
            "SELECT episode_id, position_ms, played, keep_file, changed_at"  # noqa: S608  # nosec B608
            f" FROM podcast_progress WHERE user_id = ? AND episode_id IN ({marks})",
            (user_id, *episode_ids),
        )
        return {row.episode_id: row for row in rows}
