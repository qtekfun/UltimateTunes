# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`Locations.itdb.cbk`: the checksum book that signs `Locations.itdb`.

Layout (checked on a nano 6 and a nano 7): the 57-byte HashAB, then the 20-byte SHA-1 of all the
block hashes joined, then one 20-byte SHA-1 per 1024-byte block of `Locations.itdb` (the last
block may be shorter). The HashAB signs the 20-byte middle value.
"""

import hashlib
from dataclasses import dataclass

from ultimatetunes_ipod.hashab import SIGNATURE_SIZE, calc_hashab, recover_random

BLOCK_SIZE = 1024
_DIGEST = 20
_HEAD = SIGNATURE_SIZE + _DIGEST


@dataclass(frozen=True)
class BookReport:
    blocks_match: bool
    top_hash_matches: bool
    signature_valid: bool

    @property
    def ok(self) -> bool:
        return self.blocks_match and self.top_hash_matches and self.signature_valid


def _block_hashes(locations: bytes) -> bytes:
    return b"".join(
        hashlib.sha1(locations[i : i + BLOCK_SIZE], usedforsecurity=False).digest()
        for i in range(0, len(locations), BLOCK_SIZE)
    )


def build(locations: bytes, guid: bytes, random: bytes) -> bytes:
    """The checksum book of `locations` for the device `guid`; `random` is 23 bytes."""
    blocks = _block_hashes(locations)
    top = hashlib.sha1(blocks, usedforsecurity=False).digest()
    return calc_hashab(top, guid, random) + top + blocks


def check(book: bytes, locations: bytes, guid: bytes) -> BookReport:
    """Compare a checksum book with the `Locations.itdb` it claims to cover."""
    if len(book) < _HEAD:
        return BookReport(blocks_match=False, top_hash_matches=False, signature_valid=False)
    signature, top, blocks = book[:SIGNATURE_SIZE], book[SIGNATURE_SIZE:_HEAD], book[_HEAD:]
    return BookReport(
        blocks_match=blocks == _block_hashes(locations),
        top_hash_matches=hashlib.sha1(blocks, usedforsecurity=False).digest() == top,
        signature_valid=calc_hashab(top, guid, recover_random(signature)) == signature,
    )
