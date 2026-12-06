# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The database tree inside `iTunesCDB`: a run of `mhsd` datasets, each holding one list.

Every chunk starts with a 4-byte tag, a header length and a total length (little endian). A
dataset (`mhsd`) says in its header which kind of list follows (`mhlt` tracks, `mhlp` playlists,
`mhla` albums, `mhli` artists); a list header carries the number of entries and no total
length. This module only walks that structure and checks it is consistent; the entries
themselves come later (T57).
"""

from collections.abc import Iterator
from dataclasses import dataclass

from ultimatetunes_ipod.errors import FormatError

DATASET_TAG = b"mhsd"
_MIN_CHUNK = 12
_DATASET_TYPE = 12
_LIST_COUNT = 8
_LIST_MIN = 12


@dataclass(frozen=True)
class Chunk:
    tag: bytes
    offset: int
    header_len: int
    total_len: int


@dataclass(frozen=True)
class Dataset:
    kind: int
    list_tag: bytes
    entries: int
    offset: int
    total_len: int


def chunk_at(data: bytes, offset: int, end: int | None = None) -> Chunk:
    """The chunk that starts at `offset`, checked to fit inside `end` (default: the data)."""
    limit = len(data) if end is None else end
    if offset < 0 or offset + _MIN_CHUNK > limit:
        message = f"a chunk header at {offset} does not fit"
        raise FormatError(message)
    header_len = int.from_bytes(data[offset + 4 : offset + 8], "little")
    total_len = int.from_bytes(data[offset + 8 : offset + 12], "little")
    if header_len < _MIN_CHUNK or total_len < header_len or offset + total_len > limit:
        message = f"the chunk at {offset} has impossible lengths ({header_len}, {total_len})"
        raise FormatError(message)
    return Chunk(bytes(data[offset : offset + 4]), offset, header_len, total_len)


def datasets(tree: bytes) -> Iterator[Dataset]:
    """The datasets of a decompressed tree, in file order."""
    offset = 0
    while offset < len(tree):
        chunk = chunk_at(tree, offset)
        if chunk.tag != DATASET_TAG:
            message = f"expected an mhsd at {offset}, found {chunk.tag!r}"
            raise FormatError(message)
        if chunk.header_len < _DATASET_TYPE + 4:
            message = f"the dataset at {offset} has a short header"
            raise FormatError(message)
        kind = int.from_bytes(tree[offset + _DATASET_TYPE : offset + _DATASET_TYPE + 4], "little")
        end = offset + chunk.total_len
        # A list header has no total length: the word at +8 is the number of entries, and the
        # entries fill the rest of the dataset.
        inner = offset + chunk.header_len
        if inner + _LIST_MIN > end:
            message = f"the dataset at {offset} holds no list"
            raise FormatError(message)
        list_tag = bytes(tree[inner : inner + 4])
        list_header_len = int.from_bytes(tree[inner + 4 : inner + 8], "little")
        if list_header_len < _LIST_MIN or inner + list_header_len > end:
            message = f"the list at {inner} has a short or oversized header"
            raise FormatError(message)
        count = int.from_bytes(tree[inner + _LIST_COUNT : inner + _LIST_COUNT + 4], "little")
        yield Dataset(kind, list_tag, count, offset, chunk.total_len)
        offset = end
