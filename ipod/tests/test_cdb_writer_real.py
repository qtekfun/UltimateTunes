# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The `iTunesCDB` editor against real files. Local and opt-in.

Set `UT_IPOD_REAL_CDB_DIRS` to a colon-separated list of directories, each holding the `iTunes`
folder of a device (`<dir>/iTunes/iTunesCDB`). Nothing from those files is committed.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ultimatetunes_ipod.itunes import cdb_writer, container, entries

DIRS = [d for d in os.environ.get("UT_IPOD_REAL_CDB_DIRS", "").split(":") if d]

pytestmark = pytest.mark.skipif(not DIRS, reason="UT_IPOD_REAL_CDB_DIRS is not set")

SAMPLES = 25


def load(directory: str) -> bytes:
    return container.body((Path(directory) / "iTunes" / "iTunesCDB").read_bytes())


def copy_of(track: entries.Track, track_id: int, dbid: int) -> cdb_writer.NewTrack:
    return cdb_writer.NewTrack(
        track_id=track_id,
        dbid=dbid,
        title=track.title,
        location=track.location,
        file_type=track.file_type,
        duration_ms=track.duration_ms,
        size=track.size,
        artist=track.artist,
        album=track.album,
        album_artist=track.album_artist,
        genre=track.genre,
        track_number=track.track_number,
        year=track.year,
        date_added=track.date_added,
    )


@pytest.mark.parametrize("directory", DIRS)
def test_the_real_tree_is_consistent_and_a_no_op_rewrite_is_identical(directory: str) -> None:
    tree = load(directory)
    cdb_writer.check_tree(tree)
    assert cdb_writer._serialise(cdb_writer._parse(tree)) == tree


@pytest.mark.parametrize("directory", DIRS)
def test_adding_then_removing_a_track_gives_back_the_same_tree(directory: str) -> None:
    tree = load(directory)
    tracks = entries.read_tracks(tree)
    step = max(1, len(tracks) // SAMPLES)
    top_id = max(t.track_id for t in tracks)
    for track in tracks[::step]:
        new = copy_of(track, top_id + 1, 0x1234567890ABCDEF)
        added = cdb_writer.add_track(tree, new)
        cdb_writer.check_tree(added)
        read = entries.read_tracks(added)
        assert len(read) == len(tracks) + 1
        mine = read[-1]
        for name in ("title", "artist", "album", "genre", "location", "duration_ms", "size"):
            assert getattr(mine, name) == getattr(new, name)
        assert (mine.track_id, mine.dbid, mine.file_type) == (top_id + 1, new.dbid, new.file_type)
        assert mine.date_added == track.date_added
        for playlist in entries.read_playlists(added):
            if playlist.is_master:
                assert playlist.track_ids[-1] == top_id + 1
        assert cdb_writer.remove_track(added, top_id + 1) == tree


@pytest.mark.parametrize("directory", DIRS)
def test_removing_real_tracks_leaves_a_consistent_tree(directory: str) -> None:
    tree = load(directory)
    tracks = entries.read_tracks(tree)
    step = max(1, len(tracks) // SAMPLES)
    for track in tracks[::step]:
        removed = cdb_writer.remove_track(tree, track.track_id)
        cdb_writer.check_tree(removed)
        assert track.track_id not in {t.track_id for t in entries.read_tracks(removed)}
        for playlist in entries.read_playlists(removed):
            assert track.track_id not in playlist.track_ids


@pytest.mark.parametrize("directory", DIRS)
def test_a_playlist_is_added_and_removed_again(directory: str) -> None:
    tree = load(directory)
    ids = [t.track_id for t in entries.read_tracks(tree)][:5]
    when = datetime(2026, 1, 2, tzinfo=UTC)
    added = cdb_writer.add_playlist(tree, "Test mix", ids, persistent_id=0x4242, created=when)
    cdb_writer.check_tree(added)
    mixes = [p for p in entries.read_playlists(added) if p.name == "Test mix"]
    assert mixes
    assert all(m.track_ids == tuple(ids) for m in mixes)
    assert cdb_writer.remove_playlist(added, 0x4242) == tree
