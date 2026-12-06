# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Track and playlist entries read from real `iTunesCDB` files. Local and opt-in.

Set `UT_IPOD_REAL_CDB_DIRS` to a colon-separated list of directories, each holding the `iTunes`
folder of a device (`<dir>/iTunes/iTunesCDB`). Nothing from those files is committed.
"""

import os
import re
from pathlib import Path

import pytest

from ultimatetunes_ipod.itunes import container, entries, tree

DIRS = [d for d in os.environ.get("UT_IPOD_REAL_CDB_DIRS", "").split(":") if d]

pytestmark = pytest.mark.skipif(not DIRS, reason="UT_IPOD_REAL_CDB_DIRS is not set")

LOCATION = re.compile(r":iPod_Control:Music:F\d\d:[A-Za-z0-9]{4}\.[a-z0-9]+")


@pytest.mark.parametrize("directory", DIRS)
def test_entries_agree_with_the_list_headers(directory: str) -> None:
    data = (Path(directory) / "iTunes" / "iTunesCDB").read_bytes()
    body = container.body(data)
    by_kind = {d.kind: d for d in tree.datasets(body)}

    tracks = entries.read_tracks(body)
    assert len(tracks) == by_kind[entries.TRACKS_KIND].entries > 0
    ids = [t.track_id for t in tracks]
    assert len(set(ids)) == len(ids)
    assert len({t.dbid for t in tracks}) == len(tracks)
    for track in tracks:
        assert LOCATION.fullmatch(track.location), "location is not an iPod music path"
        assert track.title
        assert track.size > 0
        assert track.duration_ms > 0
        assert track.file_type

    playlists = entries.read_playlists(body)
    expected = sum(by_kind[k].entries for k in entries.PLAYLIST_KINDS if k in by_kind)
    assert len(playlists) == expected
    masters = [p for p in playlists if p.is_master]
    assert masters
    for master in masters:
        assert set(master.track_ids) == set(ids)
        assert len(master.track_ids) == len(ids)
    for playlist in playlists:
        assert set(playlist.track_ids) <= set(ids)
