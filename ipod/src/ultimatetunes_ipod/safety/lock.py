# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A single-writer lock on a volume: a file that names its owner, with rules for stale locks.

A lock is stale when its owner process is gone or it is older than `max_age`. A lock file that
cannot be read is never broken automatically: it needs a person to look at it.
"""

import json
import os
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Self

from ultimatetunes_ipod.safety import layout
from ultimatetunes_ipod.safety.errors import LockHeldError

LOCK_PATH = f"{layout.CONTROL}/.ultimatetunes.lock"
DEFAULT_MAX_AGE = timedelta(hours=12)


def pid_alive(pid: int) -> bool:
    """Whether a process with this id exists on this machine."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class VolumeLock:
    def __init__(
        self,
        volume_root: Path,
        *,
        clock: Callable[[], datetime],
        pid: int,
        alive: Callable[[int], bool] = pid_alive,
        max_age: timedelta = DEFAULT_MAX_AGE,
    ) -> None:
        self._path = volume_root / LOCK_PATH
        self._clock = clock
        self._pid = pid
        self._alive = alive
        self._max_age = max_age
        self._stamp = ""

    def _create(self) -> None:
        stamp = json.dumps({"pid": self._pid, "taken_at": self._clock().isoformat()})
        descriptor = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(descriptor, "w", encoding="utf-8") as lock_file:
            lock_file.write(stamp)
            lock_file.flush()
            os.fsync(lock_file.fileno())
        self._stamp = stamp

    def _is_stale(self, content: str) -> bool:
        try:
            data = json.loads(content)
            pid = int(data["pid"])
            taken_at = datetime.fromisoformat(data["taken_at"])
        except (ValueError, KeyError, TypeError) as error:
            message = (
                f"the lock file is unreadable; remove it by hand if no sync is running ({error})"
            )
            raise LockHeldError(message) from error
        return not self._alive(pid) or self._clock() - taken_at >= self._max_age

    def acquire(self) -> None:
        try:
            self._create()
        except FileExistsError:
            pass
        else:
            return
        content = self._path.read_text(encoding="utf-8", errors="replace")
        if not self._is_stale(content):
            message = f"the volume is locked by another writer ({content})"
            raise LockHeldError(message)
        self._path.unlink(missing_ok=True)
        try:
            self._create()
        except FileExistsError as error:
            message = "another writer took the lock first"
            raise LockHeldError(message) from error

    def release(self) -> None:
        """Remove the lock if it is still ours; a lock someone else took over is left alone."""
        with suppress(FileNotFoundError):
            if self._path.read_text(encoding="utf-8", errors="replace") == self._stamp:
                self._path.unlink()
        self._stamp = ""

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()
