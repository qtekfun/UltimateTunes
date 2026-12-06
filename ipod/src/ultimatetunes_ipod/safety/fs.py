# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The filesystem operations a write needs, behind a small interface so tests can inject faults.

Every file is written to a temporary name next to its destination, flushed to the disk and then
renamed over it (a rename within one directory is atomic, also on FAT32 as Linux implements it).
"""

import os
import shutil
from contextlib import suppress
from pathlib import Path
from typing import Protocol

TEMP_SUFFIX = ".ut-tmp"
_CHUNK = 1 << 20


def temp_name(dest: Path) -> Path:
    """The temporary name used while `dest` is written: same directory, so the rename is atomic."""
    return dest.with_name(f".{dest.name}{TEMP_SUFFIX}")


class FileSystem(Protocol):
    def makedirs(self, path: Path) -> None: ...

    def write_temp(self, path: Path, content: bytes | Path) -> None:
        """Create `path` with `content` (bytes, or the file to copy) and flush it to the disk."""

    def replace(self, temp: Path, dest: Path) -> None:
        """Rename `temp` over `dest` and flush the directory."""

    def remove(self, path: Path) -> None:
        """Delete `path`; a missing file is not an error."""

    def free_bytes(self, path: Path) -> int:
        """Bytes available to an ordinary user on the volume holding `path`."""


class RealFileSystem:
    def makedirs(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)

    def write_temp(self, path: Path, content: bytes | Path) -> None:
        with path.open("wb") as target:
            if isinstance(content, bytes):
                target.write(content)
            else:
                with content.open("rb") as source:
                    shutil.copyfileobj(source, target, _CHUNK)
            target.flush()
            os.fsync(target.fileno())

    def replace(self, temp: Path, dest: Path) -> None:
        temp.replace(dest)
        # Not every filesystem can flush a directory; the file itself was flushed before.
        with suppress(OSError):
            descriptor = os.open(dest.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def remove(self, path: Path) -> None:
        path.unlink(missing_ok=True)

    def free_bytes(self, path: Path) -> int:
        stats = os.statvfs(path)
        return stats.f_bavail * stats.f_frsize
