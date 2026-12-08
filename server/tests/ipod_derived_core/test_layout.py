# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The derived path layout: fixed shape, sanitized names, never outside the root."""

from pathlib import Path

import pytest

from ultimatetunes.core.storage import LocalStore
from ultimatetunes.ipod.derived_core.layout import (
    check_sha256,
    derived_rel_path,
    previous_rel_path,
    work_rel_path,
)

SHA = "ab" + "0123456789" * 6 + "cd"
TRACK = "0192a3b4-5c6d-7e8f-9012-3456789abcde"


def test_layout_is_shard_id_and_sha8() -> None:
    assert derived_rel_path(TRACK, SHA) == f"ab/{TRACK}-ab012345-r2.m4a"


def test_the_first_recipe_had_another_path() -> None:
    assert previous_rel_path(TRACK, SHA) == f"ab/{TRACK}-ab012345.m4a"


def test_a_changed_source_has_a_new_path() -> None:
    other = "cd" + SHA[2:]
    assert derived_rel_path(TRACK, other) != derived_rel_path(TRACK, SHA)


@pytest.mark.parametrize(
    "bad", ["", "AB" + SHA[2:], SHA[:-1], SHA + "0", "g" * 64, "../" + "a" * 61]
)
def test_a_bad_hash_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="SHA-256"):
        derived_rel_path(TRACK, bad)
    with pytest.raises(ValueError, match="SHA-256"):
        check_sha256(bad)


@pytest.mark.parametrize(
    "hostile", ["../../etc/passwd", "/abs/path", "a/b", "..", ".", "", "x\x00y", "CON", "a\\b"]
)
def test_hostile_track_ids_stay_one_safe_component(tmp_path: Path, hostile: str) -> None:
    rel = derived_rel_path(hostile, SHA)
    shard, name = rel.split("/")
    assert shard == "ab"
    assert name.endswith("-ab012345-r2.m4a")
    assert ".." not in rel.split("/")
    # The store accepts it and keeps it inside the root.
    assert LocalStore(tmp_path).local_path(rel).is_relative_to(tmp_path)


def test_a_long_track_id_is_capped() -> None:
    assert len(derived_rel_path("x" * 1000, SHA).encode()) < 100


def test_work_paths_sit_next_to_the_final_file() -> None:
    part = work_rel_path(TRACK, SHA, "0a1b2c3d", "part")
    cover = work_rel_path(TRACK, SHA, "0a1b2c3d", "cover")
    assert part == f"ab/.{TRACK}-ab012345.0a1b2c3d.part.m4a"
    assert cover == f"ab/.{TRACK}-ab012345.0a1b2c3d.cover.jpg"


@pytest.mark.parametrize("token", ["", "xyz", "0a1b2c3", "0A1B2C3D", "../../../a"])
def test_a_bad_token_is_refused(token: str) -> None:
    with pytest.raises(ValueError, match="token"):
        work_rel_path(TRACK, SHA, token, "part")


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="kind"):
        work_rel_path(TRACK, SHA, "0a1b2c3d", "other")
