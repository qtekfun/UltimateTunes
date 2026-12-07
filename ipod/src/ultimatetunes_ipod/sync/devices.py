# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Finding mounted iPods: the volumes that look like a nano 6 or 7 (`scan`)."""

from dataclasses import dataclass
from pathlib import Path

from ultimatetunes_ipod.errors import IpodError
from ultimatetunes_ipod.safety.identify import DeviceInfo, identify

_FAT = frozenset({"vfat", "msdos", "exfat", "fuseblk"})


@dataclass(frozen=True)
class Found:
    path: Path
    info: DeviceInfo | None  # None when it looks like an iPod but is refused
    reason: str  # why it is refused; empty when accepted


def _mount_point(raw: str) -> str:
    """`/proc/mounts` escapes spaces and a few others as octal (`\\040`)."""
    out = raw
    for code, char in (("\\040", " "), ("\\011", "\t"), ("\\012", "\n"), ("\\134", "\\")):
        out = out.replace(code, char)
    return out


def candidates(mounts: str) -> list[Path]:
    """The mount points of FAT volumes that hold an `iPod_Control` folder."""
    found = []
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2] in _FAT:  # noqa: PLR2004 - device, mount point, type
            path = Path(_mount_point(parts[1]))
            try:
                has_control = (path / "iPod_Control").is_dir()
            except OSError:  # a volume this user cannot read (the EFI partition): not an iPod
                continue
            if has_control:
                found.append(path)
    return found


def scan(mounts: str) -> list[Found]:
    results = []
    for path in candidates(mounts):
        try:
            results.append(Found(path, identify(path), ""))
        except IpodError as error:
            results.append(Found(path, None, str(error)))
    return results
