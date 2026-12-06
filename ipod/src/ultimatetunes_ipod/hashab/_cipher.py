# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The two table-driven block ciphers of HashAB (AES-128 shaped, with obfuscated tables).

Ported from dstaley/hashab (Unlicense, see NOTICE).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from ultimatetunes_ipod.hashab import _tables as t

BLOCK = 16
_ROUNDS = 10


@dataclass(frozen=True)
class Profile:
    input_map: Sequence[int]
    final_map: Sequence[int]
    output_map: Sequence[int]
    round_base: Sequence[int]
    round_affine: Sequence[Sequence[int]]
    schedule: Sequence[int]


STAGE1 = Profile(
    t.STAGE1_INPUT_MAP,
    t.STAGE1_FINAL_MAP,
    t.STAGE1_OUTPUT_MAP,
    t.STAGE1_ROUND_BASE,
    t.STAGE1_ROUND_AFFINE,
    t.STAGE1_SCHEDULE,
)
STAGE2 = Profile(
    t.STAGE2_INPUT_MAP,
    t.STAGE2_FINAL_MAP,
    t.STAGE2_OUTPUT_MAP,
    t.STAGE2_ROUND_BASE,
    t.STAGE2_ROUND_AFFINE,
    t.STAGE2_SCHEDULE,
)


def _affine_byte(parameters: Sequence[int], value: int) -> int:
    result = parameters[0]
    for bit in range(8):
        if value & (1 << bit):
            result ^= parameters[bit + 1]
    return result


def _profile_word(profile: Profile, table_number: int, index: int) -> int:
    base = profile.round_base[index]
    word = 0
    for byte in range(4):
        lane = table_number * 4 + byte
        value = base if lane == 0 else _affine_byte(profile.round_affine[lane - 1], base)
        word |= value << (byte * 8)
    return word


def _table_round(profile: Profile, data: Sequence[int], round_key: Sequence[int]) -> list[int]:
    out: list[int] = []
    for word in range(4):
        value = int.from_bytes(bytes(round_key[word * 4 : word * 4 + 4]), "little")
        for table in range(4):
            value ^= _profile_word(profile, table, data[(word * 4 + table * 5) & 15])
        out.extend(value.to_bytes(4, "little"))
    return out


def _final_round(profile: Profile, data: Sequence[int], round_key: Sequence[int]) -> list[int]:
    out: list[int] = []
    for position in range(BLOCK):
        source = ((position & 12) + (position & 3) * 5) & 15
        table_value = profile.final_map[data[source]]
        out.append(((table_value * 0x81 + 0x7A) & 0xFF) ^ round_key[position])
    return out


def _cbc(profile: Profile, data: bytes, initial_chain: Sequence[int]) -> bytes:
    chaining = list(initial_chain)
    output = bytearray()
    for offset in range(0, len(data), BLOCK):
        state = [
            profile.input_map[data[offset + p]] ^ chaining[p] ^ profile.schedule[p]
            for p in range(BLOCK)
        ]
        for round_number in range(1, _ROUNDS):
            key = profile.schedule[round_number * BLOCK : (round_number + 1) * BLOCK]
            state = _table_round(profile, state, key)
        chaining = _final_round(profile, state, profile.schedule[_ROUNDS * BLOCK :])
        output.extend(profile.output_map[b] for b in chaining)
    return bytes(output)


def stage1(data: bytes) -> bytes:
    """Encrypt `data` (a multiple of 16 bytes) with the first profile."""
    return _cbc(STAGE1, data, t.STAGE1_INITIAL_CHAIN)


def stage2(data: bytes, iv: bytes) -> bytes:
    """Encrypt `data` (a multiple of 16 bytes) with the second profile and a 16-byte `iv`.

    The IV is given in output space: it is mapped back through the profile's output map.
    """
    chain = [STAGE2.output_map.index(b) for b in iv]
    return _cbc(STAGE2, data, chain)
