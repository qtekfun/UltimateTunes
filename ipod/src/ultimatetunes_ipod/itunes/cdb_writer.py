# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit the decompressed `iTunesCDB` tree: add and remove tracks and playlists.

Every function takes the tree bytes (what `container.body` returns) and returns a new tree; the
caller seals it with `container.seal`. The tree is parsed into a small node model, edited and
written back with every enclosing length recomputed, so an untouched tree round-trips byte for
byte. Layouts were learnt from a nano 6 and a nano 7 (opt-in test `tests/test_cdb_writer_real.py`):

- A track (`mhit`, header `0x270`) is built from a template, the last track of the tree: its
  header is copied, the per-file fields are set from `NewTrack`, and the fields that describe the
  analysis of another file (gapless data, play counts, ...) are cleared. The child `mhod` strings
  follow the order the device vendor writes (title, artist, album, genre, location, ...); a tree
  whose template carries the empty `mhod` types 19, 20 and 22 (nano 7) gets them too. The first
  track of an empty library has no template: it starts from the few words that every track of a
  nano 6 or of a nano 7 had in common.
- The master playlist (`mhyp` with the master flag) lists every track as an `mhip` whose only child
  is an `mhod` type 100 holding the zero-based position. A nano 7 keeps the master in datasets 2
  and 3 and, in each, sorted indexes of it (`mhod` 52, one per sort type, each with an `mhod` 53
  jump table of first letters); both are kept consistent. A nano 6 has neither.
- User playlists live in dataset 3 and, when the tree has dataset 2, in dataset 2 as well.

Not written (see `NewTrack`): the album and artist records (datasets 4 and 8) and the
ArtworkDB; a track only points at them by id.
"""

import struct
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import tree as tree_module
from ultimatetunes_ipod.itunes.tree import Chunk

_MAC_EPOCH = datetime(1904, 1, 1, tzinfo=UTC)
_U16_MAX = 0xFFFF
_U32_MAX = 0xFFFFFFFF
_MAX_RATING = 100
_FILE_TYPE_MAX = 4
_U64_MASK = 0xFFFFFFFFFFFFFFFF

_TRACKS = 1
_PLAYLIST_KINDS = (2, 3, 5)
_MIRRORED_KINDS = (2, 3)
_LIST_MIN = 12

_MHOD = b"mhod"
_MHIP = b"mhip"
_MHSD = b"mhsd"

_MHIT_HEADER = 0x270
_MHIP_HEADER = 0x4C
_MHOD_HEADER = 0x18

# mhod types
_TITLE, _LOCATION, _ALBUM, _ARTIST, _GENRE, _FILE_KIND, _COMPOSER = 1, 2, 3, 4, 5, 6, 12
_EMPTY_19, _EMPTY_20, _ALBUM_ARTIST = 19, 20, 22
_SORT_ARTIST, _SORT_TITLE, _SORT_ALBUM = 23, 27, 28
_PLAYLIST_VIEW, _PLAYLIST_PREFS = 100, 102
_INDEX, _JUMP = 52, 53
_STRING_TYPES = frozenset(
    {1, 2, 3, 4, 5, 6, 8, 12, 14, 19, 20, 22, 23, 27, 28, 29, 30}
)  # string mhods seen in real files, plus the other sort keys

# Sorted-index sort types of the master playlist: the (sort override, plain) mhod types of the key.
_INDEX_KEYS: dict[int, tuple[int | None, int]] = {
    3: (_SORT_TITLE, _TITLE),
    4: (_SORT_ALBUM, _ALBUM),
    5: (_SORT_ARTIST, _ARTIST),
    7: (None, _GENRE),
    0x12: (None, _COMPOSER),
}
_INDEX_PREFIX = 72  # mhod 52: header 24, sort type, count, 40 zero bytes
_JUMP_PREFIX = 40  # mhod 53: header 24, sort type, count, 8 zero bytes
_JUMP_ENTRY = 12  # letter, first position, count

# mhit offsets
_T_MHODS = 0x0C
_T_ID = 0x10
_T_FLAGS = 0x1C
_T_RATING = 0x1F
_T_MODIFIED = 0x20
_T_SIZE = 0x24
_T_DURATION = 0x28
_T_NUMBER = 0x2C
_T_YEAR = 0x34
_T_BITRATE = 0x38
_T_RATE_FIXED = 0x3C
_T_ADDED = 0x68
_T_DBID = 0x70
_T_ARTWORK = 0x7C
_T_RATE_FLOAT = 0x88
_T_DBID_COPY = 0xA8
_T_ALBUM_ID = 0x120
_T_SIZE_COPY = 0x12C
_T_SORT_FLAGS = 0x134
_T_ARTWORK_ID = 0x160
_T_ARTIST_ID = 0x1E0
# Words that describe the analysis or the play history of the template's own file.
_T_CLEARED = (
    (0x50, 0x5C),  # play counts and last played
    (0x80, 0x84),
    (0x8C, 0xA4),
    (0xB8, 0xC0),
    (0xC8, 0xD0),
    (0xF8, 0xFC),
    (0x100, 0x104),
    (0x124, 0x12C),
    (0x138, 0x13C),
    (0x1F4, 0x1F8),
)

# mhyp / mhip offsets
_P_MHODS = 0x0C
_P_MHIPS = 0x10
_P_MASTER = 0x14
_P_CREATED = 0x18
_P_PID = 0x1C
_P_CATEGORY = 0x50
_P_CREATED_AGAIN = 0x58
_I_MHODS = 0x0C
_I_TRACK = 0x18
_I_ADDED = 0x1C
_I_DBID = 0x2C
_I_PID = 0x3C

_FILE_KIND_NAMES = {"MP3": "MPEG audio file", "M4A": "AAC audio file"}


def _u32(data: bytes | bytearray, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")


def _u64(data: bytes | bytearray, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 8], "little")


def _mac_seconds(moment: datetime | None) -> int:
    if moment is None:
        return 0
    seconds = int((moment - _MAC_EPOCH).total_seconds())
    if not 0 <= seconds <= _U32_MAX:
        message = f"{moment.isoformat()} is outside what an iPod date can hold"
        raise ValueError(message)
    return seconds


@dataclass(frozen=True)
class NewTrack:
    """The per-track values of a track to add.

    `album_id` and `artist_id` are the ids of the album (dataset 4) and artist (dataset 8)
    records the track belongs to; this module does not create those records, so the caller must
    pass ids that exist (0 when it has none). `artwork_id` is the image id in the ArtworkDB and
    `artwork_count` the number of images the track carries.
    """

    track_id: int
    dbid: int
    title: str
    location: str
    file_type: str
    duration_ms: int
    size: int
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    track_number: int = 0
    year: int = 0
    rating: int = 0
    bitrate_kbps: int = 0
    sample_rate: int = 44100
    date_added: datetime | None = None
    kind_description: str = ""
    sort_title: str = ""
    sort_artist: str = ""
    sort_album: str = ""
    artwork_count: int = 0
    artwork_id: int = 0
    album_id: int = 0
    artist_id: int = 0

    def validate(self) -> None:
        if not (self.title and self.location):
            message = "a track needs a title and a location"
            raise ValueError(message)
        if not 1 <= len(self.file_type) <= _FILE_TYPE_MAX or not self.file_type.isascii():
            message = "the file type must be one to four ASCII characters"
            raise ValueError(message)
        if not 0 <= self.rating <= _MAX_RATING:
            message = "the rating must be between 0 and 100"
            raise ValueError(message)
        for name in (
            "track_id",
            "duration_ms",
            "size",
            "track_number",
            "year",
            "bitrate_kbps",
            "album_id",
            "artist_id",
            "artwork_id",
        ):
            if not 0 <= getattr(self, name) <= _U32_MAX:
                message = f"{name} must fit in 32 bits"
                raise ValueError(message)
        if not 0 <= self.dbid <= _U64_MASK:
            message = "dbid must fit in 64 bits"
            raise ValueError(message)
        if not 0 < self.sample_rate <= _U16_MAX or not 0 <= self.artwork_count <= _U16_MAX:
            message = "the sample rate and the artwork count must fit in 16 bits"
            raise ValueError(message)


@dataclass
class _Node:
    """A chunk: its header bytes, the raw bytes after the header (`mhod` only) and its children."""

    header: bytearray
    tail: bytes = b""
    children: list["_Node"] = field(default_factory=list)

    @property
    def tag(self) -> bytes:
        return bytes(self.header[:4])

    @property
    def size(self) -> int:
        return len(self.header) + len(self.tail) + sum(child.size for child in self.children)

    def write(self, out: bytearray) -> None:
        self.header[8:12] = self.size.to_bytes(4, "little")
        out += self.header
        out += self.tail
        for child in self.children:
            child.write(out)

    def u32(self, offset: int) -> int:
        return _u32(self.header, offset)

    def set_u32(self, offset: int, value: int) -> None:
        self.header[offset : offset + 4] = value.to_bytes(4, "little")

    def mhods(self, kind: int) -> list["_Node"]:
        return [c for c in self.children if c.tag == _MHOD and c.u32(12) == kind]


@dataclass
class _Dataset:
    header: bytearray
    list_header: bytearray
    entries: list[_Node]

    @property
    def kind(self) -> int:
        return _u32(self.header, 12)

    def write(self, out: bytearray) -> None:
        self.list_header[8:12] = len(self.entries).to_bytes(4, "little")
        body = bytearray()
        for entry in self.entries:
            entry.write(body)
        total = len(self.header) + len(self.list_header) + len(body)
        self.header[8:12] = total.to_bytes(4, "little")
        out += self.header
        out += self.list_header
        out += body


def _parse_run(data: bytes, start: int, end: int) -> list[_Node]:
    nodes: list[_Node] = []
    offset = start
    while offset < end:
        chunk = tree_module.chunk_at(data, offset, end)
        nodes.append(_parse_node(data, chunk))
        offset += chunk.total_len
    return nodes


def _parse_node(data: bytes, chunk: Chunk) -> _Node:
    header = bytearray(data[chunk.offset : chunk.offset + chunk.header_len])
    inner = chunk.offset + chunk.header_len
    end = chunk.offset + chunk.total_len
    if chunk.tag == _MHOD:
        return _Node(header, bytes(data[inner:end]))
    return _Node(header, children=_parse_run(data, inner, end))


def _parse(tree: bytes) -> list[_Dataset]:
    datasets: list[_Dataset] = []
    offset = 0
    while offset < len(tree):
        chunk = tree_module.chunk_at(tree, offset)
        if chunk.tag != _MHSD:
            message = f"expected an mhsd at {offset}, found {chunk.tag!r}"
            raise FormatError(message)
        inner = offset + chunk.header_len
        end = offset + chunk.total_len
        list_len = _u32(tree, inner + 4) if inner + _LIST_MIN <= end else 0
        if list_len < _LIST_MIN or inner + list_len > end:
            message = f"the dataset at {offset} holds no valid list"
            raise FormatError(message)
        datasets.append(
            _Dataset(
                bytearray(tree[offset:inner]),
                bytearray(tree[inner : inner + list_len]),
                _parse_run(tree, inner + list_len, end),
            )
        )
        offset = end
    return datasets


def _serialise(datasets: list[_Dataset]) -> bytes:
    out = bytearray()
    for dataset in datasets:
        dataset.write(out)
    return bytes(out)


# -- strings ---------------------------------------------------------------------------------


def _string_mhod(kind: int, text: str) -> _Node:
    raw = text.encode("utf-16-le")
    header = bytearray(_MHOD_HEADER)
    header[:8] = _MHOD + _MHOD_HEADER.to_bytes(4, "little")
    header[12:16] = kind.to_bytes(4, "little")
    tail = struct.pack("<IIII", 1, len(raw), 1, 0) + raw
    return _Node(header, tail)


def _mhod_text(node: _Node) -> str:
    encoding = _u32(node.tail, 0)
    length = _u32(node.tail, 4)
    raw = node.tail[16 : 16 + length]
    return raw.decode("utf-16-le" if encoding == 1 else "utf-8", errors="replace")


def _strings(track: _Node) -> dict[int, str]:
    return {
        child.u32(12): _mhod_text(child)
        for child in track.children
        if child.u32(12) in _STRING_TYPES
    }


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _letter(key: str) -> int:
    first = key[:1].upper()
    return ord(first) if "A" <= first <= "Z" else 0


# -- lookups ---------------------------------------------------------------------------------


def _dataset(datasets: list[_Dataset], kind: int) -> _Dataset | None:
    found = [d for d in datasets if d.kind == kind]
    if len(found) > 1:
        message = f"the tree has more than one dataset of kind {kind}"
        raise FormatError(message)
    return found[0] if found else None


def _tracks(datasets: list[_Dataset]) -> list[_Node]:
    dataset = _dataset(datasets, _TRACKS)
    if dataset is None:
        message = "the tree has no track dataset"
        raise FormatError(message)
    return dataset.entries


def _playlists(datasets: list[_Dataset], kinds: tuple[int, ...]) -> list[tuple[int, _Node]]:
    return [(d.kind, p) for d in datasets if d.kind in kinds for p in d.entries]


def _is_master(playlist: _Node) -> bool:
    return playlist.u32(_P_MASTER) == 1


def _items(playlist: _Node) -> list[_Node]:
    return [child for child in playlist.children if child.tag == _MHIP]


# -- indexes ---------------------------------------------------------------------------------


def _read_index(node: _Node) -> tuple[int, list[int]]:
    count = _u32(node.tail, 4)
    return _u32(node.tail, 0), [_u32(node.tail, _INDEX_PREFIX - 24 + 4 * i) for i in range(count)]


def _write_index(node: _Node, entries: list[int]) -> None:
    prefix = node.tail[8 : _INDEX_PREFIX - 24]
    node.tail = (
        node.tail[:4]
        + len(entries).to_bytes(4, "little")
        + prefix
        + b"".join(e.to_bytes(4, "little") for e in entries)
    )


def _read_jump(node: _Node) -> list[list[int]]:
    count = _u32(node.tail, 4)
    base = _JUMP_PREFIX - 24
    return [
        [_u32(node.tail, base + _JUMP_ENTRY * i + 4 * j) for j in range(3)] for i in range(count)
    ]


def _write_jump(node: _Node, runs: list[list[int]]) -> None:
    prefix = node.tail[8 : _JUMP_PREFIX - 24]
    node.tail = (
        node.tail[:4]
        + len(runs).to_bytes(4, "little")
        + prefix
        + b"".join(struct.pack("<III", *run) for run in runs)
    )


def _index_pairs(playlist: _Node) -> list[tuple[int, _Node, _Node | None]]:
    """Each sorted index of a playlist with its sort type and jump table (if it has one)."""
    jumps = {_u32(j.tail, 0): j for j in playlist.mhods(_JUMP)}
    pairs: list[tuple[int, _Node, _Node | None]] = []
    for node in playlist.mhods(_INDEX):
        sort_type = _u32(node.tail, 0)
        if sort_type not in _INDEX_KEYS:
            message = f"the playlist has a sorted index of unsupported type {sort_type}"
            raise FormatError(message)
        pairs.append((sort_type, node, jumps.get(sort_type)))
    return pairs


def _index_key(sort_type: int, strings: dict[int, str]) -> str:
    override, plain = _INDEX_KEYS[sort_type]
    text = strings.get(override, "") if override is not None else ""
    return _fold(text or strings.get(plain, ""))


def _jump_add(runs: list[list[int]], slot: int, letter: int) -> int:
    """Account for one entry inserted at `slot`; returns the slot to really use.

    A slot strictly inside a run of another letter moves to the end of that run, so a run is never
    split and removing the entry again restores the table exactly.
    """
    inside = next((r for r in runs if r[1] < slot < r[1] + r[2]), None)
    if inside is not None and inside[0] != letter:
        slot = inside[1] + inside[2]
    previous = next((r for r in runs if r[1] < slot <= r[1] + r[2]), None)
    following = next((r for r in runs if r[1] == slot), None)
    target = next((r for r in (previous, following) if r is not None and r[0] == letter), None)
    for run in runs:
        if run[1] >= slot and run is not target:
            run[1] += 1
    if target is None:
        runs.insert(sum(1 for r in runs if r[1] < slot), [letter, slot, 1])
    else:
        target[2] += 1
    return slot


def _jump_remove(runs: list[list[int]], slot: int) -> None:
    run = next((r for r in runs if r[1] <= slot < r[1] + r[2]), None)
    if run is None:
        message = f"the jump table has no run for the sorted position {slot}"
        raise FormatError(message)
    run[2] -= 1
    runs[:] = [r for r in runs if r[2] > 0]
    for run in runs:
        if run[1] > slot:
            run[1] -= 1


def _tracks_by_id(tracks: list[_Node]) -> dict[int, _Node]:
    return {t.u32(_T_ID): t for t in tracks}


def _index_add(
    playlist: _Node, by_id: dict[int, _Node], strings: dict[int, str], position: int
) -> None:
    """Insert the new last item (`position`) of `playlist` into its sorted indexes."""
    items = _items(playlist)
    for sort_type, node, jump in _index_pairs(playlist):
        _, entries = _read_index(node)
        keys = [_index_key(sort_type, _strings(by_id[items[e].u32(_I_TRACK)])) for e in entries]
        key = _index_key(sort_type, strings)
        slot = bisect_right(keys, key)
        if jump is not None:
            runs = _read_jump(jump)
            slot = _jump_add(runs, slot, _letter(key))
            _write_jump(jump, runs)
        entries.insert(slot, position)
        _write_index(node, entries)


def _index_remove(playlist: _Node, removed: list[int]) -> None:
    """Drop the items at the old positions `removed` from the sorted indexes."""
    for _, node, jump in _index_pairs(playlist):
        _, entries = _read_index(node)
        runs = _read_jump(jump) if jump is not None else None
        for position in sorted(removed, reverse=True):
            slot = entries.index(position)
            del entries[slot]
            entries = [e - 1 if e > position else e for e in entries]
            if runs is not None:
                _jump_remove(runs, slot)
        _write_index(node, entries)
        if jump is not None and runs is not None:
            _write_jump(jump, runs)


# -- playlist items --------------------------------------------------------------------------


def _item(track_id: int, dbid: int, added: int, pid: int, position: int) -> _Node:
    header = bytearray(_MHIP_HEADER)
    header[:8] = _MHIP + _MHIP_HEADER.to_bytes(4, "little")
    header[_I_MHODS : _I_MHODS + 4] = (1).to_bytes(4, "little")
    header[_I_TRACK : _I_TRACK + 4] = track_id.to_bytes(4, "little")
    header[_I_ADDED : _I_ADDED + 4] = added.to_bytes(4, "little")
    header[_I_DBID : _I_DBID + 8] = dbid.to_bytes(8, "little")
    header[_I_PID : _I_PID + 8] = pid.to_bytes(8, "little")
    view = bytearray(_MHOD_HEADER)
    view[:8] = _MHOD + _MHOD_HEADER.to_bytes(4, "little")
    view[12:16] = _PLAYLIST_VIEW.to_bytes(4, "little")
    return _Node(header, children=[_Node(view, position.to_bytes(4, "little") + bytes(16))])


def _item_position(item: _Node) -> int | None:
    views = item.mhods(_PLAYLIST_VIEW)
    return _u32(views[0].tail, 0) if views else None


def _next_pid(items: list[_Node]) -> int:
    return (max((_u64(i.header, _I_PID) for i in items), default=0) + 1) & _U64_MASK


def _append_item(playlist: _Node, track: _Node) -> int:
    """Append an item for `track`; returns its position."""
    items = _items(playlist)
    position = len(items)
    item = _item(
        track.u32(_T_ID),
        _u64(track.header, _T_DBID),
        track.u32(_T_ADDED),
        _next_pid(items),
        position,
    )
    playlist.children.append(item)
    playlist.set_u32(_P_MHIPS, position + 1)
    return position


# -- tracks ----------------------------------------------------------------------------------

# Header words with one value in every track read from a real device: (offset, value). The
# per-file fields are not here, `_build_track` sets them.
_BLANK_COMMON = ((0x14, 1), (0x7C, 0xFFFF0000), (0xA4, 1), (0xD0, 1), (0x20C, 2))
_BLANK_NANO6 = ((0xB0, 0x00020000), (0x134, 0x80808000), (0x168, 0x20), (0x214, 0x100))
_BLANK_NANO7 = ((0xB0, 0x00010000), (0x168, 1), (0x194, 0x01000000), (0x1EC, 1))


def _blank_track(*, nano7: bool) -> _Node:
    """The template for the first track of an empty library."""
    header = bytearray(_MHIT_HEADER)
    header[:4] = b"mhit"
    header[4:8] = _MHIT_HEADER.to_bytes(4, "little")
    for offset, value in _BLANK_COMMON + (_BLANK_NANO7 if nano7 else _BLANK_NANO6):
        header[offset : offset + 4] = value.to_bytes(4, "little")
    return _Node(header, children=[_string_mhod(_EMPTY_19, "")] if nano7 else [])


def _build_track(template: _Node, new: NewTrack) -> _Node:
    header = bytearray(template.header)
    if len(header) != _MHIT_HEADER:
        message = (
            f"the template track has a header of {len(header):#x} bytes, not {_MHIT_HEADER:#x}"
        )
        raise FormatError(message)
    for start, end in _T_CLEARED:
        header[start:end] = bytes(end - start)
    added = _mac_seconds(new.date_added)
    packed = {
        _T_ID: new.track_id,
        _T_MODIFIED: added,
        _T_SIZE: new.size,
        _T_DURATION: new.duration_ms,
        _T_NUMBER: new.track_number,
        _T_YEAR: new.year,
        _T_BITRATE: new.bitrate_kbps,
        _T_RATE_FIXED: new.sample_rate << 16,
        _T_ADDED: added,
        _T_SIZE_COPY: new.size,
        _T_ARTWORK_ID: new.artwork_id,
        _T_ALBUM_ID: new.album_id,
        _T_ARTIST_ID: new.artist_id,
    }
    for offset, value in packed.items():
        header[offset : offset + 4] = value.to_bytes(4, "little")
    header[_T_FLAGS : _T_FLAGS + 2] = b"\x01\x01" if new.file_type == "MP3" else b"\x00\x00"
    header[_T_RATING] = new.rating
    header[0x18:0x1C] = new.file_type.ljust(4).encode("ascii")[::-1]
    header[_T_DBID : _T_DBID + 8] = new.dbid.to_bytes(8, "little")
    header[_T_DBID_COPY : _T_DBID_COPY + 8] = new.dbid.to_bytes(8, "little")
    header[_T_ARTWORK : _T_ARTWORK + 2] = new.artwork_count.to_bytes(2, "little")
    header[_T_RATE_FLOAT : _T_RATE_FLOAT + 4] = struct.pack("<f", float(new.sample_rate))
    for offset, text in enumerate((new.sort_title, new.sort_album, new.sort_artist)):
        header[_T_SORT_FLAGS + offset] = (header[_T_SORT_FLAGS + offset] & 0xFE) | bool(text)
    children = _track_mhods(template, new)
    node = _Node(header, children=children)
    node.set_u32(_T_MHODS, len(children))
    return node


def _track_mhods(template: _Node, new: NewTrack) -> list[_Node]:
    """The string mhods of a new track, in the order the device vendor writes them."""
    kind_text = new.kind_description or _FILE_KIND_NAMES.get(new.file_type, "")
    plan = [(_TITLE, new.title), (_ARTIST, new.artist), (_ALBUM, new.album), (_GENRE, new.genre)]
    if template.mhods(_EMPTY_19):  # a nano 7 writes these three, even empty, and the kind last
        plan += [(_EMPTY_19, ""), (_EMPTY_20, ""), (_ALBUM_ARTIST, new.album_artist)]
        plan += [(_LOCATION, new.location), (_FILE_KIND, kind_text)]
        plan += [(_SORT_TITLE, new.sort_title), (_SORT_ARTIST, new.sort_artist)]
        plan += [(_SORT_ALBUM, new.sort_album)]
    else:
        plan += [(_ALBUM_ARTIST, new.album_artist), (_FILE_KIND, kind_text)]
        plan += [(_LOCATION, new.location), (_SORT_TITLE, new.sort_title)]
        plan += [(_SORT_ALBUM, new.sort_album), (_SORT_ARTIST, new.sort_artist)]
    always = {_EMPTY_19, _EMPTY_20, _ALBUM_ARTIST} if template.mhods(_EMPTY_19) else set()
    return [_string_mhod(kind, text) for kind, text in plan if text or kind in always]


def add_track(tree: bytes, new: NewTrack, *, nano7: bool | None = None) -> bytes:
    """`tree` with `new` appended to the track list and to every master playlist.

    The track is built from the last track of the tree. An empty library needs `nano7` (which of
    the two models it is). A nano 7's sorted indexes of the master get the new item at its sorted
    place.
    """
    new.validate()
    datasets = _parse(tree)
    tracks = _tracks(datasets)
    if not tracks and nano7 is None:
        message = "the tree has no track to use as a template"
        raise FormatError(message)
    if any(t.u32(_T_ID) == new.track_id or _u64(t.header, _T_DBID) == new.dbid for t in tracks):
        message = "a track with this id or database id already exists"
        raise ValueError(message)
    template = tracks[-1] if tracks else _blank_track(nano7=bool(nano7))
    track = _build_track(template, new)
    tracks.append(track)
    by_id = _tracks_by_id(tracks)
    strings = _strings(track)
    for _, playlist in _playlists(datasets, _MIRRORED_KINDS):
        if _is_master(playlist):
            position = _append_item(playlist, track)
            _index_add(playlist, by_id, strings, position)
    return _serialise(datasets)


def remove_track(tree: bytes, track_id: int) -> bytes:
    """`tree` without the track `track_id` and without every playlist item that points at it."""
    datasets = _parse(tree)
    tracks = _tracks(datasets)
    found = [t for t in tracks if t.u32(_T_ID) == track_id]
    if not found:
        message = f"there is no track {track_id}"
        raise ValueError(message)
    tracks.remove(found[0])
    for _, playlist in _playlists(datasets, _PLAYLIST_KINDS):
        items = _items(playlist)
        removed = [i for i, item in enumerate(items) if item.u32(_I_TRACK) == track_id]
        if not removed:
            continue
        _index_remove(playlist, removed)
        playlist.children = [
            c for c in playlist.children if c.tag != _MHIP or c.u32(_I_TRACK) != track_id
        ]
        kept = _items(playlist)
        playlist.set_u32(_P_MHIPS, len(kept))
        survivors = [i for i in range(len(items)) if i not in removed]
        for new_position, old_position in enumerate(survivors):
            if _item_position(items[old_position]) == old_position:
                _renumber(items[old_position], new_position)
    return _serialise(datasets)


def _renumber(item: _Node, position: int) -> None:
    view = item.mhods(_PLAYLIST_VIEW)[0]
    view.tail = position.to_bytes(4, "little") + view.tail[4:]


# -- playlists -------------------------------------------------------------------------------


def add_playlist(
    tree: bytes, name: str, track_ids: list[int], *, persistent_id: int, created: datetime
) -> bytes:
    """`tree` with a user playlist added to dataset 3 (and dataset 2 when the tree has it).

    The new playlist copies the master's header and display preferences; `persistent_id` must be
    unused. `track_ids` may repeat a track.
    """
    if not 0 < persistent_id <= _U64_MASK:
        message = "the persistent id must be a non-zero 64-bit number"
        raise ValueError(message)
    datasets = _parse(tree)
    by_id = _tracks_by_id(_tracks(datasets))
    missing = [i for i in track_ids if i not in by_id]
    if missing:
        message = f"the playlist refers to unknown tracks {missing}"
        raise ValueError(message)
    taken = {_u64(p.header, _P_PID) for _, p in _playlists(datasets, _PLAYLIST_KINDS)}
    if persistent_id in taken:
        message = "a playlist with this persistent id already exists"
        raise ValueError(message)
    when = _mac_seconds(created)
    placed = 0
    for dataset in datasets:
        if dataset.kind not in _MIRRORED_KINDS:
            continue
        masters = [p for p in dataset.entries if _is_master(p)]
        if not masters:
            continue
        tracks = [by_id[i] for i in track_ids]
        dataset.entries.append(_build_playlist(masters[0], name, tracks, persistent_id, when))
        placed += 1
    if not placed:
        message = "the tree has no master playlist to copy"
        raise FormatError(message)
    return _serialise(datasets)


def _build_playlist(master: _Node, name: str, tracks: list[_Node], pid: int, when: int) -> _Node:
    header = bytearray(master.header)
    header[_P_MASTER : _P_MASTER + 4] = bytes(4)
    header[_P_CREATED : _P_CREATED + 4] = when.to_bytes(4, "little")
    header[_P_PID : _P_PID + 8] = pid.to_bytes(8, "little")
    header[_P_CATEGORY : _P_CATEGORY + 4] = bytes(4)
    header[_P_CREATED_AGAIN : _P_CREATED_AGAIN + 4] = when.to_bytes(4, "little")
    kept = [_string_mhod(_TITLE, name)]
    for kind in (_PLAYLIST_VIEW, _PLAYLIST_PREFS):
        kept += [_Node(bytearray(m.header), m.tail) for m in master.mhods(kind)]
    playlist = _Node(header, children=kept)
    playlist.set_u32(_P_MHODS, len(kept))
    playlist.set_u32(_P_MHIPS, 0)
    for track in tracks:
        _append_item(playlist, track)
    return playlist


def remove_playlist(tree: bytes, persistent_id: int) -> bytes:
    """`tree` without the user playlist `persistent_id`, in every dataset that holds it."""
    datasets = _parse(tree)
    found = 0
    for dataset in datasets:
        if dataset.kind not in _PLAYLIST_KINDS:
            continue
        hit = [p for p in dataset.entries if _u64(p.header, _P_PID) == persistent_id]
        if any(_is_master(p) for p in hit):
            message = "the master playlist cannot be removed"
            raise ValueError(message)
        dataset.entries = [p for p in dataset.entries if p not in hit]
        found += len(hit)
    if not found:
        message = f"there is no playlist {persistent_id}"
        raise ValueError(message)
    return _serialise(datasets)


# -- validation ------------------------------------------------------------------------------

_LISTS = {
    1: (b"mhlt", b"mhit"),
    2: (b"mhlp", b"mhyp"),
    3: (b"mhlp", b"mhyp"),
    4: (b"mhla", b"mhia"),
    5: (b"mhlp", b"mhyp"),
    8: (b"mhli", b"mhii"),
}
_MHIT_MIN = 0x80
_MHIP_MIN = 0x1C
_MHYP_MIN = 0x24
_RECORD_MHODS = 0x0C
_RECORD_KINDS = (4, 8)


def _check_run(data: bytes, start: int, end: int) -> list[Chunk]:
    """The chunks that fill `start` to `end`; `chunk_at` rejects any that does not fit."""
    chunks: list[Chunk] = []
    offset = start
    while offset < end:
        chunk = tree_module.chunk_at(data, offset, end)
        chunks.append(chunk)
        offset += chunk.total_len
    return chunks


def _check_string(data: bytes, chunk: Chunk) -> None:
    kind = _u32(data, chunk.offset + 12)
    at = chunk.offset + chunk.header_len
    if (
        chunk.header_len != _MHOD_HEADER
        or chunk.total_len < _MHOD_HEADER + 16
        or _u32(data, at) not in (1, 2)
        or _MHOD_HEADER + 16 + _u32(data, at + 4) != chunk.total_len
    ):
        message = f"the string mhod type {kind} at {chunk.offset} is malformed"
        raise FormatError(message)


def _check_index(data: bytes, chunk: Chunk, items: int) -> int:
    """An mhod 52 must list every item once; returns its sort type."""
    at = chunk.offset + _MHOD_HEADER
    count = _u32(data, at + 4)
    entries = [_u32(data, chunk.offset + _INDEX_PREFIX + 4 * i) for i in range(count)]
    if chunk.total_len != _INDEX_PREFIX + 4 * count or sorted(entries) != list(range(items)):
        message = f"the sorted index at {chunk.offset} is not a permutation of the {items} items"
        raise FormatError(message)
    return _u32(data, at)


def _check_jump(data: bytes, chunk: Chunk, items: int) -> int:
    """An mhod 53 must cover the positions 0 to items-1 in order, without gaps."""
    at = chunk.offset + _MHOD_HEADER
    count = _u32(data, at + 4)
    runs = [
        [_u32(data, chunk.offset + _JUMP_PREFIX + _JUMP_ENTRY * i + 4 * j) for j in range(3)]
        for i in range(count)
    ]
    covered = 0
    for _, start, size in runs:
        if start != covered or size == 0:
            message = f"the jump table at {chunk.offset} has a gap or an empty run"
            raise FormatError(message)
        covered += size
    if chunk.total_len != _JUMP_PREFIX + _JUMP_ENTRY * count or covered != items:
        message = f"the jump table at {chunk.offset} does not cover the {items} items"
        raise FormatError(message)
    return _u32(data, at)


def _check_playlist(data: bytes, chunk: Chunk, track_ids: set[int]) -> None:
    where = f"the playlist at {chunk.offset}"
    kids = _check_run(data, chunk.offset + chunk.header_len, chunk.offset + chunk.total_len)
    mhods = [k for k in kids if k.tag == _MHOD]
    items = [k for k in kids if k.tag == _MHIP]
    if len(mhods) + len(items) != len(kids):
        message = f"{where} holds something other than mhod and mhip"
        raise FormatError(message)
    if (
        chunk.header_len < _MHYP_MIN
        or _u32(data, chunk.offset + _P_MHODS) != len(mhods)
        or _u32(data, chunk.offset + _P_MHIPS) != len(items)
    ):
        message = f"{where} does not hold the mhods and items its header says"
        raise FormatError(message)
    for position, item in enumerate(items):
        _check_item(data, item, position, track_ids)
    kinds = [_u32(data, m.offset + 12) for m in mhods]
    for mhod in mhods:
        kind = _u32(data, mhod.offset + 12)
        if kind == _INDEX:
            _check_index(data, mhod, len(items))
        elif kind == _JUMP:
            _check_jump(data, mhod, len(items))
        elif kind == _TITLE:
            _check_string(data, mhod)
    if _INDEX in kinds and kinds.count(_INDEX) != kinds.count(_JUMP):
        message = f"{where} has sorted indexes without their jump tables"
        raise FormatError(message)


def _check_item(data: bytes, item: Chunk, position: int, track_ids: set[int]) -> None:
    where = f"the playlist item at {item.offset}"
    kids = _check_run(data, item.offset + item.header_len, item.offset + item.total_len)
    if (
        item.header_len < _MHIP_MIN
        or _u32(data, item.offset + _I_MHODS) != len(kids)
        or _u32(data, item.offset + _I_TRACK) not in track_ids
    ):
        message = f"{where} is malformed or points at a missing track"
        raise FormatError(message)
    for kid in kids:
        if kid.tag != _MHOD:
            message = f"{where} holds a {kid.tag!r}"
            raise FormatError(message)
        if _u32(data, kid.offset + 12) == _PLAYLIST_VIEW:
            stored = _u32(data, kid.offset + _MHOD_HEADER)
            if stored != position:
                message = f"{where} says position {stored} but is number {position}"
                raise FormatError(message)


def _check_track(data: bytes, chunk: Chunk) -> None:
    where = f"the track at {chunk.offset}"
    kids = _check_run(data, chunk.offset + chunk.header_len, chunk.offset + chunk.total_len)
    if chunk.header_len < _MHIT_MIN or _u32(data, chunk.offset + _T_MHODS) != len(kids):
        message = f"{where} does not hold the mhods its header says"
        raise FormatError(message)
    for kid in kids:
        if kid.tag != _MHOD:
            message = f"{where} holds a {kid.tag!r}"
            raise FormatError(message)
        if _u32(data, kid.offset + 12) in _STRING_TYPES:
            _check_string(data, kid)


def _entries(tree: bytes, dataset: tree_module.Dataset) -> list[Chunk]:
    """The entries of a dataset, checked against its list tag, its count and the expected tag."""
    outer = tree_module.chunk_at(tree, dataset.offset)
    start = dataset.offset + outer.header_len
    start += _u32(tree, start + 4)
    entries = _check_run(tree, start, dataset.offset + dataset.total_len)
    list_tag, entry_tag = _LISTS.get(dataset.kind, (dataset.list_tag, b""))
    if dataset.list_tag != list_tag or len(entries) != dataset.entries:
        message = f"dataset {dataset.kind} does not hold the list and count its header says"
        raise FormatError(message)
    if entry_tag and any(e.tag != entry_tag for e in entries):
        message = f"dataset {dataset.kind} holds entries that are not {entry_tag!r}"
        raise FormatError(message)
    return entries


def check_tree(tree: bytes) -> None:
    """Raise `FormatError` unless every length, count and cross reference of the tree holds.

    It checks, recursively: every chunk fits and its children fill it exactly; every list count,
    mhod count and mhip count; the string mhods; that track ids and database ids are unique, that
    every playlist item points at a track and carries its own position, and that playlist
    persistent ids are unique per dataset; and, in a playlist, that each sorted index is a
    permutation of its items and its jump table covers them in order.
    """
    found = [(d, _entries(tree, d)) for d in tree_module.datasets(tree)]
    ids = {_u32(tree, e.offset + _T_ID) for d, es in found if d.kind == _TRACKS for e in es}
    dbids = {_u64(tree, e.offset + _T_DBID) for d, es in found if d.kind == _TRACKS for e in es}
    tracks = sum(len(es) for d, es in found if d.kind == _TRACKS)
    if len(ids) != tracks or len(dbids) != tracks:
        message = "two tracks share a track id or a database id"
        raise FormatError(message)
    for dataset, entries in found:
        for entry in entries:
            if dataset.kind == _TRACKS:
                _check_track(tree, entry)
            elif dataset.kind in _PLAYLIST_KINDS:
                _check_playlist(tree, entry, ids)
            elif dataset.kind in _RECORD_KINDS:
                _check_record(tree, entry)
        if dataset.kind in _PLAYLIST_KINDS:
            pids = [_u64(tree, e.offset + _P_PID) for e in entries]
            if len(set(pids)) != len(pids):
                message = f"dataset {dataset.kind} has two playlists with the same persistent id"
                raise FormatError(message)


def _check_record(data: bytes, chunk: Chunk) -> None:
    where = f"the record at {chunk.offset}"
    kids = _check_run(data, chunk.offset + chunk.header_len, chunk.offset + chunk.total_len)
    if _u32(data, chunk.offset + _RECORD_MHODS) != len(kids):
        message = f"{where} does not hold the mhods its header says"
        raise FormatError(message)
