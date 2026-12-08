# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Adding and removing tracks and playlists in a synthetic tree (invented titles and paths).

The tree is built here with the layout the real files have: a track list whose template track
carries the empty mhods 19, 20 and 22 (a nano 7) or does not (a nano 6), the master playlist with
one item per track, and on a nano 7 the master in datasets 2 and 3 with its sorted indexes and jump
tables. The oracle for the indexes is a plain re-sort of the tracks done by the test itself.
"""

import struct
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import cdb_writer, entries
from ultimatetunes_ipod.itunes.cdb_writer import NewTrack

WHEN = datetime(2025, 3, 4, 5, 6, 7, tzinfo=UTC)
WHEN_MAC = int((WHEN - datetime(1904, 1, 1, tzinfo=UTC)).total_seconds())
FILLER = 0x11


def le(value: int, size: int = 4) -> bytes:
    return value.to_bytes(size, "little")


# --- builders ------------------------------------------------------------------------------


def mhod_text(kind: int, text: str, encoding: int = 1) -> bytes:
    raw = text.encode("utf-16-le" if encoding == 1 else "utf-8")
    return (
        b"mhod"
        + le(24)
        + le(40 + len(raw))
        + le(kind)
        + bytes(8)
        + le(encoding)
        + le(len(raw))
        + le(1)
        + le(0)
        + raw
    )


def mhod_blob(kind: int, tail: bytes) -> bytes:
    return b"mhod" + le(24) + le(24 + len(tail)) + le(kind) + bytes(8) + tail


def mhod_index(sort_type: int, positions: list[int]) -> bytes:
    tail = le(sort_type) + le(len(positions)) + bytes(40) + b"".join(le(p) for p in positions)
    return mhod_blob(52, tail)


def mhod_jump(sort_type: int, runs: list[tuple[int, int, int]]) -> bytes:
    tail = (
        le(sort_type) + le(len(runs)) + bytes(8) + b"".join(struct.pack("<III", *r) for r in runs)
    )
    return mhod_blob(53, tail)


@dataclass(frozen=True)
class Song:
    track_id: int
    title: str
    artist: str = ""
    album: str = ""
    genre: str = ""
    sort_artist: str = ""
    utf8_title: bool = False


def mhit(song: Song, *, extended: bool) -> bytes:
    kids = [mhod_text(1, song.title, 2 if song.utf8_title else 1)]
    kids += [mhod_text(4, song.artist)] if song.artist else []
    kids += [mhod_text(3, song.album)] if song.album else []
    kids += [mhod_text(5, song.genre)] if song.genre else []
    if extended:
        kids += [mhod_blob(19, le(1) + le(0) + le(1) + le(0))]
        kids += [mhod_blob(20, le(1) + le(0) + le(1) + le(0))]
        kids += [mhod_text(22, "")]
    kids += [mhod_text(2, f":iPod_Control:Music:F00:T{song.track_id:03d}.mp3")]
    kids += [mhod_text(23, song.sort_artist)] if song.sort_artist else []
    header = bytearray([FILLER]) * 0x270
    header[0:4] = b"mhit"
    header[4:8] = le(0x270)
    header[8:12] = le(0x270 + sum(map(len, kids)))
    header[0x0C:0x10] = le(len(kids))
    header[0x10:0x14] = le(song.track_id)
    header[0x70:0x78] = le(1000 + song.track_id, 8)
    header[0x68:0x6C] = le(WHEN_MAC)
    return bytes(header) + b"".join(kids)


def mhip(track_id: int, position: int, pid: int, *, odd_position: bool = False) -> bytes:
    header = bytearray(0x4C)
    header[0:4] = b"mhip"
    header[4:8] = le(0x4C)
    header[8:12] = le(0x4C + 0x2C)
    header[0x0C:0x10] = le(1)
    header[0x18:0x1C] = le(track_id)
    header[0x2C:0x34] = le(1000 + track_id, 8)
    header[0x3C:0x44] = le(pid, 8)
    return bytes(header) + mhod_blob(100, le(position + (7 if odd_position else 0)) + bytes(16))


@dataclass(frozen=True)
class Master:
    songs: list[Song]
    indexes: bool = False
    order_override: dict[int, list[int]] | None = None
    jump_override: dict[int, list[tuple[int, int, int]]] | None = None


def sort_key(song: Song, sort_type: int) -> str:
    return {
        3: song.title,
        4: song.album,
        5: song.sort_artist or song.artist,
        7: song.genre,
        0x12: "",
    }[sort_type].lower()


def expected_index(songs: list[Song], sort_type: int) -> list[int]:
    return sorted(range(len(songs)), key=lambda i: (sort_key(songs[i], sort_type), i))


def expected_jump(songs: list[Song], sort_type: int) -> list[tuple[int, int, int]]:
    runs: list[list[int]] = []
    for slot, position in enumerate(expected_index(songs, sort_type)):
        key = sort_key(songs[position], sort_type)
        letter = ord(key[0].upper()) if key[:1].isalpha() and key.isascii() else 0
        if runs and runs[-1][0] == letter:
            runs[-1][2] += 1
        else:
            runs.append([letter, slot, 1])
    return [(r[0], r[1], r[2]) for r in runs]


def mhyp(
    pid: int,
    name: str,
    items: list[bytes],
    *,
    master: bool = False,
    extra: list[bytes] | None = None,
) -> bytes:
    kids = [mhod_text(1, name), mhod_blob(100, b"V" * 624), mhod_blob(102, b"P" * 332)]
    kids += extra or []
    header = bytearray(0xB8)
    header[0:4] = b"mhyp"
    header[4:8] = le(0xB8)
    header[8:12] = le(0xB8 + sum(map(len, kids)) + sum(map(len, items)))
    header[0x0C:0x10] = le(len(kids))
    header[0x10:0x14] = le(len(items))
    header[0x14:0x18] = le(int(master))
    header[0x18:0x1C] = le(77)
    header[0x1C:0x24] = le(pid, 8)
    header[0x28:0x2C] = le(1)
    header[0x2C:0x30] = le(5)
    header[0x58:0x5C] = le(77)
    return bytes(header) + b"".join(kids) + b"".join(items)


def master_playlist(spec: Master, pid: int = 0xAA00) -> bytes:
    songs = spec.songs
    items = [mhip(s.track_id, i, 0x500 + i) for i, s in enumerate(songs)]
    extra: list[bytes] = []
    if spec.indexes:
        for sort_type in (3, 4, 5, 7, 0x12):
            order = (spec.order_override or {}).get(sort_type) or expected_index(songs, sort_type)
            runs = (spec.jump_override or {}).get(sort_type) or expected_jump(songs, sort_type)
            extra += [mhod_index(sort_type, order), mhod_jump(sort_type, runs)]
    return mhyp(pid, "Pod", items, master=True, extra=extra)


def dataset(kind: int, list_tag: bytes, items: list[bytes]) -> bytes:
    list_header = list_tag + le(0x5C) + le(len(items)) + bytes(0x50)
    body = list_header + b"".join(items)
    return b"mhsd" + le(0x60) + le(0x60 + len(body)) + le(kind) + bytes(0x50) + body


def build(
    spec: Master,
    *,
    extended: bool = True,
    mirrored: bool = True,
    user: list[bytes] | None = None,
    special: list[bytes] | None = None,
) -> bytes:
    tracks = dataset(1, b"mhlt", [mhit(s, extended=extended) for s in spec.songs])
    albums = dataset(4, b"mhla", [])
    master = master_playlist(spec)
    mirror = [dataset(2, b"mhlp", [master])] if mirrored else []
    users = dataset(3, b"mhlp", [master, *(user or [])])
    specials = [dataset(5, b"mhlp", special)] if special else []
    return albums + tracks + b"".join(mirror) + users + b"".join(specials)


SONGS = [
    Song(10, "Charlie", "Zed", "Alpha", "Rock"),
    Song(11, "alpha", "Yan", "", "Pop"),
    Song(12, "Echo", "Zed", "Beta", "Rock", sort_artist="Abe"),
    Song(13, "7 rings", "Xi", "Alpha", "Pop", utf8_title=True),
    Song(14, "Bravo", "Wu", "Gamma", ""),
]


def new_track(**fields: Any) -> NewTrack:
    values: dict[str, Any] = {
        "track_id": 20,
        "dbid": 5020,
        "title": "Delta",
        "location": ":iPod_Control:Music:F01:N20.m4a",
        "file_type": "M4A",
        "duration_ms": 180_000,
        "size": 4_000_000,
        "artist": "Vic",
        "album": "Delta Album",
        "genre": "Jazz",
        "date_added": WHEN,
    }
    return NewTrack(**{**values, **fields})


def nano7() -> bytes:
    return build(Master(SONGS, indexes=True))


def nano6() -> bytes:
    return build(Master(SONGS), extended=False, mirrored=False)


def mhods_of(tree: bytes, track_id: int) -> list[int]:
    tree_nodes = cdb_writer._parse(tree)
    node = next(t for t in cdb_writer._tracks(tree_nodes) if t.u32(0x10) == track_id)
    return [c.u32(12) for c in node.children]


def header_of(tree: bytes, track_id: int) -> bytes:
    nodes = cdb_writer._parse(tree)
    node = next(t for t in cdb_writer._tracks(nodes) if t.u32(0x10) == track_id)
    return bytes(node.header)


def masters(tree: bytes) -> list[tuple[int, Any]]:
    nodes = cdb_writer._parse(tree)
    return [
        (kind, p) for kind, p in cdb_writer._playlists(nodes, (2, 3)) if cdb_writer._is_master(p)
    ]


Runs = list[tuple[int, int, int]]


def index_of(tree: bytes, kind: int, sort_type: int) -> tuple[list[int], Runs]:
    for found_kind, playlist in masters(tree):
        if found_kind == kind:
            for st, node, jump in cdb_writer._index_pairs(playlist):
                if st == sort_type:
                    assert jump is not None
                    runs = cdb_writer._read_jump(jump)
                    return cdb_writer._read_index(node)[1], [(a, b, c) for a, b, c in runs]
    raise AssertionError("no such index")


# --- the builders themselves are valid -----------------------------------------------------


def test_the_synthetic_trees_are_consistent_and_round_trip() -> None:
    for tree in (nano7(), nano6()):
        cdb_writer.check_tree(tree)
        assert cdb_writer._serialise(cdb_writer._parse(tree)) == tree
    assert [t.title for t in entries.read_tracks(nano7())] == [s.title for s in SONGS]


# --- add_track -----------------------------------------------------------------------------


def test_an_added_track_reads_back_with_the_fields_that_were_set() -> None:
    new = new_track(
        track_number=3,
        year=2020,
        rating=60,
        file_type="MP3",
        album_artist="Various",
        artwork_count=2,
        sample_rate=48_000,
        bitrate_kbps=256,
        kind_description="Own kind",
    )
    tree = cdb_writer.add_track(nano7(), new)
    cdb_writer.check_tree(tree)
    track = entries.read_tracks(tree)[-1]
    assert track == entries.Track(
        dbid=5020,
        track_id=20,
        title="Delta",
        artist="Vic",
        album="Delta Album",
        album_artist="Various",
        genre="Jazz",
        location=new.location,
        duration_ms=180_000,
        size=4_000_000,
        file_type="MP3",
        track_number=3,
        year=2020,
        rating=60,
        play_count=0,
        last_played=None,
        date_added=WHEN,
        has_artwork=True,
    )
    header = header_of(tree, 20)
    assert header[0x1C:0x1E] == b"\x01\x01"
    assert struct.unpack_from("<f", header, 0x88)[0] == 48_000.0
    assert int.from_bytes(header[0x3C:0x40], "little") == 48_000 << 16
    assert int.from_bytes(header[0x38:0x3C], "little") == 256
    assert int.from_bytes(header[0x7C:0x7E], "little") == 2
    assert header[0xA8:0xB0] == header[0x70:0x78] == le(5020, 8)
    assert header[0x12C:0x130] == header[0x24:0x28] == le(4_000_000)
    assert header[0x20:0x24] == header[0x68:0x6C] == le(WHEN_MAC)


def test_the_header_keeps_the_template_and_clears_the_analysis_of_the_other_file() -> None:
    header = header_of(cdb_writer.add_track(nano7(), new_track()), 20)
    template = header_of(nano7(), 14)
    cleared = list(cdb_writer._T_CLEARED)
    for start, end in cleared:
        assert header[start:end] == bytes(end - start)
    per_track = [
        (0x08, 0x14),  # length, mhod count, track id
        (0x18, 0x30),  # type, flags, rating, dates, size, duration, track number
        (0x34, 0x40),  # year, bitrate, sample rate
        (0x68, 0x6C),
        (0x70, 0x78),
        (0x7C, 0x7E),
        (0x88, 0x8C),
        (0xA8, 0xB0),
        (0x120, 0x124),
        (0x12C, 0x130),
        (0x134, 0x137),
        (0x160, 0x164),
        (0x1E0, 0x1E4),
    ]
    for offset in range(0x270):
        covered = [(a, b) for a, b in cleared + per_track if a <= offset < b]
        assert covered or header[offset] == template[offset], hex(offset)


def test_the_strings_follow_the_order_the_device_writes_them() -> None:
    nano7_tree = cdb_writer.add_track(nano7(), new_track(sort_artist="Abe", sort_album="Del"))
    assert mhods_of(nano7_tree, 20) == [1, 4, 3, 5, 19, 20, 22, 2, 6, 23, 28]
    nano6_tree = cdb_writer.add_track(nano6(), new_track(sort_title="Dl", sort_artist="Abe"))
    assert mhods_of(nano6_tree, 20) == [1, 4, 3, 5, 6, 2, 27, 23]
    plain = cdb_writer.add_track(
        nano6(), new_track(artist="", album="", genre="", album_artist="x")
    )
    assert mhods_of(plain, 20) == [1, 22, 6, 2]
    bare = cdb_writer.add_track(nano6(), new_track(artist="", album="", genre="", file_type="OGG"))
    assert mhods_of(bare, 20) == [1, 2]  # no kind text for a type it has no name for


def test_the_sort_flags_follow_the_sort_strings() -> None:
    tree = cdb_writer.add_track(nano7(), new_track(sort_title="a", sort_album="b", sort_artist="c"))
    assert header_of(tree, 20)[0x134:0x137] == bytes([FILLER & 0xFE | 1] * 3)
    tree = cdb_writer.add_track(nano7(), new_track())
    assert header_of(tree, 20)[0x134:0x137] == bytes([FILLER & 0xFE] * 3)


def test_the_master_gets_one_item_in_every_dataset_that_holds_it() -> None:
    tree = cdb_writer.add_track(nano7(), new_track(date_added=None))
    played = {(p.dataset_kind, p.is_master): p.track_ids for p in entries.read_playlists(tree)}
    assert played[2, True] == played[3, True] == (10, 11, 12, 13, 14, 20)
    nodes = cdb_writer._parse(tree)
    for kind, master in cdb_writer._playlists(nodes, (2, 3)):
        item = cdb_writer._items(master)[-1]
        assert (kind, item.u32(0x18), item.u32(0x1C), item.u32(0x0C)) == (kind, 20, 0, 1)
        assert item.header[0x2C:0x34] == le(5020, 8)
        assert item.header[0x3C:0x44] == le(0x500 + 5, 8)  # one more than the largest before
        assert item.children[0].tail[:4] == le(5)
    only = cdb_writer.add_track(nano6(), new_track())
    assert [p.dataset_kind for p in entries.read_playlists(only)] == [3]


def test_a_tree_without_tracks_has_no_template_to_add_from() -> None:
    empty = build(Master([SONGS[0]]))
    stripped = cdb_writer.remove_track(empty, 10)
    with pytest.raises(FormatError, match="no track to use as a template"):
        cdb_writer.add_track(stripped, new_track())


@pytest.mark.parametrize(
    ("nano7", "extended_mhods", "word_at_168"), [(True, True, 1), (False, False, 0x20)]
)
def test_the_first_track_of_an_empty_library_needs_only_the_model(
    nano7: bool, extended_mhods: bool, word_at_168: int
) -> None:
    empty = cdb_writer.remove_track(build(Master([SONGS[0]]), extended=nano7), 10)
    tree = cdb_writer.add_track(empty, new_track(), nano7=nano7)
    cdb_writer.check_tree(tree)
    (only,) = entries.read_tracks(tree)
    assert (only.track_id, only.title) == (new_track().track_id, new_track().title)
    header = header_of(tree, only.track_id)
    assert int.from_bytes(header[0x168:0x16C], "little") == word_at_168
    assert int.from_bytes(header[0xD0:0xD4], "little") == 1
    assert header[0x7E:0x80] == b"\xff\xff"
    assert (19 in mhods_of(tree, only.track_id)) is extended_mhods
    for _, master in masters(tree):
        assert len(cdb_writer._items(master)) == 1


def test_the_new_item_is_placed_where_a_full_sort_would_put_it() -> None:
    songs = [*SONGS, Song(20, "delta", "Vic", "Delta Album", "Jazz")]
    tree = cdb_writer.add_track(nano7(), new_track())
    for kind in (2, 3):
        for sort_type in (3, 4, 5, 7, 0x12):
            assert index_of(tree, kind, sort_type) == (
                expected_index(songs, sort_type),
                expected_jump(songs, sort_type),
            ), (kind, sort_type)
    cdb_writer.check_tree(tree)


def test_a_new_artist_that_sorts_before_the_sort_override_goes_first() -> None:
    songs = [*SONGS, Song(20, "Delta", "Abbey", "Delta Album", "Jazz")]
    tree = cdb_writer.add_track(nano7(), new_track(artist="Abbey"))
    assert index_of(tree, 3, 5)[0][0] == 5  # before "Abe" (a sort artist of another track)
    assert index_of(tree, 3, 5) == (expected_index(songs, 5), expected_jump(songs, 5))


def test_accents_and_case_are_folded_in_the_key() -> None:
    songs = [Song(1, "Zeta"), Song(2, "Émile")]
    spec = Master(
        songs,
        indexes=True,
        order_override={3: [1, 0]},
        jump_override={3: [(ord("E"), 0, 1), (ord("Z"), 1, 1)]},
    )
    added = cdb_writer.add_track(
        build(spec), new_track(title="eagle", artist="", album="", genre="")
    )
    assert index_of(added, 3, 3)[0] == [2, 1, 0]  # eagle, Émile, Zeta
    assert index_of(added, 3, 3)[1] == [(ord("E"), 0, 2), (ord("Z"), 2, 1)]


@pytest.mark.parametrize(
    ("runs", "title", "expected_runs"),
    [
        # joins the run before it
        ([(65, 0, 1), (66, 1, 1)], "a2", [(65, 0, 2), (66, 2, 1)]),
        # joins the run that starts at its slot
        ([(65, 0, 1), (66, 1, 1)], "b", [(65, 0, 1), (66, 1, 2)]),
        # opens a run between two others
        ([(65, 0, 1), (67, 1, 1)], "b", [(65, 0, 1), (66, 1, 1), (67, 2, 1)]),
        # a slot inside a run of another letter moves to the end of that run
        ([(90, 0, 2)], "aa", [(90, 0, 2), (65, 2, 1)]),
    ],
)
def test_the_jump_table_follows_an_insertion(runs: Runs, title: str, expected_runs: Runs) -> None:
    songs = [Song(1, "a"), Song(2, "c")]
    spec = Master(songs, indexes=True, order_override={3: [0, 1]}, jump_override={3: runs})
    tree = build(spec)
    added = cdb_writer.add_track(tree, new_track(title=title, artist="", album="", genre=""))
    assert index_of(added, 3, 3)[1] == expected_runs
    assert cdb_writer.remove_track(added, 20) == tree


# --- remove_track --------------------------------------------------------------------------


@pytest.mark.parametrize("make", [nano7, nano6])
def test_adding_then_removing_a_track_restores_the_tree_byte_for_byte(
    make: Callable[[], bytes],
) -> None:
    tree = make()
    for new in (new_track(), new_track(title="aaa", artist="", album="", genre="")):
        added = cdb_writer.add_track(tree, new)
        assert added != tree
        assert cdb_writer.remove_track(added, 20) == tree


def test_removing_a_track_removes_its_items_everywhere_and_renumbers_the_rest() -> None:
    songs = [s for s in SONGS if s.track_id != 12]
    mine = mhyp(0xBB00, "Mine", [mhip(10, 0, 1), mhip(12, 1, 2), mhip(14, 2, 3)])
    odd = mhyp(
        0xCC00, "Odd", [mhip(12, 0, 1, odd_position=True), mhip(13, 1, 2, odd_position=True)]
    )
    unrelated = mhyp(0xDD00, "Other", [mhip(13, 0, 1)])
    tree = build(Master(SONGS, indexes=True), user=[mine, unrelated], special=[odd])
    removed = cdb_writer.remove_track(tree, 12)
    by_name = {p.name: p.track_ids for p in entries.read_playlists(removed)}
    assert by_name == {
        "Pod": (10, 11, 13, 14),
        "Mine": (10, 14),
        "Other": (13,),
        "Odd": (13,),
    }
    assert [t.track_id for t in entries.read_tracks(removed)] == [10, 11, 13, 14]
    for kind in (2, 3):
        for sort_type in (3, 4, 5, 7, 0x12):
            assert index_of(removed, kind, sort_type) == (
                expected_index(songs, sort_type),
                expected_jump(songs, sort_type),
            )
    # an item whose stored position was not its place keeps what it had
    nodes = cdb_writer._parse(removed)
    odd_item = cdb_writer._items(cdb_writer._playlists(nodes, (5,))[0][1])[0]
    assert odd_item.children[0].tail[:4] == le(1 + 7)


def test_removing_a_track_that_is_in_no_playlist_changes_only_the_track_list() -> None:
    tracks = dataset(1, b"mhlt", [mhit(SONGS[0], extended=True), mhit(SONGS[1], extended=True)])
    master = mhyp(0xAA00, "Pod", [mhip(10, 0, 1)], master=True)
    tree = tracks + dataset(3, b"mhlp", [master])
    removed = cdb_writer.remove_track(tree, 11)
    cdb_writer.check_tree(removed)
    assert [t.track_id for t in entries.read_tracks(removed)] == [10]
    assert removed.endswith(dataset(3, b"mhlp", [master]))


def test_an_item_without_a_position_is_left_alone() -> None:
    bare = bytearray(mhip(11, 1, 2))
    bare[8:12] = le(0x4C)
    bare[0x0C:0x10] = le(0)
    tree = build(
        Master(SONGS),
        user=[mhyp(0xBB00, "Mine", [mhip(10, 0, 1), bytes(bare[:0x4C]), mhip(14, 2, 3)])],
    )
    removed = cdb_writer.remove_track(tree, 10)
    assert {p.name: p.track_ids for p in entries.read_playlists(removed)}["Mine"] == (11, 14)


# --- playlists -----------------------------------------------------------------------------


def test_a_playlist_is_added_to_dataset_3_and_to_dataset_2_when_there_is_one() -> None:
    for tree, kinds in ((nano7(), [2, 3]), (nano6(), [3])):
        added = cdb_writer.add_playlist(
            tree, "Mix", [11, 13, 11], persistent_id=0x1234, created=WHEN
        )
        cdb_writer.check_tree(added)
        mixes = [p for p in entries.read_playlists(added) if p.name == "Mix"]
        assert [p.dataset_kind for p in mixes] == kinds
        for mix in mixes:
            assert (mix.track_ids, mix.persistent_id, mix.is_master) == (
                (11, 13, 11),
                0x1234,
                False,
            )
        nodes = cdb_writer._parse(added)
        playlist = cdb_writer._playlists(nodes, (3,))[-1][1]
        assert playlist.u32(0x18) == playlist.u32(0x58) == WHEN_MAC
        assert playlist.u32(0x50) == 0
        assert [c.u32(12) for c in playlist.children[:3]] == [1, 100, 102]
        assert playlist.children[1].tail == b"V" * 624  # the master's display preferences
        assert [i.u32(0x1C) for i in cdb_writer._items(playlist)] == [WHEN_MAC] * 3
        assert cdb_writer.remove_playlist(added, 0x1234) == tree


def test_a_playlist_can_be_empty_and_is_removed_from_the_special_dataset_too() -> None:
    tree = build(Master(SONGS), special=[mhyp(0x77, "Special", [mhip(10, 0, 1)])])
    added = cdb_writer.add_playlist(tree, "Empty", [], persistent_id=9, created=WHEN)
    assert cdb_writer.remove_playlist(added, 9) == tree
    gone = cdb_writer.remove_playlist(tree, 0x77)
    assert [p.name for p in entries.read_playlists(gone)] == ["Pod", "Pod"]


def test_playlist_arguments_are_checked() -> None:
    tree = nano7()
    with pytest.raises(ValueError, match="non-zero 64-bit"):
        cdb_writer.add_playlist(tree, "x", [], persistent_id=0, created=WHEN)
    with pytest.raises(ValueError, match="unknown tracks"):
        cdb_writer.add_playlist(tree, "x", [10, 99], persistent_id=3, created=WHEN)
    with pytest.raises(ValueError, match="already exists"):
        cdb_writer.add_playlist(tree, "x", [], persistent_id=0xAA00, created=WHEN)
    with pytest.raises(ValueError, match="master playlist cannot be removed"):
        cdb_writer.remove_playlist(tree, 0xAA00)
    with pytest.raises(ValueError, match="no playlist"):
        cdb_writer.remove_playlist(tree, 5)


def test_a_tree_without_a_master_cannot_receive_a_playlist() -> None:
    headless = dataset(1, b"mhlt", [mhit(SONGS[0], extended=True)]) + dataset(
        3, b"mhlp", [mhyp(1, "Only", [])]
    )
    with pytest.raises(FormatError, match="no master playlist"):
        cdb_writer.add_playlist(headless, "x", [], persistent_id=3, created=WHEN)
    no_playlists = dataset(1, b"mhlt", [mhit(SONGS[0], extended=True)])
    with pytest.raises(FormatError, match="no master playlist"):
        cdb_writer.add_playlist(no_playlists, "x", [], persistent_id=3, created=WHEN)


# --- argument and structure errors ---------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"title": ""}, "title and a location"),
        ({"location": ""}, "title and a location"),
        ({"file_type": ""}, "one to four ASCII"),
        ({"file_type": "ABCDE"}, "one to four ASCII"),
        ({"file_type": "ñ"}, "one to four ASCII"),
        ({"rating": 101}, "between 0 and 100"),
        ({"size": 2**32}, "size must fit"),
        ({"track_id": -1}, "track_id must fit"),
        ({"dbid": 2**64}, "dbid must fit"),
        ({"sample_rate": 0}, "16 bits"),
        ({"artwork_count": 2**16}, "16 bits"),
    ],
)
def test_a_new_track_with_a_bad_value_is_refused(fields: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        cdb_writer.add_track(nano7(), new_track(**fields))


def test_dates_outside_what_a_device_holds_are_refused() -> None:
    with pytest.raises(ValueError, match="outside what an iPod date can hold"):
        cdb_writer.add_track(nano7(), new_track(date_added=datetime(1900, 1, 1, tzinfo=UTC)))


def test_a_duplicate_track_or_a_missing_one_is_refused() -> None:
    with pytest.raises(ValueError, match="already exists"):
        cdb_writer.add_track(nano7(), new_track(track_id=11))
    with pytest.raises(ValueError, match="already exists"):
        cdb_writer.add_track(nano7(), new_track(track_id=99, dbid=1011))
    with pytest.raises(ValueError, match="no track 99"):
        cdb_writer.remove_track(nano7(), 99)


def test_a_template_with_another_header_size_is_refused() -> None:
    short = bytearray(mhit(SONGS[0], extended=True))
    short[4:8] = le(0x200)
    short[8:12] = le(len(short) - 0x70)
    tree = dataset(1, b"mhlt", [bytes(short[:0x200]) + bytes(short[0x270:])])
    with pytest.raises(FormatError, match="not 0x270"):
        cdb_writer.add_track(tree, new_track())


def test_trees_that_are_not_a_run_of_datasets_are_refused() -> None:
    with pytest.raises(FormatError, match="expected an mhsd"):
        cdb_writer.add_track(b"mhlt" + le(12) + le(12), new_track())
    tree = bytearray(nano6())
    tree[0x60 + 4 : 0x60 + 8] = le(4)  # the list header of the first dataset: too short
    with pytest.raises(FormatError, match="no valid list"):
        cdb_writer.remove_track(bytes(tree), 10)
    stub = b"mhsd" + le(0x60) + le(0x60) + le(1) + bytes(0x50)
    with pytest.raises(FormatError, match="no valid list"):
        cdb_writer.remove_track(stub, 10)


def test_a_tree_without_a_track_dataset_or_with_two_is_refused() -> None:
    albums = dataset(4, b"mhla", [])
    with pytest.raises(FormatError, match="no track dataset"):
        cdb_writer.add_track(albums, new_track())
    tracks = dataset(1, b"mhlt", [mhit(SONGS[0], extended=True)])
    with pytest.raises(FormatError, match="more than one dataset"):
        cdb_writer.add_track(tracks + tracks, new_track())


def test_a_master_with_an_index_of_an_unknown_sort_type_is_refused() -> None:
    odd = mhyp(0xAA00, "Pod", [mhip(10, 0, 1)], master=True, extra=[mhod_index(36, [0])])
    tree = dataset(1, b"mhlt", [mhit(SONGS[0], extended=True)]) + dataset(3, b"mhlp", [odd])
    with pytest.raises(FormatError, match="unsupported type 36"):
        cdb_writer.add_track(tree, new_track())


# --- check_tree ----------------------------------------------------------------------------


def poke(offset: int, value: bytes) -> Callable[[bytearray], None]:
    def apply(tree: bytearray) -> None:
        tree[offset : offset + len(value)] = value

    return apply


def locate(tree: bytes, tag: bytes, nth: int = 0, after: int = 0) -> int:
    offset = after - 1
    for _ in range(nth + 1):
        offset = tree.index(tag, offset + 1)
    return offset


INDEX_3 = b"mhod" + le(24) + le(72 + 4 * 4) + le(52)
JUMP_3 = b"mhod" + le(24) + le(40 + 12 * 4) + le(53)


def tamper_index(tree: bytearray) -> None:
    at = locate(bytes(tree), INDEX_3)
    tree[at + 72 : at + 76] = le(1)  # the first entry now repeats the second


def tamper_jump_gap(tree: bytearray) -> None:
    at = locate(bytes(tree), JUMP_3)
    tree[at + 40 + 4 : at + 40 + 8] = le(1)  # the first run starts at 1


def tamper_jump_total(tree: bytearray) -> None:
    at = locate(bytes(tree), JUMP_3)
    tree[at + 40 + 12 * 3 + 8 : at + 40 + 12 * 3 + 12] = le(5)  # the last run is too long


def tamper_empty_run(tree: bytearray) -> None:
    at = locate(bytes(tree), JUMP_3)
    tree[at + 40 + 8 : at + 40 + 12] = le(0)


def tamper_item_track(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhip")
    tree[at + 0x18 : at + 0x1C] = le(999)


def tamper_item_position(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhip")
    tree[at + 0x4C + 0x18 : at + 0x4C + 0x1C] = le(9)


def tamper_item_count(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhip")
    tree[at + 0x0C : at + 0x10] = le(2)


def tamper_item_child(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhip")
    tree[at + 0x4C : at + 0x50] = b"mhxx"


def tamper_playlist_mhips(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhyp")
    tree[at + 0x10 : at + 0x14] = le(9)


def tamper_playlist_child(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhyp")
    first = at + 0xB8
    tree[first : first + 4] = b"mhxx"


def tamper_track_mhods(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhit")
    tree[at + 0x0C : at + 0x10] = le(99)


def tamper_track_child(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhit")
    tree[at + 0x270 : at + 0x274] = b"mhxx"


def tamper_string(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhit") + 0x270
    tree[at + 0x1C : at + 0x20] = le(1)  # the length no longer matches the mhod


def tamper_track_id(tree: bytearray) -> None:
    second = locate(bytes(tree), b"mhit", 1)
    tree[second + 0x10 : second + 0x14] = le(10)


def tamper_dbid(tree: bytearray) -> None:
    second = locate(bytes(tree), b"mhit", 1)
    first = locate(bytes(tree), b"mhit")
    tree[second + 0x70 : second + 0x78] = tree[first + 0x70 : first + 0x78]


def tamper_pid(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhyp", 2)  # the user playlist of dataset 3
    tree[at + 0x1C : at + 0x24] = le(0xAA00, 8)


def tamper_list_count(tree: bytearray) -> None:
    tree[0x60 + 8 : 0x60 + 12] = le(3)  # the album list claims 3 entries


def tamper_list_tag(tree: bytearray) -> None:
    tree[0x60:0x64] = b"mhlt"


def tamper_entry_tag(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhia")
    tree[at : at + 4] = b"mhxx"


def tamper_record(tree: bytearray) -> None:
    at = locate(bytes(tree), b"mhia")
    tree[at + 0x0C : at + 0x10] = le(5)


def tamper_missing_jump(tree: bytearray) -> None:
    at = locate(bytes(tree), JUMP_3)
    tree[at + 12 : at + 16] = le(99)  # an unknown mhod now: the jump table is gone


@pytest.mark.parametrize(
    ("tamper", "message"),
    [
        (tamper_index, "not a permutation"),
        (tamper_jump_gap, "gap or an empty run"),
        (tamper_empty_run, "gap or an empty run"),
        (tamper_jump_total, "does not cover"),
        (tamper_item_track, "missing track"),
        (tamper_item_position, "says position 9"),
        (tamper_item_count, "malformed or points"),
        (tamper_item_child, "holds a"),
        (tamper_playlist_mhips, "does not hold the mhods and items"),
        (tamper_playlist_child, "other than mhod and mhip"),
        (tamper_track_mhods, "does not hold the mhods"),
        (tamper_track_child, "holds a"),
        (tamper_string, "string mhod type 1"),
        (tamper_track_id, "share a track id"),
        (tamper_dbid, "share a track id"),
        (tamper_pid, "same persistent id"),
        (tamper_list_count, "does not hold the list and count"),
        (tamper_list_tag, "does not hold the list and count"),
        (tamper_entry_tag, "are not"),
        (tamper_record, "does not hold the mhods its header says"),
        (tamper_missing_jump, "without their jump tables"),
    ],
)
def test_check_tree_finds_each_kind_of_inconsistency(
    tamper: Callable[[bytearray], None], message: str
) -> None:
    mine = mhyp(0xBB00, "Mine", [mhip(10, 0, 1)])
    spec = Master(SONGS[:4], indexes=True)
    base = build(spec, user=[mine])
    albums = dataset(4, b"mhla", [b"mhia" + le(0x58) + le(0x58) + le(0) + bytes(0x48)])
    tree = bytearray(albums + base[len(dataset(4, b"mhla", [])) :])
    cdb_writer.check_tree(bytes(tree))
    tamper(tree)
    with pytest.raises(FormatError, match=message):
        cdb_writer.check_tree(bytes(tree))


def test_check_tree_refuses_a_chunk_that_does_not_fit() -> None:
    tree = bytearray(nano6())
    tree[8:12] = le(len(tree) * 2)
    with pytest.raises(FormatError):
        cdb_writer.check_tree(bytes(tree))


def test_check_tree_accepts_unknown_mhods_and_datasets_and_lone_indexes() -> None:
    head = bytearray(mhip(10, 0, 1))
    head[8:12] = le(0x4C + 0x2C + 0x1C)
    head[0x0C:0x10] = le(2)
    item = bytes(head) + mhod_blob(101, bytes(4))
    track = bytearray(mhit(SONGS[0], extended=False))
    extra = mhod_blob(99, bytes(8))
    track[8:12] = le(len(track) + len(extra))
    track[0x0C:0x10] = le(cdb_writer._u32(track, 0x0C) + 1)
    master = mhyp(0xAA00, "Pod", [item], master=True)
    tree = dataset(1, b"mhlt", [bytes(track) + extra]) + dataset(3, b"mhlp", [master])
    cdb_writer.check_tree(tree + dataset(6, b"mhlx", [b"mhxx" + le(12) + le(12)]))


def test_an_index_without_a_jump_table_is_kept_in_step() -> None:
    songs = SONGS[:3]
    items = [mhip(s.track_id, i, i + 1) for i, s in enumerate(songs)]
    master = mhyp(
        0xAA00, "Pod", items, master=True, extra=[mhod_index(3, expected_index(songs, 3))]
    )
    tree = dataset(1, b"mhlt", [mhit(s, extended=True) for s in songs]) + dataset(
        3, b"mhlp", [master]
    )
    added = cdb_writer.add_track(tree, new_track(title="Beta"))
    assert cdb_writer.remove_track(added, 20) == tree
    expected = [*songs, Song(20, "Beta")]
    nodes = cdb_writer._parse(added)
    playlist = cdb_writer._playlists(nodes, (3,))[0][1]
    assert cdb_writer._read_index(playlist.mhods(52)[0])[1] == expected_index(expected, 3)


def test_a_jump_table_that_does_not_cover_the_index_is_refused_on_removal() -> None:
    spec = Master(SONGS[:2], indexes=True, jump_override={3: [(65, 0, 1)]})
    with pytest.raises(FormatError, match="no run for the sorted position"):
        cdb_writer.remove_track(build(spec), SONGS[0].track_id)


def test_playlists_other_than_the_master_are_left_alone_when_a_track_is_added() -> None:
    mine = mhyp(0xBB00, "Mine", [mhip(10, 0, 1)])
    tree = build(Master(SONGS, indexes=True), user=[mine])
    added = cdb_writer.add_track(tree, new_track())
    assert {p.name: p.track_ids for p in entries.read_playlists(added)}["Mine"] == (10,)
    assert cdb_writer.remove_track(added, 20) == tree
