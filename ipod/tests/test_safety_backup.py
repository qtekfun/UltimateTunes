# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Backup, manifest checks and restore, on synthetic volumes."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.safety_faults import FaultFS
from tests.safety_volume import NOW, clock, make_volume, snapshot
from ultimatetunes_ipod.safety import (
    BackupError,
    InsufficientSpaceError,
    RestoreError,
    backup,
    read_manifest,
    restore,
    verify_backup,
)
from ultimatetunes_ipod.safety.backup import ABSENT, MANIFEST, PRESENT, _digest

CONTROL = "iPod_Control"
CDB = f"{CONTROL}/iTunes/iTunesCDB"
SET = f"{CONTROL}/iTunes/iTunes Library.itlp"


def taken(tmp_path: Path) -> tuple[Path, Path]:
    root = make_volume(tmp_path / "vol")
    backup(root, tmp_path / "bk", clock)
    return root, tmp_path / "bk"


def edit_manifest(backup_dir: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """Change the manifest and recompute its digest, as a careful forger would."""
    path = backup_dir / MANIFEST
    document = json.loads(path.read_text(encoding="utf-8"))
    del document["digest"]
    change(document)
    document["digest"] = _digest(document)
    path.write_text(json.dumps(document), encoding="utf-8")


def test_the_backup_has_exactly_what_a_sync_may_change(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    manifest = backup(root, tmp_path / "bk", clock)
    present = {e.path for e in manifest.entries if e.state == PRESENT}
    assert present == {
        CDB,
        f"{CONTROL}/iTunes/iTunesDB",
        f"{CONTROL}/iTunes/Play Counts",
        f"{CONTROL}/Artwork/ArtworkDB",
        f"{CONTROL}/Artwork/F1073_1.ithmb",
        *(
            f"{SET}/{name}"
            for name in (
                "Library.itdb",
                "Locations.itdb",
                "Dynamic.itdb",
                "Extras.itdb",
                "Genius.itdb",
                "Locations.itdb.cbk",
            )
        ),
    }
    assert manifest.music == (f"{CONTROL}/Music/F00/OLDONE.m4a",)
    assert manifest.taken_at == NOW
    # SysInfo and the rest of Device are read-only for us and never copied.
    assert not any("SysInfo" in e.path or "Device" in e.path for e in manifest.entries)
    saved = {
        p.relative_to(tmp_path / "bk/files").as_posix()
        for p in (tmp_path / "bk/files").rglob("*")
        if p.is_file()
    }
    assert saved == present
    for entry in manifest.entries:
        if entry.state == PRESENT:
            assert entry.size == (root / entry.path).stat().st_size
            assert len(entry.sha256) == 64


def test_files_the_volume_lacks_are_recorded_as_absent(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    (root / f"{CONTROL}/Artwork/ArtworkDB").unlink()
    (root / f"{CONTROL}/iTunes/iTunesDB").unlink()
    manifest = backup(root, tmp_path / "bk", clock)
    absent = {e.path for e in manifest.entries if e.state == ABSENT}
    assert absent == {f"{CONTROL}/Artwork/ArtworkDB", f"{CONTROL}/iTunes/iTunesDB"}
    assert read_manifest(tmp_path / "bk") == manifest


def test_a_stale_temporary_file_is_not_backed_up(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    (root / SET / ".Library.itdb.ut-tmp").write_bytes(b"half")
    manifest = backup(root, tmp_path / "bk", clock)
    assert not any(e.path.endswith(".ut-tmp") for e in manifest.entries)


def test_the_backup_folder_must_be_new_or_empty(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    (tmp_path / "full").mkdir()
    (tmp_path / "full/x").write_bytes(b"x")
    with pytest.raises(BackupError, match="empty"):
        backup(root, tmp_path / "full", clock)
    (tmp_path / "file").write_bytes(b"x")
    with pytest.raises(BackupError, match="empty"):
        backup(root, tmp_path / "file", clock)
    (tmp_path / "empty").mkdir()
    backup(root, tmp_path / "empty", clock)
    verify_backup(tmp_path / "empty")


def test_a_volume_without_ipod_control_still_gives_an_all_absent_manifest(tmp_path: Path) -> None:
    (tmp_path / "vol").mkdir()
    manifest = backup(tmp_path / "vol", tmp_path / "bk", clock)
    assert manifest.music == ()
    assert {e.state for e in manifest.entries} == {ABSENT}


def test_a_changed_saved_file_is_detected(tmp_path: Path) -> None:
    _, bk = taken(tmp_path)
    saved = bk / "files" / CDB
    data = bytearray(saved.read_bytes())
    data[10] ^= 1
    saved.write_bytes(bytes(data))
    with pytest.raises(BackupError, match="does not match"):
        verify_backup(bk)


def test_a_truncated_or_missing_saved_file_is_detected(tmp_path: Path) -> None:
    _, bk = taken(tmp_path)
    saved = bk / "files" / CDB
    saved.write_bytes(saved.read_bytes()[:-1])
    with pytest.raises(BackupError, match="does not match"):
        verify_backup(bk)
    saved.unlink()
    with pytest.raises(BackupError, match="does not match"):
        verify_backup(bk)


def test_an_edited_manifest_is_detected(tmp_path: Path) -> None:
    _, bk = taken(tmp_path)
    path = bk / MANIFEST
    path.write_text(
        path.read_text(encoding="utf-8").replace('"size": ', '"size": 1', 1), encoding="utf-8"
    )
    with pytest.raises(BackupError, match="altered"):
        verify_backup(bk)


def test_a_manifest_that_is_missing_or_not_json_is_refused(tmp_path: Path) -> None:
    _, bk = taken(tmp_path)
    (bk / MANIFEST).write_text("{not json", encoding="utf-8")
    with pytest.raises(BackupError, match="no usable manifest"):
        verify_backup(bk)
    (bk / MANIFEST).unlink()
    with pytest.raises(BackupError, match="no usable manifest"):
        verify_backup(bk)
    (bk / MANIFEST).write_text("[]", encoding="utf-8")
    with pytest.raises(BackupError, match="no usable manifest"):
        verify_backup(bk)


def test_an_interrupted_backup_without_a_manifest_is_refused(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    # The manifest is the last file written: without it the folder is an unfinished backup.
    (bk / MANIFEST).unlink()
    with pytest.raises(BackupError):
        restore(bk, root)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(format=2),
        lambda d: d["files"][0].update(path="../../etc/passwd"),
        lambda d: d["files"][0].update(path="iPod_Control/Device/SysInfo"),
        lambda d: d["files"][0].update(path="iPod_Control/Music/F00/A.m4a"),
        lambda d: d["files"][0].update(path="/iPod_Control/iTunes/iTunesCDB"),
        lambda d: d["files"][0].update(state="weird"),
        lambda d: d["files"][0].update(sha256="xyz"),
        lambda d: d["files"][0].update(sha256="G" * 64),
        lambda d: d["files"][0].update(size=-1),
        lambda d: d["files"][0].update(size="7"),
        lambda d: d["files"].append(d["files"][0]),
        lambda d: d["music"].append("iPod_Control/Device/SysInfo"),
        lambda d: d["music"].append("../x"),
        lambda d: d.update(taken_at="yesterday"),
        lambda d: d.pop("music"),
        lambda d: d["files"].append({"path": CDB}),
    ],
)
def test_a_forged_manifest_with_a_valid_digest_is_still_refused(
    tmp_path: Path, change: Callable[[dict[str, Any]], None]
) -> None:
    _, bk = taken(tmp_path)
    edit_manifest(bk, change)
    with pytest.raises(BackupError):
        verify_backup(bk)


def test_an_absent_entry_with_a_size_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    (root / f"{CONTROL}/iTunes/iTunesDB").unlink()
    backup(root, tmp_path / "bk", clock)

    def change(document: dict[str, Any]) -> None:
        for entry in document["files"]:
            if entry["state"] == ABSENT:
                entry["size"] = 5

    edit_manifest(tmp_path / "bk", change)
    with pytest.raises(BackupError, match="malformed"):
        verify_backup(tmp_path / "bk")


def damage(root: Path) -> None:
    """What a bad sync leaves: changed, deleted, new and half-written files."""
    (root / CDB).write_bytes(b"garbage")
    (root / SET / "Library.itdb").unlink()
    (root / SET / "Locations.itdb.cbk").write_bytes(b"new-cbk")
    (root / f"{CONTROL}/Artwork/F1073_1.ithmb").write_bytes(b"new-image")
    (root / f"{CONTROL}/Artwork/F1074_1.ithmb").write_bytes(b"created-by-sync")
    (root / f"{CONTROL}/iTunes/Play Counts").unlink()
    (root / f"{CONTROL}/Music/F00/NEWONE.m4a").write_bytes(b"new-song")
    (root / f"{CONTROL}/Music/F01").mkdir()
    (root / f"{CONTROL}/Music/F01/NEWTWO.m4a").write_bytes(b"new-song-2")
    (root / f"{CONTROL}/Music/F00/.NEWTHREE.m4a.ut-tmp").write_bytes(b"half")
    (root / f"{CONTROL}/Artwork/.F9999_1.ithmb.ut-tmp").write_bytes(b"half")


def test_restore_returns_the_volume_byte_identical(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    original = snapshot(root)
    damage(root)
    report = restore(bk, root)
    assert snapshot(root) == original
    assert report.restored == 11
    assert f"{CONTROL}/Artwork/F1074_1.ithmb" in report.removed
    assert f"{CONTROL}/Music/F01/NEWTWO.m4a" in report.removed
    assert f"{CONTROL}/Artwork/.F9999_1.ithmb.ut-tmp" in report.removed


def test_restore_removes_a_file_the_sync_created_that_the_backup_lacked(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    (root / f"{CONTROL}/Artwork/ArtworkDB").unlink()
    bk = tmp_path / "bk"
    backup(root, bk, clock)
    original = snapshot(root)
    (root / f"{CONTROL}/Artwork/ArtworkDB").write_bytes(b"made by the sync")
    restore(bk, root)
    assert snapshot(root) == original


def test_restore_can_keep_the_music_added_since(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    new_song = root / f"{CONTROL}/Music/F00/KEEPME.m4a"
    new_song.write_bytes(b"keep")
    report = restore(bk, root, prune_music=False)
    assert new_song.read_bytes() == b"keep"
    assert str(new_song.relative_to(root)) not in report.removed


def test_restoring_twice_is_harmless(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    original = snapshot(root)
    damage(root)
    restore(bk, root)
    again = restore(bk, root)
    assert again.removed == ()
    assert snapshot(root) == original


def test_restore_refuses_a_tampered_backup_before_touching_the_volume(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    damage(root)
    damaged = snapshot(root)
    (bk / "files" / CDB).write_bytes(b"tampered")
    with pytest.raises(BackupError):
        restore(bk, root)
    assert snapshot(root) == damaged


def test_restore_refuses_when_the_volume_cannot_hold_the_largest_file(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    largest = max(p.stat().st_size for p in (bk / "files").rglob("*") if p.is_file())
    damaged = snapshot(root)
    with pytest.raises(InsufficientSpaceError):
        restore(bk, root, FaultFS(free=largest - 1))
    assert snapshot(root) == damaged
    restore(bk, root, FaultFS(free=largest))


def test_a_restore_that_hits_a_write_error_says_so_and_can_be_run_again(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)
    original = snapshot(root)
    damage(root)
    fs = FaultFS(fail_at=7, mode="partial")
    with pytest.raises(RestoreError, match="run it again"):
        restore(bk, root, fs)
    restore(bk, root)
    assert snapshot(root) == original


def test_a_restore_that_cannot_prove_the_hashes_is_an_error(tmp_path: Path) -> None:
    root, bk = taken(tmp_path)

    class Lying(FaultFS):
        def write_temp(self, path: Path, content: bytes | Path) -> None:
            super().write_temp(path, b"wrong" if path.name.startswith(".iTunesCDB") else content)

    with pytest.raises(RestoreError, match="not as the backup says"):
        restore(bk, root, Lying())


def test_a_restore_that_leaves_an_absent_file_in_place_is_an_error(tmp_path: Path) -> None:
    root = make_volume(tmp_path / "vol")
    (root / f"{CONTROL}/iTunes/iTunesDB").unlink()
    backup(root, tmp_path / "bk", clock)
    (root / f"{CONTROL}/iTunes/iTunesDB").write_bytes(b"created by the sync")

    class Stubborn(FaultFS):
        def remove(self, path: Path) -> None:
            return None

    with pytest.raises(RestoreError, match="not as the backup says"):
        restore(tmp_path / "bk", root, Stubborn())
