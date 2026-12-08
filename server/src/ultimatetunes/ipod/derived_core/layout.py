# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a derived copy lives under the derived root: `ab/<track id>-<sha8>-<recipe>.m4a`.

`ab` are the first two hex digits of the source's SHA-256 (track ids are time-ordered UUIDs,
which would all share one directory), `<sha8>` its first eight. A changed source file has a
new hash and so a new path: an old copy is never overwritten. Every name passes through the
path sanitizer and the result through `check_relative`, the floor all stores share.

`RECIPE` changes when the way a copy is encoded changes, so that a file made the old way is
never reused. `previous_rel_path` is where the older file was, to delete it.
"""

import re

from ultimatetunes.core.storage import check_relative
from ultimatetunes.paths.sanitize import sanitize_component

FORMAT = "m4a"
SUFFIX = f".{FORMAT}"
RECIPE = "r2"  # r2: AAC without perceptual noise substitution
_SHA256 = re.compile(r"[0-9a-f]{64}")
_TOKEN = re.compile(r"[0-9a-f]{8}")
# A track id is a UUID (36 characters); the cap keeps a hostile id from growing the name.
_MAX_ID_BYTES = 64


def check_sha256(value: str) -> str:
    """`value` when it is a lowercase hex SHA-256, else `ValueError`."""
    if not _SHA256.fullmatch(value):
        raise ValueError("expected a lowercase hex SHA-256")
    return value


def _stem(track_id: str, source_sha256: str) -> tuple[str, str]:
    check_sha256(source_sha256)
    name = sanitize_component(track_id, fallback="track", max_bytes=_MAX_ID_BYTES)
    return source_sha256[:2], f"{name}-{source_sha256[:8]}"


def derived_rel_path(track_id: str, source_sha256: str) -> str:
    """The final path of the copy, relative to the derived root."""
    shard, stem = _stem(track_id, source_sha256)
    return check_relative(f"{shard}/{stem}-{RECIPE}{SUFFIX}")


def previous_rel_path(track_id: str, source_sha256: str) -> str:
    """Where the copy of the first recipe was."""
    shard, stem = _stem(track_id, source_sha256)
    return check_relative(f"{shard}/{stem}{SUFFIX}")


def work_rel_path(track_id: str, source_sha256: str, token: str, kind: str) -> str:
    """A temporary file of one attempt, in the final file's directory (so the rename onto the
    final path is atomic). `kind` is `part` (the audio) or `cover`; `token` is eight hex digits
    that keep two attempts apart."""
    if not _TOKEN.fullmatch(token):
        raise ValueError("the token must be eight hex digits")
    extension = {"part": SUFFIX, "cover": ".jpg"}.get(kind)
    if extension is None:
        raise ValueError("kind must be 'part' or 'cover'")
    shard, stem = _stem(track_id, source_sha256)
    return check_relative(f"{shard}/.{stem}.{token}.{kind}{extension}")
