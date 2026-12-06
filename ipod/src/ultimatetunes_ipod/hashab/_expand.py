# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Expansion of the first cipher's output into 190 bytes (six keyed hashes).

Ported from dstaley/hashab (Unlicense, see NOTICE).
"""

from ultimatetunes_ipod.hashab._hash import hash_work

M = 0xFFFFFFFF
OUTPUT_SIZE = 190


def _transform_chunk(digest: bytes) -> bytes:
    out = bytearray()
    for i in range(8):
        word = int.from_bytes(digest[i * 4 : i * 4 + 4], "little")
        product = (word * 0xC8180AFF) & M
        transformed = (
            ((word * 0x6B) & 0xFF)
            | ((((product >> 8) * 0x95) & 0xFF) << 8)
            | ((((product >> 16) * 0x95) & 0xFF) << 16)
            | ((((product >> 24) * 0x95) & 0xFF) << 24)
        )
        out.extend(transformed.to_bytes(4, "little"))
    return bytes(out)


def expand(cipher_at_20: bytes, cipher_at_0: bytes) -> bytes:
    """190 bytes from 24 bytes of the first cipher's output at offset 20 and 20 bytes at 0."""
    work = bytearray(64)
    for i in range(24):
        work[i] = (cipher_at_20[i] * 0x6F) & 0xFF
    for i in range(20):
        work[24 + i] = (cipher_at_0[i] * 0x6F) & 0xFF
    work[48:52] = (12).to_bytes(4, "little")

    output = bytearray()
    for iteration in range(6):
        work[44:48] = iteration.to_bytes(4, "little")
        chunk = _transform_chunk(hash_work(work))
        output.extend(chunk[: OUTPUT_SIZE - len(output)])
    return bytes(output)
