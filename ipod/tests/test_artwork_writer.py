# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ArtworkDB writer: generated gradients and small hand-built databases, nothing from a device.

The oracles are independent of the writer: the existing reader (`artwork.py`) must see the ids,
offsets and sizes that were written; the pixel decoder must give back what was encoded; and the
header of an added image is checked against the layout written out here byte by byte.
"""

import struct
from fractions import Fraction
from pathlib import Path

import pytest

from tests.test_artwork import database, listing, mhfd, mhif, mhii, mhni, mhod, mhsd, sized, thumb
from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import artwork
from ultimatetunes_ipod.itunes import artwork_writer as writer
from ultimatetunes_ipod.itunes.artwork_writer import (
    NANO6,
    NANO7,
    ArtworkStore,
    Model,
    RawImage,
    ThumbnailFormat,
)

RANDOM = bytes(range(24))
MODELS = pytest.mark.parametrize("model", [NANO6, NANO7], ids=["nano6", "nano7"])


def gradient(width: int, height: int, tint: int = 0) -> RawImage:
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes(
                (
                    x * 255 // max(width - 1, 1),
                    y * 255 // max(height - 1, 1),
                    (tint + x + y) % 256,
                )
            )
    return RawImage(width, height, bytes(pixels))


def solid(width: int, height: int, colour: tuple[int, int, int]) -> RawImage:
    return RawImage(width, height, bytes(colour) * (width * height))


def reload(model: Model, store: ArtworkStore) -> ArtworkStore:
    out = store.serialise()
    return ArtworkStore.parse(
        model,
        out.files["ArtworkDB"],
        {fmt.format_id: out.files[fmt.file_name] for fmt in model.formats},
    )


# --- formats and pixels -----------------------------------------------------------------------


def test_the_formats_have_the_sizes_the_devices_declare() -> None:
    sizes = {fmt.format_id: fmt.size for model in (NANO6, NANO7) for fmt in model.formats}
    assert sizes == {
        1085: 15488,
        1073: 115200,
        1074: 5000,
        1089: 6728,
        1010: 115200,
        1013: 5000,
        1015: 6728,
        1016: 6612,
    }
    assert writer.KNOWN_FORMATS[1016].stride == 116
    assert writer.KNOWN_FORMATS[1016].file_name == "F1016_1.ithmb"


def test_every_rgb565_word_survives_decode_then_encode() -> None:
    fmt = ThumbnailFormat(9000, 256, 256)
    words = struct.pack("<65536H", *range(65536))
    image = writer.decode_thumbnail(fmt, words)
    assert writer.encode_thumbnail(fmt, image) == words


def test_pixels_are_little_endian_rgb565() -> None:
    fmt = ThumbnailFormat(9001, 2, 1)
    image = RawImage(2, 1, bytes([255, 0, 0, 0, 255, 0]))
    assert writer.encode_thumbnail(fmt, image) == bytes([0x00, 0xF8, 0xE0, 0x07])
    assert writer.decode_thumbnail(fmt, bytes([0x1F, 0x00, 0xFF, 0xFF])).rgb == bytes(
        [0, 0, 255, 255, 255, 255]
    )


def test_rows_are_padded_to_four_bytes_with_zeros() -> None:
    fmt = ThumbnailFormat(9002, 3, 2)  # 6 bytes of pixels, a stride of 8
    assert (fmt.stride, fmt.size) == (8, 16)
    image = solid(3, 2, (255, 255, 255))
    data = writer.encode_thumbnail(fmt, image)
    assert data == (b"\xff\xff" * 3 + b"\x00\x00") * 2
    assert writer.decode_thumbnail(fmt, data) == image


def test_sizes_that_do_not_fit_are_refused() -> None:
    fmt = ThumbnailFormat(9003, 2, 2)
    with pytest.raises(ValueError, match="not the size"):
        writer.encode_thumbnail(fmt, solid(3, 2, (0, 0, 0)))
    with pytest.raises(ValueError, match="not 3"):
        writer.decode_thumbnail(fmt, b"abc")
    with pytest.raises(ValueError, match="RawImage"):
        RawImage(2, 2, bytes(11))
    with pytest.raises(ValueError, match="RawImage"):
        RawImage(0, 2, b"")


def test_scaling_keeps_flat_colours_whatever_the_shapes() -> None:
    for width, height in ((7, 7), (300, 120), (50, 301), (1, 1)):
        for fmt in (ThumbnailFormat(9004, 5, 5), ThumbnailFormat(9005, 13, 13)):
            out = writer.fit_to_format(solid(width, height, (10, 128, 250)), fmt)
            assert out == solid(fmt.width, fmt.height, (10, 128, 250))


def test_scaling_down_averages_the_area_exactly() -> None:
    four = RawImage(2, 2, bytes([0, 0, 0, 100, 0, 0, 0, 100, 0, 0, 0, 200]))
    one = writer.fit_to_format(four, ThumbnailFormat(9006, 1, 1))
    assert one.rgb == bytes([25, 25, 50])
    thirds = RawImage(3, 3, bytes(range(10, 37)))
    out = writer.fit_to_format(thirds, ThumbnailFormat(9007, 2, 2))
    third = Fraction(3, 2)  # each output pixel covers 1.5 x 1.5 source pixels

    def overlap(index: int, source: int) -> Fraction:
        low, high = (
            max(index * third, Fraction(source)),
            min((index + 1) * third, Fraction(source + 1)),
        )
        return max(Fraction(0), high - low)

    for y in range(2):
        for x in range(2):
            for channel in range(3):
                total = sum(
                    overlap(x, sx) * overlap(y, sy) * thirds.rgb[(sy * 3 + sx) * 3 + channel]
                    for sx in range(3)
                    for sy in range(3)
                )
                expected = total / (third * third)
                assert out.rgb[(y * 2 + x) * 3 + channel] == int(expected + Fraction(1, 2))


def test_scaling_up_repeats_pixels() -> None:
    two = RawImage(2, 2, bytes([10, 0, 0, 20, 0, 0, 30, 0, 0, 40, 0, 0]))
    out = writer.fit_to_format(two, ThumbnailFormat(9008, 4, 4))
    reds = [out.rgb[i * 3] for i in range(16)]
    assert reds == [10, 10, 20, 20] * 2 + [30, 30, 40, 40] * 2


def test_a_wide_picture_is_cropped_in_the_centre() -> None:
    row = bytes([255, 0, 0]) * 2 + bytes([0, 255, 0]) * 2 + bytes([0, 0, 255]) * 2
    out = writer.fit_to_format(RawImage(6, 2, row * 2), ThumbnailFormat(9009, 2, 2))
    assert out == solid(2, 2, (0, 255, 0))
    bands = (bytes([255, 0, 0]), bytes([0, 255, 0]), bytes([0, 0, 255]))
    tall = RawImage(2, 6, b"".join(colour * 2 for colour in bands for _ in range(2)))
    assert writer.fit_to_format(tall, ThumbnailFormat(9010, 2, 2)) == solid(2, 2, (0, 255, 0))


# --- an empty database, adding, and the reader as oracle --------------------------------------


@MODELS
def test_an_empty_database_is_a_valid_artwork_database(model: Model) -> None:
    store = ArtworkStore.empty(model, RANDOM)
    out = store.serialise()
    assert out.changed == {"ArtworkDB"}
    assert set(out.files) == {"ArtworkDB", *(fmt.file_name for fmt in model.formats)}
    report = artwork.parse(out.files["ArtworkDB"])
    assert (report.image_count, report.album_count, report.thumbnails) == (0, 0, ())
    assert [(f.format_id, f.image_size) for f in report.declared_formats] == [
        (fmt.format_id, fmt.size) for fmt in model.formats
    ]
    root = out.files["ArtworkDB"][:0x84]
    assert struct.unpack_from("<IIII", root, 0x10) == (6, 3, 0, 100)
    assert root[0x20:0x30] == RANDOM[:16]
    assert root[0x3C:0x44] == RANDOM[16:]
    assert writer.rewrite_database(out.files["ArtworkDB"]) == out.files["ArtworkDB"]


def test_the_random_bytes_must_be_24() -> None:
    with pytest.raises(ValueError, match="24 bytes"):
        ArtworkStore.empty(NANO6, b"short")


@MODELS
def test_an_added_image_is_seen_by_the_reader_and_decodes_back(model: Model) -> None:
    store = ArtworkStore.empty(model, RANDOM)
    first = store.add(gradient(90, 60), 0x1122334455667788)
    second = store.add(gradient(31, 31, tint=50), 5, references=3)
    assert (first, second) == (100, 101)
    out = store.serialise()
    assert out.changed == set(out.files)
    report = artwork.parse(out.files["ArtworkDB"])
    assert report.image_count == 2
    assert struct.unpack_from("<I", out.files["ArtworkDB"], 0x1C)[0] == 102
    by_image = {(t.image_id, t.format_id): t for t in report.thumbnails}
    for image_id, slot in ((100, 0), (101, 1)):
        for fmt in model.formats:
            thumbnail = by_image[(image_id, fmt.format_id)]
            assert (thumbnail.offset, thumbnail.size) == (slot * fmt.size, fmt.size)
            assert (thumbnail.width, thumbnail.height) == (fmt.width, fmt.height)
            assert len(out.files[fmt.file_name]) == 2 * fmt.size
    # the pixels: the picture at 100 is a 60x60 crop of the gradient; compare with the same scaling
    # done on a fresh crop (the red channel is horizontal, so it grows from left to right)
    for fmt in model.formats:
        stored = writer.decode_thumbnail(fmt, store.thumbnail_bytes(100, fmt.format_id))
        row = [stored.rgb[x * 3] for x in range(fmt.width)]
        assert row == sorted(row)
        assert row[0] < 70
        assert row[-1] > 190
        other = writer.decode_thumbnail(fmt, store.thumbnail_bytes(101, fmt.format_id))
        assert other.rgb[2] != stored.rgb[2]
    assert reload(model, store).image_ids == (100, 101)
    assert store.references(100) == 1
    assert store.references(101) == 3


@MODELS
def test_the_header_of_an_added_image_has_the_layout_the_devices_write(model: Model) -> None:
    store = ArtworkStore.empty(model, RANDOM)
    store.add(solid(4, 4, (1, 2, 3)), 0xAABBCCDD11223344, source_size=777)
    db = store.serialise().files["ArtworkDB"]
    start = db.find(b"mhii")
    total = struct.unpack_from("<I", db, start + 8)[0]
    image = db[start : start + total]
    assert total == 928
    header = bytearray(0x98)
    header[:4] = b"mhii"
    struct.pack_into("<III", header, 4, 0x98, 928, 5)
    struct.pack_into("<I", header, 0x10, 100)
    struct.pack_into("<Q", header, 0x14, 0xAABBCCDD11223344 if model.link_track_dbid else 0)
    struct.pack_into("<I", header, 0x30, 777)
    struct.pack_into("<II", header, 0x38, 1, 1)
    struct.pack_into("<QQ", header, 0x48, 0x7FF8000000000000, 0x7FF8000000000000)
    assert image[:0x98] == header
    position = 0x98
    for fmt in model.formats:
        name = f":{fmt.file_name}".encode("utf-16-le")
        mhni_part = bytearray(0x4C)
        mhni_part[:4] = b"mhni"
        struct.pack_into("<III", mhni_part, 4, 0x4C, 0x4C + 0x18 + 12 + len(name), 1)
        struct.pack_into("<III", mhni_part, 0x10, fmt.format_id, 0, fmt.size)
        struct.pack_into("<HH", mhni_part, 0x20, fmt.height, fmt.width)
        struct.pack_into("<I", mhni_part, 0x28, fmt.size)
        string_mhod = (
            b"mhod"
            + struct.pack("<III", 0x18, 0x18 + 12 + len(name), 3)
            + bytes(8)
            + struct.pack("<I", len(name))
            + bytes([2, 0, 0, 0])
            + bytes(4)
            + name
        )
        node = bytes(mhni_part) + string_mhod
        holder = b"mhod" + struct.pack("<III", 0x18, 0x18 + len(node), 2) + bytes(8) + node
        assert image[position : position + len(holder)] == holder
        position += len(holder)
    assert image[position:] == b"mhod" + struct.pack("<III", 0x18, 0x78, 6) + bytes(8) + (
        b"mhaf" + struct.pack("<II", 96, 60) + bytes(84)
    )


def test_the_source_size_defaults_to_the_raw_size() -> None:
    store = ArtworkStore.empty(NANO6, RANDOM)
    store.add(solid(5, 4, (0, 0, 0)))
    db = store.serialise().files["ArtworkDB"]
    assert struct.unpack_from("<I", db, db.find(b"mhii") + 0x30)[0] == 60


def test_bad_arguments_change_nothing() -> None:
    store = ArtworkStore.empty(NANO6, RANDOM)
    before = store.serialise()
    for dbid, references in ((-1, 1), (1 << 64, 1), (0, 0), (0, 1 << 32)):
        with pytest.raises(ValueError, match="must fit"):
            store.add(solid(2, 2, (0, 0, 0)), dbid, references=references)
    assert store.serialise() == before


def test_a_thumbnail_file_with_a_partial_slot_is_not_extended() -> None:
    db = ArtworkStore.empty(NANO6, RANDOM).serialise().files["ArtworkDB"]
    store = ArtworkStore.parse(NANO6, db, {1073: bytes(5)})
    with pytest.raises(FormatError, match="whole number"):
        store.add(solid(2, 2, (0, 0, 0)))
    assert store.image_ids == ()
    assert store.serialise().files["F1085_1.ithmb"] == b""


# --- no-op rewrite ----------------------------------------------------------------------------


@MODELS
def test_a_parse_and_write_without_changes_is_byte_identical(model: Model) -> None:
    store = ArtworkStore.empty(model, RANDOM)
    for index in range(3):
        store.add(gradient(20 + index, 20), index)
    out = store.serialise()
    again = reload(model, store).serialise()
    assert again.files == out.files
    assert again.changed == {"ArtworkDB"}
    assert writer.rewrite_database(out.files["ArtworkDB"]) == out.files["ArtworkDB"]


def test_unknown_objects_and_odd_headers_are_kept() -> None:
    data = bytearray(
        database(
            [
                mhii(
                    7, [mhod(2, b"not a node"), mhod(5, mhni(1085, 0, 15488)), mhod(4, b"opaque")]
                ),
            ],
            [mhif(1085, 15488)],
        )
    )
    assert writer.rewrite_database(bytes(data)) == bytes(data)
    albums = mhfd([mhsd(2, listing(b"mhla", [sized(b"mhba", 148, b"abcd")]))])
    assert writer.rewrite_database(albums) == albums


# --- refusing odd files -----------------------------------------------------------------------


def refused(data: bytes, message: str) -> None:
    with pytest.raises(FormatError, match=message):
        writer.rewrite_database(data)


def valid_bytes() -> bytes:
    store = ArtworkStore.empty(NANO6, RANDOM)
    store.add(solid(2, 2, (9, 9, 9)))
    return store.serialise().files["ArtworkDB"]


def test_damaged_trees_are_refused() -> None:
    good = valid_bytes()
    refused(b"", "truncated")
    refused(good[:-1], "length outside")
    refused(good + b"\x00", "fills the file")
    refused(sized(b"mhsd", 96, listing(b"mhla", [])), "fills the file")
    patched = bytearray(good)
    patched[4:8] = struct.pack("<I", 8)
    refused(bytes(patched), "header that does not fit")
    patched[4:8] = struct.pack("<I", len(good) + 1)
    refused(bytes(patched), "header that does not fit")
    patched = bytearray(good)
    patched[0x84 : 0x84 + 4] = b"zzzz"
    refused(bytes(patched), "unknown record")
    patched = bytearray(good)
    patched[0x84 : 0x84 + 4] = b"mhii"  # a dataset that is not one
    refused(bytes(patched), "unexpected children")
    patched = bytearray(good)
    first = good.find(b"mhii")
    patched[first : first + 4] = b"mhba"
    refused(bytes(patched), "inside")
    patched = bytearray(good)
    mhod_at = good.find(b"mhod")
    patched[mhod_at + 8 : mhod_at + 12] = struct.pack("<I", 0x18 + 0x4C + 0x18 + 40 + 4)
    refused(bytes(patched), "bytes after the mhni")
    patched = bytearray(good)
    patched[first + 8 : first + 12] = struct.pack("<I", 1 << 20)
    refused(bytes(patched), "outside its parent")
    patched = bytearray(good)
    patched[first + 8 : first + 12] = struct.pack("<I", 4)
    refused(bytes(patched), "outside its parent")


def test_a_dataset_must_hold_exactly_one_list() -> None:
    refused(mhfd([mhsd(2, b"")]), "unexpected children")
    refused(mhfd([mhsd(2, listing(b"mhla", []) + listing(b"mhla", []))]), "unexpected children")


# --- store checks -----------------------------------------------------------------------------

FORMATS = [mhif(fmt.format_id, fmt.size) for fmt in NANO6.formats]


def with_next_id(data: bytes, value: int) -> bytes:
    patched = bytearray(data)
    patched[0x1C:0x20] = struct.pack("<I", value)
    return bytes(patched)


def parse_nano6(images: list[bytes], files: dict[int, bytes], next_id: int = 500) -> ArtworkStore:
    return ArtworkStore.parse(NANO6, with_next_id(database(images, FORMATS), next_id), files)


def test_a_consistent_hand_built_database_is_accepted() -> None:
    store = parse_nano6(
        [mhii(100, [thumb(1085, 0, 15488)]), mhii(101, [thumb(1085, 15488, 15488)])],
        {1085: bytes(2 * 15488)},
    )
    assert store.image_ids == (100, 101)
    with pytest.raises(ValueError, match="no thumbnail of format 1073"):
        store.thumbnail_bytes(100, 1073)
    with pytest.raises(ValueError, match="no image 7"):
        store.references(7)


def test_inconsistent_stores_are_refused() -> None:
    fits = {1085: bytes(2 * 15488)}

    def refused_store(images: list[bytes], files: dict[int, bytes], message: str) -> None:
        with pytest.raises(FormatError, match=message):
            parse_nano6(images, files)

    refused_store([mhii(1, [thumb(9999, 0, 4)])], fits, "undeclared format")
    refused_store([mhii(1, [thumb(1085, 0, 4)])], fits, "undeclared format")
    refused_store([mhii(1, [thumb(1013, 0, 5000)])], fits, "undeclared format")
    refused_store(
        [mhii(1, [thumb(1085, 0, 15488)]), mhii(2, [thumb(1085, 0, 15488)])], fits, "share"
    )
    refused_store([mhii(1, [thumb(1085, 15488, 15488)])], {1085: bytes(15488)}, "shorter")
    refused_store(
        [mhii(1, [thumb(1085, 0, 15488)]), mhii(1, [thumb(1085, 15488, 15488)])], fits, "twice"
    )
    with pytest.raises(FormatError, match="next image id"):
        parse_nano6([mhii(600, [])], fits)


def test_the_declared_formats_must_be_the_models() -> None:
    def parse(declared: list[bytes], model: Model = NANO6) -> None:
        ArtworkStore.parse(model, database([], declared), {})

    with pytest.raises(FormatError, match="does not know"):
        parse([mhif(4242, 100)])
    with pytest.raises(FormatError, match="does not know"):
        parse([mhif(1085, 100)])
    with pytest.raises(FormatError, match="not the ones of a nano6"):
        parse(FORMATS[:3])
    with pytest.raises(FormatError, match="not the ones of a nano7"):
        parse(FORMATS, NANO7)
    parse(FORMATS)


def test_every_kind_of_dataset_must_be_there() -> None:
    data = mhfd([mhsd(1, listing(b"mhli", [])), mhsd(3, listing(b"mhlf", FORMATS))])
    with pytest.raises(FormatError, match="no dataset of kind"):
        ArtworkStore.parse(NANO6, data, {})
    with pytest.raises(FormatError, match="not a single mhfd"):
        ArtworkStore.parse(NANO6, sized(b"mhsd", 96, listing(b"mhla", [])), {})


# --- removing ---------------------------------------------------------------------------------


@MODELS
def test_removing_an_image_closes_the_gap_and_keeps_the_others(model: Model) -> None:
    store = ArtworkStore.empty(model, RANDOM)
    ids = [store.add(gradient(30, 30, tint=10 * n), n + 1) for n in range(4)]
    saved = {
        (image_id, fmt.format_id): store.thumbnail_bytes(image_id, fmt.format_id)
        for image_id in ids
        for fmt in model.formats
    }
    store.remove(ids[1])
    assert store.image_ids == (ids[0], ids[2], ids[3])
    with pytest.raises(ValueError, match="no image"):
        store.remove(ids[1])
    out = store.serialise()
    assert out.changed == set(out.files)
    report = artwork.parse(out.files["ArtworkDB"])
    for thumbnail in report.thumbnails:
        fmt = writer.KNOWN_FORMATS[thumbnail.format_id]
        slot = (ids[0], ids[2], ids[3]).index(thumbnail.image_id)
        assert thumbnail.offset == slot * fmt.size
        stored = out.files[fmt.file_name][thumbnail.offset : thumbnail.offset + thumbnail.size]
        assert stored == saved[(thumbnail.image_id, fmt.format_id)]
    assert all(len(out.files[fmt.file_name]) == 3 * fmt.size for fmt in model.formats)
    assert reload(model, store).image_ids == (ids[0], ids[2], ids[3])
    store.remove(ids[3])
    store.remove(ids[0])
    store.remove(ids[2])
    assert not store.image_ids
    assert all(not store.serialise().files[fmt.file_name] for fmt in model.formats)
    assert store.add(solid(3, 3, (1, 1, 1))) == 104  # ids are never reused


def test_references_are_counted_and_the_last_release_removes_the_image() -> None:
    store = ArtworkStore.empty(NANO6, RANDOM)
    first = store.add(solid(3, 3, (1, 1, 1)))
    second = store.add(solid(3, 3, (2, 2, 2)))
    store.add_reference(first)
    assert store.references(first) == 2
    assert store.release(first) is False
    assert store.references(first) == 1
    assert store.release(first) is True
    assert store.image_ids == (second,)
    with pytest.raises(ValueError, match="no image"):
        store.release(first)
    with pytest.raises(ValueError, match="no image"):
        store.add_reference(first)


def test_an_unchanged_store_only_lists_the_database_as_changed() -> None:
    store = ArtworkStore.empty(NANO7, RANDOM)
    store.add(solid(3, 3, (1, 1, 1)))
    store.add_reference(100)
    other = reload(NANO7, store)
    other.add_reference(100)
    assert other.serialise().changed == {"ArtworkDB"}


# --- from a folder ----------------------------------------------------------------------------


def test_a_store_is_loaded_from_a_folder(tmp_path: Path) -> None:
    store = ArtworkStore.empty(NANO7, RANDOM)
    store.add(gradient(20, 20))
    for name, data in store.serialise().files.items():
        if name != "F1013_1.ithmb":
            (tmp_path / name).write_bytes(data)
    with pytest.raises(FormatError, match="shorter"):
        ArtworkStore.load(NANO7, tmp_path)
    (tmp_path / "F1013_1.ithmb").write_bytes(store.serialise().files["F1013_1.ithmb"])
    assert ArtworkStore.load(NANO7, tmp_path).image_ids == (100,)
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "ArtworkDB").write_bytes(
        ArtworkStore.empty(NANO7, RANDOM).serialise().files["ArtworkDB"]
    )
    assert ArtworkStore.load(NANO7, empty).image_ids == ()
