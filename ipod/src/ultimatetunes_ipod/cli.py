# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The `ultimatetunes-ipod` command: scan, verify, backup, restore and sync.

Everything that writes to the device is explicit: `sync` is a dry run unless `--apply` is given,
`restore` needs `--yes`, and `backup`, `verify` and `scan` only read it. The API key comes from
`--key-file` or `UT_API_KEY`, never from the command line, so it stays out of the process list
and the shell history.
"""

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ultimatetunes_ipod.errors import IpodError
from ultimatetunes_ipod.itunes import container, entries, sqlite_set
from ultimatetunes_ipod.safety import backup, layout, restore
from ultimatetunes_ipod.safety.identify import identify
from ultimatetunes_ipod.sync import devices, engine, media
from ultimatetunes_ipod.sync.server import Server

OK, FAILED, USAGE = 0, 1, 2


def _write(text: str) -> None:
    sys.stdout.write(text + "\n")


_EVERY = 25  # without a terminal, one counter line every this many


def _progress(stage: str, done: int, total: int) -> None:
    """On stderr. A terminal gets one line that counts up in place; a log gets a few lines."""
    stream = sys.stderr
    if not total:
        stream.write(f"{stage}...\n")
    elif stream.isatty():
        end = "\n" if done == total else ""
        stream.write(f"\r\x1b[K{stage} {done}/{total}{end}")
    elif done == total or not done % _EVERY:
        stream.write(f"{stage} {done}/{total}\n")
    stream.flush()


@dataclass
class Deps:
    """What the commands use from outside, so tests can replace it."""

    out: Callable[[str], None] = _write
    mounts: Callable[[], str] = lambda: Path("/proc/mounts").read_text(encoding="utf-8")
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    server: Callable[[str, str], engine.Remote] = Server
    cover: engine.Cover = field(default=media.cover)
    progress: engine.Progress = _progress


def state_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "ultimatetunes-ipod"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ultimatetunes-ipod", description="Sync an iPod nano 6 or 7 with UltimateTunes"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="list the iPods that are mounted")
    for name, text in (("verify", "check a device"), ("backup", "back up a device")):
        one = sub.add_parser(name, help=text)
        one.add_argument("volume", type=Path)
        if name == "backup":
            one.add_argument("--dest", type=Path)
    back = sub.add_parser("restore", help="put a backup back on a device")
    back.add_argument("volume", type=Path)
    back.add_argument("backup", type=Path)
    back.add_argument("--yes", action="store_true", help="really write to the device")
    sync = sub.add_parser("sync", help="sync a device with the server")
    sync.add_argument("volume", type=Path)
    sync.add_argument("--server", help="the server address (or UT_SERVER_URL)")
    sync.add_argument("--key-file", type=Path, help="a file with the API key (or UT_API_KEY)")
    sync.add_argument("--name", default="iPod", help="the name the server shows for this device")
    sync.add_argument("--apply", action="store_true", help="write to the device (else a dry run)")
    sync.add_argument("--allow-shrink", action="store_true", help="allow removing most tracks")
    sync.add_argument(
        "--replace-all",
        action="store_true",
        help="leave only what the server lists: remove every other track and its file",
    )
    return parser


def _scan(deps: Deps) -> int:
    found = devices.scan(deps.mounts())
    if not found:
        deps.out("no iPod is mounted")
        return OK
    for item in found:
        if item.info is None:
            deps.out(f"{item.path}: not usable ({item.reason})")
        else:
            info = item.info
            deps.out(
                f"{item.path}: {info.model.name} {info.capacity}, library {info.signature.value}"
            )
    return OK


def _verify(volume: Path, deps: Deps) -> int:
    info = identify(volume)
    lib = volume / layout.ITUNES
    tree = container.body((lib / "iTunesCDB").read_bytes())
    report = sqlite_set.inspect_set(lib / sqlite_set.SET_DIR)
    book = sqlite_set.verify_locations(lib / sqlite_set.SET_DIR, info.guid)
    deps.out(f"{info.model.name} {info.capacity}, schema {info.schema}")
    deps.out(f"iTunesCDB signature: {info.signature.value}")
    deps.out(
        f"tracks: {len(entries.read_tracks(tree))}, playlists: {len(entries.read_playlists(tree))}"
    )
    deps.out(f"SQLite set: {'sound' if report.healthy else 'DAMAGED'}")
    deps.out(f"Locations.itdb.cbk: {'valid' if book.signature_valid else 'INVALID'}")
    return OK if report.healthy and book.signature_valid else FAILED


def _backup(volume: Path, dest: Path | None, env: Mapping[str, str], deps: Deps) -> int:
    identify(volume)  # a volume that is not a supported nano is never copied
    target = dest or state_dir(env) / "backups" / f"manual-{deps.now():%Y%m%d-%H%M%S}"
    manifest = backup(volume, target, deps.now)
    deps.out(f"backed up {len(manifest.entries)} files to {target}")
    return OK


def _restore(volume: Path, source: Path, yes: bool, deps: Deps) -> int:
    identify(volume)
    if not yes:
        deps.out("this overwrites the device library with the backup; run again with --yes")
        return USAGE
    report = restore(source, volume)
    deps.out(f"restored {report.restored} files, removed {len(report.removed)}")
    return OK


def _key(args: argparse.Namespace, env: Mapping[str, str], deps: Deps) -> str:
    if args.key_file is not None:
        if args.key_file.stat().st_mode & 0o077:
            deps.out(f"warning: {args.key_file} can be read by other users; run chmod 600 on it")
        return str(args.key_file.read_text(encoding="utf-8").strip())
    return env.get("UT_API_KEY", "")


def _sync(args: argparse.Namespace, env: Mapping[str, str], deps: Deps) -> int:
    url = args.server or env.get("UT_SERVER_URL", "")
    key = _key(args, env, deps)
    if not url or not key:
        deps.out(
            "sync needs the server (--server or UT_SERVER_URL) and a key (--key-file or UT_API_KEY)"
        )
        return USAGE
    options = engine.Options(
        volume=args.volume,
        state_dir=state_dir(env),
        device_name=args.name,
        apply=args.apply,
        allow_shrink=args.allow_shrink,
        replace_all=args.replace_all,
        now=deps.now,
        progress=deps.progress,
    )
    outcome = engine.run(options, deps.server(url, key), deps.cover)
    for line in outcome.plan:
        deps.out(line)
    deps.out(
        f"{outcome.status}: +{outcome.added} -{outcome.removed} kept {outcome.kept}"
        f", waiting for a copy {outcome.skipped}, tracks played {outcome.plays}"
    )
    for error in outcome.errors:
        deps.out(f"error: {error}")
    if outcome.status == "dry-run":
        deps.out("dry run: nothing was written; add --apply to write")
        if args.replace_all:
            deps.out(
                "warning: --replace-all deletes music files too, and the automatic backup does "
                "not hold them; copy the iPod first if you may want them back"
            )
    return FAILED if outcome.status == "failed" else OK


def main(argv: Sequence[str], env: Mapping[str, str], deps: Deps | None = None) -> int:
    deps = deps or Deps()
    args = _parser().parse_args(argv)
    try:
        match args.command:
            case "scan":
                return _scan(deps)
            case "verify":
                return _verify(args.volume, deps)
            case "backup":
                return _backup(args.volume, args.dest, env, deps)
            case "restore":
                return _restore(args.volume, args.backup, args.yes, deps)
            case _:
                return _sync(args, env, deps)
    except (IpodError, OSError) as error:
        deps.out(f"error: {error}")
        return FAILED


def entry() -> None:  # pragma: no cover - the console script, tested through `main`
    import os  # noqa: PLC0415

    sys.exit(main(sys.argv[1:], os.environ))
