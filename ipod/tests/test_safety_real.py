# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Identify, back up and restore on copies of real device dumps. Local and opt-in.

Set `UT_IPOD_REAL_DIRS` to colon-separated folders, each holding `Artwork`, `Device` and `iTunes`
(the content of `iPod_Control`) or a folder that has `iPod_Control`. Each one is copied into a
temporary folder first: nothing is ever written to the originals, and nothing here may write to a
device. A dump without `Device/SysInfo` skips `identify`. Nothing identifying a device is printed.
"""

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ultimatetunes_ipod.safety import backup, identify, restore
from ultimatetunes_ipod.safety.backup import PRESENT

DIRS = [Path(item) for item in os.environ.get("UT_IPOD_REAL_DIRS", "").split(":") if item]

pytestmark = pytest.mark.skipif(not DIRS, reason="UT_IPOD_REAL_DIRS is not set")


def copy_volume(source: Path, target: Path) -> Path:
    control = source / "iPod_Control" if (source / "iPod_Control").is_dir() else source
    shutil.copytree(control, target / "iPod_Control")
    return target


def tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.mark.parametrize("source", DIRS, ids=lambda source: f"device-{DIRS.index(source)}")
def test_identify_backup_and_restore_on_a_copy(source: Path, tmp_path: Path) -> None:
    root = copy_volume(source, tmp_path / "volume")
    if (root / "iPod_Control/Device/SysInfo").is_file():
        info = identify(root)
        assert "guid" not in repr(info).replace("guid=<hidden>", "")
    manifest = backup(root, tmp_path / "backup", lambda: datetime.now(UTC))
    saved = [e for e in manifest.entries if e.state == PRESENT]
    assert saved
    original = tree(root)

    # What a failed sync could do: replace the library, drop the artwork, add files.
    for entry in saved:
        if entry.path.endswith("iTunesCDB"):
            (root / entry.path).write_bytes(b"damaged")
        if entry.path.endswith("ArtworkDB"):
            (root / entry.path).unlink()
    (root / "iPod_Control/Artwork/F9999_1.ithmb").write_bytes(b"added")
    (root / "iPod_Control/Music").mkdir(exist_ok=True)
    (root / "iPod_Control/Music/F00").mkdir(exist_ok=True)
    (root / "iPod_Control/Music/F00/ADDED.m4a").write_bytes(b"added")

    restore(tmp_path / "backup", root)
    assert tree(root) == original
