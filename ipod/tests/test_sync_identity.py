# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which tracks are ours, the diff against the manifest, and the file names."""

from collections.abc import Iterator
from dataclasses import replace

import pytest

from ultimatetunes_ipod.itunes.entries import Track
from ultimatetunes_ipod.sync import diff, identity
from ultimatetunes_ipod.sync.server import ManifestTrack

SHA_A = "a" * 64
SHA_B = "b" * 64


def wanted(track_id: str, sha: str | None, title: str = "T") -> ManifestTrack:
    return ManifestTrack(track_id, title, "A", "L", "A", "", 1, 1, 2020, 1000, 10, sha, 256)


def on_device(dbid: int, location: str, track_id: int = 2) -> Track:
    return Track(
        dbid=dbid,
        track_id=track_id,
        title="T",
        artist="A",
        album="L",
        album_artist="A",
        genre="",
        location=location,
        duration_ms=1000,
        size=10,
        file_type="M4A",
        track_number=1,
        year=2020,
        rating=0,
        play_count=0,
        last_played=None,
        date_added=None,
        has_artwork=False,
    )


def test_device_key_is_a_stable_hex_hash_that_hides_the_serial() -> None:
    key = identity.device_key(bytes.fromhex("0123456789abcdef"))
    assert key == identity.device_key(bytes.fromhex("0123456789abcdef"))
    assert len(key) == 64
    assert "0123456789abcdef" not in key
    assert key != identity.device_key(b"\x00" * 8)


def test_owned_ids_carry_the_mark_and_change_with_the_copy() -> None:
    first = identity.owned_dbid("yt:abc", SHA_A)
    assert first >> 48 == identity.MAGIC
    assert first != identity.owned_dbid("yt:abc", SHA_B)
    assert first != identity.owned_dbid("yt:xyz", SHA_A)


def test_a_track_is_ours_only_with_both_marks() -> None:
    dbid = identity.owned_dbid("t", SHA_A)
    place = identity.location_for(dbid, set())
    assert identity.is_ours(dbid, place)
    assert not identity.is_ours(dbid, ":iPod_Control:Music:F00:ABCD.m4a")
    assert not identity.is_ours(1234, place)
    assert not identity.is_ours(dbid, ":iPod_Control:Music:F00:UABCD.m4a")


def test_locations_are_free_and_map_to_music_keys() -> None:
    dbid = identity.owned_dbid("t", SHA_A)
    first = identity.location_for(dbid, set())
    second = identity.location_for(dbid, {first})
    assert first != second
    assert first.startswith(":iPod_Control:Music:F")
    key = identity.music_key(first)
    assert key.startswith("F")
    assert key.endswith(".m4a")
    assert ":" not in key


class Everything:
    """A set that holds every name."""

    def __contains__(self, item: object) -> bool:
        return True

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0


def test_a_full_folder_is_an_error() -> None:
    with pytest.raises(ValueError, match="no free file name"):
        identity.location_for(identity.owned_dbid("t", SHA_A), Everything())


def test_diff_adds_removes_keeps_and_skips() -> None:
    keep = wanted("keep", SHA_A)
    new = wanted("new", SHA_A)
    pending = wanted("pending", None, "Another song")
    kept_id = identity.owned_dbid("keep", SHA_A)
    gone_id = identity.owned_dbid("gone", SHA_A)
    device = [
        on_device(kept_id, identity.location_for(kept_id, set()), 2),
        on_device(gone_id, identity.location_for(gone_id, set()), 4),
        on_device(99, ":iPod_Control:Music:F00:QWER.m4a", 6),  # not ours: never touched
    ]
    result = diff.compute([keep, new, pending], device)
    assert [t.id for t in result.add] == ["new"]
    assert [t.track_id for t in result.remove] == [4]
    assert result.keep == 1
    assert result.skipped == 1


def test_a_changed_copy_is_removed_and_added_again() -> None:
    old_id = identity.owned_dbid("x", SHA_A)
    device = [on_device(old_id, identity.location_for(old_id, set()))]
    result = diff.compute([wanted("x", SHA_B)], device)
    assert len(result.add) == 1
    assert len(result.remove) == 1


@pytest.mark.parametrize("replace_all", [False, True])
def test_a_wanted_track_without_a_copy_right_now_stays(replace_all: bool) -> None:
    ids = [identity.owned_dbid(name, SHA_A) for name in ("x", "y")]
    device = [
        on_device(dbid, identity.location_for(dbid, set()), number)
        for number, dbid in enumerate(ids)
    ]
    result = diff.compute([wanted("x", None)], device, replace_all=replace_all)
    assert [t.track_id for t in result.remove] == [1]  # one wanted track holds one, not both
    assert result.keep == 1
    assert result.skipped == 1


def test_a_track_without_a_title_is_matched_by_the_name_it_was_given() -> None:
    dbid = identity.owned_dbid("x", SHA_A)
    device = [replace(on_device(dbid, identity.location_for(dbid, set())), title="Unknown")]
    assert diff.compute([wanted("x", None, "")], device).remove == ()
