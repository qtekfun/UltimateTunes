# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Backup and restore of exactly the files a sync may change.

The backup folder holds `manifest.json` and a copy of each file under `files/`. The manifest is
written last, so a folder without one is an interrupted backup and is refused. It records, for each
file, its size and SHA-256, and the files of the managed set that the volume did not have
(`absent`), so that a restore can remove what a sync created. It also lists the music files that
existed, so that a restore can remove the ones a sync added (they are unreferenced by the old
library). `SysInfo` is read-only for us and is never copied.

The manifest carries a digest of itself. That catches damage and careless edits, not an attacker
who can recompute it; every path in it is checked against the managed set before it is used.
"""

import hashlib
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from ultimatetunes_ipod.safety import layout
from ultimatetunes_ipod.safety.errors import BackupError, InsufficientSpaceError, RestoreError
from ultimatetunes_ipod.safety.fs import TEMP_SUFFIX, FileSystem, RealFileSystem, temp_name
from ultimatetunes_ipod.safety.layout import StepKind

MANIFEST = "manifest.json"
FILES_DIR = "files"
FORMAT = 1
PRESENT = "present"
ABSENT = "absent"
_CHUNK = 1 << 20


@dataclass(frozen=True)
class Entry:
    path: str
    state: str  # PRESENT or ABSENT
    size: int = 0
    sha256: str = ""


@dataclass(frozen=True)
class Manifest:
    taken_at: datetime
    entries: tuple[Entry, ...]
    music: tuple[str, ...]


@dataclass(frozen=True)
class RestoreReport:
    restored: int
    removed: tuple[str, ...]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _local(root: Path, relative: str) -> Path:
    return root.joinpath(*PurePosixPath(relative).parts)


def _walk(volume_root: Path) -> Iterator[tuple[str, Path]]:
    control = volume_root / layout.CONTROL
    if control.is_dir():
        for path in sorted(control.rglob("*")):
            if path.is_file():
                yield path.relative_to(volume_root).as_posix(), path


def _digest(document: dict[str, Any]) -> str:
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _write_manifest(path: Path, manifest: Manifest) -> None:
    document: dict[str, Any] = {
        "format": FORMAT,
        "taken_at": manifest.taken_at.isoformat(),
        "files": [
            {"path": e.path, "state": e.state, "size": e.size, "sha256": e.sha256}
            for e in manifest.entries
        ],
        "music": list(manifest.music),
    }
    document["digest"] = _digest(document)
    temporary = path.with_name(path.name + TEMP_SUFFIX)
    fs = RealFileSystem()
    fs.write_temp(temporary, json.dumps(document, indent=1).encode("utf-8"))
    fs.replace(temporary, path)


def _parse_entry(raw: dict[str, Any]) -> Entry:
    entry = Entry(str(raw["path"]), str(raw["state"]), raw["size"], str(raw["sha256"]))
    if not layout.is_safe(entry.path) or not layout.is_backed_up(entry.path):
        message = f"the manifest names a file outside the managed set: {entry.path!r}"
        raise BackupError(message)
    if entry.state == ABSENT:
        valid = entry.size == 0 and entry.sha256 == ""
    else:
        valid = (
            entry.state == PRESENT
            and isinstance(entry.size, int)
            and entry.size >= 0
            and len(entry.sha256) == 64  # noqa: PLR2004 - hex SHA-256
            and all(c in "0123456789abcdef" for c in entry.sha256)
        )
    if not valid:
        message = f"the manifest entry for {entry.path!r} is malformed"
        raise BackupError(message)
    return entry


def read_manifest(backup_dir: Path) -> Manifest:
    """Parse and check the manifest of a backup folder (its own digest, format and every path)."""
    try:
        document = json.loads((backup_dir / MANIFEST).read_text(encoding="utf-8"))
        claimed = document.pop("digest")
        if claimed != _digest(document) or document["format"] != FORMAT:
            message = "the manifest was altered or has an unknown format"
            raise BackupError(message)
        entries = tuple(_parse_entry(raw) for raw in document["files"])
        music = tuple(str(name) for name in document["music"])
        taken_at = datetime.fromisoformat(document["taken_at"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        message = f"the backup has no usable manifest ({error})"
        raise BackupError(message) from error
    if len({e.path for e in entries}) != len(entries) or not all(
        layout.is_safe(name) and layout.classify(name) is StepKind.COPY_MUSIC for name in music
    ):
        message = "the manifest repeats a file or lists a bad music path"
        raise BackupError(message)
    return Manifest(taken_at, entries, music)


def verify_backup(backup_dir: Path) -> Manifest:
    """Check the manifest and that every saved file has the recorded size and SHA-256."""
    manifest = read_manifest(backup_dir)
    for entry in manifest.entries:
        if entry.state != PRESENT:
            continue
        saved = _local(backup_dir / FILES_DIR, entry.path)
        if (
            not saved.is_file()
            or saved.stat().st_size != entry.size
            or _sha256(saved) != entry.sha256
        ):
            message = f"the saved copy of {entry.path!r} is missing or does not match the manifest"
            raise BackupError(message)
    return manifest


def backup(volume_root: Path, dest_dir: Path, clock: Callable[[], datetime]) -> Manifest:
    """Copy the files a sync may change into `dest_dir` (new or empty) and write the manifest."""
    if dest_dir.exists() and (not dest_dir.is_dir() or any(dest_dir.iterdir())):
        message = "the backup folder must not exist or must be empty"
        raise BackupError(message)
    taken_at = clock()
    entries: list[Entry] = []
    music: list[str] = []
    fs = RealFileSystem()
    for relative, path in _walk(volume_root):
        if layout.classify(relative) is StepKind.COPY_MUSIC:
            music.append(relative)
        elif layout.is_backed_up(relative):
            saved = _local(dest_dir / FILES_DIR, relative)
            fs.makedirs(saved.parent)
            fs.write_temp(saved, path)
            entries.append(Entry(relative, PRESENT, saved.stat().st_size, _sha256(saved)))
    known = {e.path for e in entries}
    entries += [Entry(name, ABSENT) for name in layout.ABSENT_CANDIDATES if name not in known]
    manifest = Manifest(taken_at, tuple(sorted(entries, key=lambda e: e.path)), tuple(music))
    fs.makedirs(dest_dir)
    _write_manifest(dest_dir / MANIFEST, manifest)
    verify_backup(dest_dir)
    return manifest


def _rank(entry: Entry) -> tuple[int, str]:
    kind = layout.classify(entry.path)
    return (kind.value if kind else StepKind.WRITE_CBK.value, entry.path)


def restore(
    backup_dir: Path,
    volume_root: Path,
    fs: FileSystem | None = None,
    *,
    prune_music: bool = True,
) -> RestoreReport:
    """Put the volume back as the backup says. Safe to run again after an interruption.

    The backup is verified first. Each file is written to a temporary name and renamed over the
    original (`iTunesCDB` last), then files the backup did not have are removed (new library files,
    leftover temporary files and, unless `prune_music`is false, music files added since), and
    finally every hash is checked on the volume.
    """
    fs = fs or RealFileSystem()
    manifest = verify_backup(backup_dir)
    present = sorted((e for e in manifest.entries if e.state == PRESENT), key=_rank)
    largest = max((e.size for e in present), default=0)
    free = fs.free_bytes(volume_root)
    if free < largest:
        raise InsufficientSpaceError(largest, free)
    try:
        for entry in present:
            dest = _local(volume_root, entry.path)
            temp = temp_name(dest)
            fs.makedirs(dest.parent)
            try:
                fs.write_temp(temp, _local(backup_dir / FILES_DIR, entry.path))
                fs.replace(temp, dest)
            except OSError:
                fs.remove(temp)
                raise
        removed = _prune(manifest, volume_root, fs, prune_music=prune_music)
    except OSError as error:
        message = f"the restore stopped ({error.strerror or error}); run it again"
        raise RestoreError(message) from error
    for entry in manifest.entries:
        target = _local(volume_root, entry.path)
        ok = (
            not target.exists()
            if entry.state == ABSENT
            else target.is_file() and _sha256(target) == entry.sha256
        )
        if not ok:
            message = f"after the restore, {entry.path!r} is not as the backup says"
            raise RestoreError(message)
    return RestoreReport(len(present), tuple(removed))


def _prune(
    manifest: Manifest, volume_root: Path, fs: FileSystem, *, prune_music: bool
) -> list[str]:
    keep = {e.path for e in manifest.entries if e.state == PRESENT}
    music = set(manifest.music)
    removed: list[str] = []
    for relative, path in _walk(volume_root):
        if relative.endswith(TEMP_SUFFIX):
            extra = True
        elif layout.classify(relative) is StepKind.COPY_MUSIC:
            extra = prune_music and relative not in music
        else:
            extra = layout.is_backed_up(relative) and relative not in keep
        if extra:
            fs.remove(path)
            removed.append(relative)
    return removed
