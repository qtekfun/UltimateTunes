# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the files of an iPod nano 6 or 7 live, and which of them a sync may change."""

import re
from enum import Enum
from pathlib import PurePosixPath

from ultimatetunes_ipod.itunes import sqlite_set
from ultimatetunes_ipod.safety.fs import TEMP_SUFFIX

CONTROL = "iPod_Control"
SYSINFO = f"{CONTROL}/Device/SysInfo"
ITUNES = f"{CONTROL}/iTunes"
ITUNES_CDB = f"{ITUNES}/iTunesCDB"
ITUNES_DB = f"{ITUNES}/iTunesDB"
PLAY_COUNTS = f"{ITUNES}/Play Counts"
LIBRARY_DIR = f"{ITUNES}/{sqlite_set.SET_DIR}"
ARTWORK = f"{CONTROL}/Artwork"
ARTWORK_DB = f"{ARTWORK}/ArtworkDB"
MUSIC = f"{CONTROL}/Music"

_MUSIC = re.compile(r"^F\d\d/[A-Za-z0-9][A-Za-z0-9_.-]*$")
_ITHMB = re.compile(r"^F\d+_\d+\.ithmb$")


class StepKind(Enum):
    """The kinds of write, in the order they must happen: the value is the rank."""

    COPY_MUSIC = 0
    WRITE_ITHMB = 1
    WRITE_ARTWORK_DB = 2
    WRITE_SQLITE_SET = 3
    WRITE_CBK = 4
    WRITE_ITUNES_CDB = 5


def classify(relative: str) -> StepKind | None:
    """The kind of write that may target `relative` (a path under the volume), or None."""
    path = PurePosixPath(relative)
    parent = path.parent.as_posix()
    result: StepKind | None = None
    if relative == ITUNES_CDB:
        result = StepKind.WRITE_ITUNES_CDB
    elif relative == ARTWORK_DB:
        result = StepKind.WRITE_ARTWORK_DB
    elif parent == ARTWORK and _ITHMB.match(path.name):
        result = StepKind.WRITE_ITHMB
    elif parent == LIBRARY_DIR and path.name in sqlite_set.FILES:
        result = StepKind.WRITE_SQLITE_SET
    elif parent == LIBRARY_DIR and path.name == sqlite_set.LOCATIONS_BOOK:
        result = StepKind.WRITE_CBK
    elif relative.startswith(f"{MUSIC}/") and _MUSIC.match(relative[len(MUSIC) + 1 :]):
        result = StepKind.COPY_MUSIC
    return result


def is_safe(relative: str) -> bool:
    """A path made only of plain names, under `iPod_Control`, with no way out of it."""
    path = PurePosixPath(relative)
    return (
        "\\" not in relative
        and "\x00" not in relative
        and not path.is_absolute()
        and len(path.parts) > 1
        and path.parts[0] == CONTROL
        and all(part not in ("", ".", "..") for part in path.parts)
    )


def is_backed_up(relative: str) -> bool:
    """Whether the backup covers `relative`: a file a sync may change (never SysInfo)."""
    path = PurePosixPath(relative)
    parent = path.parent.as_posix()
    kind = classify(relative)
    return not relative.endswith(TEMP_SUFFIX) and (
        (kind is not None and kind is not StepKind.COPY_MUSIC)
        or relative == ITUNES_DB
        or (parent == ITUNES and path.name.startswith("Play Counts"))
        or parent == LIBRARY_DIR
    )


# Files that are recorded as "absent" in a backup when the volume does not have them yet.
ABSENT_CANDIDATES = (
    ITUNES_CDB,
    ITUNES_DB,
    PLAY_COUNTS,
    ARTWORK_DB,
    *(f"{LIBRARY_DIR}/{name}" for name in (*sqlite_set.FILES, sqlite_set.LOCATIONS_BOOK)),
)
