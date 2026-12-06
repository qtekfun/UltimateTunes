# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tracks and playlists read from a synthetic tree built here (invented titles and paths)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import entries
from ultimatetunes_ipod.itunes.entries import Playlist, Track

MAC_EPOCH_TO_2000 = 3_029_529_600  # seconds from 1904-01-01 to 2000-01-01


def le(value: int, size: int = 4) -> bytes:
    return value.to_bytes(size, "little")


def mhod_string(kind: int, text: str, encoding: int = 1) -> bytes:
    return mhod_raw(kind, text.encode("utf-16-le" if encoding == 1 else "utf-8"), encoding)


def mhod_raw(kind: int, raw: bytes, encoding: int) -> bytes:
    body = le(encoding) + le(len(raw)) + bytes(8) + raw
    return b"mhod" + le(24) + le(24 + len(body)) + le(kind) + bytes(8) + body


def mhod_other(kind: int) -> bytes:
    return b"mhod" + le(24) + le(24 + 16) + le(kind) + bytes(8) + bytes(16)


@dataclass(frozen=True)
class TrackSpec:
    mhods: list[bytes] | None = None
    header_len: int = 0x90
    rating: int = 0
    file_type: bytes = b" 3PM"
    artwork: int = 0
    last_played: int = 0
    mhod_count: int | None = None


def mhit(track_id: int = 1, spec: TrackSpec = TrackSpec()) -> bytes:
    mhods, header_len, rating = spec.mhods, spec.header_len, spec.rating
    file_type, artwork, last_played = spec.file_type, spec.artwork, spec.last_played
    mhod_count = spec.mhod_count
    children = [mhod_string(1, "Song")] if mhods is None else mhods
    header = bytearray(0x90)
    header[0:4] = b"mhit"
    header[4:8] = le(header_len)
    header[8:12] = le(header_len + sum(map(len, children)))
    header[0x0C:0x10] = le(len(children) if mhod_count is None else mhod_count)
    header[0x10:0x14] = le(track_id)
    header[0x18:0x1C] = file_type
    header[0x1F] = rating
    header[0x24:0x28] = le(5_000_000)
    header[0x28:0x2C] = le(215_000)
    header[0x2C:0x30] = le(7)
    header[0x34:0x38] = le(1999)
    header[0x50:0x54] = le(3)
    header[0x58:0x5C] = le(last_played)
    header[0x68:0x6C] = le(MAC_EPOCH_TO_2000)
    header[0x70:0x78] = le(0xFEDCBA9876543210, 8)
    header[0x7C:0x7E] = le(artwork, 2)
    return bytes(header[:header_len]) + b"".join(children)


def mhip(track_id: int, header_len: int = 76) -> bytes:
    header = bytearray(header_len)
    header[0:4] = b"mhip"
    header[4:8] = le(header_len)
    header[8:12] = le(header_len)
    header[0x18:0x1C] = le(track_id)
    return bytes(header)


@dataclass(frozen=True)
class ListSpec:
    master: bool = False
    pid: int = 0x1122334455667788
    extra: bytes = b""
    mhod_count: int | None = None
    mhip_count: int | None = None
    header_len: int = 0x30


def mhyp(name: str | None, track_ids: list[int], spec: ListSpec = ListSpec()) -> bytes:
    master, pid, extra = spec.master, spec.pid, spec.extra
    mhod_count, mhip_count, header_len = spec.mhod_count, spec.mhip_count, spec.header_len
    children = [mhod_other(100)] if name is None else [mhod_string(1, name), mhod_other(100)]
    body = b"".join(children) + b"".join(mhip(i) for i in track_ids) + extra
    header = bytearray(0x30)
    header[0:4] = b"mhyp"
    header[4:8] = le(header_len)
    header[8:12] = le(header_len + len(body))
    header[0x0C:0x10] = le(len(children) if mhod_count is None else mhod_count)
    header[0x10:0x14] = le(len(track_ids) if mhip_count is None else mhip_count)
    header[0x14:0x18] = le(int(master))
    header[0x1C:0x24] = le(pid, 8)
    return bytes(header[:header_len]) + body


def dataset(kind: int, list_tag: bytes, items: list[bytes], count: int | None = None) -> bytes:
    list_header = list_tag + le(0x5C) + le(len(items) if count is None else count) + bytes(0x50)
    body = list_header + b"".join(items)
    return b"mhsd" + le(16) + le(16 + len(body)) + le(kind) + body


def tracks_dataset(items: list[bytes], count: int | None = None) -> bytes:
    return dataset(1, b"mhlt", items, count)


# --- tracks ---------------------------------------------------------------------------------


def test_every_field_of_a_track_is_read() -> None:
    track = mhit(
        42,
        TrackSpec(
            mhods=[
                mhod_string(1, "Título ñ"),
                mhod_string(4, "Artist"),
                mhod_string(3, "Album", encoding=2),
                mhod_string(5, "Genre"),
                mhod_string(22, "Album Artist"),
                mhod_string(2, ":iPod_Control:Music:F07:ABCD.m4a"),
                mhod_other(28),
            ],
            rating=80,
            file_type=b" A4M",
            artwork=1,
            last_played=MAC_EPOCH_TO_2000 + 86_400,
        ),
    )
    assert entries.read_tracks(tracks_dataset([track])) == (
        Track(
            dbid=0xFEDCBA9876543210,
            track_id=42,
            title="Título ñ",
            artist="Artist",
            album="Album",
            album_artist="Album Artist",
            genre="Genre",
            location=":iPod_Control:Music:F07:ABCD.m4a",
            duration_ms=215_000,
            size=5_000_000,
            file_type="M4A",
            track_number=7,
            year=1999,
            rating=80,
            play_count=3,
            last_played=datetime(2000, 1, 2, tzinfo=UTC),
            date_added=datetime(2000, 1, 1, tzinfo=UTC),
            has_artwork=True,
        ),
    )


def test_missing_strings_are_empty_and_zero_times_mean_never() -> None:
    (track,) = entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=[]))]))
    assert (track.title, track.artist, track.album, track.genre, track.location) == ("",) * 5
    assert track.album_artist == ""
    assert track.last_played is None
    assert not track.has_artwork


def test_tracks_keep_file_order_and_other_datasets_are_ignored() -> None:
    other = dataset(4, b"mhla", [])
    tree = other + tracks_dataset([mhit(5), mhit(3), mhit(9)])
    assert [t.track_id for t in entries.read_tracks(tree)] == [5, 3, 9]


def test_a_tree_without_tracks_gives_none() -> None:
    assert entries.read_tracks(dataset(4, b"mhla", [])) == ()
    assert entries.read_tracks(b"") == ()


def test_two_track_datasets_are_refused() -> None:
    with pytest.raises(FormatError, match="more than one"):
        entries.read_tracks(tracks_dataset([]) + tracks_dataset([]))


def test_the_track_count_in_the_list_header_must_match() -> None:
    with pytest.raises(FormatError, match="says 2 entries but holds 1"):
        entries.read_tracks(tracks_dataset([mhit()], count=2))


def test_a_track_list_that_is_not_an_mhlt_is_refused() -> None:
    with pytest.raises(FormatError, match="not b'mhlt'"):
        entries.read_tracks(dataset(1, b"mhlp", []))


def test_something_other_than_an_mhit_in_the_list_is_refused() -> None:
    with pytest.raises(FormatError, match="expected b'mhit'"):
        entries.read_tracks(tracks_dataset([mhip(1)]))


def test_a_track_with_a_short_header_is_refused() -> None:
    with pytest.raises(FormatError, match="short header"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(header_len=0x40, mhods=[]))]))


def test_a_rating_above_one_hundred_is_refused() -> None:
    with pytest.raises(FormatError, match="rating 101"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(rating=101))]))


def test_a_file_type_that_is_not_ascii_is_refused() -> None:
    with pytest.raises(FormatError, match="not ASCII"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(file_type=b"\xff\xfe\xfd\xfc"))]))


def test_a_file_type_of_zero_is_empty() -> None:
    (track,) = entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(file_type=bytes(4)))]))
    assert track.file_type == ""


def test_the_mhod_count_of_a_track_must_match() -> None:
    with pytest.raises(FormatError, match="says 3 mhods but holds 1"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhod_count=3))]))


def test_a_repeated_string_type_is_refused() -> None:
    mhods = [mhod_string(1, "a"), mhod_string(1, "b")]
    with pytest.raises(FormatError, match="repeated"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=mhods))]))


def test_a_child_of_a_track_that_is_not_an_mhod_is_refused() -> None:
    with pytest.raises(FormatError, match="expected b'mhod'"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=[mhip(1)]))]))


def break_mhod(change: Callable[[bytearray], None]) -> bytes:
    raw = bytearray(mhod_string(1, "abcd"))
    change(raw)
    return bytes(raw)


def test_a_string_with_an_inconsistent_length_is_refused() -> None:
    longer = break_mhod(lambda raw: raw.__setitem__(slice(0x1C, 0x20), le(100)))
    shorter = break_mhod(lambda raw: raw.__setitem__(slice(0x1C, 0x20), le(2)))
    for bad in (longer, shorter):
        with pytest.raises(FormatError, match=r"says \d+ bytes"):
            entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=[bad]))]))


def test_a_string_mhod_with_an_odd_header_is_refused() -> None:
    wrong_header = break_mhod(lambda raw: raw.__setitem__(slice(4, 8), le(28)))
    too_short = b"mhod" + le(24) + le(30) + le(1) + bytes(14)
    for bad in (wrong_header, too_short):
        with pytest.raises(FormatError, match="unexpected header"):
            entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=[bad]))]))


def test_an_unknown_string_encoding_is_refused() -> None:
    bad = break_mhod(lambda raw: raw.__setitem__(slice(0x18, 0x1C), le(7)))
    with pytest.raises(FormatError, match="unknown encoding 7"):
        entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=[bad]))]))


def test_strings_that_do_not_decode_are_refused() -> None:
    lone_surrogate = break_mhod(lambda raw: raw.__setitem__(slice(0x28, 0x2A), b"\x00\xd8"))
    bad_utf8 = mhod_string(1, "x", encoding=2)[:-1] + b"\xff"
    odd = mhod_raw(1, b"a\x00b", 1)  # 3 bytes: not a whole number of UTF-16 units
    for bad in (lone_surrogate, bad_utf8, odd):
        with pytest.raises(FormatError, match="not valid utf"):
            entries.read_tracks(tracks_dataset([mhit(spec=TrackSpec(mhods=[bad]))]))


# --- playlists ------------------------------------------------------------------------------


def test_playlists_come_from_datasets_2_3_and_5_with_their_track_order() -> None:
    tree = (
        tracks_dataset([mhit()])
        + dataset(2, b"mhlp", [mhyp("Library", [30, 10, 20], ListSpec(master=True, pid=1))])
        + dataset(3, b"mhlp", [mhyp("Library", [30, 10, 20], ListSpec(master=True, pid=1))])
        + dataset(
            5, b"mhlp", [mhyp("Música", [], ListSpec(pid=2)), mhyp(None, [10], ListSpec(pid=3))]
        )
        + dataset(4, b"mhla", [])
    )
    assert entries.read_playlists(tree) == (
        Playlist(2, "Library", 1, (30, 10, 20), is_master=True),
        Playlist(3, "Library", 1, (30, 10, 20), is_master=True),
        Playlist(5, "Música", 2, (), is_master=False),
        Playlist(5, "", 3, (10,), is_master=False),
    )


def test_a_tree_without_playlists_gives_none() -> None:
    assert entries.read_playlists(tracks_dataset([mhit()])) == ()


def test_a_playlist_list_that_is_not_an_mhlp_is_refused() -> None:
    with pytest.raises(FormatError, match="not b'mhlp'"):
        entries.read_playlists(dataset(3, b"mhlt", []))


def test_a_playlist_list_with_the_wrong_count_is_refused() -> None:
    with pytest.raises(FormatError, match="says 2 entries but holds 1"):
        entries.read_playlists(dataset(3, b"mhlp", [mhyp("a", [])], count=2))


def test_a_playlist_with_a_short_header_is_refused() -> None:
    with pytest.raises(FormatError, match="short header"):
        entries.read_playlists(dataset(3, b"mhlp", [mhyp("a", [], ListSpec(header_len=0x20))]))


def test_playlist_counts_must_match_what_it_holds() -> None:
    for bad in (
        mhyp("a", [1, 2], ListSpec(mhip_count=3)),
        mhyp("a", [1], ListSpec(mhod_count=5)),
    ):
        with pytest.raises(FormatError, match="does not hold"):
            entries.read_playlists(dataset(3, b"mhlp", [bad]))


def test_a_playlist_with_a_foreign_child_is_refused() -> None:
    bad = mhyp("a", [], ListSpec(extra=mhit(spec=TrackSpec(mhods=[]))))
    with pytest.raises(FormatError, match="unexpected b'mhit'"):
        entries.read_playlists(dataset(3, b"mhlp", [bad]))


def test_a_playlist_item_with_a_short_header_is_refused() -> None:
    raw = bytearray(mhyp("a", [1]))
    start = raw.index(b"mhip")
    raw[start + 4 : start + 8] = le(16)
    with pytest.raises(FormatError, match="short header"):
        entries.read_playlists(dataset(3, b"mhlp", [bytes(raw)]))


def test_a_playlist_that_overruns_its_dataset_is_refused() -> None:
    raw = bytearray(mhyp("a", []))
    raw[8:12] = le(len(raw) + 10)
    with pytest.raises(FormatError, match="impossible lengths"):
        entries.read_playlists(dataset(3, b"mhlp", [bytes(raw)]))
