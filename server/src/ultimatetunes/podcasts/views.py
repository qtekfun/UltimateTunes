# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""What a caller sees of a show or an episode, built from a database row or a catalog record,
and its `/ut/v1` and OpenSubsonic forms.
"""

from dataclasses import dataclass

from ultimatetunes.podcasts.chapters import chapters
from ultimatetunes.podcasts.ids import EPISODE_COVER, SHOW_COVER
from ultimatetunes.podcasts.repository import FollowRow, ProgressRow, ShowRow

Obj = dict[str, object]

# OpenSubsonic episode status per state (SPEC §11, T41).
STATUS = {"remote": "new", "downloading": "downloading", "ready": "completed", "failed": "error"}
SUFFIXES = {"audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "opus", "audio/mpeg": "mp3"}


@dataclass(frozen=True)
class Download:
    progress: float = 0.0
    bytes_downloaded: int | None = None
    size_bytes: int | None = None
    streamable: bool = False
    error_code: str | None = None


@dataclass(frozen=True)
class ShowView:
    id: str
    source: str
    title: str
    author: str | None
    description: str | None
    cover_art: str
    follow: FollowRow | None = None
    refreshed_at: str | None = None
    playlist_id: str | None = None


@dataclass(frozen=True)
class EpisodeView:
    id: str
    show_id: str
    show_title: str
    title: str
    cover_art: str
    show_author: str | None = None
    description: str | None = None
    published_at: str | None = None
    duration_ms: int | None = None
    added_at: str | None = None
    state: str = "remote"
    size_bytes: int | None = None
    content_type: str | None = None
    progress: ProgressRow | None = None
    download: Download | None = None


def show_cover(show_id: str) -> str:
    return SHOW_COVER + show_id


def episode_cover(episode_id: str) -> str:
    return EPISODE_COVER + episode_id


def row_show(row: ShowRow, follow: FollowRow | None) -> ShowView:
    return ShowView(
        row.id,
        row.source,
        row.title,
        row.author,
        row.description,
        show_cover(row.id),
        follow,
        row.refreshed_at,
        row.yt_playlist_id,
    )


# ---------------------------------------------------------------------- /ut/v1


def show_item(show: ShowView) -> Obj:
    follow = show.follow
    return {
        "id": show.id,
        "source": show.source,
        "title": show.title,
        "author": show.author,
        "description": show.description,
        "coverArt": show.cover_art,
        "follow": None
        if follow is None
        else {
            "speed": follow.speed,
            "autoDownload": follow.auto_download,
            "followedAt": follow.created_at,
        },
        "refreshedAt": show.refreshed_at,
    }


def episode_item(episode: EpisodeView) -> Obj:
    progress = episode.progress
    return {
        "id": episode.id,
        "showId": episode.show_id,
        "showTitle": episode.show_title,
        "title": episode.title,
        "coverArt": episode.cover_art,
        "publishedAt": episode.published_at,
        "durationMs": episode.duration_ms,
        "addedAt": episode.added_at,
        "state": episode.state,
        "sizeBytes": episode.size_bytes,
        "progress": None
        if progress is None
        else {
            "episodeId": progress.episode_id,
            "positionMs": progress.position_ms,
            "played": progress.played,
            "keep": progress.keep_file,
            "changedAt": progress.changed_at,
        },
    }


def episode_detail(episode: EpisodeView) -> Obj:
    download = episode.download
    return {
        **episode_item(episode),
        "description": episode.description,
        "chapters": [
            {"startMs": c.start_ms, "title": c.title} for c in chapters(episode.description)
        ],
        "download": None
        if download is None
        else {
            "progress": download.progress,
            "bytesDownloaded": download.bytes_downloaded,
            "sizeBytes": download.size_bytes,
            "streamable": download.streamable,
            "error": None
            if download.error_code is None
            else {"code": download.error_code, "message": "The download failed"},
        },
    }


# ---------------------------------------------------------------------- OpenSubsonic


def _present(values: Obj) -> Obj:
    return {key: value for key, value in values.items() if value is not None}


def subsonic_episode(episode: EpisodeView) -> Obj:
    duration = None if episode.duration_ms is None else episode.duration_ms // 1000
    content_type = episode.content_type if episode.state == "ready" else None
    size = episode.size_bytes if episode.state == "ready" else None
    return _present(
        {
            "id": episode.id,
            "streamId": episode.id,
            "channelId": episode.show_id,
            "isDir": False,
            "title": episode.title,
            "album": episode.show_title,
            "artist": episode.show_author,
            "description": episode.description,
            "status": STATUS[episode.state],
            "type": "podcast",
            "isVideo": False,
            "coverArt": episode.cover_art,
            "created": episode.added_at,
            "publishDate": episode.published_at,
            "duration": duration,
            "size": size,
            "contentType": content_type,
            "suffix": SUFFIXES.get(content_type or ""),
            # kbit/s: bits per millisecond.
            "bitRate": round(size * 8 / episode.duration_ms)
            if size and episode.duration_ms
            else None,
        }
    )


def subsonic_channel(show: ShowView, episodes: list[EpisodeView] | None) -> Obj:
    return _present(
        {
            "id": show.id,
            "url": f"https://music.youtube.com/playlist?list={show.playlist_id}",
            "title": show.title,
            "description": show.description,
            "coverArt": show.cover_art,
            "status": "completed" if show.refreshed_at else "new",
            "episode": None if episodes is None else [subsonic_episode(e) for e in episodes],
        }
    )
