# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tracks and playlists read from the decompressed `iTunesCDB` tree.

The offsets below were taken from the files of a nano 6 and a nano 7 and checked against them
(the opt-in test `tests/test_entries_real.py`): the same layout holds on both. Only the fields a
sync needs are read; the rest of every record is skipped after its lengths are checked.

Records (little endian, offsets from the start of the record):

- `mhit` (a track), header 0x270 bytes on these devices: track id `0x10`, file type `0x18`
  (four ASCII characters, stored reversed), rating `0x1F` (0 to 100), size `0x24`, duration in
  milliseconds `0x28`, track number `0x2C`, year `0x34`, play count `0x50`, last played `0x58`,
  date added `0x68`, database id `0x70` (64 bits), artwork count `0x7C` (16 bits). The child
  `mhod` records follow the header.
- `mhod` (a string, types 1 title, 2 location, 3 album, 4 artist, 5 genre, 22 album artist):
  a 24-byte header whose type is at `0x0C`, then the encoding (1 UTF-16LE, 2 UTF-8) at `0x18`,
  the byte length of the string at `0x1C`, 8 unused bytes and the string at `0x28`. Other mhod
  types (sort keys, playlist preferences, indexes) have other layouts and are skipped.
- `mhyp` (a playlist): mhod count `0x0C`, mhip count `0x10`, master flag `0x14`, persistent id
  `0x1C` (64 bits), then its mhods (the name is type 1) and its mhips.
- `mhip` (a playlist item): track id at `0x18`.

Times are seconds since 1904-01-01 UTC; zero means never.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import tree as tree_module
from ultimatetunes_ipod.itunes.tree import Chunk, Dataset

TRACKS_KIND = 1
PLAYLIST_KINDS = (2, 3, 5)

_MHIT = b"mhit"
_MHOD = b"mhod"
_MHYP = b"mhyp"
_MHIP = b"mhip"
_MHLT = b"mhlt"
_MHLP = b"mhlp"

_MAC_EPOCH = datetime(1904, 1, 1, tzinfo=UTC)

# mhod
_MHOD_HEADER = 24
_MHOD_ENCODING = 0x18
_MHOD_LENGTH = 0x1C
_MHOD_STRING = 0x28
_UTF16LE = 1
_UTF8 = 2
_TITLE, _LOCATION, _ALBUM, _ARTIST, _GENRE, _ALBUM_ARTIST = 1, 2, 3, 4, 5, 22
_STRING_TYPES = frozenset({_TITLE, _LOCATION, _ALBUM, _ARTIST, _GENRE, _ALBUM_ARTIST})

# mhit
_MHIT_MIN_HEADER = 0x80
_MHIT_MHODS = 0x0C
_TRACK_ID = 0x10
_FILE_TYPE = 0x18
_RATING = 0x1F
_SIZE = 0x24
_DURATION = 0x28
_TRACK_NUMBER = 0x2C
_YEAR = 0x34
_PLAY_COUNT = 0x50
_LAST_PLAYED = 0x58
_DATE_ADDED = 0x68
_DBID = 0x70
_ARTWORK_COUNT = 0x7C
_BIT_RATE = 0x38
_RATE_FIXED = 0x3C
_ARTWORK_ID = 0x160
_MAX_RATING = 100

# mhyp, mhip
_MHYP_MIN_HEADER = 0x24
_MHYP_MHODS = 0x0C
_MHYP_MHIPS = 0x10
_MASTER = 0x14
_PERSISTENT_ID = 0x1C
_MHIP_MIN_HEADER = 0x1C
_MHIP_TRACK_ID = 0x18


@dataclass(frozen=True)
class Track:
    dbid: int
    track_id: int
    title: str
    artist: str
    album: str
    album_artist: str
    genre: str
    location: str
    duration_ms: int
    size: int
    file_type: str
    track_number: int
    year: int
    rating: int
    play_count: int
    last_played: datetime | None
    date_added: datetime | None
    has_artwork: bool


@dataclass(frozen=True)
class Playlist:
    dataset_kind: int
    name: str
    persistent_id: int
    track_ids: tuple[int, ...]
    is_master: bool


def _u16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "little")


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")


def _u64(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 8], "little")


def _mac_time(seconds: int) -> datetime | None:
    return None if seconds == 0 else _MAC_EPOCH + timedelta(seconds=seconds)


def _file_type(value: int) -> str:
    raw = value.to_bytes(4, "little")[::-1]
    try:
        return raw.decode("ascii").strip("\x00 ")
    except UnicodeDecodeError as error:
        message = f"the file type {raw!r} is not ASCII"
        raise FormatError(message) from error


def _children(data: bytes, parent: Chunk, tag: bytes) -> Iterator[Chunk]:
    """The consecutive chunks that fill `parent` after its header, all of kind `tag`."""
    offset = parent.offset + parent.header_len
    end = parent.offset + parent.total_len
    while offset < end:
        child = tree_module.chunk_at(data, offset, end)
        if child.tag != tag:
            message = f"expected {tag!r} at {offset}, found {child.tag!r}"
            raise FormatError(message)
        yield child
        offset += child.total_len


def _mhod_string(data: bytes, chunk: Chunk) -> str:
    if chunk.header_len != _MHOD_HEADER or chunk.total_len < _MHOD_STRING:
        message = f"the string mhod at {chunk.offset} has an unexpected header"
        raise FormatError(message)
    encoding = _u32(data, chunk.offset + _MHOD_ENCODING)
    length = _u32(data, chunk.offset + _MHOD_LENGTH)
    if _MHOD_STRING + length != chunk.total_len:
        message = f"the string mhod at {chunk.offset} says {length} bytes but holds a different run"
        raise FormatError(message)
    raw = data[chunk.offset + _MHOD_STRING : chunk.offset + chunk.total_len]
    if encoding == _UTF16LE:
        codec = "utf-16-le"
    elif encoding == _UTF8:
        codec = "utf-8"
    else:
        message = f"the string mhod at {chunk.offset} has unknown encoding {encoding}"
        raise FormatError(message)
    try:
        return raw.decode(codec)
    except UnicodeDecodeError as error:
        message = f"the string mhod at {chunk.offset} is not valid {codec}"
        raise FormatError(message) from error


def _item_strings(data: bytes, item: Chunk, mhod_count: int) -> dict[int, str]:
    """The known string mhods of a track or playlist, by type; the count must match its header."""
    strings: dict[int, str] = {}
    seen = 0
    for child in _children(data, item, _MHOD):
        seen += 1
        kind = _u32(data, child.offset + 12)
        if kind not in _STRING_TYPES:
            continue
        if kind in strings:
            message = f"the mhod type {kind} is repeated in the record at {item.offset}"
            raise FormatError(message)
        strings[kind] = _mhod_string(data, child)
    if seen != mhod_count:
        message = f"the record at {item.offset} says {mhod_count} mhods but holds {seen}"
        raise FormatError(message)
    return strings


def _list_entries(data: bytes, dataset: Dataset, list_tag: bytes, entry_tag: bytes) -> list[Chunk]:
    """The entries of a dataset's list, checked against the count in the list header."""
    if dataset.list_tag != list_tag:
        message = f"dataset kind {dataset.kind} holds {dataset.list_tag!r}, not {list_tag!r}"
        raise FormatError(message)
    outer = tree_module.chunk_at(data, dataset.offset)
    list_offset = dataset.offset + outer.header_len
    list_header_len = _u32(data, list_offset + 4)
    # The list header has no total length, so the entries run to the end of the dataset.
    run = dataset.offset + dataset.total_len - list_offset
    shell = Chunk(list_tag, list_offset, list_header_len, run)
    found = list(_children(data, shell, entry_tag))
    if len(found) != dataset.entries:
        message = (
            f"dataset kind {dataset.kind} says {dataset.entries} entries but holds {len(found)}"
        )
        raise FormatError(message)
    return found


def _track(data: bytes, chunk: Chunk) -> Track:
    if chunk.header_len < _MHIT_MIN_HEADER:
        message = f"the track at {chunk.offset} has a short header"
        raise FormatError(message)
    at = chunk.offset
    rating = data[at + _RATING]
    if rating > _MAX_RATING:
        message = f"the track at {at} has rating {rating}"
        raise FormatError(message)
    strings = _item_strings(data, chunk, _u32(data, at + _MHIT_MHODS))
    return Track(
        dbid=_u64(data, at + _DBID),
        track_id=_u32(data, at + _TRACK_ID),
        title=strings.get(_TITLE, ""),
        artist=strings.get(_ARTIST, ""),
        album=strings.get(_ALBUM, ""),
        album_artist=strings.get(_ALBUM_ARTIST, ""),
        genre=strings.get(_GENRE, ""),
        location=strings.get(_LOCATION, ""),
        duration_ms=_u32(data, at + _DURATION),
        size=_u32(data, at + _SIZE),
        file_type=_file_type(_u32(data, at + _FILE_TYPE)),
        track_number=_u32(data, at + _TRACK_NUMBER),
        year=_u32(data, at + _YEAR),
        rating=rating,
        play_count=_u32(data, at + _PLAY_COUNT),
        last_played=_mac_time(_u32(data, at + _LAST_PLAYED)),
        date_added=_mac_time(_u32(data, at + _DATE_ADDED)),
        has_artwork=_u16(data, at + _ARTWORK_COUNT) > 0,
    )


def read_tracks(tree: bytes) -> tuple[Track, ...]:
    """The tracks of a decompressed tree, in file order; empty when it has no track dataset."""
    found = [dataset for dataset in tree_module.datasets(tree) if dataset.kind == TRACKS_KIND]
    if len(found) > 1:
        message = "the tree has more than one track dataset"
        raise FormatError(message)
    if not found:
        return ()
    return tuple(_track(tree, chunk) for chunk in _list_entries(tree, found[0], _MHLT, _MHIT))


def _playlist(data: bytes, chunk: Chunk, kind: int) -> Playlist:
    if chunk.header_len < _MHYP_MIN_HEADER:
        message = f"the playlist at {chunk.offset} has a short header"
        raise FormatError(message)
    at = chunk.offset
    track_ids: list[int] = []
    mhods = 0
    end = chunk.offset + chunk.total_len
    offset = chunk.offset + chunk.header_len
    strings: dict[int, str] = {}
    while offset < end:
        child = tree_module.chunk_at(data, offset, end)
        if child.tag == _MHOD:
            mhods += 1
            if _u32(data, child.offset + 12) == _TITLE:
                strings[_TITLE] = _mhod_string(data, child)
        elif child.tag == _MHIP:
            if child.header_len < _MHIP_MIN_HEADER:
                message = f"the playlist item at {offset} has a short header"
                raise FormatError(message)
            track_ids.append(_u32(data, offset + _MHIP_TRACK_ID))
        else:
            message = f"unexpected {child.tag!r} inside the playlist at {at}"
            raise FormatError(message)
        offset += child.total_len
    if mhods != _u32(data, at + _MHYP_MHODS) or len(track_ids) != _u32(data, at + _MHYP_MHIPS):
        message = f"the playlist at {at} does not hold the mhods and items its header says"
        raise FormatError(message)
    return Playlist(
        dataset_kind=kind,
        name=strings.get(_TITLE, ""),
        persistent_id=_u64(data, at + _PERSISTENT_ID),
        track_ids=tuple(track_ids),
        is_master=_u32(data, at + _MASTER) == 1,
    )


def read_playlists(tree: bytes) -> tuple[Playlist, ...]:
    """Every playlist of datasets 2, 3 and 5, in file order.

    A nano 7 stores its master playlist in both dataset 2 and dataset 3; the dataset kind is kept
    so the caller can tell the copies apart.
    """
    result: list[Playlist] = []
    for dataset in tree_module.datasets(tree):
        if dataset.kind in PLAYLIST_KINDS:
            result.extend(
                _playlist(tree, chunk, dataset.kind)
                for chunk in _list_entries(tree, dataset, _MHLP, _MHYP)
            )
    return tuple(result)


@dataclass(frozen=True)
class Extras:
    """What a track record holds beyond `Track` and a rewrite of the library must keep."""

    track_id: int
    artwork_id: int  # the image id in the ArtworkDB; 0 for none
    bit_rate: int  # kilobits per second
    sample_rate: int  # hertz


def read_extras(tree: bytes) -> dict[int, Extras]:
    """The `Extras` of every track, keyed by database id."""
    found = [dataset for dataset in tree_module.datasets(tree) if dataset.kind == TRACKS_KIND]
    if not found:
        return {}
    out: dict[int, Extras] = {}
    for chunk in _list_entries(tree, found[0], _MHLT, _MHIT):
        at = chunk.offset
        has_art_id = chunk.header_len >= _ARTWORK_ID + 4
        out[_u64(tree, at + _DBID)] = Extras(
            track_id=_u32(tree, at + _TRACK_ID),
            artwork_id=_u32(tree, at + _ARTWORK_ID) if has_art_id else 0,
            bit_rate=_u32(tree, at + _BIT_RATE),
            sample_rate=(_u32(tree, at + _RATE_FIXED) >> 16) or 44100,
        )
    return out
