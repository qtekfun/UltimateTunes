# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A filesystem that fails on demand, to prove what an interrupted write leaves behind."""

from pathlib import Path

from ultimatetunes_ipod.safety.fs import RealFileSystem


class Crash(BaseException):
    """The process dies here: no cleanup code runs."""


class FaultFS(RealFileSystem):
    """Counts the mutating operations (makedirs, write_temp, replace) and fails on the n-th.

    mode "error": an OSError, as when the disk is full or the cable is pulled;
    mode "partial": half of the bytes reach the temporary file, then an OSError;
    mode "crash": the process dies (`Crash`), leaving whatever is on the disk.
    """

    def __init__(self, fail_at: int | None = None, mode: str = "error", free: int | None = None):
        self.fail_at = fail_at
        self.mode = mode
        self.count = 0
        self.free = free
        self.removed: list[Path] = []

    def _tick(self) -> bool:
        self.count += 1
        return self.fail_at is not None and self.count - 1 == self.fail_at

    def _fail(self) -> None:
        if self.mode == "crash":
            raise Crash
        raise OSError(5, "injected fault")

    def makedirs(self, path: Path) -> None:
        if self._tick():
            self._fail()
        super().makedirs(path)

    def write_temp(self, path: Path, content: bytes | Path) -> None:
        if self._tick():
            data = content if isinstance(content, bytes) else content.read_bytes()
            if self.mode in ("partial", "crash"):
                path.write_bytes(data[: len(data) // 2])
            self._fail()
        super().write_temp(path, content)

    def replace(self, temp: Path, dest: Path) -> None:
        if self._tick():
            self._fail()
        super().replace(temp, dest)

    def remove(self, path: Path) -> None:
        self.removed.append(path)
        super().remove(path)

    def free_bytes(self, path: Path) -> int:
        return super().free_bytes(path) if self.free is None else self.free
