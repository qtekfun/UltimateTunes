# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reader for `iPod_Control/Artwork/ArtworkDB` and the `.ithmb` files it points into.

Every record starts with 12 bytes: a 4-byte tag, the header length and a third word that is the
total length, or the child count for the list records (`mhli`, `mhla`, `mhlf`). Layout checked on a
nano 6 and a nano 7:

    mhfd (header 0x84) -> three mhsd (kind at 0x0C: 1 images, 2 albums, 3 file formats)
      mhsd 1 -> mhli -> mhii (image id at 0x10, child count at 0x0C) -> mhod
                 type 2 (thumbnail) -> mhni (child count 0x0C, format 0x10, ithmb offset 0x14,
                 size 0x18, height 0x20 and width 0x22) -> mhod type 3 (path)
      mhsd 3 -> mhlf -> mhif (format 0x10, size per image 0x14)

A thumbnail lives in `F<format>_1.ithmb`, in the folder of the ArtworkDB, at `offset` for `size`
bytes. The reader walks the whole file, refuses lengths that do not fit their parent and counts
that do not match the children, and never writes.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

from ultimatetunes_ipod.errors import FormatError

_GENERIC = 12
_MHFD = b"mhfd"
_MHSD = b"mhsd"
_MHLI = b"mhli"
_MHLA = b"mhla"
_MHLF = b"mhlf"
_MHII = b"mhii"
_MHOD = b"mhod"
_MHNI = b"mhni"
_MHIF = b"mhif"
_MHBA = b"mhba"
_IMAGES, _ALBUMS, _FORMATS = 1, 2, 3
# dataset kind -> (list tag, member tag)
_DATASETS = {
    _IMAGES: (_MHLI, _MHII),
    _ALBUMS: (_MHLA, _MHBA),
    _FORMATS: (_MHLF, _MHIF),
}
_THUMBNAIL_MHOD = (2, 5)
_MHNI_MIN = 0x24  # the fields below are read up to 0x24
_MHII_MIN = 0x14
_MHIF_MIN = 0x18
_MHFD_MIN = 0x18


@dataclass(frozen=True)
class Thumbnail:
    image_id: int
    format_id: int
    offset: int
    size: int
    height: int
    width: int


@dataclass(frozen=True)
class FormatEntry:
    """An `mhif`: a thumbnail format the database declares."""

    format_id: int
    image_size: int


@dataclass(frozen=True)
class ArtworkReport:
    image_count: int
    album_count: int
    thumbnails: tuple[Thumbnail, ...]
    declared_formats: tuple[FormatEntry, ...]

    @property
    def format_ids(self) -> tuple[int, ...]:
        """The correlation ids the thumbnails use, sorted."""
        return tuple(sorted({thumb.format_id for thumb in self.thumbnails}))


@dataclass(frozen=True)
class ThumbnailFileCheck:
    format_id: int
    path: Path
    present: bool
    file_size: int
    needed: int  # the highest offset + size the database refers to

    @property
    def ok(self) -> bool:
        return self.present and self.file_size >= self.needed


def _u32(data: bytes, offset: int) -> int:
    value: int = struct.unpack_from("<I", data, offset)[0]
    return value


def _u16(data: bytes, offset: int) -> int:
    value: int = struct.unpack_from("<H", data, offset)[0]
    return value


@dataclass(frozen=True)
class _Chunk:
    tag: bytes
    start: int
    header_len: int
    third: int  # total length, or child count for the list records
    end: int  # where the chunk ends; for a list, where its parent ends


def _chunk(data: bytes, start: int, limit: int, *, is_list: bool) -> _Chunk:
    """The record at `start`, checked to fit inside `limit`."""
    if start + _GENERIC > limit:
        message = f"ArtworkDB: truncated record at {start:#x}"
        raise FormatError(message)
    tag = data[start : start + 4]
    header_len, third = _u32(data, start + 4), _u32(data, start + 8)
    if header_len < _GENERIC or start + header_len > limit:
        message = f"ArtworkDB: {tag!r} at {start:#x} has a header length outside its parent"
        raise FormatError(message)
    end = limit if is_list else start + third
    if end < start + header_len or end > limit:
        message = f"ArtworkDB: {tag!r} at {start:#x} has a length outside its parent"
        raise FormatError(message)
    return _Chunk(tag, start, header_len, third, end)


def _expect(chunk: _Chunk, tag: bytes, minimum: int) -> None:
    if chunk.tag != tag:
        message = f"ArtworkDB: expected {tag!r} at {chunk.start:#x}, found {chunk.tag!r}"
        raise FormatError(message)
    if chunk.header_len < minimum:
        message = f"ArtworkDB: {tag!r} at {chunk.start:#x} has a header that is too short"
        raise FormatError(message)


def _children(data: bytes, parent: _Chunk, tag: bytes) -> list[_Chunk]:
    """The records laid end to end after the header of `parent` (up to `parent.end`)."""
    found: list[_Chunk] = []
    position = parent.start + parent.header_len
    while position < parent.end:
        child = _chunk(data, position, parent.end, is_list=False)
        _expect(child, tag, _GENERIC)
        found.append(child)
        position = child.end
    return found


def _list_children(data: bytes, list_chunk: _Chunk, parent_end: int, tag: bytes) -> list[_Chunk]:
    """The children of an `mhli`, `mhla` or `mhlf`: `third` of them follow the header."""
    found: list[_Chunk] = []
    position = list_chunk.start + list_chunk.header_len
    for _ in range(list_chunk.third):
        child = _chunk(data, position, parent_end, is_list=False)
        _expect(child, tag, _GENERIC)
        found.append(child)
        position = child.end
    if position != parent_end:
        message = (
            f"ArtworkDB: {list_chunk.tag!r} at {list_chunk.start:#x} declares "
            f"{list_chunk.third} children but its dataset has other bytes after them"
        )
        raise FormatError(message)
    return found


def _thumbnails_of(data: bytes, image: _Chunk) -> list[Thumbnail]:
    _expect(image, _MHII, _MHII_MIN)
    expected = _u32(data, image.start + 0x0C)
    image_id = _u32(data, image.start + 0x10)
    position = image.start + image.header_len
    found: list[Thumbnail] = []
    seen = 0
    while position < image.end:
        record = _chunk(data, position, image.end, is_list=False)
        _expect(record, _MHOD, 0x10)
        seen += 1
        kind = _u16(data, record.start + 0x0C)
        inner = record.start + record.header_len
        if kind in _THUMBNAIL_MHOD and inner + _GENERIC <= record.end:
            found.append(_thumbnail(data, image_id, _chunk(data, inner, record.end, is_list=False)))
        position = record.end
    if seen != expected:
        message = f"ArtworkDB: image {image_id} declares {expected} objects but holds {seen}"
        raise FormatError(message)
    return found


def _thumbnail(data: bytes, image_id: int, node: _Chunk) -> Thumbnail:
    _expect(node, _MHNI, _MHNI_MIN)
    base = node.start
    return Thumbnail(
        image_id=image_id,
        format_id=_u32(data, base + 0x10),
        offset=_u32(data, base + 0x14),
        size=_u32(data, base + 0x18),
        height=_u16(data, base + 0x20),
        width=_u16(data, base + 0x22),
    )


def parse(data: bytes) -> ArtworkReport:
    """Walk an ArtworkDB. Raises `FormatError` on any length or count that does not fit."""
    root = _chunk(data, 0, len(data), is_list=False)
    _expect(root, _MHFD, _MHFD_MIN)
    if root.end != len(data):
        message = f"ArtworkDB: header says {root.end} bytes, the file has {len(data)}"
        raise FormatError(message)
    declared = _u32(data, 0x14)
    datasets = _children(data, root, _MHSD)
    if len(datasets) != declared:
        message = f"ArtworkDB: {declared} datasets declared, {len(datasets)} found"
        raise FormatError(message)
    thumbnails: list[Thumbnail] = []
    formats: list[FormatEntry] = []
    images = albums = 0
    for dataset in datasets:
        _expect(dataset, _MHSD, _GENERIC + 4)
        kind = _u16(data, dataset.start + 0x0C)
        tags = _DATASETS.get(kind)
        if tags is None:
            continue  # a dataset this reader does not know: skipped, not an error
        list_tag, member_tag = tags
        list_chunk = _chunk(data, dataset.start + dataset.header_len, dataset.end, is_list=True)
        _expect(list_chunk, list_tag, _GENERIC)
        members = _list_children(data, list_chunk, dataset.end, member_tag)
        if kind == _IMAGES:
            images = len(members)
            for member in members:
                thumbnails.extend(_thumbnails_of(data, member))
        elif kind == _ALBUMS:
            albums = len(members)
        else:
            for member in members:
                if member.header_len < _MHIF_MIN:
                    message = f"ArtworkDB: mhif at {member.start:#x} has a header that is too short"
                    raise FormatError(message)
                formats.append(
                    FormatEntry(_u32(data, member.start + 0x10), _u32(data, member.start + 0x14))
                )
    return ArtworkReport(images, albums, tuple(thumbnails), tuple(formats))


def read(artwork_dir: Path) -> ArtworkReport:
    """Parse `ArtworkDB` in `artwork_dir` (the `iPod_Control/Artwork` folder)."""
    try:
        data = (artwork_dir / "ArtworkDB").read_bytes()
    except OSError as error:
        message = f"cannot read ArtworkDB ({error.strerror})"
        raise FormatError(message) from error
    return parse(data)


def check_files(report: ArtworkReport, artwork_dir: Path) -> tuple[ThumbnailFileCheck, ...]:
    """For each format in use: does its `F<id>_1.ithmb` exist and cover every reference?"""
    needed: dict[int, int] = {}
    for thumb in report.thumbnails:
        reach = thumb.offset + thumb.size
        needed[thumb.format_id] = max(needed.get(thumb.format_id, 0), reach)
    checks: list[ThumbnailFileCheck] = []
    for format_id in sorted(needed):
        path = artwork_dir / f"F{format_id}_1.ithmb"
        present = path.is_file()
        size = path.stat().st_size if present else 0
        checks.append(ThumbnailFileCheck(format_id, path, present, size, needed[format_id]))
    return tuple(checks)
