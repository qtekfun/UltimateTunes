# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Signatures read from real devices. Local and opt-in: never commit the file this reads.

Set `UT_IPOD_REAL_VECTORS` to a text file with one vector per line: `label sha1 guid random
signature`, all in hex. The vectors hold device GUIDs, so they live outside the repository.
"""

import os
from pathlib import Path

import pytest

from ultimatetunes_ipod import hashab

PATH = os.environ.get("UT_IPOD_REAL_VECTORS")

pytestmark = pytest.mark.skipif(PATH is None, reason="UT_IPOD_REAL_VECTORS is not set")


def test_signatures_read_from_real_devices_verify() -> None:
    assert PATH is not None
    valid: dict[str, list[str]] = {}
    for line in Path(PATH).read_text(encoding="utf-8").splitlines():
        label, sha1, guid, _random, signature = line.split()
        ok = hashab.verify_hashab(
            bytes.fromhex(signature), bytes.fromhex(sha1), bytes.fromhex(guid)
        )
        # A database file is tried with both digests (scheme 3 and scheme 4); a checksum file once.
        valid.setdefault(label.rsplit("-scheme", 1)[0], []).append("y" if ok else "n")
    assert valid
    for stem, results in valid.items():
        if stem.endswith("-cdb"):
            # Exactly one digest is the real one. An older writer used scheme 4 under a scheme 3
            # header (docs/spikes/T53.md): those files verify with 4 only.
            assert results.count("y") == 1, stem
        else:
            assert results == ["y"], stem
