# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""What a sync adds and removes: the server's wanted tracks against ours on the device."""

from collections.abc import Iterable
from dataclasses import dataclass

from ultimatetunes_ipod.itunes.entries import Track
from ultimatetunes_ipod.sync import identity
from ultimatetunes_ipod.sync.server import ManifestTrack


@dataclass(frozen=True)
class Diff:
    add: tuple[ManifestTrack, ...]
    remove: tuple[Track, ...]
    keep: int
    skipped: int  # wanted tracks whose copy is not ready yet


def compute(
    wanted: Iterable[ManifestTrack], device: Iterable[Track], *, replace_all: bool = False
) -> Diff:
    """What to add and remove. Only our own tracks are ever removed, unless `replace_all`: then
    every track the server does not list goes."""
    ready = {}
    skipped = 0
    for item in wanted:
        if item.copy_sha256 is None:
            skipped += 1
        else:
            ready[identity.owned_dbid(item.id, item.copy_sha256)] = item
    tracks = tuple(device)
    ours = {t.dbid: t for t in tracks if identity.is_ours(t.dbid, t.location)}
    add = tuple(ready[dbid] for dbid in ready if dbid not in ours)
    candidates = tracks if replace_all else tuple(ours.values())
    remove = tuple(t for t in candidates if t.dbid not in ready)
    return Diff(add, remove, len(ready.keys() & ours.keys()), skipped)
