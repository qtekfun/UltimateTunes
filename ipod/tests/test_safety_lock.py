# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The single-writer lock: refusal while held, stale rules, release."""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tests.safety_volume import NOW, make_volume
from ultimatetunes_ipod.safety import LockHeldError, VolumeLock
from ultimatetunes_ipod.safety.lock import LOCK_PATH, pid_alive


def lock_for(root: Path, *, pid: int = 100, now: datetime = NOW, alive: bool = True) -> VolumeLock:
    return VolumeLock(root, clock=lambda: now, pid=pid, alive=lambda _pid: alive)


def test_the_lock_names_its_owner_and_is_removed_on_exit(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    with lock_for(root, pid=42):
        data = json.loads((root / LOCK_PATH).read_text(encoding="utf-8"))
        assert data == {"pid": 42, "taken_at": NOW.isoformat()}
    assert not (root / LOCK_PATH).exists()


def test_a_second_writer_is_refused_while_the_first_is_alive_and_recent(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    with lock_for(root, pid=1), pytest.raises(LockHeldError, match="locked by another"):
        lock_for(root, pid=2, now=NOW + timedelta(hours=1)).acquire()
    # The refused writer must not have removed the first one's lock.
    assert not (root / LOCK_PATH).exists()  # released by the first context exit


def test_the_lock_survives_a_refused_attempt(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    first = lock_for(root, pid=1)
    first.acquire()
    with pytest.raises(LockHeldError):
        lock_for(root, pid=2).acquire()
    assert (root / LOCK_PATH).exists()
    first.release()
    assert not (root / LOCK_PATH).exists()


def test_a_lock_of_a_dead_process_is_stale_and_taken_over(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    lock_for(root, pid=1).acquire()
    with lock_for(root, pid=2, alive=False):
        assert json.loads((root / LOCK_PATH).read_text(encoding="utf-8"))["pid"] == 2


def test_an_old_lock_is_stale_even_if_the_pid_looks_alive(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    lock_for(root, pid=1).acquire()
    with lock_for(root, pid=2, now=NOW + timedelta(hours=12)):
        assert json.loads((root / LOCK_PATH).read_text(encoding="utf-8"))["pid"] == 2
    lock_for(root, pid=1).acquire()
    with pytest.raises(LockHeldError):
        lock_for(root, pid=2, now=NOW + timedelta(hours=12) - timedelta(seconds=1)).acquire()


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        '{"pid": "x", "taken_at": "2026-01-01T00:00:00"}',
        '{"pid": 1}',
        '{"pid": 1, "taken_at": "yesterday"}',
    ],
)
def test_an_unreadable_lock_is_never_broken_automatically(tmp_path: Path, content: str) -> None:
    root = make_volume(tmp_path)
    (root / LOCK_PATH).write_text(content, encoding="utf-8")
    with pytest.raises(LockHeldError, match="unreadable"):
        lock_for(root, alive=False).acquire()
    assert (root / LOCK_PATH).read_text(encoding="utf-8") == content


def test_losing_the_race_to_take_over_a_stale_lock_is_a_refusal(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    lock_for(root, pid=1).acquire()
    calls = []

    def clock() -> datetime:
        calls.append(1)
        if len(calls) == 2:  # the retry is about to create the file: someone else got there
            (root / LOCK_PATH).write_text("other", encoding="utf-8")
        return NOW

    racer = VolumeLock(root, clock=clock, pid=2, alive=lambda _pid: False)
    with pytest.raises(LockHeldError, match="took the lock first"):
        racer.acquire()


def test_release_leaves_a_lock_that_someone_else_took_over(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    mine = lock_for(root, pid=1)
    mine.acquire()
    (root / LOCK_PATH).write_text("someone else", encoding="utf-8")
    mine.release()
    assert (root / LOCK_PATH).read_text(encoding="utf-8") == "someone else"


def test_release_without_acquire_or_twice_is_harmless(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    lock = lock_for(root)
    lock.release()
    lock.acquire()
    lock.release()
    lock.release()
    assert not (root / LOCK_PATH).exists()


def test_the_lock_is_released_when_the_block_fails(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    with pytest.raises(RuntimeError), lock_for(root):
        raise RuntimeError
    assert not (root / LOCK_PATH).exists()


def test_pid_alive_asks_the_system(monkeypatch: pytest.MonkeyPatch) -> None:
    assert pid_alive(os.getpid())

    def gone(pid: int, signal: int) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", gone)
    assert not pid_alive(1)

    def denied(pid: int, signal: int) -> None:
        raise PermissionError

    monkeypatch.setattr(os, "kill", denied)
    assert pid_alive(1)
