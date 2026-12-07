# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A write plan: typed steps in the one order that keeps the old library valid until the last.

Order (see `StepKind`): music files, then the artwork images, then `ArtworkDB`, then the SQLite
set, then its checksum book, and `iTunesCDB` last. Until `iTunesCDB` is renamed into place the
previous database is untouched and still points only at files that exist; everything written
before it is either new and unreferenced (music, images) or replaced atomically. Each file is
written to a temporary name beside its destination, flushed, then renamed over it.
"""

from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ultimatetunes_ipod.itunes import sqlite_set
from ultimatetunes_ipod.safety import layout
from ultimatetunes_ipod.safety.errors import (
    InsufficientSpaceError,
    InvalidPlanError,
    WriteFailedError,
)
from ultimatetunes_ipod.safety.fs import FileSystem, RealFileSystem, temp_name
from ultimatetunes_ipod.safety.layout import StepKind

# Room kept free on top of what a plan writes (directory entries, the FAT itself).
RESERVE_BYTES = 4 << 20


@dataclass(frozen=True)
class Step:
    kind: StepKind
    target: str  # relative to the volume root, always with forward slashes
    content: bytes | Path  # the bytes to write, or the file to copy

    @property
    def size(self) -> int:
        return len(self.content) if isinstance(self.content, bytes) else self.content.stat().st_size


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...]

    def __post_init__(self) -> None:
        seen: set[str] = set()
        previous = -1
        for step in self.steps:
            if not layout.is_safe(step.target) or layout.classify(step.target) is not step.kind:
                message = f"{step.target!r} is not a valid target for {step.kind.name}"
                raise InvalidPlanError(message)
            if step.target in seen:
                message = f"{step.target!r} appears twice"
                raise InvalidPlanError(message)
            if step.kind.value < previous:
                message = f"{step.kind.name} comes after a later kind of step"
                raise InvalidPlanError(message)
            seen.add(step.target)
            previous = step.kind.value

    @property
    def required_bytes(self) -> int:
        """What the plan writes, as if nothing it replaces were freed (upper bound)."""
        return sum(step.size for step in self.steps)

    def describe(self) -> list[str]:
        """The dry run: one line per step, in execution order. Touches nothing."""
        return [
            f"{index + 1:>3}. {step.kind.name:<17} {step.target} ({step.size} bytes)"
            for index, step in enumerate(self.steps)
        ]


@dataclass(frozen=True)
class SyncOutput:
    """Everything a sync wants on the device, in no particular order.

    `music` maps `F00/ABCD.m4a` (a path under `iPod_Control/Music`) to the file to copy, `ithmb`
    maps `F1073_1.ithmb` to its bytes and `sqlite_files` maps a name of the set to its bytes.
    """

    music: Mapping[str, Path] | None = None
    ithmb: Mapping[str, bytes] | None = None
    artwork_db: bytes | None = None
    sqlite_files: Mapping[str, bytes] | None = None
    cbk: bytes | None = None
    itunes_cdb: bytes | None = None


def build_plan(output: SyncOutput) -> Plan:
    """Put what a sync wants to write into the required order."""
    steps = [
        *(
            Step(StepKind.COPY_MUSIC, f"{layout.MUSIC}/{name}", source)
            for name, source in (output.music or {}).items()
        ),
        *(
            Step(StepKind.WRITE_ITHMB, f"{layout.ARTWORK}/{name}", data)
            for name, data in (output.ithmb or {}).items()
        ),
    ]
    if output.artwork_db is not None:
        steps.append(Step(StepKind.WRITE_ARTWORK_DB, layout.ARTWORK_DB, output.artwork_db))
    steps += [
        Step(StepKind.WRITE_SQLITE_SET, f"{layout.LIBRARY_DIR}/{name}", data)
        for name, data in (output.sqlite_files or {}).items()
    ]
    if output.cbk is not None:
        book = f"{layout.LIBRARY_DIR}/{sqlite_set.LOCATIONS_BOOK}"
        steps.append(Step(StepKind.WRITE_CBK, book, output.cbk))
    if output.itunes_cdb is not None:
        steps.append(Step(StepKind.WRITE_ITUNES_CDB, layout.ITUNES_CDB, output.itunes_cdb))
    return Plan(tuple(steps))


def check_space(plan: Plan, volume_root: Path, fs: FileSystem) -> None:
    """Refuse a plan that does not fit, with a reserve; nothing is written."""
    required = plan.required_bytes + RESERVE_BYTES
    free = fs.free_bytes(volume_root)
    if free < required:
        raise InsufficientSpaceError(required, free)


def execute(
    plan: Plan,
    volume_root: Path,
    fs: FileSystem | None = None,
    on_step: Callable[[int, int], None] | None = None,
) -> None:
    """Carry the plan out. On a failure the files already renamed stay; nothing is half written.

    A failed step raises `WriteFailedError` after its temporary file is removed. The caller decides
    whether to restore the backup. The caller also holds the volume lock.
    """
    fs = fs or RealFileSystem()
    check_space(plan, volume_root, fs)
    for index, step in enumerate(plan.steps):
        dest = volume_root.joinpath(*PurePosixPath(step.target).parts)
        temp = temp_name(dest)
        try:
            fs.makedirs(dest.parent)
            fs.write_temp(temp, step.content)
            fs.replace(temp, dest)
        except OSError as error:
            with suppress(OSError):
                fs.remove(temp)
            raise WriteFailedError(index, step.target, error) from error
        if on_step is not None:
            on_step(index + 1, len(plan.steps))
