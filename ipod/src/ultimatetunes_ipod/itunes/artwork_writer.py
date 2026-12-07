# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Writer for `iPod_Control/Artwork/ArtworkDB` and the `F<format>_1.ithmb` files of a nano 6 or 7.

What a real nano 6 and nano 7 hold (checked on both, see `tests/test_artwork_writer_real.py`):

- Every thumbnail format is a square of RGB565 pixels, little endian words, rows padded to a
  multiple of 4 bytes, no header: the thumbnail is `stride * height` bytes and the n-th image of a
  format sits at `n * size` in `F<format>_1.ithmb`. Nano 6: 1085 (88 px), 1073 (240), 1074 (50),
  1089 (58). Nano 7: 1010 (240), 1013 (50), 1015 (58), 1016 (57, so a 116-byte stride).
- The ArtworkDB is the tree `mhfd -> mhsd x3 -> (mhli -> mhii, mhla, mhlf -> mhif)` that
  `artwork.py` reads. An image (`mhii`, header 0x98) holds one `mhod` type 2 (`mhni` + an `mhod`
  type 3 with the file name, UTF-16LE) per format in the order of the `mhlf`, then an `mhod` type 6
  with an empty `mhaf`. In the `mhii`: image id `0x10`, database id of the first track using it
  `0x14` (64 bits; the nano 6 writes it, the nano 7 leaves 0), size of the source image `0x30`,
  number of tracks using it `0x38`. The `mhfd` keeps the next image id at `0x1C`.

The writer parses the whole file into a tree that keeps every header byte, so an untouched file is
written back byte for byte, and changes only what it names. Pictures come in as raw RGB pixels
(`RawImage`): scaling a cover to the sizes the device wants is done here (centre crop to a square,
then area averaging); decoding a JPEG or PNG is the caller's job.
"""

import struct
from dataclasses import dataclass, field
from pathlib import Path

from ultimatetunes_ipod.errors import FormatError

_GENERIC = 12
_U32_MAX = 0xFFFFFFFF
_ALIGNMENT = 4

_MHFD, _MHSD = b"mhfd", b"mhsd"
_MHLI, _MHLA, _MHLF = b"mhli", b"mhla", b"mhlf"
_MHII, _MHBA, _MHIF = b"mhii", b"mhba", b"mhif"
_MHOD, _MHNI = b"mhod", b"mhni"
_MEMBERS = {_MHLI: _MHII, _MHLA: _MHBA, _MHLF: _MHIF}
_IMAGES, _ALBUMS, _FORMATS = 1, 2, 3

# header lengths of what this module builds (the ones the devices write)
_MHFD_HEADER, _MHSD_HEADER, _LIST_HEADER = 0x84, 0x60, 0x5C
_MHII_HEADER, _MHOD_HEADER, _MHNI_HEADER, _MHIF_HEADER = 0x98, 0x18, 0x4C, 0x7C
_MHFD_VERSION = 6
_FIRST_IMAGE_ID = 100
_RANDOM_SIZE = 24

# minimum header lengths, so that every field read below exists
_MINIMUM_HEADER = {
    _MHFD: 0x44,
    _MHSD: 0x10,
    _MHII: 0x3C,
    _MHOD: 0x10,
    _MHNI: 0x2C,
    _MHIF: 0x18,
}

# mhfd
_F_DATASETS, _F_NEXT_ID, _F_IDS_A, _F_FLAGS, _F_IDS_B = 0x14, 0x1C, 0x20, 0x30, 0x3C
# mhii
_I_COUNT, _I_ID, _I_DBID, _I_SOURCE_SIZE, _I_REFERENCES, _I_NAN = 0x0C, 0x10, 0x14, 0x30, 0x38, 0x48
_NAN_BITS = 0x7FF8000000000000  # the vendor writes a quiet NaN double in two unused slots
# mhni
_N_FORMAT, _N_OFFSET, _N_SIZE, _N_HEIGHT, _N_SIZE_COPY = 0x10, 0x14, 0x18, 0x20, 0x28
_MHOD_THUMBNAIL, _MHOD_NAME, _MHOD_AUX = 2, 3, 6
_MHOD_IMAGE_TYPES = (2, 5)
_MHAF_BODY = b"mhaf" + struct.pack("<II", 96, 60) + bytes(84)
_UTF16LE = 2


@dataclass(frozen=True)
class ThumbnailFormat:
    """One `F<format_id>_1.ithmb`: square RGB565 little endian, rows padded to 4 bytes."""

    format_id: int
    width: int
    height: int

    @property
    def stride(self) -> int:
        return -(-2 * self.width // _ALIGNMENT) * _ALIGNMENT

    @property
    def size(self) -> int:
        return self.stride * self.height

    @property
    def file_name(self) -> str:
        return f"F{self.format_id}_1.ithmb"


@dataclass(frozen=True)
class Model:
    """The formats and the small conventions of one device generation.

    `link_track_dbid`: the nano 6 writes the database id of a track into the image; the nano 7
    leaves it 0 (the images of an iTunes-written nano 7 all do). `track_artwork_count` is the
    value the track record (`mhit` 0x7C) carries; both devices were seen with an image per track
    through `mhit` 0x160, which `NewTrack.artwork_id` sets.
    """

    name: str
    formats: tuple[ThumbnailFormat, ...]
    link_track_dbid: bool
    track_artwork_count: int = 1


NANO6 = Model(
    "nano6",
    (
        ThumbnailFormat(1085, 88, 88),
        ThumbnailFormat(1073, 240, 240),
        ThumbnailFormat(1074, 50, 50),
        ThumbnailFormat(1089, 58, 58),
    ),
    link_track_dbid=True,
)
NANO7 = Model(
    "nano7",
    (
        ThumbnailFormat(1010, 240, 240),
        ThumbnailFormat(1013, 50, 50),
        ThumbnailFormat(1015, 58, 58),
        ThumbnailFormat(1016, 57, 57),
    ),
    link_track_dbid=False,
)
KNOWN_FORMATS = {fmt.format_id: fmt for model in (NANO6, NANO7) for fmt in model.formats}


@dataclass(frozen=True)
class RawImage:
    """Packed 8-bit RGB pixels, row after row, no padding."""

    width: int
    height: int
    rgb: bytes
    # The same picture already scaled by someone faster (a browser does it natively): used
    # for a thumbnail of exactly that size, instead of scaling here.
    fitted: tuple["RawImage", ...] = ()

    def __post_init__(self) -> None:
        if self.width < 1 or self.height < 1 or len(self.rgb) != self.width * self.height * 3:
            message = "a RawImage needs positive sizes and width * height * 3 bytes"
            raise ValueError(message)


# --- pixels -----------------------------------------------------------------------------------

_TO_5 = bytes((value * 31 + 127) // 255 for value in range(256))
_TO_6 = bytes((value * 63 + 127) // 255 for value in range(256))
_FROM_5 = bytes((value << 3) | (value >> 2) for value in range(32))
_FROM_6 = bytes((value << 2) | (value >> 4) for value in range(64))


def _taps(start: int, side: int, target: int) -> list[list[tuple[int, int]]]:
    """For each of `target` outputs: (source index, weight) over `side` source pixels.

    Everything is in units of 1/target of a source pixel, so the weights are integers and the
    weights of an output add up to `side`: an exact area average.
    """
    taps = []
    for index in range(target):
        low, high = index * side, (index + 1) * side
        row = []
        for source in range(low // target, (high - 1) // target + 1):
            weight = min(high, (source + 1) * target) - max(low, source * target)
            row.append((start + source, weight))
        taps.append(row)
    return taps


def fit_to_format(image: RawImage, fmt: ThumbnailFormat) -> RawImage:
    """Centre-crop `image` to a square and average it down (or up) to the format's size."""
    side = min(image.width, image.height)
    left, top = (image.width - side) // 2, (image.height - side) // 2
    columns = _taps(left, side, fmt.width)
    rows = _taps(top, side, fmt.height)
    wide = image.width * 3
    # horizontal pass, once per source row the output needs: [channel][output column]
    middle: dict[int, list[list[int]]] = {}
    for source in sorted({source for row in rows for source, _ in row}):
        line = image.rgb[source * wide : (source + 1) * wide]
        planes = (line[0::3], line[1::3], line[2::3])
        middle[source] = [
            [sum(plane[x] * weight for x, weight in column) for column in columns]
            for plane in planes
        ]
    divisor = side * side
    out = bytearray()
    for row in rows:
        channels = [
            [
                (sum(middle[source][channel][x] * weight for source, weight in row) + divisor // 2)
                // divisor
                for x in range(fmt.width)
            ]
            for channel in range(3)
        ]
        for pixel in zip(*channels, strict=True):
            out += bytes(pixel)
    return RawImage(fmt.width, fmt.height, bytes(out))


def _sized(image: RawImage, fmt: ThumbnailFormat) -> RawImage:
    for ready in image.fitted:
        if (ready.width, ready.height) == (fmt.width, fmt.height):
            return ready
    return fit_to_format(image, fmt)


def encode_thumbnail(fmt: ThumbnailFormat, image: RawImage) -> bytes:
    """The bytes of one thumbnail: RGB565 little endian, rows padded with zeros to the stride."""
    if (image.width, image.height) != (fmt.width, fmt.height):
        message = f"format {fmt.format_id} is {fmt.width}x{fmt.height}, not the size of the image"
        raise ValueError(message)
    pad = bytes(fmt.stride - 2 * fmt.width)
    out = bytearray()
    for y in range(fmt.height):
        line = image.rgb[y * fmt.width * 3 : (y + 1) * fmt.width * 3]
        words = [
            (_TO_5[red] << 11) | (_TO_6[green] << 5) | _TO_5[blue]
            for red, green, blue in zip(line[0::3], line[1::3], line[2::3], strict=True)
        ]
        out += struct.pack(f"<{fmt.width}H", *words) + pad
    return bytes(out)


def decode_thumbnail(fmt: ThumbnailFormat, data: bytes) -> RawImage:
    """The visible pixels of one thumbnail (the row padding is dropped)."""
    if len(data) != fmt.size:
        message = f"format {fmt.format_id} thumbnails are {fmt.size} bytes, not {len(data)}"
        raise ValueError(message)
    out = bytearray()
    for y in range(fmt.height):
        for word in struct.unpack_from(f"<{fmt.width}H", data, y * fmt.stride):
            out += bytes((_FROM_5[word >> 11], _FROM_6[(word >> 5) & 63], _FROM_5[word & 31]))
    return RawImage(fmt.width, fmt.height, bytes(out))


# --- the tree ---------------------------------------------------------------------------------


@dataclass
class _Node:
    """A record: its header bytes, the raw bytes after the header and its children."""

    header: bytearray
    tail: bytes = b""
    children: list["_Node"] = field(default_factory=list)

    @property
    def tag(self) -> bytes:
        return bytes(self.header[:4])

    def u32(self, offset: int) -> int:
        value: int = struct.unpack_from("<I", self.header, offset)[0]
        return value

    def set_u32(self, offset: int, value: int) -> None:
        struct.pack_into("<I", self.header, offset, value)


def _word(data: bytes, offset: int) -> int:
    value: int = struct.unpack_from("<I", data, offset)[0]
    return value


def _parse_node(data: bytes, start: int, limit: int) -> tuple[_Node, int]:
    """The record at `start` (it must fit before `limit`) and where it ends."""
    if start + _GENERIC > limit:
        message = f"ArtworkDB: truncated record at {start:#x}"
        raise FormatError(message)
    tag = data[start : start + 4]
    header_len, third = _word(data, start + 4), _word(data, start + 8)
    if header_len < max(_GENERIC, _MINIMUM_HEADER.get(tag, 0)) or start + header_len > limit:
        message = f"ArtworkDB: {tag!r} at {start:#x} has a header that does not fit"
        raise FormatError(message)
    header = bytearray(data[start : start + header_len])
    if tag in _MEMBERS:
        node = _Node(header)
        position = start + header_len
        for _ in range(third):
            child, position = _parse_node(data, position, limit)
            if child.tag != _MEMBERS[tag]:
                message = f"ArtworkDB: {child.tag!r} inside {tag!r} at {start:#x}"
                raise FormatError(message)
            node.children.append(child)
        return node, position
    if tag not in {_MHFD, _MHSD, _MHII, _MHOD, _MHNI, _MHIF, _MHBA}:
        message = f"ArtworkDB: unknown record {tag!r} at {start:#x}"
        raise FormatError(message)
    end = start + third
    if end < start + header_len or end > limit:
        message = f"ArtworkDB: {tag!r} at {start:#x} has a length outside its parent"
        raise FormatError(message)
    node = _Node(header)
    position = start + header_len
    if tag in (_MHFD, _MHSD, _MHII, _MHNI):
        while position < end:
            child, position = _parse_node(data, position, end)
            node.children.append(child)
        _check_children(node, start)
    elif tag == _MHOD and _is_image_object(header, data[position:end]):
        child, position = _parse_node(data, position, end)
        node.children.append(child)
        if position != end:
            message = f"ArtworkDB: bytes after the mhni at {start:#x}"
            raise FormatError(message)
    else:
        node.tail = data[position:end]
    return node, end


def _is_image_object(header: bytearray, body: bytes) -> bool:
    kind = struct.unpack_from("<H", header, 0x0C)[0]
    return kind in _MHOD_IMAGE_TYPES and body[:4] == _MHNI


_CHILD_TAGS = {_MHFD: _MHSD, _MHII: _MHOD, _MHNI: _MHOD}


def _check_children(node: _Node, start: int) -> None:
    expected = _CHILD_TAGS.get(node.tag)
    if expected is None:  # an mhsd: exactly one list
        valid = len(node.children) == 1 and node.children[0].tag in _MEMBERS
    else:
        valid = all(child.tag == expected for child in node.children)
    if not valid:
        message = f"ArtworkDB: unexpected children in {node.tag!r} at {start:#x}"
        raise FormatError(message)


def _encode(node: _Node) -> bytes:
    body = node.tail + b"".join(_encode(child) for child in node.children)
    header = bytearray(node.header)
    tag = bytes(header[:4])
    struct.pack_into(
        "<I", header, 8, len(node.children) if tag in _MEMBERS else len(header) + len(body)
    )
    if tag == _MHFD:
        struct.pack_into("<I", header, _F_DATASETS, len(node.children))
    elif tag in (_MHII, _MHNI):
        struct.pack_into("<I", header, _I_COUNT, len(node.children))
    return bytes(header) + body


def rewrite_database(database: bytes) -> bytes:
    """Parse an ArtworkDB and write it back: the same bytes, or `FormatError` if it is odd."""
    root, end = _parse_node(database, 0, len(database))
    if root.tag != _MHFD or end != len(database):
        message = "ArtworkDB: not a single mhfd that fills the file"
        raise FormatError(message)
    return _encode(root)


# --- builders ---------------------------------------------------------------------------------


def _header(tag: bytes, length: int) -> bytearray:
    header = bytearray(length)
    header[:4] = tag
    struct.pack_into("<I", header, 4, length)
    return header


def _string_mhod(text: str) -> _Node:
    encoded = text.encode("utf-16-le")
    body = struct.pack("<IB3xI", len(encoded), _UTF16LE, 0) + encoded
    header = _header(_MHOD, _MHOD_HEADER)
    struct.pack_into("<H", header, 0x0C, _MHOD_NAME)
    return _Node(header, tail=body)


def _thumbnail_mhod(fmt: ThumbnailFormat, offset: int) -> _Node:
    node = _header(_MHNI, _MHNI_HEADER)
    struct.pack_into("<III", node, _N_FORMAT, fmt.format_id, offset, fmt.size)
    struct.pack_into("<HH", node, _N_HEIGHT, fmt.height, fmt.width)
    struct.pack_into("<I", node, _N_SIZE_COPY, fmt.size)
    holder = _header(_MHOD, _MHOD_HEADER)
    struct.pack_into("<H", holder, 0x0C, _MHOD_THUMBNAIL)
    child = _Node(node, children=[_string_mhod(f":{fmt.file_name}")])
    return _Node(holder, children=[child])


def _image_node(
    image_id: int,
    dbid: int,
    source_size: int,
    references: int,
    thumbnails: list[tuple[ThumbnailFormat, int]],
) -> _Node:
    header = _header(_MHII, _MHII_HEADER)
    struct.pack_into("<IQ", header, _I_ID, image_id, dbid)
    struct.pack_into("<I", header, _I_SOURCE_SIZE, source_size)
    struct.pack_into("<II", header, _I_REFERENCES, references, 1)
    struct.pack_into("<QQ", header, _I_NAN, _NAN_BITS, _NAN_BITS)
    aux = _header(_MHOD, _MHOD_HEADER)
    struct.pack_into("<H", aux, 0x0C, _MHOD_AUX)
    children = [_thumbnail_mhod(fmt, offset) for fmt, offset in thumbnails]
    return _Node(header, children=[*children, _Node(aux, tail=_MHAF_BODY)])


def _empty_tree(model: Model, random: bytes) -> _Node:
    root = _header(_MHFD, _MHFD_HEADER)
    struct.pack_into("<II", root, 0x10, _MHFD_VERSION, 3)
    struct.pack_into("<I", root, _F_NEXT_ID, _FIRST_IMAGE_ID)
    root[_F_IDS_A : _F_IDS_A + 16] = random[:16]
    struct.pack_into("<I", root, _F_FLAGS, 2)
    root[_F_IDS_B : _F_IDS_B + 8] = random[16:]
    datasets = []
    for kind, tag in ((_IMAGES, _MHLI), (_ALBUMS, _MHLA), (_FORMATS, _MHLF)):
        members = []
        if kind == _FORMATS:
            for fmt in model.formats:
                entry = _header(_MHIF, _MHIF_HEADER)
                struct.pack_into("<II", entry, 0x10, fmt.format_id, fmt.size)
                members.append(_Node(entry))
        wrapper = _header(_MHSD, _MHSD_HEADER)
        struct.pack_into("<H", wrapper, 0x0C, kind)
        datasets.append(
            _Node(wrapper, children=[_Node(_header(tag, _LIST_HEADER), children=members)])
        )
    return _Node(root, children=datasets)


# --- the store --------------------------------------------------------------------------------


@dataclass(frozen=True)
class ArtworkFiles:
    """What to write into `iPod_Control/Artwork/`: every file, and the names that changed."""

    files: dict[str, bytes]
    changed: frozenset[str]


class ArtworkStore:
    """An ArtworkDB and its thumbnail files, in memory, with add and remove."""

    def __init__(self, model: Model, root: _Node, thumbnails: dict[int, bytearray]) -> None:
        self._model = model
        self._root = root
        self._files = thumbnails
        self._changed: set[int] = set()
        by_kind = {node.u32(0x0C) & 0xFFFF: node.children[0] for node in root.children}
        missing = {_IMAGES, _ALBUMS, _FORMATS} - by_kind.keys()
        if missing:
            message = f"ArtworkDB: no dataset of kind {sorted(missing)}"
            raise FormatError(message)
        self._images = by_kind[_IMAGES]
        self._formats = self._declared_formats(by_kind[_FORMATS])
        self._check_images()

    # construction

    @classmethod
    def empty(cls, model: Model, random: bytes) -> "ArtworkStore":
        """A database with no image. `random` is 24 bytes: the ids the root header carries."""
        if len(random) != _RANDOM_SIZE:
            message = f"random must be {_RANDOM_SIZE} bytes"
            raise ValueError(message)
        return cls(
            model, _empty_tree(model, random), {fmt.format_id: bytearray() for fmt in model.formats}
        )

    @classmethod
    def parse(cls, model: Model, database: bytes, thumbnails: dict[int, bytes]) -> "ArtworkStore":
        """Read `database` and the content of each `F<format>_1.ithmb` (by format id)."""
        root, end = _parse_node(database, 0, len(database))
        if root.tag != _MHFD or end != len(database):
            message = "ArtworkDB: not a single mhfd that fills the file"
            raise FormatError(message)
        files = {
            fmt.format_id: bytearray(thumbnails.get(fmt.format_id, b"")) for fmt in model.formats
        }
        return cls(model, root, files)

    @classmethod
    def load(cls, model: Model, folder: Path) -> "ArtworkStore":
        """Read `ArtworkDB` and the thumbnail files of `folder` (`iPod_Control/Artwork`)."""
        files = {}
        for fmt in model.formats:
            path = folder / fmt.file_name
            if path.is_file():
                files[fmt.format_id] = path.read_bytes()
        return cls.parse(model, (folder / "ArtworkDB").read_bytes(), files)

    def _declared_formats(self, listing: _Node) -> tuple[ThumbnailFormat, ...]:
        declared = []
        for entry in listing.children:
            fmt = KNOWN_FORMATS.get(entry.u32(0x10))
            if fmt is None or entry.u32(0x14) != fmt.size:
                message = "ArtworkDB: a thumbnail format this module does not know"
                raise FormatError(message)
            declared.append(fmt)
        if sorted(f.format_id for f in declared) != sorted(
            f.format_id for f in self._model.formats
        ):
            message = f"ArtworkDB: its formats are not the ones of a {self._model.name}"
            raise FormatError(message)
        return tuple(declared)

    def _thumbnails(self, image: _Node) -> list[_Node]:
        """The `mhni` of an image."""
        return [obj.children[0] for obj in image.children if obj.children]

    def _check_images(self) -> None:
        seen: set[tuple[int, int]] = set()
        ids: set[int] = set()
        for image in self._images.children:
            if image.u32(_I_ID) in ids:
                message = f"ArtworkDB: image {image.u32(_I_ID)} appears twice"
                raise FormatError(message)
            ids.add(image.u32(_I_ID))
            for node in self._thumbnails(image):
                key = (node.u32(_N_FORMAT), node.u32(_N_OFFSET))
                fmt = KNOWN_FORMATS.get(key[0])
                if fmt is None or fmt not in self._formats or node.u32(_N_SIZE) != fmt.size:
                    message = f"ArtworkDB: image {image.u32(_I_ID)} uses an undeclared format"
                    raise FormatError(message)
                if key in seen:
                    message = "ArtworkDB: two images share one thumbnail"
                    raise FormatError(message)
                seen.add(key)
                if key[1] + fmt.size > len(self._files[key[0]]):
                    message = f"ArtworkDB: {fmt.file_name} is shorter than the database says"
                    raise FormatError(message)
        if self._images.children and max(ids) >= self._root.u32(_F_NEXT_ID):
            message = "ArtworkDB: the next image id is not above every image id"
            raise FormatError(message)

    # queries

    @property
    def image_ids(self) -> tuple[int, ...]:
        return tuple(image.u32(_I_ID) for image in self._images.children)

    def thumbnail_bytes(self, image_id: int, format_id: int) -> bytes:
        """The stored bytes of an image in one format."""
        for node in self._thumbnails(self._image(image_id)):
            if node.u32(_N_FORMAT) == format_id:
                offset = node.u32(_N_OFFSET)
                return bytes(self._files[format_id][offset : offset + node.u32(_N_SIZE)])
        message = f"image {image_id} has no thumbnail of format {format_id}"
        raise ValueError(message)

    def references(self, image_id: int) -> int:
        return self._image(image_id).u32(_I_REFERENCES)

    def _image(self, image_id: int) -> _Node:
        for image in self._images.children:
            if image.u32(_I_ID) == image_id:
                return image
        message = f"there is no image {image_id}"
        raise ValueError(message)

    # changes

    def add(
        self,
        image: RawImage,
        track_dbid: int = 0,
        *,
        references: int = 1,
        source_size: int | None = None,
    ) -> int:
        """Register a cover in every format and return its image id (`NewTrack.artwork_id`).

        `track_dbid` is the database id of the first track that uses it; `references` how many
        tracks do. Nothing is changed if any format fails.
        """
        if not 0 <= track_dbid < 1 << 64 or not 1 <= references <= _U32_MAX:
            message = "the track database id must fit in 64 bits and references in 32"
            raise ValueError(message)
        pending = []
        for fmt in self._formats:
            data = encode_thumbnail(fmt, _sized(image, fmt))
            offset = len(self._files[fmt.format_id])
            if offset % fmt.size:
                message = f"{fmt.file_name} does not hold a whole number of thumbnails"
                raise FormatError(message)
            pending.append((fmt, offset, data))
        image_id = self._root.u32(_F_NEXT_ID)
        for fmt, _, data in pending:
            self._files[fmt.format_id] += data
            self._changed.add(fmt.format_id)
        size = image.width * image.height * 3 if source_size is None else source_size
        node = _image_node(
            image_id,
            track_dbid if self._model.link_track_dbid else 0,
            size,
            references,
            [(fmt, offset) for fmt, offset, _ in pending],
        )
        self._images.children.append(node)
        self._root.set_u32(_F_NEXT_ID, image_id + 1)
        return image_id

    def add_reference(self, image_id: int) -> None:
        """One more track uses the image."""
        image = self._image(image_id)
        image.set_u32(_I_REFERENCES, image.u32(_I_REFERENCES) + 1)

    def release(self, image_id: int) -> bool:
        """One track less uses the image; it is removed when none is left. True if removed."""
        image = self._image(image_id)
        count = image.u32(_I_REFERENCES)
        if count > 1:
            image.set_u32(_I_REFERENCES, count - 1)
            return False
        self.remove(image_id)
        return True

    def remove(self, image_id: int) -> None:
        """Drop an image and close the gap it leaves in each thumbnail file."""
        image = self._image(image_id)
        for node in self._thumbnails(image):
            format_id, offset, size = node.u32(_N_FORMAT), node.u32(_N_OFFSET), node.u32(_N_SIZE)
            del self._files[format_id][offset : offset + size]
            self._changed.add(format_id)
            for other in self._images.children:
                if other is image:
                    continue
                for moved in self._thumbnails(other):
                    if moved.u32(_N_FORMAT) == format_id and moved.u32(_N_OFFSET) > offset:
                        moved.set_u32(_N_OFFSET, moved.u32(_N_OFFSET) - size)
        self._images.children[:] = [node for node in self._images.children if node is not image]

    # output

    def serialise(self) -> ArtworkFiles:
        """The files to write. `ArtworkDB` is always listed; thumbnail files only if changed."""
        files = {"ArtworkDB": _encode(self._root)}
        for fmt in self._model.formats:
            files[fmt.file_name] = bytes(self._files[fmt.format_id])
        changed = {fmt.file_name for fmt in self._model.formats if fmt.format_id in self._changed}
        return ArtworkFiles(files, frozenset({"ArtworkDB", *changed}))
