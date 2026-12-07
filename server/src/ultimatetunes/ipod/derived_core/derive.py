# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`derive`: makes one derived copy through an injected `Runner` and checks what came out.

Steps: the source must still be the file the job was made for (its SHA-256); an existing copy
at the final path is reused (a copy only appears there by an atomic rename); the cover is
prepared (a failure there only drops the cover); ffmpeg writes a temporary file next to the
final path; the output must be a non-empty AAC file whose duration is within one second of the
source's (when both are known); its SHA-256 and size are computed; the file is renamed onto
its final path. Temporary files are removed on every exit.

The runner is `tagging.ffmpeg.run_process` in production (argument list, no stdin, minimal
environment, timeout) and a fake in tests. This module touches no database: the caller feeds
the result to `DerivedRepository.complete` (or a failure to `fail`).
"""

import hashlib
import logging
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

import anyio

from ultimatetunes.core.clock import Clock
from ultimatetunes.core.storage import LocalStore
from ultimatetunes.ipod.derived_core.ffmpeg import (
    SOURCE_DEMUXERS,
    Roots,
    Tags,
    cover_args,
    ffmpeg_args,
    probe_output_args,
)
from ultimatetunes.ipod.derived_core.layout import derived_rel_path, work_rel_path
from ultimatetunes.tagging.ffmpeg import FfmpegError, Probe, ProcessResult, parse_probe, probe_args

log = logging.getLogger(__name__)

DURATION_TOLERANCE_MS = 1000
_CHUNK = 1024 * 1024
_KEEP_STDERR = 300
_FILE_ARG = re.compile(r"file:\S+")


class Runner(Protocol):
    """Runs one command (an argument list) with a timeout. `run_process` is one."""

    async def __call__(self, args: Sequence[str], timeout_s: float, /) -> ProcessResult: ...


class DeriveError(Exception):
    """The copy could not be made. `permanent` means retrying cannot help (the source is gone
    or changed); anything else is worth a retry with backoff."""

    def __init__(self, message: str, *, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


@dataclass(frozen=True)
class DeriveJob:
    track_id: str
    source_sha256: str
    src: Path
    tags: Tags
    cover: Path | None = None


@dataclass(frozen=True)
class DeriveSettings:
    roots: Roots
    ffmpeg: Path = Path("ffmpeg")
    ffprobe: Path = Path("ffprobe")
    timeout_s: float = 600.0


@dataclass(frozen=True)
class DeriveResult:
    path: str
    size_bytes: int
    sha256: str
    duration_ms: int | None
    finished_at: datetime


def _sha256_and_size(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _failure(result: ProcessResult, what: str) -> DeriveError:
    tail = result.stderr.decode("utf-8", errors="replace").strip()[-_KEEP_STDERR:]
    return DeriveError(f"{what} exited {result.returncode}: {_FILE_ARG.sub('<file>', tail)}")


async def _probe(runner: Runner, args: list[str], timeout_s: float) -> Probe | None:
    try:
        result = await runner(args, timeout_s)
        if result.returncode != 0:
            return None
        return parse_probe(result.stdout)
    except FfmpegError:
        return None


async def _hash(path: Path) -> tuple[str, int]:
    return await anyio.to_thread.run_sync(_sha256_and_size, path)


async def derive(
    job: DeriveJob, runner: Runner, clock: Clock, settings: DeriveSettings
) -> DeriveResult:
    store = LocalStore(settings.roots.derived)
    final_rel = derived_rel_path(job.track_id, job.source_sha256)
    token = secrets.token_hex(4)
    part_rel = work_rel_path(job.track_id, job.source_sha256, token, "part")
    cover_rel = work_rel_path(job.track_id, job.source_sha256, token, "cover")
    try:
        await _check_source(job)
        if store.exists(final_rel):
            return await _describe(store, final_rel, clock, None)
        await anyio.Path(store.local_path(part_rel).parent).mkdir(parents=True, exist_ok=True)
        source = await _probe(
            runner, probe_args(settings.ffprobe, job.src, SOURCE_DEMUXERS), settings.timeout_s
        )
        cover = await _prepare_cover(job, runner, settings, store, cover_rel)
        part = store.local_path(part_rel)
        args = ffmpeg_args(job.src, part, job.tags, cover, settings.roots, ffmpeg=settings.ffmpeg)
        try:
            result = await runner(args, settings.timeout_s)
        except FfmpegError as exc:
            raise DeriveError(str(exc)) from exc
        if result.returncode != 0:
            raise _failure(result, "ffmpeg")
        duration = await _verify(runner, settings, part, source)
        if store.exists(final_rel):  # another worker finished first: keep its file
            return await _describe(store, final_rel, clock, duration)
        out = await _describe(store, part_rel, clock, duration, path=final_rel)
        store.rename(part_rel, final_rel)
        return out
    finally:
        store.delete(part_rel)
        store.delete(cover_rel)


async def _check_source(job: DeriveJob) -> None:
    try:
        digest, _ = await _hash(job.src)
    except OSError as exc:
        raise DeriveError("the source file cannot be read", permanent=True) from exc
    if digest != job.source_sha256:
        raise DeriveError("the source file changed", permanent=True)


async def _describe(
    store: LocalStore,
    rel: str,
    clock: Clock,
    duration_ms: int | None,
    *,
    path: str | None = None,
) -> DeriveResult:
    digest, size = await _hash(store.local_path(rel))
    return DeriveResult(path or rel, size, digest, duration_ms, clock.now())


async def _prepare_cover(
    job: DeriveJob, runner: Runner, settings: DeriveSettings, store: LocalStore, rel: str
) -> Path | None:
    """The prepared cover, or None: a cover that cannot be made never fails the copy."""
    if job.cover is None:
        return None
    target = store.local_path(rel)
    try:
        args = cover_args(settings.ffmpeg, job.cover, target, settings.roots)
        result = await runner(args, settings.timeout_s)
    except (FfmpegError, OSError, ValueError) as exc:
        log.warning("derived copy without cover: %s", exc)
        return None
    made = anyio.Path(target)
    if result.returncode != 0 or not await made.is_file() or (await made.stat()).st_size == 0:
        log.warning("derived copy without cover: the cover could not be prepared")
        return None
    return target


async def _verify(
    runner: Runner, settings: DeriveSettings, part: Path, source: Probe | None
) -> int | None:
    target = anyio.Path(part)
    if not await target.is_file() or (await target.stat()).st_size == 0:
        raise DeriveError("ffmpeg wrote no output")
    probe = await _probe(
        runner, probe_output_args(settings.ffprobe, part, settings.roots), settings.timeout_s
    )
    if probe is None or probe.codec != "aac":
        raise DeriveError("the output is not a readable AAC file")
    expected = None if source is None else source.duration_ms
    if (
        expected is not None
        and probe.duration_ms is not None
        and abs(probe.duration_ms - expected) > DURATION_TOLERANCE_MS
    ):
        raise DeriveError("the output duration differs from the source")
    return probe.duration_ms
