# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sync as the web page runs it (the same code in the browser, through Pyodide).

The page cannot hand the engine the iPod itself, so it works on a **shadow** of it in memory:
the library files are copies, every music file is there by name only, and a new track's file is
a placeholder holding its id. The engine runs on the shadow exactly as it does on a device,
including its checks, and what changed is the list of things the page then does for real:
write these music files (downloaded straight to the iPod), then these library files in this
order, then delete these. Nothing here touches the network or the real device.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ultimatetunes_ipod.errors import IpodError
from ultimatetunes_ipod.itunes.artwork_writer import NANO6, NANO7, RawImage
from ultimatetunes_ipod.safety import layout
from ultimatetunes_ipod.safety.fs import RealFileSystem
from ultimatetunes_ipod.safety.identify import identify
from ultimatetunes_ipod.sync import engine, identity
from ultimatetunes_ipod.sync.server import Manifest, parse_manifest

_NAMES = {"NANO_6": "nano6", "NANO_7": "nano7"}
_PLENTY = 1 << 50  # the shadow's free space; the page finds out about the real one by writing

# The cover of a track, by its server id, ready to be written (or None: it has none).
Covers = Callable[[str], RawImage | None]


@dataclass(frozen=True)
class Shadow:
    """The shadow volume, a private folder for the engine, and the user's choices."""

    volume: Path
    state: Path
    replace_all: bool = False
    allow_shrink: bool = False


def device(volume: Path) -> dict[str, str]:
    """Which iPod this is, as the server wants it: never the serial number itself."""
    info = identify(volume)
    return {
        "model": _NAMES[info.model.name],
        "capacity": info.capacity,
        "deviceKey": identity.device_key(info.guid),
    }


def thumbnail_sizes(model: str) -> list[int]:
    """The sides of the square thumbnails that model keeps, the largest first."""
    formats = {"nano6": NANO6, "nano7": NANO7}[model].formats
    return sorted({fmt.width for fmt in formats}, reverse=True)


class _Recording(RealFileSystem):
    """The order the engine writes in, which the page must keep."""

    def __init__(self) -> None:
        self.written: list[Path] = []

    def replace(self, temp: Path, dest: Path) -> None:
        super().replace(temp, dest)
        self.written.append(dest)

    def free_bytes(self, path: Path) -> int:
        return _PLENTY


class _Offline:
    """The engine's server, answered from what the page already fetched."""

    def __init__(self, manifest: Manifest) -> None:
        self._manifest = manifest
        self.sent: dict[str, object] | None = None

    def register(self, name: str, model: str, device_key: str) -> str:
        return self._manifest.device_id

    def manifest(self, device_id: str) -> Manifest:
        return self._manifest

    def download(self, track_id: str, dest: Path, size: int, sha256: str) -> None:
        dest.write_bytes(track_id.encode())

    def report(self, device_id: str, report: dict[str, object]) -> None:
        self.sent = report


def _run(
    shadow: Shadow,
    manifest: Manifest,
    covers: Covers,
    fs: _Recording | None = None,
    progress: engine.Progress | None = None,
) -> tuple[engine.Outcome, _Offline]:
    """The engine on the shadow: a dry run without `fs`, the real thing with it."""
    options = engine.Options(
        volume=shadow.volume,
        state_dir=shadow.state,
        apply=fs is not None,
        replace_all=shadow.replace_all,
        allow_shrink=shadow.allow_shrink,
        fs=fs,
    )
    if progress is not None:
        options = replace(options, progress=progress)
    remote = _Offline(manifest)

    def cover_of(path: Path) -> RawImage | None:
        return covers(path.read_text(encoding="utf-8"))

    return engine.run(options, remote, cover_of), remote


def plan(shadow: Shadow, manifest_json: str) -> dict[str, Any]:
    """The dry run: what would change, and nothing changes."""
    manifest = parse_manifest(json.loads(manifest_json), "")
    outcome, _ = _run(shadow, manifest, lambda _: None)
    failed = sum(1 for track in manifest.tracks if track.copy_failed)
    return {
        "add": outcome.added,
        "remove": outcome.removed,
        "keep": outcome.kept,
        # Pending copies are worth waiting for (and block --replace-all); failed ones are not.
        "waiting": outcome.skipped - failed,
        "failed": failed,
        "lines": outcome.plan,
        "adding": list(outcome.adding),
    }


def _files(volume: Path, folder: str) -> dict[str, str]:
    """Every file under `folder`, by its path on the volume, with its hash."""
    root = volume / folder
    return {
        path.relative_to(volume).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def build(
    shadow: Shadow, manifest_json: str, covers: Covers, progress: engine.Progress | None = None
) -> dict[str, Any]:
    """Run the sync on the shadow and say what the page has to do on the iPod."""
    manifest = parse_manifest(json.loads(manifest_json), "")
    before = _files(shadow.volume, layout.CONTROL)
    recording = _Recording()
    outcome, remote = _run(shadow, manifest, covers, recording, progress)
    if outcome.status == "failed":
        raise IpodError("; ".join(outcome.errors))
    after = _files(shadow.volume, layout.CONTROL)

    wanted = {t.id: t for t in manifest.tracks}
    music_root = layout.MUSIC + "/"
    music, library = [], []
    for dest in recording.written:
        name = dest.relative_to(shadow.volume).as_posix()
        if name.startswith(music_root):
            track = wanted[dest.read_text(encoding="utf-8")]
            music.append(
                {
                    "path": name,
                    "trackId": track.id,
                    "size": track.size_bytes,
                    "sha256": track.copy_sha256,
                }
            )
        elif before.get(name) != after[name]:
            library.append(name)
    # Anything else the engine changed (the consumed play counts), after what it wrote in order.
    library += [
        name
        for name, digest in after.items()
        if before.get(name) != digest and name not in library and not name.startswith(music_root)
    ]
    return {
        "music": music,
        "library": library,
        "delete": [name for name in before if name not in after],
        "added": outcome.added,
        "removed": outcome.removed,
        "report": remote.sent,
    }
