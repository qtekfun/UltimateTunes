# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The keyed 64-byte to 32-byte hash that HashAB uses between its cipher stages.

Ported from dstaley/hashab (Unlicense, see NOTICE). The C code spells every operation with
multiplications by odd constants; they are kept as written, modulo 2**32.
"""

from ultimatetunes_ipod.hashab import _edonr
from ultimatetunes_ipod.hashab._tables import (
    HASH_BYTE_TABLE_0,
    HASH_BYTE_TABLE_1,
    HASH_BYTE_TABLE_2,
    HASH_BYTE_TABLE_3,
)

M = 0xFFFFFFFF
_INPUT_MUL = 0xA272BE3F
_COMBINE_MUL = 0x7F8631BF
_BYTE_MUL = 0xC83BEBC7
_WORD_BIAS = 0x44E57C7E
_STATE_ENCODE_MUL = 0xC2ED397F
_INDEX_MUL = 0x5D8D41C1
_STATE_MUL = 0xBCB95B41
_ROTATE_INPUT = 0x1E051C21
_OR_MUL = 0x00F39C82
_LAST_ROUND = 3


def _encoded_rol(value: int, count: int) -> int:
    decoded = (value * 0x8FA491DF) & M
    shift = count & 31
    return ((decoded << shift) | (decoded >> ((32 - shift) & 31))) & M


def _mask(product: int) -> int:
    """The "high mask" of the C code: ~(product) | 0xff on 32 bits."""
    return (~product & M) | 0xFF


def _preprocess_word(word: int) -> int:
    byte0 = HASH_BYTE_TABLE_0[word & 0xFF]
    byte1 = HASH_BYTE_TABLE_1[(word >> 8) & 0xFF]
    byte2 = HASH_BYTE_TABLE_2[(word >> 16) & 0xFF]
    byte3 = HASH_BYTE_TABLE_3[word >> 24]

    scaled = ((((byte0 * 0xC9 * 0x79) & 0xFF) << 8) * _INPUT_MUL) & M

    byte1 = (byte1 * 0xC9) & 0xFF
    high = _mask(byte1 * 0x79)
    partial = (
        byte1 * _BYTE_MUL + _WORD_BIAS + (~high & M) * _INPUT_MUL + high * _WORD_BIAS + scaled
    ) & M
    scaled = (partial * _COMBINE_MUL * 0x100 * _INPUT_MUL) & M

    high = _mask(byte2 * 0x79)
    partial = (
        byte2 * _BYTE_MUL
        + _WORD_BIAS
        + (~high & M) * _INPUT_MUL
        + high * _WORD_BIAS
        + partial
        + scaled
    ) & M

    high = _mask(byte3 * 0x79)
    partial = (
        high * _WORD_BIAS
        + byte3 * _BYTE_MUL
        + _WORD_BIAS
        + (~high & M) * _INPUT_MUL
        + partial * _COMBINE_MUL * 0x100 * _INPUT_MUL
        + partial
    ) & M

    partial = (partial * _COMBINE_MUL * 0x100 * _INPUT_MUL + partial) & M
    return (partial * _COMBINE_MUL) & M


def _byte_index(value: int) -> int:
    return (value * 0xBF) & 0xFF


def _state_to_word(canonical: int) -> int:
    state_word = (canonical * _STATE_ENCODE_MUL) & M

    mapped = HASH_BYTE_TABLE_0[_byte_index(state_word * _STATE_MUL)]
    mapped = (mapped * 0xC9) & 0xFF
    high = _mask(mapped * 0x79)
    combined = (
        state_word * _STATE_MUL
        + high * _WORD_BIAS
        + mapped * _BYTE_MUL
        + _WORD_BIAS
        + (~high & M) * _INPUT_MUL
    ) & M
    rotated = _encoded_rol(combined * _ROTATE_INPUT & M, 11)
    rotated = (rotated * _INPUT_MUL) & M

    mapped = HASH_BYTE_TABLE_1[_byte_index(rotated)]
    mapped = (mapped * 0xC9) & 0xFF
    high = _mask(mapped * 0x79)
    combined = ((~high & M) * _INPUT_MUL + mapped * _BYTE_MUL + _WORD_BIAS + high * _WORD_BIAS) & M
    inner = (((combined * _OR_MUL - 1) & M) | ((rotated * _OR_MUL - 1) & M)) * _INPUT_MUL
    rotated = _encoded_rol(((inner + rotated + combined - _INDEX_MUL) & M) * _ROTATE_INPUT & M, 10)

    mapped = HASH_BYTE_TABLE_2[_byte_index(rotated * _INPUT_MUL)]
    high = _mask(mapped * 0x79)
    combined = (mapped * _BYTE_MUL + _WORD_BIAS + (~high & M) * _INPUT_MUL + high * _WORD_BIAS) & M
    rotated = _encoded_rol(((rotated * _INPUT_MUL - combined) & M) * _ROTATE_INPUT & M, 7)
    return (rotated * _INPUT_MUL * _COMBINE_MUL) & M


def hash_work(work: bytearray) -> bytes:
    """Hash the 64-byte `work` buffer and return 32 bytes.

    Like the C code, this also overwrites `work` with the final block words: the next call of
    `expand` depends on that.
    """
    block = [_preprocess_word(int.from_bytes(work[i * 4 : i * 4 + 4], "little")) for i in range(16)]
    state = list(_edonr.INITIAL_STATE)
    for round_number in range(4):
        _edonr.compress(state, block)
        if round_number != _LAST_ROUND:
            block = [_state_to_word(word) for word in state]
    for i, word in enumerate(block):
        work[i * 4 : i * 4 + 4] = word.to_bytes(4, "little")
    return b"".join(((state[8 + i] * 0xF46EF4FF) & M).to_bytes(4, "little") for i in range(8))
