# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Play counts back from the device (T65).

The iPod keeps what was played since the last sync in `iPod_Control/iTunes/Play Counts`: a header
`mhdp` (header length at 4, entry length at 8, number of entries at 12) and one entry per track,
in the order of the track list of the library the device had. An entry starts with the play count
and the time of the last play (seconds since 1904-01-01 UTC); the rest (bookmark, rating, skips)
is not used. The entries line up with the tracks only while the file and the library are the same
size, so a file that does not match is left alone and nothing is reported from it.

Plays of tracks that are not ours are never reported, and a track that this sync removes, or
whose copy changed, is not in the manifest any more, so its plays cannot be named and are lost.

Counts not yet delivered live in `pending-plays.json` in the state folder, so a failed report
loses nothing; the next report carries the sum.
"""

import json
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ultimatetunes_ipod.itunes.entries import Track
from ultimatetunes_ipod.sync import identity
from ultimatetunes_ipod.sync.server import ManifestTrack

FILE = "Play Counts"
PENDING = "pending-plays.json"
MAX_REPORTED = 5000
MAX_COUNT = 100_000  # the server refuses more per entry (contracts/openapi/ut-v1.yaml)
_MAGIC = b"mhdp"
_MIN_HEADER = 0x10
_MIN_ENTRY = 8
_EPOCH = datetime(1904, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Play:
    count: int
    last: int  # seconds since 1904-01-01 UTC; 0 for never


def parse(raw: bytes) -> list[Play] | None:
    """The entries of a `Play Counts` file, or None when it is not one we can read."""
    if len(raw) < _MIN_HEADER or raw[:4] != _MAGIC:
        return None
    header, size, count = struct.unpack_from("<III", raw, 4)
    if header < _MIN_HEADER or size < _MIN_ENTRY or len(raw) != header + size * count:
        return None
    return [Play(*struct.unpack_from("<II", raw, header + i * size)) for i in range(count)]


def collect(
    raw: bytes | None, tracks: tuple[Track, ...], wanted: Iterable[ManifestTrack]
) -> dict[str, Play]:
    """Plays since the last sync, by server track id, for the tracks we put on the device."""
    entries = None if raw is None else parse(raw)
    if entries is None or len(entries) != len(tracks):
        return {}
    ids = {
        identity.owned_dbid(item.id, item.copy_sha256): item.id
        for item in wanted
        if item.copy_sha256 is not None
    }
    found: dict[str, Play] = {}
    for track, play in zip(tracks, entries, strict=True):
        server_id = ids.get(track.dbid)
        if server_id is not None and play.count > 0:
            found[server_id] = play
    return found


def merge(old: dict[str, Play], new: dict[str, Play]) -> dict[str, Play]:
    out = dict(old)
    for key, play in new.items():
        before = out.get(key)
        out[key] = (
            play if before is None else Play(before.count + play.count, max(before.last, play.last))
        )
    return out


def load(path: Path) -> dict[str, Play]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): Play(int(v[0]), int(v[1])) for k, v in raw.items()}
    except (OSError, ValueError, TypeError, IndexError, AttributeError):
        return {}


def save(path: Path, plays: dict[str, Play]) -> None:
    if not plays:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: [p.count, p.last] for k, p in plays.items()}), encoding="utf-8")


def to_report(plays: dict[str, Play]) -> tuple[list[dict[str, object]], dict[str, Play]]:
    """The first `MAX_REPORTED` plays as report entries, and the rest for the next time."""
    keys = sorted(plays)
    out: list[dict[str, object]] = []
    for key in keys[:MAX_REPORTED]:
        play = plays[key]
        entry: dict[str, object] = {"trackId": key, "count": min(play.count, MAX_COUNT)}
        if play.last:
            when = _EPOCH + timedelta(seconds=play.last)
            entry["lastPlayedAt"] = when.strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(entry)
    return out, {k: plays[k] for k in keys[MAX_REPORTED:]}
