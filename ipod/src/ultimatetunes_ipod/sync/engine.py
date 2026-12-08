# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""One sync: the server's manifest against the device, then (with `apply`) the writes.

Order, and why:
1. Identify the device before anything else (a volume that is not a supported nano is refused
   before a single file is copied).
2. Compare. Nothing is written for a dry run.
3. Take the lock and a verified backup, then download every new copy to a work folder (a copy
   that does not match its hash is never used).
4. Build the whole result in memory (tracks, SQLite set, signatures, artwork) and only then
   write it in the safe order of `safety.plan` (`iTunesCDB` last).
5. Read the device back. If it does not verify, restore the backup.
"""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Protocol

from ultimatetunes_ipod.errors import IpodError
from ultimatetunes_ipod.itunes import artwork_writer as artwork
from ultimatetunes_ipod.itunes import cdb_writer, container, entries, sqlite_set, sqlite_writer
from ultimatetunes_ipod.itunes.container import SignatureStatus
from ultimatetunes_ipod.safety import backup, layout, restore
from ultimatetunes_ipod.safety.errors import Unsupported
from ultimatetunes_ipod.safety.fs import FileSystem
from ultimatetunes_ipod.safety.identify import DeviceInfo, Model, identify
from ultimatetunes_ipod.safety.lock import VolumeLock
from ultimatetunes_ipod.safety.plan import SyncOutput, build_plan, execute
from ultimatetunes_ipod.sync import diff as differ
from ultimatetunes_ipod.sync import identity, plays
from ultimatetunes_ipod.sync.server import Manifest, ManifestTrack

log = logging.getLogger(__name__)

KEEP_BACKUPS = 3
_MODELS = {Model.NANO_6: artwork.NANO6, Model.NANO_7: artwork.NANO7}
_NAMES = {Model.NANO_6: "nano6", Model.NANO_7: "nano7"}
_SHRINK_GUARD = 0.5  # refuse to remove more than this share of ours unless allowed


class Remote(Protocol):
    def register(self, name: str, model: str, device_key: str) -> str: ...

    def manifest(self, device_id: str) -> Manifest: ...

    def download(self, track_id: str, dest: Path, size: int, sha256: str) -> None: ...

    def report(self, device_id: str, report: dict[str, object]) -> None: ...


Cover = Callable[[Path], artwork.RawImage | None]
# What the sync is doing, and how far it is: (stage, done, total). Total 0: nothing to count.
Progress = Callable[[str, int, int], None]


def _quiet(stage: str, done: int, total: int) -> None:
    """The default: say nothing."""


@dataclass(frozen=True)
class Options:
    volume: Path
    state_dir: Path
    device_name: str = "iPod"
    apply: bool = False
    allow_shrink: bool = False
    replace_all: bool = False  # leave only what the server lists, whoever put the rest there
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    urandom: Callable[[int], bytes] = os.urandom
    pid: int = field(default_factory=os.getpid)
    progress: Progress = _quiet
    fs: FileSystem | None = None  # how the plan is written; None: the real file system


@dataclass
class Outcome:
    status: str  # ok, partial, failed or dry-run
    added: int = 0
    removed: int = 0
    kept: int = 0
    skipped: int = 0
    plays: int = 0  # tracks with plays found on the device
    errors: list[str] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)
    adding: tuple[str, ...] = ()  # the server ids of the tracks to add
    backup: Path | None = None


@dataclass(frozen=True)
class _Session:
    """What one sync talks to: its options, the server, the device's id there, its start."""

    options: Options
    remote: Remote
    device_id: str
    started: datetime


class SyncError(IpodError):
    """The sync stopped on purpose; the message is safe to show."""


def _guard(diff: differ.Diff, owned: int, allow: bool) -> None:
    if not allow and owned and len(diff.remove) > owned * _SHRINK_GUARD and len(diff.remove) > 1:
        raise SyncError(
            f"this would remove {len(diff.remove)} of {owned} tracks; "
            "check the device's sources on the server, or pass --allow-shrink"
        )


def _guard_replace(manifest: Manifest, apply: bool) -> None:
    """`replace_all` deletes music it did not put there, which no backup brings back: never on
    an empty or half-made selection."""
    if not any(t.copy_sha256 for t in manifest.tracks):
        raise SyncError(
            "the server has no copy ready for this iPod, so --replace-all would only empty it; "
            "choose its music on the server, or try again later"
        )
    waiting = sum(1 for t in manifest.tracks if t.copy_sha256 is None and not t.copy_failed)
    if apply and waiting:
        raise SyncError(
            f"{waiting} copies are still being made and --replace-all would leave the iPod "
            "without them; try again later"
        )


def _images(info: DeviceInfo, volume: Path) -> artwork.ArtworkStore:
    folder = volume / layout.ARTWORK
    if not (folder / "ArtworkDB").is_file():
        raise Unsupported("the device has no ArtworkDB")
    return artwork.ArtworkStore.load(_MODELS[info.model], folder)


@dataclass
class _Covers:
    images: artwork.ArtworkStore
    cover_of: Cover
    taken: set[str]
    now: datetime


def _new_track(
    item: ManifestTrack, track_id: int, path: Path, covers: _Covers
) -> tuple[cdb_writer.NewTrack, sqlite_writer.TrackExtras]:
    dbid = identity.owned_dbid(item.id, item.copy_sha256 or "")
    location = identity.location_for(dbid, covers.taken)
    covers.taken.add(location)
    picture = covers.cover_of(path)
    image_id = covers.images.add(picture, dbid) if picture is not None else 0
    new = cdb_writer.NewTrack(
        track_id=track_id,
        dbid=dbid,
        title=item.title or "Unknown",
        location=location,
        file_type="M4A",
        duration_ms=item.duration_ms,
        size=item.size_bytes,
        artist=item.artist,
        album=item.album,
        album_artist=item.album_artist or item.artist,
        genre=item.genre,
        track_number=item.track_number,
        year=item.year,
        bitrate_kbps=item.bitrate_kbps or 256,
        sample_rate=44100,
        date_added=covers.now,
        kind_description="AAC audio file",
        artwork_count=0 if picture is None else 1,
        artwork_id=image_id,
    )
    return new, sqlite_writer.TrackExtras(image_id, 44100, new.bitrate_kbps)


def _verify(options: Options, expected: set[int]) -> None:
    info = identify(options.volume)
    if info.signature not in (SignatureStatus.VALID, SignatureStatus.LEGACY_SCHEME_4):
        raise SyncError("the device library has no valid signature after the write")
    lib = options.volume / layout.ITUNES
    tree = container.body((lib / "iTunesCDB").read_bytes())
    found = {t.dbid for t in entries.read_tracks(tree)}
    if not expected <= found:
        raise SyncError("the device library does not hold the tracks that were written")
    report = sqlite_set.inspect_set(lib / sqlite_set.SET_DIR)
    if not report.healthy:
        raise SyncError("the SQLite set of the device is not sound after the write")


def _compare(
    options: Options, manifest: Manifest, tracks: tuple[entries.Track, ...]
) -> differ.Diff:
    """The changes to make, refused here when they look like a mistake."""
    diff = differ.compute(manifest.tracks, tracks, replace_all=options.replace_all)
    if options.replace_all:
        _guard_replace(manifest, options.apply)
    else:
        owned = sum(1 for t in tracks if identity.is_ours(t.dbid, t.location))
        _guard(diff, owned, options.allow_shrink)
    return diff


def run(options: Options, remote: Remote, cover_of: Cover) -> Outcome:
    info = identify(options.volume)
    device_id = remote.register(
        options.device_name, _NAMES[info.model], identity.device_key(info.guid)
    )
    manifest = remote.manifest(device_id)
    lib = options.volume / layout.ITUNES
    cdb = (lib / "iTunesCDB").read_bytes()
    tree = container.body(cdb)
    tracks = entries.read_tracks(tree)
    diff = _compare(options, manifest, tracks)
    outcome = Outcome(
        "dry-run",
        kept=diff.keep,
        skipped=diff.skipped,
        adding=tuple(t.id for t in diff.add),
        plan=[f"+ {t.artist} - {t.title}" for t in diff.add]
        + [f"- {t.artist} - {t.title}" for t in diff.remove]
        + [
            f"! {t.artist} - {t.title}: the server could not make its copy"
            for t in manifest.tracks
            if t.copy_failed
        ],
    )
    counts_file = lib / "Play Counts"
    found = plays.collect(
        counts_file.read_bytes() if counts_file.is_file() else None, tracks, manifest.tracks
    )
    outcome.plays = len(found)
    if not options.apply:
        outcome.added, outcome.removed = len(diff.add), len(diff.remove)
        return outcome
    started = options.now()
    session = _Session(options, remote, device_id, started)
    if not (diff.add or diff.remove):
        outcome.status = "ok"
        _only_plays(session, found, outcome)
        return outcome

    _private(options.state_dir)
    work = options.state_dir / "work"
    work.mkdir(exist_ok=True)
    with VolumeLock(options.volume, clock=options.now, pid=options.pid):
        dest = _free_folder(options.state_dir / "backups", started.strftime("%Y%m%d-%H%M%S"))
        options.progress("backing up the iPod library", 0, 0)
        backup(options.volume, dest, options.now)
        outcome.backup = dest
        try:
            device = _Device(info, tree, tracks, cdb)
            added = _change(session, device, diff, cover_of, outcome)
        except (IpodError, OSError) as error:
            log.warning("the sync failed (%s): restoring the backup", type(error).__name__)
            options.progress("restoring the backup, do not unplug the iPod", 0, 0)
            restore(dest, options.volume)
            outcome.errors.append(f"{type(error).__name__}: {error}"[:300])
            outcome.status = "failed"
            _report(session, outcome)
            return outcome
        finally:
            for path in work.glob("*"):
                path.unlink(missing_ok=True)
    _remove_files(options.volume, diff.remove, outcome)
    outcome.added = added
    outcome.removed = len(diff.remove)
    outcome.status = "partial" if outcome.errors else "ok"
    _prune(options.state_dir / "backups")
    _deliver(session, found, outcome)
    return outcome


def _change(
    session: _Session, device: "_Device", diff: differ.Diff, cover_of: Cover, outcome: Outcome
) -> int:
    """Download, build, write and check: the number of tracks added. The caller holds the lock
    and has the backup that undoes this."""
    options = session.options
    downloaded = _download(session, diff.add, options.state_dir / "work", outcome)
    if options.replace_all and len(downloaded) < len(diff.add):
        raise SyncError("a download failed, so nothing was removed or written; try again")
    built = _build(options, device, diff, downloaded, cover_of)
    output = build_plan(built.output)
    writing = partial(options.progress, "writing to the iPod, do not unplug it")
    execute(output, options.volume, options.fs, on_step=writing)
    options.progress("checking the iPod", 0, 0)
    _verify(options, built.dbids)
    return len(downloaded)


def _only_plays(session: _Session, found: dict[str, plays.Play], outcome: Outcome) -> None:
    """Nothing to add or remove: still hand over the plays, under the lock, if there are any."""
    options = session.options
    if found or plays.load(options.state_dir / plays.PENDING):
        _private(options.state_dir)
        with VolumeLock(options.volume, clock=options.now, pid=options.pid):
            _deliver(session, found, outcome)


def _deliver(session: _Session, found: dict[str, plays.Play], outcome: Outcome) -> None:
    """Keep the plays found, consume the device's file, and report them with the sync."""
    options = session.options
    pending_file = options.state_dir / plays.PENDING
    pending = plays.merge(plays.load(pending_file), found)
    plays.save(pending_file, pending)
    counts_file = options.volume / layout.ITUNES / plays.FILE
    if counts_file.is_file():
        counts_file.replace(counts_file.with_name(plays.FILE + ".bak"))
    sent, rest = plays.to_report(pending)
    if _report(session, outcome, sent):
        plays.save(pending_file, rest)


def _download(
    session: _Session, add: tuple[ManifestTrack, ...], work: Path, outcome: Outcome
) -> dict[str, Path]:
    done: dict[str, Path] = {}
    for number, item in enumerate(add, start=1):
        target = work / f"{len(done):06d}.m4a"
        try:
            session.remote.download(item.id, target, item.size_bytes, item.copy_sha256 or "")
        except IpodError as error:
            outcome.errors.append(f"download of '{item.title}'"[:300] + f" failed: {error}"[:200])
        else:
            done[item.id] = target
        session.options.progress("downloading", number, len(add))
    return done


@dataclass
class _Built:
    output: SyncOutput
    dbids: set[int]


@dataclass(frozen=True)
class _Device:
    info: DeviceInfo
    tree: bytes
    tracks: tuple[entries.Track, ...]
    cdb: bytes


def _build(
    options: Options, device: _Device, diff: differ.Diff, files: dict[str, Path], cover_of: Cover
) -> _Built:
    info, tree, tracks, cdb = device.info, device.tree, device.tracks, device.cdb
    images = _images(info, options.volume)
    extras = {
        dbid: sqlite_writer.TrackExtras(e.artwork_id, e.sample_rate, e.bit_rate)
        for dbid, e in entries.read_extras(tree).items()
    }
    old = entries.read_extras(tree)
    next_id = max((t.track_id for t in tracks), default=0) + 2
    covers = _Covers(images, cover_of, {t.location for t in tracks}, options.now())
    music: dict[str, Path] = {}
    dbids: set[int] = set()
    for number, item in enumerate(diff.add, start=1):
        options.progress("preparing the new library", number, len(diff.add))
        path = files.get(item.id)
        if path is None:
            continue
        new, extra = _new_track(item, next_id, path, covers)
        tree = cdb_writer.add_track(tree, new, nano7=info.model is Model.NANO_7)
        extras[new.dbid] = extra
        music[identity.music_key(new.location)] = path
        dbids.add(new.dbid)
        next_id += 2
    # Removals last: a new track is built from one that is already there.
    for number, gone in enumerate(diff.remove, start=1):
        options.progress("taking tracks off the library", number, len(diff.remove))
        tree = cdb_writer.remove_track(tree, gone.track_id)
        extras.pop(gone.dbid, None)
        image = old[gone.dbid].artwork_id
        if image and image in images.image_ids:
            images.release(image)
    cdb_writer.check_tree(tree)
    out = options.state_dir / "itlp"
    if out.exists():
        for stale in out.glob("*"):
            stale.unlink()
    now = options.now()
    sqlite_writer.generate_set(
        entries.read_tracks(tree),
        entries.read_playlists(tree),
        options.volume / layout.ITUNES / sqlite_set.SET_DIR,
        out,
        now=now,
        extras=extras,
    )
    sqlite_writer.write_locations_book(out, info.guid, options.urandom(23))
    art = images.serialise()
    output = SyncOutput(
        music=music,
        ithmb={n: art.files[n] for n in art.changed if n != "ArtworkDB"},
        artwork_db=art.files["ArtworkDB"],
        sqlite_files={n: (out / n).read_bytes() for n in sqlite_set.FILES},
        cbk=(out / sqlite_set.LOCATIONS_BOOK).read_bytes(),
        itunes_cdb=container.seal(cdb, tree, info.guid, options.urandom(23)),
    )
    return _Built(output, dbids)


def _private(folder: Path) -> None:
    """The state folder holds copies of the device's library and its identifiers: owner only."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)


def _free_folder(parent: Path, name: str) -> Path:
    """`parent/name`, or `parent/name-2`, `-3`... when two syncs start in the same second."""
    candidate = parent / name
    number = 2
    while candidate.exists():
        candidate = parent / f"{name}-{number}"
        number += 1
    return candidate


def _delete_files(volume: Path, gone: tuple[entries.Track, ...]) -> None:
    """Delete the music files of removed tracks, after the new library has been verified. Only
    names that `identity.music_key` gives and that stay inside `iPod_Control/Music`."""
    music = (volume / layout.MUSIC).resolve()
    for track in gone:
        try:
            path = (music / identity.music_key(track.location)).resolve()
        except IndexError:
            continue
        if music in path.parents:
            path.unlink(missing_ok=True)


def _remove_files(volume: Path, gone: tuple[entries.Track, ...], outcome: Outcome) -> None:
    """After the new library is written and checked: a file that cannot be deleted is only left
    over, and must not bring the old library back with some of its files already gone."""
    try:
        _delete_files(volume, gone)
    except OSError as error:
        outcome.errors.append(f"some removed files are still on the iPod ({type(error).__name__})")


def _prune(folder: Path) -> None:
    kept = sorted(p for p in folder.iterdir() if p.is_dir())
    for old in kept[:-KEEP_BACKUPS]:
        for child in sorted(old.rglob("*"), reverse=True):
            child.unlink() if child.is_file() else child.rmdir()
        old.rmdir()


def _report(
    session: _Session, outcome: Outcome, sent: list[dict[str, object]] | None = None
) -> bool:
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    try:
        session.remote.report(
            session.device_id,
            {
                "startedAt": session.started.strftime(stamp),
                "finishedAt": session.options.now().strftime(stamp),
                "status": outcome.status,
                "added": outcome.added,
                "removed": outcome.removed,
                "errors": outcome.errors[:50],
                "plays": sent or [],
            },
        )
    except IpodError as error:
        outcome.errors.append(f"the report was not delivered: {error}"[:300])
        return False
    return True
