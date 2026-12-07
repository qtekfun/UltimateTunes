# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cover extraction through ffmpeg (fake runner) and the scan of mounted volumes."""

import os
import sys
from pathlib import Path

import pytest

from tests import safety_volume as sv
from ultimatetunes_ipod.sync import devices, media


def test_a_cover_is_raw_square_pixels(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(args: object, timeout: float) -> tuple[int, bytes]:
        calls.append(list(args))  # type: ignore[call-overload]
        return 0, bytes(media.SIZE * media.SIZE * 3)

    image = media.cover(tmp_path / "a.m4a", runner)
    assert image is not None
    assert image.width == media.SIZE
    assert calls[0][0] == "ffmpeg"
    assert "-map" in calls[0]
    assert "-nostdin" in calls[0]
    assert calls[0][calls[0].index("-protocol_whitelist") + 1] == "file"
    assert not any(part == "sh" for part in calls[0])


def test_no_cover_when_ffmpeg_fails_or_the_size_is_wrong(tmp_path: Path) -> None:
    assert media.cover(tmp_path / "a.m4a", lambda a, t: (1, b"")) is None
    assert media.cover(tmp_path / "a.m4a", lambda a, t: (0, b"short")) is None


def test_the_real_runner_reports_failure_not_exceptions() -> None:
    assert media.run([sys.executable, "-c", "print('x')"], 20)[1].strip() == b"x"
    assert media.run(["/nonexistent-binary-xyz"], 5) == (1, b"")
    assert media.run([sys.executable, "-c", "import time; time.sleep(5)"], 0.2) == (1, b"")


def test_scan_finds_fat_volumes_with_ipod_control(tmp_path: Path) -> None:
    good = sv.make_volume(tmp_path / "my pod")
    plain = tmp_path / "plain"
    plain.mkdir()
    broken = tmp_path / "broken"
    (broken / "iPod_Control").mkdir(parents=True)
    mounts = "\n".join(
        [
            f"/dev/sdb1 {str(good).replace(' ', chr(92) + '040')} vfat rw 0 0",
            f"/dev/sdc1 {plain} vfat rw 0 0",
            f"/dev/sdd1 {broken} vfat rw 0 0",
            f"/dev/sde1 {good} ext4 rw 0 0",
            "short",
        ]
    )
    found = devices.scan(mounts)
    assert [f.path for f in found] == [good, broken]
    assert found[0].info is not None
    assert found[0].reason == ""
    assert found[1].info is None
    assert found[1].reason
    assert devices.scan("") == []


def test_scan_skips_a_volume_it_cannot_read(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        if os.access(locked, os.R_OK | os.X_OK):  # running as root: the lock does not apply
            pytest.skip("directory permissions are not enforced here")
        assert devices.scan(f"/dev/sda1 {locked} vfat rw 0 0") == []
    finally:
        locked.chmod(0o700)
