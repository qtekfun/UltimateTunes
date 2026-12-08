# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Devices, their sources and reports, the manifest's tracks and the derived copies in the
database (migration 0705). Portable SQL only. The device key is only ever a lookup value here:
no query selects it."""

from collections.abc import Sequence
from dataclasses import dataclass

from ultimatetunes.db.repository import Repository


@dataclass(frozen=True)
class DeviceRow:
    id: str
    name: str
    model: str
    max_bytes: int | None
    created_at: str


@dataclass(frozen=True)
class SourceRow:
    kind: str
    source_id: str


@dataclass(frozen=True)
class LastSyncRow:
    at: str
    status: str
    added: int
    removed: int


@dataclass(frozen=True)
class TrackRow:
    id: str
    title: str
    artist_name: str
    album_name: str | None
    album_artist: str | None
    genre: str | None
    track_number: int | None
    disc_number: int | None
    year: int | None
    duration_ms: int | None
    album_id: str | None


@dataclass(frozen=True)
class DerivedRow:
    state: str
    bitrate_kbps: int
    path: str | None
    size_bytes: int | None
    sha256: str | None


_DEVICE = "SELECT id, name, model, max_bytes, created_at FROM ipod_devices"
_TRACK = (
    "SELECT t.id, t.title, t.artist_name, t.album_name, ar.name AS album_artist, t.genre,"
    " t.track_number, t.disc_number, t.year, t.duration_ms, t.album_id"
    " FROM tracks t LEFT JOIN albums al ON al.id = t.album_id"
    " LEFT JOIN artists ar ON ar.id = al.artist_id"
)
_READY = " t.status = 'ready' AND t.path IS NOT NULL"
_DERIVED = (
    "SELECT state, bitrate_kbps, path, size_bytes, sha256 FROM ipod_derived"
    " WHERE track_id = ? ORDER BY created_at DESC, source_sha256"
)


class IpodRepository(Repository):
    # ---------------------------------------------------------------- devices

    def devices(self, user_id: str) -> list[DeviceRow]:
        return self.all(
            DeviceRow, f"{_DEVICE} WHERE user_id = ? ORDER BY created_at, id", (user_id,)
        )

    def device(self, user_id: str, device_id: str) -> DeviceRow | None:
        """The caller's own device; another user's is simply not found."""
        return self.one(DeviceRow, f"{_DEVICE} WHERE user_id = ? AND id = ?", (user_id, device_id))

    def device_by_key(self, user_id: str, device_key: str) -> DeviceRow | None:
        return self.one(
            DeviceRow, f"{_DEVICE} WHERE user_id = ? AND device_key = ?", (user_id, device_key)
        )

    def count_devices(self, user_id: str) -> int:
        count = self.conn.execute(
            "SELECT COUNT(*) FROM ipod_devices WHERE user_id = ?", (user_id,)
        ).scalar()
        return int(str(count))

    def insert_device(  # noqa: PLR0913 - one row
        self, *, device_id: str, user_id: str, name: str, model: str, device_key: str, now: str
    ) -> None:
        self.run(
            "INSERT INTO ipod_devices (id, user_id, name, model, device_key, max_bytes,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, NULL, ?, ?)",
            (device_id, user_id, name, model, device_key, now, now),
        )

    def update_device(self, device_id: str, name: str, max_bytes: int | None, now: str) -> None:
        self.run(
            "UPDATE ipod_devices SET name = ?, max_bytes = ?, updated_at = ? WHERE id = ?",
            (name, max_bytes, now, device_id),
        )

    def delete_device(self, device_id: str) -> None:
        """The device with its sources and reports (also what the cascade would remove)."""
        self.run("DELETE FROM ipod_sync_reports WHERE device_id = ?", (device_id,))
        self.run("DELETE FROM ipod_device_sources WHERE device_id = ?", (device_id,))
        self.run("DELETE FROM ipod_devices WHERE id = ?", (device_id,))

    # ---------------------------------------------------------------- sources

    def sources(self, device_id: str) -> list[SourceRow]:
        return self.all(
            SourceRow,
            "SELECT kind, source_id FROM ipod_device_sources WHERE device_id = ? ORDER BY position",
            (device_id,),
        )

    def replace_sources(self, device_id: str, sources: Sequence[SourceRow]) -> None:
        self.run("DELETE FROM ipod_device_sources WHERE device_id = ?", (device_id,))
        for position, source in enumerate(sources):
            self.run(
                "INSERT INTO ipod_device_sources (device_id, position, kind, source_id)"
                " VALUES (?, ?, ?, ?)",
                (device_id, position, source.kind, source.source_id),
            )

    def playlist_visible(self, user_id: str, playlist_id: str) -> bool:
        found = self.conn.execute(
            "SELECT 1 FROM playlists WHERE id = ? AND (owner_id = ? OR is_public = 1)",
            (playlist_id, user_id),
        ).scalar()
        return found is not None

    def album_exists(self, album_id: str) -> bool:
        return (
            self.conn.execute("SELECT 1 FROM albums WHERE id = ?", (album_id,)).scalar() is not None
        )

    # ---------------------------------------------------------------- reports

    def last_sync(self, device_id: str) -> LastSyncRow | None:
        return self.one(
            LastSyncRow,
            "SELECT finished_at AS at, status, added, removed FROM ipod_sync_reports"
            " WHERE device_id = ? ORDER BY reported_at DESC, id DESC LIMIT 1",
            (device_id,),
        )

    def merge_plays(  # noqa: PLR0913 - one play
        self,
        *,
        user_id: str,
        track_id: str,
        count: int,
        played_at: str,
        client: str,
        history_id: str,
    ) -> bool:
        """Add `count` plays of a track last heard at `played_at`, like a played scrobble does
        (`play_history` row, `user_track_stats`). False when the track is not in the library or
        this exact play was already merged (a replayed report), so nothing counts twice."""
        known = self.conn.execute("SELECT 1 FROM tracks WHERE id = ?", (track_id,)).fetchone()
        seen = self.conn.execute(
            "SELECT 1 FROM play_history WHERE user_id = ? AND track_id = ? AND played_at = ?"
            " AND client = ?",
            (user_id, track_id, played_at, client),
        ).fetchone()
        if known is None or seen is not None:
            return False
        self.run(
            "INSERT INTO play_history (id, user_id, track_id, played_at, submission, client)"
            " VALUES (?, ?, ?, ?, 1, ?)",
            (history_id, user_id, track_id, played_at, client),
        )
        self.run(
            "INSERT INTO user_track_stats (user_id, track_id, play_count, last_played_at)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (user_id, track_id) DO UPDATE SET"
            " play_count = user_track_stats.play_count + excluded.play_count,"
            " last_played_at = CASE WHEN user_track_stats.last_played_at IS NULL"
            " OR user_track_stats.last_played_at < excluded.last_played_at"
            " THEN excluded.last_played_at ELSE user_track_stats.last_played_at END",
            (user_id, track_id, count, played_at),
        )
        return True

    def insert_report(  # noqa: PLR0913 - one row
        self,
        *,
        report_id: str,
        device_id: str,
        started_at: str,
        finished_at: str,
        status: str,
        added: int,
        removed: int,
        errors_json: str,
        now: str,
    ) -> None:
        self.run(
            "INSERT INTO ipod_sync_reports (id, device_id, started_at, finished_at, status,"
            " added, removed, errors, reported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                report_id,
                device_id,
                started_at,
                finished_at,
                status,
                added,
                removed,
                errors_json,
                now,
            ),
        )

    # ----------------------------------------------------------------- tracks

    def playlist_tracks(self, playlist_id: str) -> list[TrackRow]:
        return self.all(
            TrackRow,
            f"{_TRACK} JOIN playlist_tracks pt ON pt.track_id = t.id"
            f" WHERE pt.playlist_id = ? AND{_READY} ORDER BY pt.position",
            (playlist_id,),
        )

    def album_tracks(self, album_id: str) -> list[TrackRow]:
        return self.all(
            TrackRow,
            f"{_TRACK} WHERE t.album_id = ? AND{_READY}"
            " ORDER BY COALESCE(t.disc_number, 0), COALESCE(t.track_number, 0), t.title, t.id",
            (album_id,),
        )

    def song(self, track_id: str) -> list[TrackRow]:
        """One song picked by hand, empty when it is not in the library."""
        return self.all(TrackRow, f"{_TRACK} WHERE t.id = ? AND{_READY}", (track_id,))

    def library_tracks(self) -> list[TrackRow]:
        """Every song, by artist and album (so a size cap keeps whole albums)."""
        return self.all(
            TrackRow,
            f"{_TRACK} WHERE{_READY}"
            " ORDER BY LOWER(COALESCE(ar.name, t.artist_name)),"
            " LOWER(COALESCE(t.album_name, '')), COALESCE(t.disc_number, 0),"
            " COALESCE(t.track_number, 0), t.title, t.id",
        )

    def starred_tracks(self, user_id: str) -> list[TrackRow]:
        """The caller's favourites, the newest first (so a size cap keeps the latest)."""
        return self.all(
            TrackRow,
            f"{_TRACK} JOIN starred_tracks st ON st.track_id = t.id"
            f" WHERE st.user_id = ? AND{_READY} ORDER BY st.starred_at DESC, t.id",
            (user_id,),
        )

    def track_in_sources(self, user_id: str, track_id: str) -> bool:
        """Is the track in what one of the caller's devices keeps (the manifest's rule)?"""
        found = self.conn.execute(
            "SELECT 1 FROM ipod_device_sources s JOIN ipod_devices d ON d.id = s.device_id"
            " WHERE d.user_id = ? AND ("
            " (s.kind = 'playlist' AND EXISTS (SELECT 1 FROM playlist_tracks pt"
            "   JOIN playlists p ON p.id = pt.playlist_id"
            "   WHERE pt.playlist_id = s.source_id AND pt.track_id = ?"
            "   AND (p.owner_id = d.user_id OR p.is_public = 1)))"
            " OR (s.kind = 'album' AND EXISTS (SELECT 1 FROM tracks t"
            "   WHERE t.id = ? AND t.album_id = s.source_id))"
            " OR (s.kind = 'starred' AND EXISTS (SELECT 1 FROM starred_tracks st"
            "   WHERE st.user_id = d.user_id AND st.track_id = ?))"
            " OR (s.kind = 'library' AND EXISTS (SELECT 1 FROM tracks t"
            "   WHERE t.id = ? AND t.status = 'ready'))"
            " OR (s.kind = 'track' AND s.source_id = ?)"
            ") LIMIT 1",
            (user_id, track_id, track_id, track_id, track_id, track_id),
        ).scalar()
        return found is not None

    # ---------------------------------------------------------------- derived

    def derived_rows(self, track_id: str) -> list[DerivedRow]:
        """The copies of a track, newest first."""
        return self.all(DerivedRow, _DERIVED, (track_id,))

    def insert_pending(
        self, track_id: str, source_sha256: str, fmt: str, bitrate_kbps: int, now: str
    ) -> None:
        self.run(
            "INSERT INTO ipod_derived (track_id, source_sha256, state, format, bitrate_kbps,"
            " created_at, last_used_at) VALUES (?, ?, 'pending', ?, ?, ?, ?)",
            (track_id, source_sha256, fmt, bitrate_kbps, now, now),
        )

    def ready_path(self, track_id: str) -> str | None:
        """Path (relative to the derived root) of the newest ready copy."""
        for row in self.derived_rows(track_id):
            if row.state == "ready" and row.path:
                return row.path
        return None

    def touch(self, track_id: str, path: str, now: str) -> None:
        self.run(
            "UPDATE ipod_derived SET last_used_at = ? WHERE track_id = ? AND path = ?",
            (now, track_id, path),
        )
