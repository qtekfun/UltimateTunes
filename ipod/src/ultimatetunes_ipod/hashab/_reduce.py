# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reduction of the 190 expanded bytes to the 16-byte key of the second cipher.

Ported statement by statement from dstaley/hashab (Unlicense, see NOTICE). The order of the
statements matters (each one reads what the previous ones wrote), so it is kept as in the C code.
All values are unsigned 32-bit: every assignment is reduced modulo 2**32.
"""

from ultimatetunes_ipod.hashab._tables import REDUCE_KEY_SEED, REDUCE_STATE_SEED, REDUCE_TABLE

M = 0xFFFFFFFF
INPUT_SIZE = 190
OUTPUT_SIZE = 16


def _rotl(value: int, count: int) -> int:
    return ((value << count) | (value >> (32 - count))) & M


def _rotl_or_ones(value: int, count: int) -> int:
    return _rotl(value, count) if count else M


def _rotr_or_ones(value: int, count: int) -> int:
    return ((value >> count) | (value << (32 - count))) & M if count else M


def _choose(mask: int, when_set: int, when_clear: int) -> int:
    return (mask & when_set) | (~mask & M & when_clear)


def _maj(a: int, b: int, c: int) -> int:
    return (a & b) | (a & c) | (b & c)


def _fold(word: int) -> int:
    folded = word & 0xFF
    folded = (folded + ((word >> 8) & 0xFF)) & 0xFF
    folded ^= (word >> 16) & 0xFF
    return (folded + ((word >> 24) & 0xFF)) & 0xFF


def _n(value: int) -> int:
    """The 32-bit complement of a constant, as C's `~` on an unsigned value."""
    return ~value & M


def reduce(data: bytes) -> bytes:  # noqa: PLR0915 - one fixed sequence of statements, as upstream
    """Reduce 190 bytes to 16."""
    key = list(REDUCE_KEY_SEED)
    state = list(REDUCE_STATE_SEED)
    table = REDUCE_TABLE
    work = [0] * 128

    for i in range(128):
        word = 0
        for byte in range(4):
            word |= ((data[(4 * i + byte) % INPUT_SIZE] * 0xBD) & 0xFF) << (24 - 8 * byte)
        work[i] = word

    for _ in range(4):
        for j in range(128):
            work[j] = (
                (work[j] ^ _rotl(work[(j - 13) & 127], 3))
                + _rotl(work[(j + 71) & 127], 5)
                - _rotl(work[(j + 101) & 127], 23)
            ) & M

    s7 = ((work[22] // 5) * 0xC3456F96) & M
    s8 = (_maj(state[60], table[63], 0x908D4D25) // 3 + 0xEF9695DD) & M
    key[42] = (key[42] + ((table[work[33] & 63] & 0x3CBA9069) + 0x43440114) // 5) & M
    s9 = _choose(state[26], state[work[87] & 63], _n(0x3CBA9069))
    rotation = _rotl_or_ones(0x6F72B2DA, -state[work[55] & 63] & 31)
    k = key[s7 & 63] // 5
    selected = _choose(state[42], _n(0x3047874D), _n(0xB0DEA603))
    s10 = rotation ^ 0x908D4D25
    key[63] = (key[63] - _maj(selected, k, s7)) & M
    state[25] = (state[25] + key[s7 & 63]) & M
    state[60] = (_choose(key[21], s8, _n(0x1FB7D8D3)) * work[122]) & M
    work[5] = (work[5] + _choose(s7, _n(0xD36D6FB6), table[work[120] & 63])) & M

    key[35] = (key[35] + 0xB1A7E76F) & M
    s18 = key[s10 & 63] ^ 0x908D4D25
    state[44] ^= (3 * _choose(0xC3456F96, table[29], table[work[18] & 63])) & M
    work[107] = (work[107] + state[work[44] & 63] + 1) & M
    inverted_rotation = _n(_rotr_or_ones(0xB0DEA603, work[71] & 31))
    key[54] = (key[54] - _maj(state[29], inverted_rotation, _n(0x6F72B2DA))) & M
    work[62] ^= 0xDBD3D289
    key[19] = (
        key[19] + state[s7 & 63] // 5 - _maj(state[45], table[work[45] & 63], _n(0x4CF50FA3))
    ) & M
    key[49] = table[(state[s18 & 63] * state[s18 & 63]) & 63]
    key[21] ^= table[work[27] & 63]
    s19 = (0x908D4D24 - _rotl_or_ones(0x98B99BD8, (state[60] * state[41]) & 31)) & M
    state[10] = work[73]
    key[20] ^= _rotl_or_ones(_n(state[work[98] & 63]), key[60] & 31)
    key[49] = (key[49] + (_choose(state[56], key[41], table[s19 & 63]) >> 1)) & M
    table_word = table[work[10] & 63]
    state[24] ^= _choose(key[39], state[37], (table_word * table_word * table_word) & M)
    s6 = table[work[43] & 63] & _n(0x45059986)
    s6 = (s6 | 0x41050082) ^ 0x3CBA9069
    rotated = _rotr_or_ones(_n(s18), table[work[31] & 63] & 31)
    state[13] ^= (key[work[50] & 63] & _n(0x147F3886)) | _n(rotated | 0xEB80C779)

    key[28] = (
        key[28] - _choose(key[35], _maj(key[58], table[s9 & 63], 0x908D4D25), _n(key[29]))
    ) & M
    state[23] = (state[23] + _n(_maj(s8, state[work[106] & 63], 0x2725FE3B))) & M
    state[24] ^= (work[118] * work[118]) & M
    key[35] ^= _maj(state[54], (2 * work[108]) & M, (state[41] * state[41] * state[41]) & M)
    work[34] ^= _choose(s18, state[work[39] & 63] ^ state[37], (table[29] + 0x02E5A7E3) & M)
    state[42] ^= _choose(state[40], state[work[35] & 63], (work[78] * work[78]) & M)
    work[49] = (work[49] + 3 * key[work[39] & 63] + 0x62116BE6) & M
    key[48] = s7
    state[62] = (key[s19 & 63] - state[work[93] & 63] - 0xEF9695DD) & M
    key[55] = (key[55] + key[60] // 3 - state[work[112] & 63] // 3) & M
    s21 = (_maj(s6, (table[60] + 0x4D485456) & M, 0x41D44D69) + 0x3CBA9069) & M
    s25 = s9 ^ key[37]
    state[55] = (state[55] + 0x1D0F1B76) & M
    work[77] = (work[77] - table[(state[60] & 127) >> 1]) & M
    state[29] = key[work[68] & 63] // 15
    state[46] ^= table[table[table[37] & 63] & 63]
    s22 = (0x4F2159FC - _maj(state[59], table[29], table[60] // 5)) & M
    s24 = (
        _choose(0xBD06DD88, _maj(0x59089BE9, table[work[16] & 63], state[60]), table[60])
        + 0x4F2159FC
    ) & M
    work[10] = 0xDE2849DD
    work[8] = (
        work[8] + _maj(_choose(state[52], 0x908D4D25, 0x5987B420), work[48] ^ s22, 0x51127D0F)
    ) & M
    state[20] = (state[20] + table[work[1] & 63]) & M
    work[32] = (work[32] + 1 + _rotr_or_ones(0x0C7AD237, ((s22 * s22 * s22) & M) & 31)) & M
    state[4] = (
        state[4]
        - (_choose(key[35], 0x4F2159FC, 0xC0540978) | _n(_rotr_or_ones(0x46EF99F4, key[41] & 31)))
    ) & M
    state[60] = _n(_rotl_or_ones(_n(work[62] // 3), (work[22] + key[work[93] & 63]) & 31))
    key[30] = 0x3CBA9069
    key[10] = _n((table[work[122] & 63] + 0x972DA190) & M)
    state[46] = (state[46] + _maj(state[8], table[work[35] & 63] | table[41], 0xF3D39067)) & M
    s26 = (
        0x3CBA9069 - ((table[work[67] & 63] | table[work[120] & 63]) - table[work[98] & 63] - 1)
    ) & M
    word = state[work[38] & 63] >> 1
    state[17] ^= (word * word * word) & M
    state[44] = (state[44] + table[62]) & M
    key[26] = (key[26] - table[s6 & 63]) & M
    first = _choose(0x313EC15D, key[s6 & 63], state[60])
    second = (table[work[79] & 63] & 0x7FBBD9FD) | 0x0C201068
    key[35] = (key[35] - _maj(key[34], first, second)) & M
    key[16] ^= _maj(state[43], work[27] >> 1, state[41] | state[37])
    work[33] = 0x1C3E9665
    key[58] = (key[58] - work[118]) & M
    state[21] = (state[21] + key[60]) & M
    state[10] = (state[10] - state[60]) & M

    initial = (
        (0xBA + s25) & 0xFF,
        0x97,
        0x97,
        (0x9B + s24) & 0xFF,
        (0xBA + s8) & 0xFF,
        0x97,
        (0xD3 + s22) & 0xFF,
        0x97,
        (0xBE + s18 + s6) & 0xFF,
        (0x27 + s7) & 0xFF,
        0x4C,
        (0x27 + s19) & 0xFF,
        (0xBE + s10 + s21) & 0xFF,
        (0xE3 + s26) & 0xFF,
        0x4C,
        (0x27 + work[92]) & 0xFF,
    )

    output = bytearray()
    for i in range(OUTPUT_SIZE):
        reduced = initial[i]
        for j in range(i, 64, OUTPUT_SIZE):
            reduced ^= (key[j] & 0xFF) ^ (state[j] & 0xFF)
        for j in range(i, 128, OUTPUT_SIZE):
            reduced ^= _fold(work[j])
        output.append((0xA5 * reduced) & 0xFF)
    return bytes(output)
