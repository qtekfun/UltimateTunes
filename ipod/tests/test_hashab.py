# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""HashAB: the Python port against the upstream C code, and the properties of a signature."""

import json
from pathlib import Path
from typing import Any

import pytest

from ultimatetunes_ipod import hashab
from ultimatetunes_ipod.hashab import _cipher, _edonr, _expand, _hash, _reduce, _tables

VECTORS: list[dict[str, str]] = json.loads(
    (Path(__file__).parent / "data" / "hashab_vectors.json").read_text(encoding="utf-8")
)

# Where the 23 random bytes sit in the signatures of real nano 6 and nano 7 files, read off the
# devices during the spike (docs/spikes/T53.md). The port must agree with what the devices wrote.
OFFSETS_SEEN_ON_DEVICES = [
    23, 13, 29, 12, 37, 8, 4, 6, 10, 41, 53, 27, 5, 43, 28, 45, 16, 46, 34, 9, 19, 2, 56,
]  # fmt: skip


def parts(vector: dict[str, str]) -> tuple[bytes, bytes, bytes, bytes]:
    return tuple(bytes.fromhex(vector[k]) for k in ("sha1", "guid", "random", "signature"))  # type: ignore[return-value]


@pytest.mark.parametrize("index", range(len(VECTORS)))
def test_the_port_gives_the_signature_of_the_upstream_c_code(index: int) -> None:
    sha1, guid, random, signature = parts(VECTORS[index])
    assert hashab.calc_hashab(sha1, guid, random) == signature


def test_the_vectors_cover_edge_and_random_inputs() -> None:
    assert len(VECTORS) >= 50
    assert len({v["signature"] for v in VECTORS}) == len(VECTORS)
    assert VECTORS[0]["sha1"] == "00" * 20
    assert VECTORS[1]["sha1"] == "ff" * 20


def test_a_signature_is_57_bytes_with_the_scheme_header() -> None:
    sha1, guid, random, _ = parts(VECTORS[5])
    signature = hashab.calc_hashab(sha1, guid, random)
    assert len(signature) == hashab.SIGNATURE_SIZE == 57
    assert signature[:2] == b"\x03\x00"


def test_the_random_bytes_sit_where_the_devices_write_them() -> None:
    assert list(hashab.RANDOM_OFFSETS) == OFFSETS_SEEN_ON_DEVICES
    assert len(set(hashab.RANDOM_OFFSETS)) == hashab.RANDOM_SIZE


@pytest.mark.parametrize("index", range(0, len(VECTORS), 7))
def test_the_random_bytes_are_recoverable_from_the_signature(index: int) -> None:
    _, _, random, signature = parts(VECTORS[index])
    assert hashab.recover_random(signature) == random


def test_a_signature_verifies_whatever_random_bytes_its_writer_chose() -> None:
    sha1, guid, _, _ = parts(VECTORS[7])
    for seed in (b"\x00", b"\x5a", b"\xff"):
        signature = hashab.calc_hashab(sha1, guid, seed * hashab.RANDOM_SIZE)
        assert hashab.verify_hashab(signature, sha1, guid)


def test_the_signature_depends_on_the_data_and_on_the_device() -> None:
    sha1, guid, random, signature = parts(VECTORS[9])
    other_sha1 = bytes([sha1[0] ^ 1]) + sha1[1:]
    other_guid = bytes([guid[0] ^ 1]) + guid[1:]
    assert not hashab.verify_hashab(signature, other_sha1, guid)
    assert not hashab.verify_hashab(signature, sha1, other_guid)
    assert hashab.calc_hashab(other_sha1, guid, random) != signature
    assert hashab.calc_hashab(sha1, other_guid, random) != signature


def test_a_tampered_signature_does_not_verify() -> None:
    sha1, guid, _, signature = parts(VECTORS[11])
    derived = next(i for i in range(2, 57) if i not in hashab.RANDOM_OFFSETS)
    flipped = bytearray(signature)
    flipped[derived] ^= 0x01
    assert not hashab.verify_hashab(bytes(flipped), sha1, guid)
    assert not hashab.verify_hashab(b"\x04" + signature[1:], sha1, guid)


@pytest.mark.parametrize(
    ("sha1", "guid", "random"),
    [(19, 8, 23), (21, 8, 23), (20, 7, 23), (20, 9, 23), (20, 8, 22), (20, 8, 24), (0, 8, 23)],
)
def test_inputs_of_the_wrong_size_are_refused(sha1: int, guid: int, random: int) -> None:
    with pytest.raises(ValueError, match="must be"):
        hashab.calc_hashab(bytes(sha1), bytes(guid), bytes(random))


def test_a_signature_of_the_wrong_size_is_refused() -> None:
    with pytest.raises(ValueError, match="signature must be 57 bytes"):
        hashab.recover_random(bytes(56))


# ---- the pieces the end-to-end vectors cannot tell apart

U32 = 0xFFFFFFFF


def test_rotations_that_the_c_code_replaces_by_all_ones_for_a_zero_count() -> None:
    assert _reduce._rotl_or_ones(0x80000001, 0) == U32
    assert _reduce._rotr_or_ones(0x80000001, 0) == U32
    assert _reduce._rotl_or_ones(0x80000001, 1) == 0x00000003
    assert _reduce._rotr_or_ones(0x80000001, 1) == 0xC0000000
    assert _reduce._rotl_or_ones(0x12345678, 31) == _reduce._rotr_or_ones(0x12345678, 1)


def test_choose_takes_each_bit_from_the_side_the_mask_selects() -> None:
    assert _reduce._choose(0xFF00FF00, 0xAAAAAAAA, 0x55555555) == 0xAA55AA55
    assert _reduce._choose(U32, 0x1234, 0xFFFF) == 0x1234
    assert _reduce._choose(0, 0x1234, 0xFFFF) == 0xFFFF


def test_majority_is_the_bitwise_majority_of_its_three_arguments() -> None:
    assert _reduce._maj(0b1100, 0b1010, 0b0110) == 0b1110
    assert _reduce._maj(U32, U32, 0) == U32
    assert _reduce._maj(U32, 0, 0) == 0


def test_the_fold_adds_and_xors_the_four_bytes_of_a_word() -> None:
    # 0x01 + 0x02, xor 0x03, plus 0x04 (byte arithmetic, wrapping)
    assert _reduce._fold(0x04030201) == (((0x01 + 0x02) ^ 0x03) + 0x04) & 0xFF
    assert _reduce._fold(0xFFFFFFFF) == (((0xFF + 0xFF) & 0xFF ^ 0xFF) + 0xFF) & 0xFF


def test_the_complement_is_taken_on_32_bits() -> None:
    assert _reduce._n(0) == U32
    assert _reduce._n(U32) == 0
    assert _reduce._n(0x3CBA9069) == 0xC3456F96


def test_the_cipher_maps_are_permutations_of_the_byte_values() -> None:
    every_byte = list(range(256))
    for table in (
        _tables.STAGE1_INPUT_MAP,
        _tables.STAGE1_OUTPUT_MAP,
        _tables.STAGE2_INPUT_MAP,
        _tables.STAGE2_OUTPUT_MAP,
    ):
        assert sorted(table) == every_byte


def test_the_generated_tables_have_the_sizes_the_algorithm_reads() -> None:
    for tag in ("STAGE1", "STAGE2"):
        assert len(getattr(_tables, f"{tag}_ROUND_AFFINE")) == 15
        assert all(len(row) == 9 for row in getattr(_tables, f"{tag}_ROUND_AFFINE"))
        assert len(getattr(_tables, f"{tag}_SCHEDULE")) == 176
    assert len(_tables.STAGE1_INITIAL_CHAIN) == 16
    for n in range(4):
        assert len(getattr(_tables, f"HASH_BYTE_TABLE_{n}")) == 256
    for name in ("REDUCE_KEY_SEED", "REDUCE_STATE_SEED", "REDUCE_TABLE"):
        values = getattr(_tables, name)
        assert len(values) == 64
        assert all(0 <= v <= U32 for v in values)


def test_the_keyed_hash_also_rewrites_its_work_buffer() -> None:
    work = bytearray(range(64))
    before = bytes(work)
    digest = _hash.hash_work(work)
    assert len(digest) == 32
    assert bytes(work) != before
    # The expansion relies on that side effect: running it again on the rewritten buffer differs.
    again = bytearray(range(64))
    assert _hash.hash_work(again) == digest
    assert _hash.hash_work(work) != digest


def test_the_expansion_gives_190_bytes_that_depend_on_both_halves_of_the_input() -> None:
    first, second = bytes(range(24)), bytes(range(100, 124))
    expanded = _expand.expand(first, second)
    assert len(expanded) == _expand.OUTPUT_SIZE == 190
    assert _expand.expand(first, second) == expanded
    assert _expand.expand(bytes([first[0] ^ 1]) + first[1:], second) != expanded
    assert _expand.expand(first, bytes([second[0] ^ 1]) + second[1:]) != expanded


def test_the_reduction_gives_16_bytes() -> None:
    reduced = _reduce.reduce(bytes(range(190)))
    assert len(reduced) == _reduce.OUTPUT_SIZE == 16
    assert _reduce.reduce(bytes(range(1, 191))) != reduced


def test_the_ciphers_work_on_whole_blocks_and_chain_them() -> None:
    one = _cipher.stage1(bytes(16))
    two = _cipher.stage1(bytes(32))
    assert len(one) == 16
    assert two[:16] == one
    assert two[16:] != one  # the second block is chained to the first
    assert _cipher.stage2(bytes(16), bytes(16)) != _cipher.stage2(bytes(16), b"\x01" * 16)


def test_the_compression_function_changes_every_word_of_the_state() -> None:
    state = list(_edonr.INITIAL_STATE)
    _edonr.compress(state, list(range(16)))
    assert all(new != old for new, old in zip(state, _edonr.INITIAL_STATE, strict=True))
    assert all(0 <= word <= U32 for word in state)


def test_the_helper_types_are_what_the_tests_assume() -> None:
    assert isinstance(hashab.RANDOM_OFFSETS, tuple)
    sample: Any = hashab.calc_hashab(bytes(20), bytes(8), bytes(23))
    assert isinstance(sample, bytes)
