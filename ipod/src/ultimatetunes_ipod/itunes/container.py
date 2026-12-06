# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The `iTunesCDB` file: a plain `mhbd` header followed by one zlib stream, signed with HashAB.

Layout (checked on a nano 6 and a nano 7, docs/spikes/T53.md): the header is `0xF4` bytes and
stays uncompressed; the physical size in it is the size of the whole file; byte `0xA8` says the
rest is a zlib stream; the 57-byte signature sits at `0xAB`. The signature is computed on the
file as stored (compressed), with the fields that change after signing set to zero.
"""

import hashlib
import zlib
from dataclasses import dataclass
from enum import Enum

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.hashab import (
    RANDOM_SIZE,
    SIGNATURE_SIZE,
    calc_hashab,
    recover_random,
)

TAG = b"mhbd"
HEADER_LEN = 0xF4
SCHEME = 3

_OFF_TOTAL = 0x08
_OFF_VERSION = 0x10
_OFF_CHILDREN = 0x14
_OFF_DB_ID = 0x18
_OFF_SCHEME = 0x30
_OFF_COMPRESSED = 0xA8
_OFF_SIGNATURE = 0xAB
_END_SIGNATURE = _OFF_SIGNATURE + SIGNATURE_SIZE

# Ranges that are zero while the digest is computed: the database id, an unknown field, the older
# HASH58 and HASH72 slots, and the HASHAB itself.
_ZEROED = ((0x18, 0x20), (0x32, 0x46), (0x58, 0x6C), (0x72, 0xA0), (_OFF_SIGNATURE, _END_SIGNATURE))
_ZLIB_LEVEL = 1


class SignatureStatus(Enum):
    VALID = "valid"
    # Older iOpenPod versions computed the digest with scheme 4 while publishing scheme 3
    # (docs/spikes/T53.md). Such a file is readable but is not what the device vendor writes.
    LEGACY_SCHEME_4 = "legacy-scheme-4"
    INVALID = "invalid"
    ABSENT = "absent"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class RootHeader:
    header_len: int
    total_len: int
    version: int
    child_count: int
    scheme: int
    compressed: bool
    signature: bytes


def parse_root(data: bytes) -> RootHeader:
    """Read the root header and check it is what a nano 6 or 7 writes."""
    if len(data) < HEADER_LEN or data[:4] != TAG:
        message = "not an iTunesCDB: no mhbd header"
        raise FormatError(message)
    header_len = int.from_bytes(data[4:8], "little")
    total_len = int.from_bytes(data[_OFF_TOTAL : _OFF_TOTAL + 4], "little")
    if header_len != HEADER_LEN:
        message = f"unexpected mhbd header length {header_len:#x}"
        raise FormatError(message)
    if total_len != len(data):
        message = f"mhbd says {total_len} bytes but the file has {len(data)}"
        raise FormatError(message)
    return RootHeader(
        header_len=header_len,
        total_len=total_len,
        version=int.from_bytes(data[_OFF_VERSION : _OFF_VERSION + 4], "little"),
        child_count=int.from_bytes(data[_OFF_CHILDREN : _OFF_CHILDREN + 4], "little"),
        scheme=int.from_bytes(data[_OFF_SCHEME : _OFF_SCHEME + 2], "little"),
        compressed=data[_OFF_COMPRESSED] == 1,
        signature=bytes(data[_OFF_SIGNATURE:_END_SIGNATURE]),
    )


def body(data: bytes) -> bytes:
    """The database tree (a run of `mhsd` chunks), decompressed when the header says so."""
    root = parse_root(data)
    rest = data[root.header_len :]
    if not root.compressed:
        return bytes(rest)
    try:
        return zlib.decompress(rest)
    except zlib.error as error:
        message = f"the compressed body is damaged: {error}"
        raise FormatError(message) from error


def _digest(data: bytes, scheme: int) -> bytes:
    work = bytearray(data)
    work[_OFF_SCHEME : _OFF_SCHEME + 2] = scheme.to_bytes(2, "little")
    for start, end in _ZEROED:
        work[start:end] = bytes(end - start)
    return hashlib.sha1(work, usedforsecurity=False).digest()


def check_signature(data: bytes, guid: bytes) -> SignatureStatus:
    """Whether the file's HashAB is the one the device `guid` would accept."""
    root = parse_root(data)
    if not any(root.signature):
        return SignatureStatus.ABSENT
    if root.scheme != SCHEME:
        return SignatureStatus.UNSUPPORTED
    random = recover_random(root.signature)
    for scheme, status in ((SCHEME, SignatureStatus.VALID), (4, SignatureStatus.LEGACY_SCHEME_4)):
        if calc_hashab(_digest(data, scheme), guid, random) == root.signature:
            return status
    return SignatureStatus.INVALID


def seal(template: bytes, tree: bytes, guid: bytes, random: bytes) -> bytes:
    """A signed `iTunesCDB` made of `template`'s root header and the database `tree`.

    `template` is a header (or a whole file) from the same device: every field is kept except the
    size, the compression flag, the scheme and the signature. `random` is the 23 bytes the signature
    carries, chosen by the caller (an injected source of randomness keeps writers testable).
    """
    if len(template) < HEADER_LEN or template[:4] != TAG:
        message = "the template is not an mhbd header"
        raise FormatError(message)
    if len(random) != RANDOM_SIZE:
        message = f"random must be {RANDOM_SIZE} bytes"
        raise ValueError(message)
    data = bytearray(template[:HEADER_LEN]) + zlib.compress(tree, _ZLIB_LEVEL)
    data[_OFF_TOTAL : _OFF_TOTAL + 4] = len(data).to_bytes(4, "little")
    data[_OFF_SCHEME : _OFF_SCHEME + 2] = SCHEME.to_bytes(2, "little")
    data[_OFF_COMPRESSED] = 1
    data[_OFF_SIGNATURE:_END_SIGNATURE] = bytes(SIGNATURE_SIZE)
    data[_OFF_SIGNATURE:_END_SIGNATURE] = calc_hashab(_digest(bytes(data), SCHEME), guid, random)
    return bytes(data)
