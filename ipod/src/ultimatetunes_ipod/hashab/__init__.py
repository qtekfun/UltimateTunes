# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""HashAB: the signature that iPod nano 6 and 7 check on their library files.

A pure-Python port of dstaley/hashab (Unlicense; see NOTICE for its provenance). The signature
is 57 bytes: two header bytes (`03 00`) and 55 bytes that interleave 23 random bytes, chosen by
the writer, with 32 bytes derived from the SHA-1 of the signed data and the device's 8-byte GUID.
The random bytes stay readable inside the signature, so a signature can be checked later.
"""

from ultimatetunes_ipod.hashab import _cipher
from ultimatetunes_ipod.hashab._expand import expand
from ultimatetunes_ipod.hashab._reduce import reduce

SIGNATURE_SIZE = 57
RANDOM_SIZE = 23
GUID_SIZE = 8
SHA1_SIZE = 20

_PERMUTATION_32 = (
    0x06, 0x18, 0x11, 0x07, 0x13, 0x0D, 0x0E, 0x09, 0x15, 0x1D, 0x02, 0x1F, 0x01, 0x04, 0x1C, 0x1A,
    0x10, 0x14, 0x0B, 0x1E, 0x03, 0x0A, 0x1B, 0x19, 0x05, 0x0F, 0x16, 0x00, 0x12, 0x17, 0x08, 0x0C,
)  # fmt: skip
_PERMUTATION_56 = (
    0x15, 0x1C, 0x06, 0x0C, 0x07, 0x1A, 0x05, 0x13, 0x08, 0x19, 0x03, 0x01, 0x2D, 0x1E, 0x10, 0x31,
    0x1D, 0x14, 0x28, 0x27, 0x35, 0x00, 0x2F, 0x1B, 0x26, 0x0B, 0x0E, 0x02, 0x23, 0x17, 0x24, 0x22,
    0x12, 0x1F, 0x20, 0x04, 0x29, 0x25, 0x21, 0x09, 0x18, 0x0D, 0x32, 0x0F, 0x11, 0x2E, 0x33, 0x2B,
    0x30, 0x2A, 0x36, 0x0A, 0x2C, 0x34, 0x16, 0x37,
)  # fmt: skip

# Where each of the 23 random bytes sits inside a signature (after the two header bytes).
RANDOM_OFFSETS: tuple[int, ...] = tuple(2 + _PERMUTATION_56.index(n) for n in range(RANDOM_SIZE))


def _check(name: str, data: bytes, size: int) -> None:
    if len(data) != size:
        message = f"{name} must be {size} bytes, got {len(data)}"
        raise ValueError(message)


def calc_hashab(sha1: bytes, guid: bytes, random: bytes) -> bytes:
    """The 57-byte signature of a 20-byte `sha1` for a device with the 8-byte `guid`.

    `random` is the 23 bytes the writer picks; they appear inside the result.
    """
    _check("sha1", sha1, SHA1_SIZE)
    _check("guid", guid, GUID_SIZE)
    _check("random", random, RANDOM_SIZE)

    stage1_input = bytearray(80)
    for i, byte in enumerate(guid):
        stage1_input[i] = (byte * 0xED) & 0xFF
    for i, byte in enumerate(sha1):
        stage1_input[8 + i] = (byte * 0xED) & 0xFF
    for i, byte in enumerate(random):
        stage1_input[28 + i] = (byte * 0xED) & 0xFF
    stage1_input[51:] = b"\xc1" * (80 - 51)

    stage1_output = _cipher.stage1(bytes(stage1_input))
    expanded = expand(stage1_output[20:44], stage1_output[0:24])
    compression = reduce(expanded)

    stage2_input = bytes(stage1_output[44 + _PERMUTATION_32[i]] for i in range(32))
    stage2_output = _cipher.stage2(stage2_input, compression)

    signature = bytearray(SIGNATURE_SIZE)
    signature[0] = 3
    signature[1] = 0
    for i in range(55):
        source = _PERMUTATION_56[i]
        signature[i + 2] = (
            random[source]
            if source < RANDOM_SIZE
            else (stage2_output[source - RANDOM_SIZE] * 0x2D) & 0xFF
        )
    return bytes(signature)


def recover_random(signature: bytes) -> bytes:
    """The 23 random bytes stored inside a 57-byte signature."""
    _check("signature", signature, SIGNATURE_SIZE)
    return bytes(signature[offset] for offset in RANDOM_OFFSETS)


def verify_hashab(signature: bytes, sha1: bytes, guid: bytes) -> bool:
    """Whether `signature` is the signature of `sha1` for the device `guid`.

    The random bytes are read from the signature itself, so any valid writer's choice verifies.
    """
    return calc_hashab(sha1, guid, recover_random(signature)) == signature
