# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ArtworkDB reader, on small databases built here byte by byte (made-up values only)."""

import struct
from pathlib import Path

import pytest

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import artwork


def record(tag: bytes, header_len: int, third: int, body: bytes = b"") -> bytes:
    """A record with a zero-filled header of `header_len`; `body` goes right after it."""
    head = bytearray(header_len)
    head[:4] = tag
    struct.pack_into("<II", head, 4, header_len, third)
    return bytes(head) + body


def sized(tag: bytes, header_len: int, body: bytes = b"") -> bytes:
    return record(tag, header_len, header_len + len(body), body)


def mhni(format_id: int, offset: int, size: int, height: int = 10, width: int = 20) -> bytes:
    node = bytearray(record(b"mhni", 76, 76))
    struct.pack_into("<IIII", node, 0x0C, 0, format_id, offset, size)
    struct.pack_into("<HH", node, 0x20, height, width)
    struct.pack_into("<I", node, 8, len(node))
    return bytes(node)


def mhod(kind: int, body: bytes = b"") -> bytes:
    data = bytearray(sized(b"mhod", 24, body))
    struct.pack_into("<H", data, 0x0C, kind)
    return bytes(data)


def thumb(format_id: int, offset: int, size: int, **dims: int) -> bytes:
    return mhod(2, mhni(format_id, offset, size, **dims))


def mhii(image_id: int, objects: list[bytes], declared: int | None = None) -> bytes:
    header = bytearray(record(b"mhii", 152, 0))
    struct.pack_into("<II", header, 0x0C, len(objects) if declared is None else declared, image_id)
    body = b"".join(objects)
    struct.pack_into("<I", header, 8, len(header) + len(body))
    return bytes(header) + body


def mhif(format_id: int, image_size: int) -> bytes:
    data = bytearray(sized(b"mhif", 124))
    struct.pack_into("<II", data, 0x10, format_id, image_size)
    return bytes(data)


def listing(tag: bytes, members: list[bytes], count: int | None = None) -> bytes:
    return record(tag, 92, len(members) if count is None else count, b"".join(members))


def mhsd(kind: int, body: bytes) -> bytes:
    data = bytearray(sized(b"mhsd", 96, body))
    struct.pack_into("<H", data, 0x0C, kind)
    return bytes(data)


def mhfd(datasets: list[bytes], declared: int | None = None) -> bytes:
    data = bytearray(sized(b"mhfd", 0x84, b"".join(datasets)))
    struct.pack_into("<I", data, 0x14, len(datasets) if declared is None else declared)
    return bytes(data)


def database(images: list[bytes], formats: list[bytes] | None = None) -> bytes:
    return mhfd(
        [
            mhsd(1, listing(b"mhli", images)),
            mhsd(2, listing(b"mhla", [])),
            mhsd(3, listing(b"mhlf", formats or [])),
        ]
    )


def test_a_database_is_walked_and_its_thumbnails_listed() -> None:
    data = database(
        [
            mhii(
                100,
                [
                    thumb(1085, 0, 15488, height=88, width=88),
                    thumb(1073, 115200, 115200, height=240, width=240),
                    mhod(6, b"mhaf" + bytes(60)),
                ],
            ),
            mhii(101, [thumb(1085, 15488, 15488)]),
        ],
        [mhif(1085, 15488), mhif(1073, 115200)],
    )
    report = artwork.parse(data)
    assert report.image_count == 2
    assert report.album_count == 0
    assert report.format_ids == (1073, 1085)
    assert report.declared_formats == (
        artwork.FormatEntry(1085, 15488),
        artwork.FormatEntry(1073, 115200),
    )
    assert report.thumbnails == (
        artwork.Thumbnail(100, 1085, 0, 15488, 88, 88),
        artwork.Thumbnail(100, 1073, 115200, 115200, 240, 240),
        artwork.Thumbnail(101, 1085, 15488, 15488, 10, 20),
    )


def test_an_empty_database_has_no_images() -> None:
    report = artwork.parse(database([]))
    assert report.image_count == 0
    assert report.thumbnails == ()
    assert report.format_ids == ()


def test_albums_unknown_datasets_and_full_size_images_are_handled() -> None:
    album = sized(b"mhba", 148)
    data = mhfd(
        [
            mhsd(1, listing(b"mhli", [mhii(5, [mhod(5, mhni(1000, 8, 4))])])),
            mhsd(2, listing(b"mhla", [album, album])),
            mhsd(9, b"whatever this dataset holds"),
        ]
    )
    report = artwork.parse(data)
    assert report.album_count == 2
    assert report.image_count == 1
    assert report.thumbnails == (artwork.Thumbnail(5, 1000, 8, 4, 10, 20),)


def test_a_thumbnail_object_without_a_node_is_skipped() -> None:
    report = artwork.parse(database([mhii(1, [mhod(2), mhod(4, b"opaque")])]))
    assert report.image_count == 1
    assert report.thumbnails == ()


def refused(data: bytes, message: str) -> None:
    with pytest.raises(FormatError, match=message):
        artwork.parse(data)


def test_a_file_that_is_not_an_artwork_database_is_refused() -> None:
    refused(b"", "truncated")
    refused(b"mhfd", "truncated")
    refused(sized(b"mhbd", 0x84), "expected b'mhfd'")
    refused(record(b"mhfd", 0x10, 0x10), "header that is too short")


def test_lengths_that_do_not_fit_are_refused() -> None:
    good = database([mhii(1, [thumb(1085, 0, 10)])])
    refused(good + b"\x00", "the file has")
    refused(good[:-1], "length outside its parent")
    refused(struct.pack("<4sII", b"mhfd", 4, 100) + bytes(100), "header length")
    refused(struct.pack("<4sII", b"mhfd", 0x84, 8) + bytes(0x84), "length outside")


def test_the_dataset_count_must_match() -> None:
    refused(mhfd([mhsd(2, listing(b"mhla", []))], declared=2), "2 datasets declared, 1 found")


def test_a_root_with_something_other_than_datasets_is_refused() -> None:
    refused(mhfd([sized(b"mhli", 92)]), "expected b'mhsd'")


def test_list_counts_must_match_the_children() -> None:
    image = mhii(1, [thumb(1085, 0, 10)])
    too_few = mhfd([mhsd(1, listing(b"mhli", [image, image], count=1))])
    refused(too_few, "other bytes after them")
    too_many = mhfd([mhsd(1, listing(b"mhli", [image], count=2))])
    refused(too_many, "truncated")


def test_a_list_with_the_wrong_members_is_refused() -> None:
    refused(mhfd([mhsd(1, listing(b"mhli", [mhif(1, 1)]))]), "expected b'mhii'")
    refused(mhfd([mhsd(1, listing(b"mhla", []))]), "expected b'mhli'")


def test_the_object_count_of_an_image_must_match() -> None:
    refused(database([mhii(7, [thumb(1085, 0, 10)], declared=2)]), "image 7 declares 2 objects")


def test_an_image_holding_something_other_than_objects_is_refused() -> None:
    refused(database([mhii(7, [sized(b"mhni", 76)])]), "expected b'mhod'")


def test_a_thumbnail_node_must_be_a_node_with_a_full_header() -> None:
    refused(database([mhii(1, [mhod(2, sized(b"mhii", 152))])]), "expected b'mhni'")
    refused(database([mhii(1, [mhod(2, sized(b"mhni", 20))])]), "header that is too short")


def test_a_short_image_or_format_header_is_refused() -> None:
    refused(database([sized(b"mhii", 0x10)]), "header that is too short")
    refused(database([], [sized(b"mhif", 0x14)]), "mhif at")


def test_a_short_dataset_header_is_refused() -> None:
    refused(mhfd([sized(b"mhsd", 0x0C)]), "header that is too short")


def test_the_database_is_read_from_a_folder(tmp_path: Path) -> None:
    (tmp_path / "ArtworkDB").write_bytes(database([mhii(1, [thumb(1085, 0, 10)])]))
    assert artwork.read(tmp_path).image_count == 1
    with pytest.raises(FormatError, match="cannot read ArtworkDB"):
        artwork.read(tmp_path / "elsewhere")


def test_every_referenced_thumbnail_file_is_checked(tmp_path: Path) -> None:
    report = artwork.parse(
        database(
            [
                mhii(1, [thumb(1085, 0, 100), thumb(1073, 0, 50)]),
                mhii(2, [thumb(1085, 100, 100), thumb(1074, 0, 10)]),
            ]
        )
    )
    (tmp_path / "F1085_1.ithmb").write_bytes(bytes(200))
    (tmp_path / "F1073_1.ithmb").write_bytes(bytes(49))  # one byte short
    checks = {check.format_id: check for check in artwork.check_files(report, tmp_path)}
    assert sorted(checks) == [1073, 1074, 1085]
    assert checks[1085].ok
    assert checks[1085].needed == 200
    assert checks[1085].path == tmp_path / "F1085_1.ithmb"
    assert not checks[1073].ok
    assert checks[1073].present
    assert (checks[1073].file_size, checks[1073].needed) == (49, 50)
    assert not checks[1074].ok
    assert not checks[1074].present
    assert checks[1074].file_size == 0


def test_a_larger_file_is_fine(tmp_path: Path) -> None:
    report = artwork.parse(database([mhii(1, [thumb(1085, 0, 100)])]))
    (tmp_path / "F1085_1.ithmb").write_bytes(bytes(5000))
    (check,) = artwork.check_files(report, tmp_path)
    assert check.ok
