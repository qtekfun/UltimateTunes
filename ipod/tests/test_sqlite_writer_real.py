# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate the SQLite set of real devices from their CDB. Local and opt-in: nothing committed.

Set `UT_IPOD_REAL_DIRS` to colon-separated folders, each holding the `iTunes` folder of a device
(the content of `iPod_Control`, or the folder that has it). The set the device already has is the
template; the set is rebuilt from `iTunesCDB` and compared with it on the columns that matter.
`tools/compare_sqlite_set.py` prints the full per-column comparison.
"""

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ultimatetunes_ipod.device import parse_sysinfo
from ultimatetunes_ipod.itunes import container, entries, sqlite_set, sqlite_writer

DIRS = [Path(item) for item in os.environ.get("UT_IPOD_REAL_DIRS", "").split(":") if item]

pytestmark = pytest.mark.skipif(not DIRS, reason="UT_IPOD_REAL_DIRS is not set")

COLUMNS = {
    "item": "pid, title, artist, album, year, total_time_ms, physical_order, album_pid, "
    "artist_pid, track_artist_pid, genre_id, artwork_status",
    "album": "pid, name, artist_pid, item_count",
    "artist": "pid, name",
    "track_artist": "pid, name, album_count",
    "genre_map": "id, genre",
    "container": "pid, name, name_order",
    "item_to_container": "item_pid, container_pid, physical_order",
    "avformat_info": "item_pid, sub_id",
}


def control(root: Path) -> Path:
    return root / "iPod_Control" if (root / "iPod_Control").is_dir() else root


def table(folder: Path, name: str, columns: str) -> list[tuple[object, ...]]:
    uri = f"file:{folder}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    try:
        query = f"SELECT {columns} FROM {name} ORDER BY {columns}"  # noqa: S608
        return connection.execute(query).fetchall()
    finally:
        connection.close()


@pytest.mark.parametrize("root", DIRS, ids=lambda root: f"device-{DIRS.index(root)}")
def test_the_regenerated_set_matches_the_devices_on_the_columns_that_matter(
    root: Path, tmp_path: Path
) -> None:
    base = control(root) / "iTunes"
    library = base / sqlite_set.SET_DIR
    body = container.body((base / "iTunesCDB").read_bytes())
    tracks, playlists = entries.read_tracks(body), entries.read_playlists(body)
    out = tmp_path / "set"
    sqlite_writer.generate_set(tracks, playlists, library, out, now=datetime.now(UTC))

    report = sqlite_set.inspect_set(out)
    assert report.healthy
    for database, real in sqlite_set.inspect_set(library).databases.items():
        assert report.databases[database].user_version == real.user_version
    for name, columns in COLUMNS.items():
        database = "Library.itdb"
        assert table(out / database, name, columns) == table(library / database, name, columns), (
            name
        )
    for database, name, columns in (
        ("Locations.itdb", "location", "item_pid, location, file_size, kind_id, extension"),
        ("Dynamic.itdb", "item_stats", "item_pid, play_count_user, user_rating, has_been_played"),
    ):
        assert table(out / database, name, columns) == table(library / database, name, columns)

    sysinfo = control(root) / "Device" / "SysInfo"
    if not sysinfo.is_file():
        pytest.skip("this copy has no Device/SysInfo, so there is no GUID to sign Locations with")
    guid = parse_sysinfo(sysinfo.read_text(encoding="utf-8")).guid
    sqlite_writer.write_locations_book(out, guid, bytes(range(23)))
    assert sqlite_set.verify_locations(out, guid).ok
