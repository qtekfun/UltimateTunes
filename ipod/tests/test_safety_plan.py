# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The write plan: its order, its rules, the space check and the real filesystem layer."""

from pathlib import Path

import pytest

from tests.safety_faults import FaultFS
from tests.safety_volume import make_volume
from ultimatetunes_ipod.safety import (
    InsufficientSpaceError,
    InvalidPlanError,
    Plan,
    RealFileSystem,
    Step,
    StepKind,
    SyncOutput,
    WriteFailedError,
    build_plan,
    check_space,
    execute,
)
from ultimatetunes_ipod.safety.fs import temp_name
from ultimatetunes_ipod.safety.plan import RESERVE_BYTES

CDB = "iPod_Control/iTunes/iTunesCDB"
SET = "iPod_Control/iTunes/iTunes Library.itlp"


def full_output(tmp_path: Path) -> SyncOutput:
    song = tmp_path / "song.m4a"
    song.write_bytes(b"song")
    return SyncOutput(
        music={"F01/NEW.m4a": song},
        ithmb={"F1073_1.ithmb": b"img"},
        artwork_db=b"adb",
        sqlite_files={"Library.itdb": b"lib", "Locations.itdb": b"loc"},
        cbk=b"cbk",
        itunes_cdb=b"cdb",
    )


def test_the_plan_is_ordered_with_the_cdb_last_whatever_the_input_order(tmp_path: Path) -> None:
    plan = build_plan(full_output(tmp_path))
    assert [step.kind for step in plan.steps] == [
        StepKind.COPY_MUSIC,
        StepKind.WRITE_ITHMB,
        StepKind.WRITE_ARTWORK_DB,
        StepKind.WRITE_SQLITE_SET,
        StepKind.WRITE_SQLITE_SET,
        StepKind.WRITE_CBK,
        StepKind.WRITE_ITUNES_CDB,
    ]
    assert plan.steps[-1].target == CDB
    assert plan.required_bytes == 4 + 3 + 3 + 3 + 3 + 3 + 3


def test_an_empty_output_is_an_empty_plan() -> None:
    plan = build_plan(SyncOutput())
    assert plan.steps == ()
    assert plan.describe() == []


def test_the_dry_run_lists_every_step_in_order_without_touching_anything(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    before = sorted(p for p in root.rglob("*"))
    lines = build_plan(full_output(tmp_path)).describe()
    assert len(lines) == 7
    assert lines[0].startswith("  1. COPY_MUSIC")
    assert "F01/NEW.m4a" in lines[0]
    assert lines[-1].startswith("  7. WRITE_ITUNES_CDB")
    assert lines[-1].endswith("(3 bytes)")
    assert sorted(root.rglob("*")) == before


@pytest.mark.parametrize(
    ("kind", "target"),
    [
        (StepKind.WRITE_ITUNES_CDB, "iPod_Control/iTunes/iTunesDB"),
        (StepKind.WRITE_ITUNES_CDB, "../iTunesCDB"),
        (StepKind.WRITE_ITUNES_CDB, "/iPod_Control/iTunes/iTunesCDB"),
        (StepKind.WRITE_ITUNES_CDB, "other/iTunes/iTunesCDB"),
        (StepKind.WRITE_ITUNES_CDB, "iPod_Control\\iTunes\\iTunesCDB"),
        (StepKind.WRITE_ITUNES_CDB, "iPod_Control/./iTunes/iTunesCDB"),
        (StepKind.COPY_MUSIC, "iPod_Control/Music/F00/../../Device/SysInfo"),
        (StepKind.COPY_MUSIC, "iPod_Control/Music/F00/.hidden"),
        (StepKind.COPY_MUSIC, "iPod_Control/Music/Fxx/AAAA.m4a"),
        (StepKind.COPY_MUSIC, "iPod_Control/Music/F00/a/b.m4a"),
        (StepKind.WRITE_ITHMB, "iPod_Control/Artwork/F1073_1.txt"),
        (StepKind.WRITE_ITHMB, "iPod_Control/Device/F1073_1.ithmb"),
        (StepKind.WRITE_SQLITE_SET, f"{SET}/Other.itdb"),
        (StepKind.WRITE_SQLITE_SET, "iPod_Control/Device/SysInfo"),
        (StepKind.WRITE_CBK, f"{SET}/Library.itdb"),
        (StepKind.WRITE_ARTWORK_DB, "iPod_Control/Artwork/ArtworkDB.bak"),
    ],
)
def test_a_step_may_only_write_the_file_its_kind_allows(kind: StepKind, target: str) -> None:
    with pytest.raises(InvalidPlanError, match="not a valid target"):
        Plan((Step(kind, target, b"x"),))


def test_duplicates_and_out_of_order_steps_are_refused() -> None:
    cdb = Step(StepKind.WRITE_ITUNES_CDB, CDB, b"x")
    art = Step(StepKind.WRITE_ARTWORK_DB, "iPod_Control/Artwork/ArtworkDB", b"x")
    with pytest.raises(InvalidPlanError, match="twice"):
        Plan((art, art))
    with pytest.raises(InvalidPlanError, match="comes after"):
        Plan((cdb, art))


def test_the_plan_is_refused_when_the_volume_is_too_small(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    plan = build_plan(SyncOutput(itunes_cdb=bytes(1000)))
    check_space(plan, root, FaultFS(free=1000 + RESERVE_BYTES))
    with pytest.raises(InsufficientSpaceError) as caught:
        check_space(plan, root, FaultFS(free=999 + RESERVE_BYTES))
    assert caught.value.required == 1000 + RESERVE_BYTES
    assert caught.value.free == 999 + RESERVE_BYTES
    fs = FaultFS(free=10)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    with pytest.raises(InsufficientSpaceError):
        execute(plan, root, fs)
    assert fs.count == 0  # nothing was attempted
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_the_real_free_space_is_reported(tmp_path: Path) -> None:
    assert RealFileSystem().free_bytes(tmp_path) > 0


def test_execute_writes_every_file_with_no_temporary_left(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    plan = build_plan(full_output(tmp_path))
    execute(plan, root)
    for step in plan.steps:
        expected = step.content.read_bytes() if isinstance(step.content, Path) else step.content
        assert (root / step.target).read_bytes() == expected
    assert not list(root.rglob("*.ut-tmp"))
    assert (root / "iPod_Control/Music/F01").is_dir()  # created on demand


def test_a_failed_step_is_reported_with_its_index_and_cleans_its_temporary_file(
    tmp_path: Path,
) -> None:
    root = make_volume(tmp_path / "vol")
    plan = build_plan(full_output(tmp_path))
    fs = FaultFS(fail_at=3 * 6 + 1, mode="partial")  # the CDB's write_temp
    with pytest.raises(WriteFailedError) as caught:
        execute(plan, root, fs)
    assert caught.value.index == 6
    assert caught.value.target == CDB
    assert "injected fault" in str(caught.value)
    assert fs.removed == [temp_name(root / CDB)]
    assert not list(root.rglob("*.ut-tmp"))


def test_a_failing_cleanup_does_not_hide_the_original_error(tmp_path: Path) -> None:
    class StuckFS(FaultFS):
        def remove(self, path: Path) -> None:
            raise OSError(5, "cannot remove")

    root = make_volume(tmp_path / "vol")
    with pytest.raises(WriteFailedError, match="injected fault"):
        execute(build_plan(SyncOutput(itunes_cdb=b"x")), root, StuckFS(fail_at=1, mode="partial"))


def test_the_real_filesystem_writes_bytes_and_copies_files(tmp_path: Path) -> None:
    fs = RealFileSystem()
    source = tmp_path / "source"
    source.write_bytes(b"abc" * 10)
    fs.write_temp(tmp_path / "a", b"bytes")
    fs.write_temp(tmp_path / "b", source)
    fs.replace(tmp_path / "a", tmp_path / "c")
    assert (tmp_path / "c").read_bytes() == b"bytes"
    assert (tmp_path / "b").read_bytes() == source.read_bytes()
    fs.remove(tmp_path / "c")
    fs.remove(tmp_path / "c")  # already gone: not an error
    assert not (tmp_path / "c").exists()
    fs.makedirs(tmp_path / "x" / "y")
    fs.makedirs(tmp_path / "x" / "y")
    assert (tmp_path / "x" / "y").is_dir()
