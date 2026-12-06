# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""EDON-R 256 compression function, as used by HashAB.

Ported from the C implementation by Aleksey Kravchenko (ISC-style licence, see NOTICE) that
dstaley/hashab carries. All arithmetic is modulo 2**32.
"""

from collections.abc import Sequence

MASK = 0xFFFFFFFF

INITIAL_STATE: tuple[int, ...] = (
    0x40414243, 0x44454647, 0x48494A4B, 0x4C4D4E4F,
    0x50515253, 0x54555657, 0x58595A5B, 0x5C5D5E5F,
    0x60616263, 0x64656667, 0x68696A6B, 0x6C6D6E6F,
    0x70717273, 0x74757677, 0x78797A7B, 0x7C7D7E7F,
)  # fmt: skip


def _rotl(value: int, shift: int) -> int:
    value &= MASK
    return ((value << shift) | (value >> (32 - shift))) & MASK


def _q256(x: Sequence[int], y: Sequence[int]) -> list[int]:  # noqa: PLR0915 - the 57 steps of one macro
    """The Q256 mixing step: eight words from two groups of eight."""
    x0, x1, x2, x3, x4, x5, x6, x7 = x
    y0, y1, y2, y3, y4, y5, y6, y7 = y
    t8 = x0 + x4
    t9 = x1 + x7
    t12 = t8 + t9
    t10 = x2 + x3
    t11 = x5 + x6
    t13 = t10 + t11
    t0 = (0xAAAAAAAA + t12 + x2) & MASK
    t1 = _rotl(t12 + x3, 4)
    t2 = _rotl(t12 + x6, 8)
    t3 = _rotl(t13 + x7, 13)
    t4 = _rotl(x1 + t13, 17)
    t5 = _rotl(t8 + t10 + x5, 22)
    t6 = _rotl(x0 + t9 + t11, 24)
    t7 = _rotl(t13 + x4, 29)
    t16 = t0 ^ t4
    t17 = t1 ^ t7
    t18 = t2 ^ t3
    t19 = t5 ^ t6
    t8 = t3 ^ t19
    t9 = t2 ^ t19
    t10 = t18 ^ t5
    t11 = t16 ^ t1
    t12 = t16 ^ t7
    t13 = t17 ^ t6
    t14 = t18 ^ t4
    t15 = t0 ^ t17
    t16 = y0 + y1
    t17 = y2 + y5
    t20 = t16 + t17
    t18 = y3 + y4
    t22 = t16 + t18
    t19 = y6 + y7
    t21 = t18 + t19
    t23 = t17 + t19
    t0 = (0x55555555 + t20 + y7) & MASK
    t1 = _rotl(t22 + y6, 5)
    t2 = _rotl(t20 + y3, 9)
    t3 = _rotl(y2 + t21, 11)
    t4 = _rotl(t22 + y5, 15)
    t5 = _rotl(t23 + y4, 20)
    t6 = _rotl(y1 + t23, 25)
    t7 = _rotl(y0 + t21, 27)
    t16 = t0 ^ t1
    t17 = t2 ^ t5
    t18 = t3 ^ t4
    t19 = t6 ^ t7
    z5 = (t8 + (t18 ^ t6)) & MASK
    z6 = (t9 + (t17 ^ t7)) & MASK
    z7 = (t10 + (t4 ^ t19)) & MASK
    z0 = (t11 + (t16 ^ t5)) & MASK
    z1 = (t12 + (t2 ^ t19)) & MASK
    z2 = (t13 + (t16 ^ t3)) & MASK
    z3 = (t14 + (t0 ^ t18)) & MASK
    z4 = (t15 + (t1 ^ t17)) & MASK
    return [z0, z1, z2, z3, z4, z5, z6, z7]


def compress(state: list[int], block: Sequence[int]) -> None:
    """One EDON-R 256 compression of a 16-word block into the 16-word state, in place."""
    b = block
    p16 = _q256([b[15], b[14], b[13], b[12], b[11], b[10], b[9], b[8]], b[0:8])
    p24 = _q256(p16, b[8:16])
    p16 = _q256(state[8:16], p16)
    p24 = _q256(p16, p24)
    p16 = _q256(p16, state[0:8])
    p24 = _q256(p24, p16)
    p16 = _q256([b[7], b[6], b[5], b[4], b[3], b[2], b[1], b[0]], p16)
    p24 = _q256(p16, p24)
    for i in range(8):
        state[i] ^= b[8 + i] ^ p16[i]
        state[8 + i] ^= b[i] ^ p24[i]
