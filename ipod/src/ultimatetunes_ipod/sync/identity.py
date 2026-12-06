# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which tracks on an iPod are ours, without keeping any state.

A track we put on the device gets a database id that is a function of its server id and the
SHA-256 of the derived copy: the top 16 bits are `MAGIC`, the low 48 bits a hash. A new copy of
the same track therefore has another id, so a changed track is simply removed and added again.
Its file is `F<nn>/U<xyz>.m4a`: a name starting with `U`, which iTunes' four random capitals
(and iOpenPod's) only rarely do. A track is ours only when both marks hold, so a track put on
the device by anything else is never touched (the chance that one carries both is below one in a
million per track).

The device key the server stores is a hash of the device's serial number and a fixed salt, so the
server never learns the serial number.
"""

import hashlib
from collections.abc import Collection
from pathlib import PurePosixPath

MAGIC = 0x5554  # "UT"
FOLDERS = 50  # F00 to F49: the folders an iPod creates
_SALT = b"ultimatetunes-ipod/device-key/v1"
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_PREFIX = "U"
_STEM = 4
_MAX_ATTEMPTS = 26**3


def device_key(guid: bytes) -> str:
    """The opaque identity of a device: hex SHA-256 of its serial number and the salt."""
    return hashlib.sha256(_SALT + guid).hexdigest()


def owned_dbid(track_id: str, copy_sha256: str) -> int:
    digest = hashlib.sha256(f"ut-track:{track_id}:{copy_sha256}".encode()).digest()
    return (MAGIC << 48) | int.from_bytes(digest[:6], "big")


def is_ours(dbid: int, location: str) -> bool:
    """True for a track this helper put on the device (see the module doc)."""
    stem = PurePosixPath(location.replace(":", "/")).stem
    return dbid >> 48 == MAGIC and stem.startswith(_PREFIX) and len(stem) == _STEM


def _letters(seed: int, offset: int) -> str:
    value = (seed + offset) % _MAX_ATTEMPTS
    return "".join(_LETTERS[(value // 26**place) % 26] for place in range(3))


def location_for(dbid: int, taken: Collection[str]) -> str:
    """A free location (`:iPod_Control:Music:F07:UABC.m4a`) for the track with this id."""
    folder = f"F{(dbid >> 8) % FOLDERS:02d}"
    for attempt in range(_MAX_ATTEMPTS):
        location = f":iPod_Control:Music:{folder}:{_PREFIX}{_letters(dbid, attempt)}.m4a"
        if location not in taken:
            return location
    message = "no free file name in the folder"
    raise ValueError(message)


def music_key(location: str) -> str:
    """The path under `iPod_Control/Music` that `SyncOutput.music` wants (`F07/UABC.m4a`)."""
    return location.split(":", 3)[3].replace(":", "/")
