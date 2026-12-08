# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sync as the web page runs it, on a shadow of a synthetic volume."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.test_sync_engine_cli import foreign_files, full_volume, library, write_counts
from ultimatetunes_ipod import browser
from ultimatetunes_ipod.errors import IpodError
from ultimatetunes_ipod.itunes import artwork_writer as art
from ultimatetunes_ipod.sync import engine


def manifest(*ids: str, waiting: tuple[str, ...] = (), failed: tuple[str, ...] = ()) -> str:
    tracks = []
    for track_id in (*ids, *waiting, *failed):
        derived: dict[str, Any] = {"state": "failed" if track_id in failed else "pending"}
        if track_id in ids:
            derived = {"state": "ready", "sizeBytes": 10, "sha256": "c" * 64}
        tracks.append({"id": track_id, "title": "Song " + track_id, "derived": derived})
    return json.dumps({"deviceId": "dev", "tracks": tracks})


def shadow(tmp_path: Path, **choices: bool) -> browser.Shadow:
    return browser.Shadow(tmp_path / "pod", tmp_path / "state", **choices)


def solid(size: int, value: int) -> art.RawImage:
    return art.RawImage(size, size, bytes([value]) * (size * size * 3))


def covers(track_id: str) -> art.RawImage | None:
    if track_id == "plain":
        return None
    sizes = {fmt.width for fmt in art.NANO6.formats}
    return replace(solid(240, 100), fitted=tuple(solid(s, 200) for s in sizes))


def test_the_device_is_named_without_its_serial_number(tmp_path: Path) -> None:
    full_volume(tmp_path)
    found = browser.device(tmp_path / "pod")
    assert found["model"] == "nano6"
    assert len(found["deviceKey"]) == 64
    assert set(found) == {"model", "capacity", "deviceKey"}


def test_the_plan_changes_nothing(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    before = library(pod)
    planned = browser.plan(shadow(tmp_path, replace_all=True), manifest("a", waiting=("b",)))
    assert (planned["add"], planned["remove"], planned["keep"], planned["waiting"]) == (1, 5, 0, 1)
    assert planned["lines"][0] == "+  - Song a"
    assert planned["adding"] == ["a"]
    assert library(pod) == before


def test_the_build_lists_what_the_page_must_do(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    old = foreign_files(pod)
    real = tmp_path / "real"
    shutil.copytree(pod, real)
    seen: list[tuple[str, int, int]] = []

    todo = browser.build(
        shadow(tmp_path, replace_all=True),
        manifest("a", "plain"),
        covers,
        lambda *step: seen.append(step),
    )

    assert (todo["added"], todo["removed"]) == (2, 5)
    assert [m["trackId"] for m in todo["music"]] == ["a", "plain"]
    assert all(m["size"] == 10 and m["sha256"] == "c" * 64 for m in todo["music"])
    cdb = todo["library"].index("iPod_Control/iTunes/iTunesCDB")
    # the library's own files come first, the database that points at them after them; only the
    # consumed play counts follow
    assert todo["library"][cdb + 1 :] in ([], ["iPod_Control/iTunes/Play Counts.bak"])
    assert any("iTunes Library.itlp" in name for name in todo["library"][:cdb])
    assert not [name for name in todo["library"] if "/Music/" in name]
    assert sorted(name for name in todo["delete"] if "/Music/" in name) == sorted(
        p.relative_to(pod).as_posix() for p in old
    )
    assert todo["report"]["added"] == 2
    assert ("preparing the new library", 2, 2) in seen
    assert ("taking tracks off the library", 5, 5) in seen

    # Doing exactly that on a copy of the untouched iPod gives the library the engine checked.
    for music in todo["music"]:
        target = real / music["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"audio")
    for name in todo["library"]:
        (real / name).parent.mkdir(parents=True, exist_ok=True)
        (real / name).write_bytes((pod / name).read_bytes())
    for name in todo["delete"]:
        (real / name).unlink()
    assert library(real) == library(pod)
    assert browser.device(real) == browser.device(pod)


def test_songs_left_by_a_stopped_sync_get_the_same_names_again(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    untouched = tmp_path / "untouched"
    shutil.copytree(pod, untouched)
    first = browser.build(shadow(tmp_path), manifest("a", "b"), covers)
    # The page stopped after copying the first song: the library is the old one.
    shutil.rmtree(pod)
    shutil.copytree(untouched, pod)
    left = pod / first["music"][0]["path"]
    left.parent.mkdir(parents=True, exist_ok=True)
    left.touch()

    again = browser.build(shadow(tmp_path), manifest("a", "b"), covers)

    assert again["music"] == first["music"]
    assert first["music"][0]["path"] not in again["delete"]


def test_consumed_play_counts_are_moved_on_the_ipod_too(tmp_path: Path) -> None:
    pod = full_volume(tmp_path)
    browser.build(shadow(tmp_path), manifest("a"), covers)
    from ultimatetunes_ipod.itunes import container, entries  # noqa: PLC0415

    tree = container.body((pod / "iPod_Control/iTunes/iTunesCDB").read_bytes())
    tracks = entries.read_tracks(tree)
    write_counts(pod, [(0, 0)] * (len(tracks) - 1) + [(2, 1000)])

    todo = browser.build(shadow(tmp_path), manifest("a"), covers)

    assert (todo["music"], todo["added"]) == ([], 0)
    assert todo["delete"] == ["iPod_Control/iTunes/Play Counts"]
    assert todo["library"] == ["iPod_Control/iTunes/Play Counts.bak"]
    assert todo["report"]["plays"] == [
        {"trackId": "a", "count": 2, "lastPlayedAt": todo["report"]["plays"][0]["lastPlayedAt"]}
    ]


def test_a_sync_the_engine_rejects_is_an_error_not_a_to_do_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    full_volume(tmp_path)

    def refuse(options: engine.Options, expected: set[int]) -> None:
        raise engine.SyncError("not sound")

    monkeypatch.setattr(engine, "_verify", refuse)
    with pytest.raises(IpodError, match="not sound"):
        browser.build(shadow(tmp_path), manifest("a"), covers)


def test_the_page_asks_which_thumbnails_to_draw() -> None:
    assert browser.thumbnail_sizes("nano6") == [240, 88, 58, 50]
    assert browser.thumbnail_sizes("nano7") == [240, 58, 57, 50]


def test_a_copy_that_failed_is_not_one_to_wait_for(tmp_path: Path) -> None:
    full_volume(tmp_path)
    planned = browser.plan(
        shadow(tmp_path, replace_all=True), manifest("a", waiting=("b",), failed=("c", "d"))
    )
    assert (planned["waiting"], planned["failed"]) == (1, 2)
    assert sum(line.startswith("! ") for line in planned["lines"]) == 2
