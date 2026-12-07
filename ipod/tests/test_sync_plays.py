# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Play counts back from the device: the file, the matching, the pending store, the report."""

import struct
from pathlib import Path

from tests.test_sync_identity import on_device
from ultimatetunes_ipod.sync import identity, plays
from ultimatetunes_ipod.sync.server import ManifestTrack

SHA = "d" * 64


def counts_file(rows: list[tuple[int, int]], *, header: int = 0x60, size: int = 28) -> bytes:
    head = b"mhdp" + struct.pack("<III", header, size, len(rows))
    head += bytes(header - len(head))
    body = b"".join(struct.pack("<II", c, t) + bytes(size - 8) for c, t in rows)
    return head + body


def wanted(track_id: str) -> ManifestTrack:
    return ManifestTrack(track_id, "T", "A", "L", "A", "", 1, 1, 2020, 1000, 10, SHA, 256)


def test_a_file_is_read_entry_by_entry() -> None:
    raw = counts_file([(0, 0), (3, 4_000_000_000)])
    assert plays.parse(raw) == [plays.Play(0, 0), plays.Play(3, 4_000_000_000)]
    assert plays.parse(counts_file([])) == []


def test_files_we_cannot_read_give_nothing() -> None:
    good = counts_file([(1, 1)])
    assert plays.parse(b"") is None
    assert plays.parse(b"xxxx" + good[4:]) is None
    assert plays.parse(good[:-1]) is None
    assert plays.parse(good + b"x") is None
    assert plays.parse(b"mhdp" + struct.pack("<III", 0x10, 4, 1) + bytes(4)) is None
    assert plays.parse(b"mhdp" + struct.pack("<III", 4, 28, 0)) is None


def test_plays_are_matched_to_our_tracks_in_list_order() -> None:
    ours = identity.owned_dbid("t1", SHA)
    place = identity.location_for(ours, set())
    tracks = (on_device(7, ":iPod_Control:Music:F00:QQQQ.mp3", 2), on_device(ours, place, 4))
    raw = counts_file([(5, 1), (2, 3_900_000_000)])
    found = plays.collect(raw, tracks, [wanted("t1"), wanted("t2")])
    assert found == {"t1": plays.Play(2, 3_900_000_000)}
    # a track with no plays, a file of another size, a damaged or missing file: nothing
    assert plays.collect(counts_file([(5, 1), (0, 0)]), tracks, [wanted("t1")]) == {}
    assert plays.collect(counts_file([(1, 1)]), tracks, [wanted("t1")]) == {}
    assert plays.collect(b"junk", tracks, [wanted("t1")]) == {}
    assert plays.collect(None, tracks, [wanted("t1")]) == {}
    pending = ManifestTrack("t1", "T", "A", "L", "A", "", 1, 1, 2020, 1000, 10, None, 256)
    assert plays.collect(raw, tracks, [pending]) == {}


def test_counts_add_up_and_the_latest_time_wins() -> None:
    merged = plays.merge({"a": plays.Play(1, 10), "b": plays.Play(1, 5)}, {"a": plays.Play(2, 7)})
    assert merged == {"a": plays.Play(3, 10), "b": plays.Play(1, 5)}
    assert plays.merge({}, {"c": plays.Play(1, 1)}) == {"c": plays.Play(1, 1)}


def test_pending_plays_survive_on_disk_and_bad_files_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "state" / plays.PENDING
    assert plays.load(path) == {}
    plays.save(path, {"a": plays.Play(2, 9)})
    assert plays.load(path) == {"a": plays.Play(2, 9)}
    plays.save(path, {})
    assert not path.exists()
    plays.save(path, {})
    path.parent.mkdir(exist_ok=True)
    path.write_text("not json", encoding="utf-8")
    assert plays.load(path) == {}
    path.write_text('{"a": 5}', encoding="utf-8")
    assert plays.load(path) == {}


def test_the_report_carries_times_and_keeps_the_excess_for_later() -> None:
    sent, rest = plays.to_report({"a": plays.Play(2, 0), "b": plays.Play(1, 3_900_000_000)})
    assert sent[0] == {"trackId": "a", "count": 2}
    assert sent[1]["lastPlayedAt"] == "2027-08-01T21:20:00Z"
    assert rest == {}
    many = {f"t{n:05d}": plays.Play(1, 0) for n in range(plays.MAX_REPORTED + 3)}
    sent, rest = plays.to_report(many)
    assert len(sent) == plays.MAX_REPORTED
    assert len(rest) == 3


def test_a_count_the_server_would_refuse_is_clamped() -> None:
    sent, rest = plays.to_report({"a": plays.Play(plays.MAX_COUNT + 50, 0)})
    assert sent == [{"trackId": "a", "count": plays.MAX_COUNT}]
    assert rest == {}
