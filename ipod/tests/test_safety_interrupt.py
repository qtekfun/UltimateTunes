# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A fault injected at every operation of a full sync: never a mixed state, and restore is exact.

What is proven here is what the write order and the atomic rename give: each file of the plan is
either exactly its old bytes or exactly its new bytes, a file is new only if every file before it
in the plan is new, and `iTunesCDB`, the last, is new only when everything else is. What the
operating system and a FAT32 volume do on a real power cut is outside what a test can show.
"""

from pathlib import Path

import pytest

from tests.safety_faults import Crash, FaultFS
from tests.safety_volume import clock, make_volume, sealed, snapshot
from ultimatetunes_ipod.safety import (
    Plan,
    SyncOutput,
    WriteFailedError,
    backup,
    build_plan,
    execute,
    restore,
)

CONTROL = "iPod_Control"
SET = f"{CONTROL}/iTunes/iTunes Library.itlp"
NEW_CDB = sealed(b"mhsd" + bytes(300))


def make_plan(tmp_path: Path) -> Plan:
    song_a = tmp_path / "a.m4a"
    song_b = tmp_path / "b.m4a"
    song_a.write_bytes(b"new song a" * 100)
    song_b.write_bytes(b"new song b" * 100)
    return build_plan(
        SyncOutput(
            music={"F00/NEWAAA.m4a": song_a, "F05/NEWBBB.m4a": song_b},  # F05 does not exist yet
            ithmb={"F1073_1.ithmb": b"new-image-a", "F1074_1.ithmb": b"new-image-b"},
            artwork_db=b"new-artworkdb",
            sqlite_files={
                "Library.itdb": b"new-library",
                "Locations.itdb": b"new-locations",
                "Dynamic.itdb": b"new-dynamic",
                "Extras.itdb": b"new-extras",
                "Genius.itdb": b"new-genius",
            },
            cbk=b"new-cbk",
            itunes_cdb=NEW_CDB,
        )
    )


def content(step_content: bytes | Path) -> bytes:
    return step_content if isinstance(step_content, bytes) else step_content.read_bytes()


def states(root: Path, plan: Plan, old: dict[str, bytes]) -> list[str]:
    """For each step: "old" (the old bytes, or absent as before) or "new"; anything else fails."""
    result = []
    for step in plan.steps:
        path = root / step.target
        data = path.read_bytes() if path.exists() else None
        if data == content(step.content):
            result.append("new")
        else:
            assert data == old.get(step.target), f"{step.target} is neither old nor new"
            result.append("old")
    return result


def run_case(tmp_path: Path, fail_at: int | None, mode: str) -> tuple[Path, Path, Plan]:
    root = make_volume(tmp_path / "vol")
    backup_dir = tmp_path / "bk"
    backup(root, backup_dir, clock)
    plan = make_plan(tmp_path)
    fs = FaultFS(fail_at=fail_at, mode=mode)
    if mode == "crash" and fail_at is not None:
        with pytest.raises(Crash):
            execute(plan, root, fs)
    elif fail_at is not None:
        with pytest.raises(WriteFailedError) as caught:
            execute(plan, root, fs)
        assert caught.value.index == fail_at // 3
        assert caught.value.target == plan.steps[fail_at // 3].target
    else:
        execute(plan, root, fs)
    return root, backup_dir, plan


STEPS = 12
OPERATIONS = 3 * STEPS


def test_the_plan_under_test_has_the_steps_the_loop_assumes(tmp_path: Path) -> None:
    plan = make_plan(tmp_path)
    assert len(plan.steps) == STEPS
    assert plan.steps[-1].target == f"{CONTROL}/iTunes/iTunesCDB"
    clean = FaultFS()
    root = make_volume(tmp_path / "vol")
    execute(plan, root, clean)
    assert clean.count == OPERATIONS


def test_a_complete_sync_gives_the_new_state_and_restore_gives_the_old(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    original = snapshot(root)
    backup(root, tmp_path / "bk", clock)
    plan = make_plan(tmp_path)
    execute(plan, root)
    assert states(root, plan, original) == ["new"] * STEPS
    assert not list(root.rglob("*.ut-tmp"))
    restore(tmp_path / "bk", root)
    assert snapshot(root) == original


@pytest.mark.parametrize("mode", ["error", "partial", "crash"])
@pytest.mark.parametrize("fail_at", range(OPERATIONS))
def test_a_fault_at_every_operation_leaves_the_old_or_the_new_state_never_a_mix(
    tmp_path: Path, fail_at: int, mode: str
) -> None:
    original = snapshot(make_volume(tmp_path / "ref"))
    root, backup_dir, plan = run_case(tmp_path, fail_at, mode)
    step = fail_at // 3
    seen = states(root, plan, original)

    # The steps before the failing one are done, the failing one and the rest are untouched.
    assert seen == ["new"] * step + ["old"] * (STEPS - step)
    # iTunesCDB is the last step: it is the old one until every other file is in place.
    assert seen[-1] == "old"
    assert (root / plan.steps[-1].target).read_bytes() == original[plan.steps[-1].target]
    if mode != "crash":  # a handled failure cleans up after itself
        assert not list(root.rglob("*.ut-tmp"))

    restore(backup_dir, root)
    assert snapshot(root) == original


def test_a_crash_between_the_last_file_and_the_cdb_still_has_the_old_cdb(tmp_path: Path) -> None:
    original = snapshot(make_volume(tmp_path / "ref"))
    root, backup_dir, plan = run_case(tmp_path, OPERATIONS - 3, "crash")
    assert states(root, plan, original)[-2:] == ["new", "old"]
    restore(backup_dir, root)
    assert snapshot(root) == original


def test_a_crash_while_renaming_the_cdb_leaves_the_old_cdb_and_a_leftover_that_restore_removes(
    tmp_path: Path,
) -> None:
    original = snapshot(make_volume(tmp_path / "ref"))
    root, backup_dir, plan = run_case(tmp_path, OPERATIONS - 1, "crash")
    leftovers = list(root.rglob("*.ut-tmp"))
    assert [p.name for p in leftovers] == [".iTunesCDB.ut-tmp"]
    assert (root / plan.steps[-1].target).read_bytes() == original[plan.steps[-1].target]
    restore(backup_dir, root)
    assert snapshot(root) == original
    assert not list(root.rglob("*.ut-tmp"))
