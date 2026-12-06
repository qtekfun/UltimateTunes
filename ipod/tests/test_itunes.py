# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""iTunesCDB container, checksum book and SysInfo, on synthetic data (made-up GUID)."""

import zlib

import pytest

from ultimatetunes_ipod import hashab
from ultimatetunes_ipod.device import SysInfo, parse_sysinfo
from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import checksum_book, container
from ultimatetunes_ipod.itunes import tree as tree_module
from ultimatetunes_ipod.itunes.container import SignatureStatus

GUID = bytes.fromhex("0123456789abcdef")  # made up
RANDOM = bytes(range(23))
TREE = b"mhsd" + bytes(200)


def make_template(version: int = 0x73) -> bytes:
    header = bytearray(container.HEADER_LEN)
    header[:4] = b"mhbd"
    header[4:8] = container.HEADER_LEN.to_bytes(4, "little")
    header[0x10:0x14] = version.to_bytes(4, "little")
    header[0x14:0x18] = (5).to_bytes(4, "little")
    header[0x18:0x20] = b"\x07" * 8  # database id: zeroed while signing
    return bytes(header)


def sealed() -> bytes:
    return container.seal(make_template(), TREE, GUID, RANDOM)


def test_a_sealed_file_has_the_layout_the_devices_use() -> None:
    data = sealed()
    root = container.parse_root(data)
    assert root.header_len == 0xF4
    assert root.total_len == len(data)
    assert root.scheme == 3
    assert root.compressed
    assert root.version == 0x73
    assert root.child_count == 5
    assert hashab.recover_random(root.signature) == RANDOM
    assert container.body(data) == TREE


def test_a_sealed_file_verifies_for_its_device_only() -> None:
    data = sealed()
    assert container.check_signature(data, GUID) is SignatureStatus.VALID
    assert container.check_signature(data, bytes(8)) is SignatureStatus.INVALID


def test_changing_the_body_or_the_header_breaks_the_signature() -> None:
    data = bytearray(sealed())
    data[-1] ^= 1
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.INVALID
    data = bytearray(sealed())
    data[0x10] ^= 1  # a header field that is signed
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.INVALID


def test_the_database_id_is_not_covered_by_the_signature() -> None:
    data = bytearray(sealed())
    data[0x18:0x20] = b"\x09" * 8
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.VALID


def test_a_file_signed_with_the_scheme_4_digest_is_reported_as_legacy() -> None:
    data = bytearray(sealed())
    data[0xAB:0xE4] = bytes(57)
    data[0xAB:0xE4] = hashab.calc_hashab(container._digest(bytes(data), 4), GUID, RANDOM)
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.LEGACY_SCHEME_4


def test_an_unsigned_file_and_another_scheme_are_told_apart() -> None:
    data = bytearray(sealed())
    data[0x30] = 4
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.UNSUPPORTED
    data[0xAB:0xE4] = bytes(57)
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.ABSENT


def test_an_uncompressed_body_is_returned_as_it_is() -> None:
    data = bytearray(container.HEADER_LEN) + TREE
    data[:4] = b"mhbd"
    data[4:8] = container.HEADER_LEN.to_bytes(4, "little")
    data[8:12] = len(data).to_bytes(4, "little")
    assert container.body(bytes(data)) == TREE


def test_a_damaged_or_foreign_file_is_refused() -> None:
    data = bytearray(sealed())
    with pytest.raises(FormatError, match="no mhbd"):
        container.parse_root(b"xxxx" + bytes(300))
    with pytest.raises(FormatError, match="no mhbd"):
        container.parse_root(b"mhbd")
    wrong_header = bytearray(data)
    wrong_header[4] = 0x10
    with pytest.raises(FormatError, match="header length"):
        container.parse_root(bytes(wrong_header))
    with pytest.raises(FormatError, match="bytes but the file has"):
        container.parse_root(bytes(data[:-3]))
    broken = bytearray(container.HEADER_LEN) + b"not zlib"
    broken[:4] = b"mhbd"
    broken[4:8] = container.HEADER_LEN.to_bytes(4, "little")
    broken[8:12] = len(broken).to_bytes(4, "little")
    broken[0xA8] = 1
    with pytest.raises(FormatError, match="damaged"):
        container.body(bytes(broken))


def test_sealing_needs_a_header_template_and_23_random_bytes() -> None:
    with pytest.raises(FormatError, match="template"):
        container.seal(b"nope", TREE, GUID, RANDOM)
    with pytest.raises(ValueError, match="random must be 23"):
        container.seal(make_template(), TREE, GUID, bytes(22))


def test_the_body_is_compressed_at_level_one_like_the_devices_files() -> None:
    assert sealed()[container.HEADER_LEN :] == zlib.compress(TREE, 1)


# ---- Locations.itdb.cbk

LOCATIONS = bytes(range(256)) * 9  # 2304 bytes: two full blocks and a short one


def test_a_checksum_book_has_the_signature_the_top_hash_and_one_hash_per_block() -> None:
    book = checksum_book.build(LOCATIONS, GUID, RANDOM)
    assert len(book) == 57 + 20 + 20 * 3
    assert checksum_book.check(book, LOCATIONS, GUID).ok


def test_a_checksum_book_notices_each_kind_of_damage() -> None:
    book = checksum_book.build(LOCATIONS, GUID, RANDOM)
    changed = checksum_book.check(book, LOCATIONS[:-1] + b"\x00", GUID)
    assert not changed.blocks_match
    assert changed.top_hash_matches
    assert changed.signature_valid
    assert not checksum_book.check(book, LOCATIONS, bytes(8)).signature_valid
    broken = bytearray(book)
    broken[-1] ^= 1
    report = checksum_book.check(bytes(broken), LOCATIONS, GUID)
    assert not report.top_hash_matches
    assert not report.ok


def test_a_truncated_checksum_book_is_not_ok() -> None:
    report = checksum_book.check(b"short", LOCATIONS, GUID)
    assert not report.blocks_match
    assert not report.top_hash_matches
    assert not report.signature_valid
    assert not report.ok


# ---- SysInfo

SYSINFO = (
    "ModelNumStr: xA899\nModelFamily: iPod nano\nGeneration: 6\nCapacity: 8GB\n"
    "FirewireGuid: 0x0123456789ABCDEF\n"
)


def test_sysinfo_is_read_and_its_guid_is_never_printed() -> None:
    info = parse_sysinfo(SYSINFO)
    assert info == SysInfo("xA899", "iPod nano", "6", "8GB", GUID)
    assert "0123456789" not in repr(info)
    assert "<hidden>" in repr(info)


def test_sysinfo_accepts_a_guid_without_prefix_and_missing_optional_keys() -> None:
    info = parse_sysinfo("FirewireGuid: 0123456789abcdef\nnoise without separator\n")
    assert info.guid == GUID
    assert info.model_number == ""


@pytest.mark.parametrize("text", ["", "FirewireGuid: 12\n", "FirewireGuid: 0xZZZZZZZZZZZZZZZZ\n"])
def test_sysinfo_without_a_usable_guid_is_refused(text: str) -> None:
    with pytest.raises(FormatError, match="FirewireGuid"):
        parse_sysinfo(text)


# ---- the tree of datasets


def chunk(
    tag: bytes, header_len: int, total_len: int, fields: dict[int, int] | None = None
) -> bytes:
    raw = bytearray(max(total_len, header_len))
    raw[:4] = tag
    raw[4:8] = header_len.to_bytes(4, "little")
    raw[8:12] = total_len.to_bytes(4, "little")
    for position, value in (fields or {}).items():
        raw[position : position + 4] = value.to_bytes(4, "little")
    return bytes(raw)


def dataset(kind: int, list_tag: bytes, entries: int, body: int = 20) -> bytes:
    """A dataset whose list header (0x5C bytes) holds the entry count at +8, then `body` bytes."""
    inner = bytearray(0x5C + body)
    inner[:4] = list_tag
    inner[4:8] = (0x5C).to_bytes(4, "little")
    inner[8:12] = entries.to_bytes(4, "little")
    return chunk(b"mhsd", 0x60, 0x60 + len(inner), {12: kind})[:0x60] + bytes(inner)


def test_the_datasets_of_a_tree_are_listed_in_order_with_their_kind_and_count() -> None:
    tree = dataset(4, b"mhla", 573) + dataset(1, b"mhlt", 1294) + dataset(3, b"mhlp", 1)
    found = list(tree_module.datasets(tree))
    assert [(d.kind, d.list_tag, d.entries) for d in found] == [
        (4, b"mhla", 573),
        (1, b"mhlt", 1294),
        (3, b"mhlp", 1),
    ]
    assert found[1].offset == found[0].total_len
    assert sum(d.total_len for d in found) == len(tree)


def test_an_empty_tree_has_no_datasets() -> None:
    assert list(tree_module.datasets(b"")) == []


@pytest.mark.parametrize(
    ("tree", "message"),
    [
        (b"mhsd" + bytes(4), "does not fit"),
        (chunk(b"mhsd", 4, 0x60), "impossible lengths"),
        (chunk(b"mhsd", 0x60, 0x20), "impossible lengths"),
        (chunk(b"mhsd", 0x60, 0x200)[:0x100], "impossible lengths"),
        (chunk(b"mhit", 0x60, 0x60), "expected an mhsd"),
        (chunk(b"mhsd", 0x0C, 0x0C), "short header"),
        (chunk(b"mhsd", 0x60, 0x60), "holds no list"),
        (chunk(b"mhsd", 0x60, 0x68), "holds no list"),
    ],
)
def test_a_malformed_tree_is_refused(tree: bytes, message: str) -> None:
    with pytest.raises(FormatError, match=message):
        list(tree_module.datasets(tree))


@pytest.mark.parametrize("list_header_len", [0x04, 0x1000])
def test_a_list_with_a_short_or_oversized_header_is_refused(list_header_len: int) -> None:
    tree = bytearray(dataset(1, b"mhlt", 1))
    tree[0x64:0x68] = list_header_len.to_bytes(4, "little")
    with pytest.raises(FormatError, match="short or oversized"):
        list(tree_module.datasets(bytes(tree)))


def test_a_chunk_cannot_start_before_the_data_or_outside_its_parent() -> None:
    with pytest.raises(FormatError, match="does not fit"):
        tree_module.chunk_at(bytes(64), -1)
    with pytest.raises(FormatError, match="does not fit"):
        tree_module.chunk_at(chunk(b"mhsd", 0x20, 0x20), 0, end=8)
