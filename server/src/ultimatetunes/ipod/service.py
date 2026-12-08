# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Devices, manifest and reports of the iPod sync (PLAN T62). Everything is per user: a device
that is not the caller's does not exist for them. Synchronous; the routes call it in a worker
thread. The device key is stored and compared, never logged or returned."""

import hashlib
import json
from dataclasses import dataclass

from ultimatetunes.core.clock import Clock, format_ts
from ultimatetunes.core.services import Services
from ultimatetunes.errors import InvalidParameter, NotFound
from ultimatetunes.ids import cover_id, new_id
from ultimatetunes.ipod.derived import FORMAT, DerivedCopies, DerivedStatus
from ultimatetunes.ipod.repository import DeviceRow, IpodRepository, SourceRow, TrackRow

MAX_DEVICES = 20
STARRED = "starred"
LIBRARY = "library"
# A copy is AAC at 256 kbit/s: 32 bytes for every millisecond, cover aside.
COPY_BYTES_PER_MS = 32
Obj = dict[str, object]


@dataclass(frozen=True)
class Registration:
    name: str
    model: str
    device_key: str


@dataclass(frozen=True)
class Play:
    """A play count read from the device, merged into the user's stats by `IpodService.report`."""

    track_id: str
    count: int
    last_played_at: str | None


@dataclass(frozen=True)
class Report:
    started_at: str
    finished_at: str
    status: str
    added: int
    removed: int
    errors: tuple[str, ...]
    plays: tuple[Play, ...]


@dataclass(frozen=True)
class Manifest:
    etag: str
    body: Obj


def _device_json(repo: IpodRepository, row: DeviceRow) -> Obj:
    last = repo.last_sync(row.id)
    return {
        "id": row.id,
        "name": row.name,
        "model": row.model,
        "sources": [{"kind": s.kind, "id": s.source_id} for s in repo.sources(row.id)],
        "maxBytes": row.max_bytes,
        "lastSync": None
        if last is None
        else {"at": last.at, "status": last.status, "added": last.added, "removed": last.removed},
        "createdAt": row.created_at,
    }


def _own(repo: IpodRepository, user_id: str, device_id: str) -> DeviceRow:
    row = repo.device(user_id, device_id)
    if row is None:
        raise NotFound("Device not found")
    return row


class IpodService:
    def __init__(self, svc: Services, copies: DerivedCopies) -> None:
        self._db = svc.db
        self._clock: Clock = svc.clock
        self._copies = copies

    # ---------------------------------------------------------------- devices

    def list_devices(self, user_id: str) -> list[Obj]:
        with self._db.read() as conn:
            repo = IpodRepository(conn)
            return [_device_json(repo, row) for row in repo.devices(user_id)]

    def register(self, user_id: str, body: Registration) -> tuple[Obj, bool]:
        """The device and whether it is new. Registering the same key again changes nothing."""
        now = format_ts(self._clock.now())
        with self._db.transaction() as conn:
            repo = IpodRepository(conn)
            found = repo.device_by_key(user_id, body.device_key)
            if found is not None:
                return _device_json(repo, found), False
            if repo.count_devices(user_id) >= MAX_DEVICES:
                raise InvalidParameter(f"At most {MAX_DEVICES} iPods per user")
            device_id = new_id(self._clock)
            repo.insert_device(
                device_id=device_id,
                user_id=user_id,
                name=body.name,
                model=body.model,
                device_key=body.device_key,
                now=now,
            )
            created = _own(repo, user_id, device_id)
            return _device_json(repo, created), True

    def update(
        self,
        user_id: str,
        device_id: str,
        name: str,
        sources: list[SourceRow],
        max_bytes: int | None,
    ) -> Obj:
        now = format_ts(self._clock.now())
        with self._db.transaction() as conn:
            repo = IpodRepository(conn)
            _own(repo, user_id, device_id)
            for source in sources:
                self._check_source(repo, user_id, source)
            repo.update_device(device_id, name, max_bytes, now)
            repo.replace_sources(device_id, sources)
            return _device_json(repo, _own(repo, user_id, device_id))

    @staticmethod
    def _check_source(repo: IpodRepository, user_id: str, source: SourceRow) -> None:
        if source.kind == "starred":
            ok = source.source_id == STARRED
        elif source.kind == "library":
            ok = source.source_id == LIBRARY
        elif source.kind == "track":
            ok = bool(repo.song(source.source_id))
        elif source.kind == "playlist":
            ok = repo.playlist_visible(user_id, source.source_id)
        else:
            ok = repo.album_exists(source.source_id)
        if not ok:
            raise InvalidParameter(f"Invalid source: {source.kind}")

    def delete(self, user_id: str, device_id: str) -> None:
        with self._db.transaction() as conn:
            repo = IpodRepository(conn)
            _own(repo, user_id, device_id)
            repo.delete_device(device_id)

    def songs(self) -> list[TrackRow]:
        """Every song that can be picked for an iPod."""
        with self._db.read() as conn:
            return IpodRepository(conn).library_tracks()

    def chosen(self, user_id: str, device_id: str) -> tuple[int, int]:
        """How many songs the saved choice of a device amounts to, and their copies' rough size."""
        with self._db.read() as conn:
            repo = IpodRepository(conn)
            _own(repo, user_id, device_id)
            tracks = self._resolve(repo, user_id, repo.sources(device_id))
        return len(tracks), sum(t.duration_ms or 0 for t in tracks) * COPY_BYTES_PER_MS

    # --------------------------------------------------------------- manifest

    def manifest(self, user_id: str, device_id: str) -> Manifest:
        """What the device should hold now. Asking starts the derived copy of every track whose
        copy is not there yet."""
        with self._db.read() as conn:
            repo = IpodRepository(conn)
            device = _own(repo, user_id, device_id)
            tracks = self._resolve(repo, user_id, repo.sources(device_id))
        rows: list[Obj] = []
        total = 0
        for track in tracks:
            status = self._copies.status(track.id)
            if status.state == "ready":
                size = status.size_bytes or 0
                if device.max_bytes is not None and total + size > device.max_bytes:
                    break  # the cap: nothing after this track is added
                total += size
            elif status.state == "pending":
                self._copies.request(track.id)
            rows.append(_track_json(track, status))
        etag = _etag(rows, total)
        body: Obj = {
            "deviceId": device_id,
            "generatedAt": format_ts(self._clock.now()),
            "etag": etag,
            "totalBytes": total,
            "tracks": rows,
        }
        return Manifest(etag, body)

    @staticmethod
    def _resolve(repo: IpodRepository, user_id: str, sources: list[SourceRow]) -> list[TrackRow]:
        """The tracks of the sources in order, each once, only what is ready in the library.
        A source that vanished or is no longer visible to the caller adds nothing."""
        seen: set[str] = set()
        out: list[TrackRow] = []
        for source in sources:
            if source.kind == "starred":
                found = repo.starred_tracks(user_id)
            elif source.kind == "library":
                found = repo.library_tracks()
            elif source.kind == "track":
                found = repo.song(source.source_id)
            elif source.kind == "playlist":
                visible = repo.playlist_visible(user_id, source.source_id)
                found = repo.playlist_tracks(source.source_id) if visible else []
            else:
                found = repo.album_tracks(source.source_id)
            for track in found:
                if track.id not in seen:
                    seen.add(track.id)
                    out.append(track)
        return out

    # ---------------------------------------------------------------- reports

    def report(self, user_id: str, device_id: str, report: Report) -> None:
        now = format_ts(self._clock.now())
        with self._db.transaction() as conn:
            repo = IpodRepository(conn)
            _own(repo, user_id, device_id)
            repo.insert_report(
                report_id=new_id(self._clock),
                device_id=device_id,
                started_at=report.started_at,
                finished_at=report.finished_at,
                status=report.status,
                added=report.added,
                removed=report.removed,
                errors_json=json.dumps(list(report.errors)),
                now=now,
            )
            for play in report.plays:
                # A device clock can be wrong: never later than now. No time, it was just now.
                played_at = min(play.last_played_at or now, now)
                repo.merge_plays(
                    user_id=user_id,
                    track_id=play.track_id,
                    count=play.count,
                    played_at=played_at,
                    client=f"ipod:{device_id}"[:64],
                    history_id=new_id(self._clock),
                )


def _track_json(track: TrackRow, status: DerivedStatus) -> Obj:
    derived: Obj = {"state": status.state}
    if status.bitrate_kbps is not None:
        derived["bitrateKbps"] = status.bitrate_kbps
    if status.state == "ready":
        derived |= {"format": FORMAT, "sizeBytes": status.size_bytes, "sha256": status.sha256}
    optional: Obj = {
        "albumArtist": track.album_artist,
        "genre": track.genre,
        "trackNumber": track.track_number,
        "discNumber": track.disc_number,
        "year": track.year,
        "coverArt": cover_id("album", track.album_id) if track.album_id else None,
    }
    return {
        "id": track.id,
        "title": track.title,
        "artist": track.artist_name,
        "album": track.album_name or "",
        **{k: v for k, v in optional.items() if v is not None},
        "durationMs": track.duration_ms or 0,
        "derived": derived,
    }


def _etag(rows: list[Obj], total: int) -> str:
    """Of the content (tracks, tags and the state of their copies), not of the time."""
    digest = hashlib.sha256(
        json.dumps([rows, total], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f'"m-{digest[:16]}"'
