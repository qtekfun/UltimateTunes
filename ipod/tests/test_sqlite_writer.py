# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SQLite set writer, on a tiny schema of our own and made-up tracks (nothing from a device)."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import sqlite_set, sqlite_writer
from ultimatetunes_ipod.itunes.entries import Playlist, Track
from ultimatetunes_ipod.itunes.sqlite_writer import TrackExtras

GUID = bytes.fromhex("0123456789abcdef")  # made up
RANDOM = bytes(range(23))
NOW = datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)
ADDED = datetime(2020, 5, 6, 7, 8, 9, tzinfo=UTC)
CORE_ADDED = 610_441_689  # ADDED in seconds since 2001-01-01
MASTER = 0xF000_0000_0000_0001  # above 2**63, so it is stored as a negative number

SCHEMA: dict[str, list[str]] = {
    "Library.itdb": [
        "CREATE TABLE version_info (id INTEGER PRIMARY KEY, major INTEGER, minor INTEGER)",
        "CREATE TABLE db_info (pid INTEGER PRIMARY KEY, primary_container_pid INTEGER, tag TEXT)",
        "CREATE TABLE item (pid INTEGER PRIMARY KEY, media_kind INTEGER, is_song INTEGER, "
        "title TEXT, artist TEXT, album TEXT, album_artist TEXT, sort_title TEXT, "
        "sort_artist TEXT, sort_album TEXT, sort_album_artist TEXT, title_order INTEGER, "
        "artist_order INTEGER, album_order INTEGER, album_artist_order INTEGER, genre_id INTEGER, "
        "genre_order INTEGER, album_pid INTEGER, artist_pid INTEGER, track_artist_pid INTEGER, "
        "year INTEGER, track_number INTEGER, total_time_ms REAL, physical_order INTEGER, "
        "artwork_status INTEGER, artwork_cache_id INTEGER, date_modified INTEGER, "
        "left_alone INTEGER DEFAULT 7)",
        "CREATE TABLE album (pid INTEGER PRIMARY KEY, name TEXT, name_order INTEGER, "
        "sort_name TEXT, sort_order INTEGER, artist_pid INTEGER, artist_order INTEGER, "
        "artwork_item_pid INTEGER, artwork_status INTEGER, is_unknown INTEGER, item_count INTEGER)",
        "CREATE TABLE artist (pid INTEGER PRIMARY KEY, name TEXT, name_order INTEGER, "
        "sort_name TEXT, artwork_album_pid INTEGER, album_count INTEGER)",
        "CREATE TABLE track_artist (pid INTEGER PRIMARY KEY, name TEXT, name_order INTEGER, "
        "sort_name TEXT, album_count INTEGER)",
        "CREATE TABLE genre_map (id INTEGER PRIMARY KEY, genre TEXT, genre_order INTEGER, "
        "artist_count_calc INTEGER, album_count_calc INTEGER, album_artist_count_calc INTEGER)",
        "CREATE TABLE location_kind_map (id INTEGER PRIMARY KEY, kind TEXT)",
        "CREATE TABLE category_map (id INTEGER PRIMARY KEY, category TEXT)",
        "CREATE TABLE track_size_calc (pid INTEGER PRIMARY KEY, kind TEXT, size INTEGER)",
        "CREATE TABLE container (pid INTEGER PRIMARY KEY, distinguished_kind INTEGER, "
        "name TEXT, name_order INTEGER, parent_pid INTEGER, media_kinds INTEGER, "
        "is_hidden INTEGER, date_created INTEGER, date_modified INTEGER, smart_criteria BLOB)",
        "CREATE TABLE item_to_container (item_pid INTEGER, container_pid INTEGER, "
        "physical_order INTEGER, shuffle_order INTEGER)",
        "CREATE TABLE avformat_info (item_pid INTEGER, sub_id INTEGER, audio_format INTEGER, "
        "bit_rate INTEGER, sample_rate REAL, duration INTEGER)",
        "CREATE INDEX item_album_idx ON item (album_pid)",
        # Would change version_info on every insert if it were created before the rows.
        "CREATE TRIGGER item_added AFTER INSERT ON item "
        "BEGIN UPDATE version_info SET minor = minor + 1; END",
    ],
    "Locations.itdb": [
        "CREATE TABLE base_location (id INTEGER PRIMARY KEY, path TEXT)",
        "CREATE TABLE location (item_pid INTEGER, sub_id INTEGER, base_location_id INTEGER, "
        "location_type INTEGER, location TEXT, extension INTEGER, kind_id INTEGER, "
        "date_created INTEGER, file_size INTEGER)",
    ],
    "Dynamic.itdb": [
        "CREATE TABLE item_stats (item_pid INTEGER PRIMARY KEY, has_been_played INTEGER, "
        "date_played INTEGER, play_count_user INTEGER, play_count_recent INTEGER, "
        "user_rating INTEGER)",
        "CREATE TABLE container_ui (container_pid INTEGER PRIMARY KEY, play_order INTEGER, "
        "album_field_order INTEGER)",
    ],
    "Extras.itdb": ["CREATE TABLE lyrics (item_pid INTEGER PRIMARY KEY, lyrics TEXT)"],
    "Genius.itdb": [
        "CREATE TABLE genius_config (id INTEGER PRIMARY KEY, version INTEGER, data BLOB)",
        "CREATE TABLE genius_metadata (genius_id INTEGER PRIMARY KEY, data BLOB)",
    ],
}
USER_VERSIONS = {"Library.itdb": 9, "Genius.itdb": 2}
PAGE_SIZES = {"Locations.itdb": 1024}
VACUUM = {"Library.itdb": 1}


def make_template(folder: Path, *, hidden: bool = True, ui: bool = True) -> Path:
    """A template set with the tables above and a few fixed rows."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, statements in SCHEMA.items():
        connection = sqlite3.connect(folder / name)
        connection.execute(f"PRAGMA page_size = {PAGE_SIZES.get(name, 4096)}")
        connection.execute(f"PRAGMA auto_vacuum = {VACUUM.get(name, 0)}")
        for statement in statements:
            connection.execute(statement)
        connection.execute(f"PRAGMA user_version = {USER_VERSIONS.get(name, 0)}")
        connection.commit()
        connection.close()
    fixed = {
        "Library.itdb": [
            "INSERT INTO version_info VALUES (1, 5, 100)",
            "INSERT INTO db_info VALUES (-77, 1, 'lib')",
            "INSERT INTO location_kind_map VALUES (1, 'MPEG audio file'), (3, 'AAC audio file')",
            "INSERT INTO container VALUES (5, 4, 'Songs', 200, 0, 1, 0, 11, 12, x'0102')",
            "INSERT INTO container VALUES (6, 0, 'Spoken', 300, 0, 0, 0, 13, 14, NULL)",
        ],
        "Locations.itdb": ["INSERT INTO base_location VALUES (1, 'iPod_Control/Music')"],
        "Genius.itdb": ["INSERT INTO genius_config VALUES (1, 2, x'aa')"],
    }
    if hidden:
        fixed["Library.itdb"].append(
            "INSERT INTO container VALUES (7, 0, 'Device', 100, 0, 1, 1, 15, 16, NULL)"
        )
    if ui:
        fixed["Dynamic.itdb"] = ["INSERT INTO container_ui VALUES (5, 7, 1)"]
    for name, statements in fixed.items():
        connection = sqlite3.connect(folder / name)
        for statement in statements:
            connection.execute(statement)
        connection.commit()
        connection.close()
    return folder


def track(track_id: int, **fields: Any) -> Track:
    values: dict[str, Any] = {
        "dbid": 1000 + track_id,
        "track_id": track_id,
        "title": f"Song {track_id}",
        "artist": "Ann",
        "album": "Disc",
        "album_artist": "",
        "genre": "Pop",
        "location": f":iPod_Control:Music:F0{track_id}:ABCD.mp3",
        "duration_ms": 200_000,
        "size": 5_000_000,
        "file_type": "MP3",
        "track_number": track_id,
        "year": 2019,
        "rating": 0,
        "play_count": 0,
        "last_played": None,
        "date_added": ADDED,
        "has_artwork": False,
    }
    values.update(fields)
    return Track(**values)


def playlist(
    name: str, kind: int, track_ids: tuple[int, ...] = (), *, master: bool = False, pid: int = 1
) -> Playlist:
    return Playlist(
        dataset_kind=kind, name=name, persistent_id=pid, track_ids=track_ids, is_master=master
    )


def generate(
    tmp_path: Path,
    tracks: list[Track],
    playlists: list[Playlist] | None = None,
    **options: Any,
) -> Path:
    template = options.pop("template", None) or make_template(tmp_path / "template")
    lists = playlists or [playlist("Device", 3, tuple(t.track_id for t in tracks), master=True)]
    out = tmp_path / "out"
    sqlite_writer.generate_set(tracks, lists, template, out, now=NOW, **options)
    return out


def rows(folder: Path, name: str, query: str) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(folder / name)
    try:
        return connection.execute(query).fetchall()
    finally:
        connection.close()


def test_the_set_has_the_templates_schema_and_settings_and_no_trigger_fires(tmp_path: Path) -> None:
    out = generate(tmp_path, [track(1), track(2)])
    for name, statements in SCHEMA.items():
        wanted = {s.split("(")[0].split(" ON ")[0].split(" AFTER")[0] for s in statements}
        found = {
            sql.split("(")[0].split(" ON ")[0].split(" AFTER")[0]
            for (sql,) in rows(out, name, "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")
        }
        assert found == wanted, name
        (page_size,) = rows(out, name, "PRAGMA page_size")[0]
        (vacuum,) = rows(out, name, "PRAGMA auto_vacuum")[0]
        (version,) = rows(out, name, "PRAGMA user_version")[0]
        assert (page_size, vacuum, version) == (
            PAGE_SIZES.get(name, 4096),
            VACUUM.get(name, 0),
            USER_VERSIONS.get(name, 0),
        )
    # The trigger exists but the rows were inserted before it was created.
    assert rows(out, "Library.itdb", "SELECT minor FROM version_info") == [(100,)]
    assert rows(out, "Library.itdb", "SELECT name FROM sqlite_master WHERE type = 'trigger'") == [
        ("item_added",)
    ]


def test_the_output_passes_the_inspector_and_locations_is_signed(tmp_path: Path) -> None:
    out = generate(tmp_path, [track(1)])
    report = sqlite_set.inspect_set(out)
    assert report.healthy
    assert report.databases["Library.itdb"].rows("item") == 1
    sqlite_writer.write_locations_book(out, GUID, RANDOM)
    assert sqlite_set.verify_locations(out, GUID).ok
    assert not sqlite_set.verify_locations(out, bytes(8)).ok
    other = tmp_path / "other"
    sqlite_writer.write_locations_book(generate(other, [track(1)]), GUID, bytes(range(1, 24)))
    assert (other / "out" / "Locations.itdb.cbk").read_bytes() != (
        out / "Locations.itdb.cbk"
    ).read_bytes()


def test_item_rows_come_from_the_tracks(tmp_path: Path) -> None:
    tracks = [
        track(1, dbid=0xFFFF_FFFF_FFFF_FFF0, title="The Wall", has_artwork=True, year=1979),
        track(2, title="Zebra", artist="Bob", album="", album_artist="Group", genre="Rock"),
    ]
    out = generate(tmp_path, tracks, extras={0xFFFF_FFFF_FFFF_FFF0: TrackExtras(artwork_id=42)})
    first, second = rows(
        out,
        "Library.itdb",
        "SELECT pid, title, sort_title, artist, album, album_artist, sort_album, year, "
        "total_time_ms, track_number, artwork_status, artwork_cache_id, physical_order, "
        "date_modified, media_kind, is_song, left_alone FROM item ORDER BY physical_order",
    )
    assert first == (
        -16, "The Wall", "Wall", "Ann", "Disc", "", "Disc", 1979, 200000.0, 1, 1, 42, 0,
        CORE_ADDED, 1, 1, 7,
    )  # fmt: skip
    assert second[:8] == (1002, "Zebra", "Zebra", "Bob", "", "Group", None, 2019)
    assert second[10:13] == (0, 0, 1)


def test_ids_are_allocated_in_track_order_and_albums_depend_on_the_album_artist(
    tmp_path: Path,
) -> None:
    tracks = [
        track(1, artist="Ann"),
        track(2, artist="Bob", album_artist="Ann"),  # same album and album artist as 1
        track(3, artist="Ann", album="Other"),  # new album, known artists
        track(4, artist="ann"),  # case-sensitive: a new artist and so a new album
        track(5, artist="Cy"),
    ]
    out = generate(tmp_path, tracks)
    assert rows(
        out,
        "Library.itdb",
        "SELECT album_pid, artist_pid, track_artist_pid FROM item ORDER BY physical_order",
    ) == [
        (101, 102, 103),
        (101, 102, 104),
        (105, 102, 103),
        (106, 107, 108),
        (109, 110, 111),
    ]
    assert rows(out, "Library.itdb", "SELECT pid, name, item_count FROM album ORDER BY pid") == [
        (101, "Disc", 2),
        (105, "Other", 1),
        (106, "Disc", 1),
        (109, "Disc", 1),
    ]
    assert rows(
        out, "Library.itdb", "SELECT pid, name, album_count, artwork_album_pid FROM artist"
    ) == [(102, "Ann", 2, 101), (107, "ann", 1, 106), (110, "Cy", 1, 109)]
    assert rows(
        out, "Library.itdb", "SELECT pid, name, album_count FROM track_artist ORDER BY pid"
    ) == [(103, "Ann", 2), (104, "Bob", 1), (108, "ann", 1), (111, "Cy", 1)]
    assert rows(
        out, "Library.itdb", "SELECT pid, artist_pid, artwork_item_pid FROM album ORDER BY pid"
    ) == [(101, 102, 1001), (105, 102, 1003), (106, 107, 1004), (109, 110, 1005)]


def test_ranks_ignore_case_share_ties_and_count_in_hundreds(tmp_path: Path) -> None:
    tracks = [
        track(1, title="banana", artist="Zed", album="b"),
        track(2, title="Apple", artist="amy", album="A"),
        track(3, title="APPLE", artist="Amy", album="a"),
        track(4, title="The Cherry", artist="Zed", album="9 lives"),
        track(5, title="cherry", artist="Zed", album=""),
    ]
    out = generate(tmp_path, tracks)
    assert rows(out, "Library.itdb", "SELECT title_order FROM item ORDER BY physical_order") == [
        (200,),
        (100,),
        (100,),
        (300,),
        (300,),
    ]
    assert rows(
        out, "Library.itdb", "SELECT artist_order, album_artist_order FROM item ORDER BY pid"
    ) == [(200, 200), (100, 100), (100, 100), (200, 200), (200, 200)]
    # Albums: letters first, then names that start with a digit, then the empty name.
    assert rows(out, "Library.itdb", "SELECT album_order FROM item ORDER BY physical_order") == [
        (200,),
        (100,),
        (100,),
        (300,),
        (400,),
    ]
    assert rows(
        out,
        "Library.itdb",
        "SELECT name, name_order, sort_order, is_unknown, artist_order FROM album ORDER BY pid",
    ) == [
        ("b", 200, 200, 0, 200),
        ("A", 100, 100, 0, 100),
        ("a", 100, 100, 0, 100),
        ("9 lives", 300, 300, 0, 200),
        (None, 400, 400, 1, 200),
    ]


def test_album_names_are_ranked_with_english_articles_and_the_sort_with_the_given_ones(
    tmp_path: Path,
) -> None:
    tracks = [
        track(1, album="El Sur", artist="x"),
        track(2, album="The Moon", artist="x"),
        track(3, album="Norte", artist="x"),
    ]
    spanish = generate(tmp_path / "es", tracks)
    english = generate(tmp_path / "en", tracks, articles=sqlite_writer.ENGLISH_ARTICLES)
    query = "SELECT name, sort_name, name_order, sort_order FROM album ORDER BY pid"
    assert rows(spanish, "Library.itdb", query) == [
        ("El Sur", "Sur", 100, 300),
        ("The Moon", "Moon", 200, 100),
        ("Norte", "Norte", 300, 200),
    ]
    assert rows(english, "Library.itdb", query) == [
        ("El Sur", "El Sur", 100, 100),
        ("The Moon", "Moon", 200, 200),
        ("Norte", "Norte", 300, 300),
    ]


@pytest.mark.parametrize(
    ("name", "sorted_as"),
    [
        ("The Wall", "Wall"),
        ("the wall", "wall"),
        ("La Casa", "Casa"),
        ("¿La Calle?", "Calle?"),
        ("¡Los Locos!", "Locos!"),
        ("¿Dónde?", "¿Dónde?"),
        ("Thing", "Thing"),
        ("Them All", "Them All"),
        ("The", "The"),
        ("", ""),
    ],
)
def test_sort_names_drop_one_leading_article(name: str, sorted_as: str) -> None:
    assert sqlite_writer._sort_name(name, sqlite_writer.DEFAULT_ARTICLES) == sorted_as


def test_genres_get_alphabetical_ids_and_counts_and_a_missing_genre_gets_none(
    tmp_path: Path,
) -> None:
    tracks = [
        track(1, genre="rock", artist="A", album="x"),
        track(2, genre="Pop", artist="B", album="y"),
        track(3, genre="Pop", artist="C", album_artist="B", album="y"),
        track(4, genre="", artist="A", album="x"),
    ]
    out = generate(tmp_path, tracks)
    assert rows(out, "Library.itdb", "SELECT * FROM genre_map ORDER BY id") == [
        (1, "Pop", 1, 2, 1, 1),
        (2, "rock", 2, 1, 1, 1),
    ]
    assert rows(
        out, "Library.itdb", "SELECT genre_id, genre_order FROM item ORDER BY physical_order"
    ) == [(2, 200), (1, 100), (1, 100), (0, 0)]


def test_location_item_stats_and_audio_rows(tmp_path: Path) -> None:
    played = datetime(2021, 1, 1, 12, tzinfo=UTC)
    tracks = [
        track(1, play_count=3, last_played=played, rating=80, size=1_000_000, duration_ms=100_000),
        track(2, file_type="M4A", location=":iPod_Control:Music:F02:WXYZ.m4a"),
        track(3, file_type="OGG", location=":iPod_Control:Music:F03:LONGER.flac", duration_ms=0),
        track(4, file_type="M4P", location=":iPod_Control:Music:F04:AB.c"),
    ]
    extras = {1001: TrackExtras(sample_rate=48000, bit_rate=190)}
    out = generate(tmp_path, tracks, offset=timedelta(hours=1), extras=extras)
    assert rows(
        out,
        "Locations.itdb",
        "SELECT item_pid, base_location_id, location_type, location, extension, kind_id, "
        "date_created, file_size FROM location",
    ) == [
        (1001, 1, 0x46494C45, "F01/ABCD.mp3", 0x4D503320, 1, CORE_ADDED - 3600, 1_000_000),
        (1002, 1, 0x46494C45, "F02/WXYZ.m4a", 0x4D344120, 3, CORE_ADDED - 3600, 5_000_000),
        (1003, 1, 0x46494C45, "F03/LONGER.flac", 0x464C4143, 0, CORE_ADDED - 3600, 5_000_000),
        (1004, 1, 0x46494C45, "F04/AB.c", 0x43202020, 0, CORE_ADDED - 3600, 5_000_000),
    ]
    assert rows(out, "Dynamic.itdb", "SELECT * FROM item_stats ORDER BY item_pid") == [
        (
            1001,
            1,
            int((played - datetime(2001, 1, 1, tzinfo=UTC)).total_seconds()) - 3600,
            3,
            3,
            80,
        ),
        (1002, 0, 0, 0, 0, 0),
        (1003, 0, 0, 0, 0, 0),
        (1004, 0, 0, 0, 0, 0),
    ]
    assert rows(
        out,
        "Library.itdb",
        "SELECT item_pid, sub_id, audio_format, bit_rate, sample_rate, duration FROM avformat_info",
    ) == [
        (1001, 0, 301, 190, 48000.0, 4_800_000),
        (1002, 0, 502, 200, 44100.0, 8_820_000),
        (1003, 0, 0, 0, 44100.0, 0),
        (1004, 0, 0, 200, 44100.0, 8_820_000),
    ]


def test_a_track_without_a_date_added_has_time_zero(tmp_path: Path) -> None:
    out = generate(tmp_path, [track(1, date_added=None)])
    assert rows(out, "Locations.itdb", "SELECT date_created FROM location") == [(0,)]


def test_track_size_calc_and_fixed_rows_come_from_the_tracks_and_the_template(
    tmp_path: Path,
) -> None:
    out = generate(tmp_path, [track(1), track(2)])
    assert rows(out, "Library.itdb", "SELECT * FROM track_size_calc ORDER BY pid") == [
        (1, "audio", 10_000_000),
        (2, "video", 0),
        (3, "music_video", 0),
    ]
    assert rows(out, "Library.itdb", "SELECT * FROM location_kind_map ORDER BY id") == [
        (1, "MPEG audio file"),
        (3, "AAC audio file"),
    ]
    assert rows(out, "Library.itdb", "SELECT * FROM category_map") == []
    assert rows(out, "Locations.itdb", "SELECT * FROM base_location") == [(1, "iPod_Control/Music")]
    assert rows(out, "Genius.itdb", "SELECT * FROM genius_config") == [(1, 2, b"\xaa")]
    assert rows(out, "Genius.itdb", "SELECT * FROM genius_metadata") == []
    assert rows(out, "Extras.itdb", "SELECT * FROM lyrics") == []


def test_containers_copy_the_templates_rules_by_name_and_hold_the_playlists(
    tmp_path: Path,
) -> None:
    tracks = [track(1), track(2), track(3)]
    lists = [
        playlist("Renamed master", 2, (3, 1, 2), master=True, pid=MASTER),
        playlist("Renamed master", 3, (3, 1, 2), master=True, pid=MASTER),
        playlist("Songs", 5, pid=10),
        playlist("Spoken", 5, pid=11),
        playlist("Mine", 3, (2, 3), pid=12),
        playlist("Elsewhere", 5, pid=13),
    ]
    out = generate(tmp_path, tracks, lists)
    assert rows(
        out,
        "Library.itdb",
        "SELECT pid, distinguished_kind, name, name_order, parent_pid, media_kinds, is_hidden, "
        "date_created, date_modified, smart_criteria FROM container ORDER BY name_order, pid",
    ) == [
        # The master takes the hidden row of the template, whatever its name.
        (MASTER - (1 << 64), 0, "Renamed master", 100, 0, 1, 1, 15, 16, None),
        (10, 4, "Songs", 200, 0, 1, 0, 11, 12, b"\x01\x02"),
        (11, 0, "Spoken", 300, 0, 0, 0, 13, 14, None),
        (12, 0, "Mine", 400, 0, 1, 0, 915_246_245, 915_246_245, None),
        (13, 0, "Elsewhere", 500, 0, 1, 0, 915_246_245, 915_246_245, None),
    ]
    assert rows(
        out,
        "Library.itdb",
        "SELECT item_pid, container_pid, physical_order, shuffle_order FROM item_to_container "
        "ORDER BY container_pid, physical_order",
    ) == [
        (1003, MASTER - (1 << 64), 0, None),
        (1001, MASTER - (1 << 64), 1, None),
        (1002, MASTER - (1 << 64), 2, None),
        (1002, 12, 0, None),
        (1003, 12, 1, None),
    ]
    assert rows(out, "Library.itdb", "SELECT pid, primary_container_pid, tag FROM db_info") == [
        (-77, MASTER - (1 << 64), "lib")
    ]
    # Every container takes the first row of the template's UI table as its model.
    assert rows(out, "Dynamic.itdb", "SELECT * FROM container_ui ORDER BY container_pid") == [
        (MASTER - (1 << 64), 7, 1),
        (10, 7, 1),
        (11, 7, 1),
        (12, 7, 1),
        (13, 7, 1),
    ]


def test_without_a_hidden_row_or_a_ui_model_the_master_is_generic(tmp_path: Path) -> None:
    template = make_template(tmp_path / "template", hidden=False, ui=False)
    out = generate(tmp_path, [track(1)], template=template)
    assert rows(
        out, "Library.itdb", "SELECT name, name_order, is_hidden, media_kinds FROM container"
    ) == [("Device", 100, 0, 1)]
    assert rows(out, "Dynamic.itdb", "SELECT * FROM container_ui") == [
        (rows(out, "Library.itdb", "SELECT pid FROM container")[0][0], None, None)
    ]


def test_a_playlist_that_lists_a_missing_track_is_refused(tmp_path: Path) -> None:
    lists = [playlist("Device", 3, (1, 99), master=True)]
    with pytest.raises(FormatError, match="unknown track id 99"):
        generate(tmp_path, [track(1)], lists)


def test_a_library_without_a_master_playlist_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="no master playlist"):
        generate(tmp_path, [track(1)], [playlist("Mine", 3, (1,))])


def test_an_empty_library_is_written_with_its_containers(tmp_path: Path) -> None:
    out = generate(tmp_path, [])
    assert sqlite_set.inspect_set(out).healthy
    assert rows(out, "Library.itdb", "SELECT COUNT(*) FROM item") == [(0,)]
    assert rows(out, "Library.itdb", "SELECT size FROM track_size_calc WHERE pid = 1") == [(0,)]
    assert rows(out, "Library.itdb", "SELECT COUNT(*) FROM container") == [(1,)]


def test_generating_again_replaces_the_files(tmp_path: Path) -> None:
    template = make_template(tmp_path / "template")
    generate(tmp_path, [track(1), track(2)], template=template)
    out = generate(tmp_path, [track(3)], template=template)
    assert rows(out, "Library.itdb", "SELECT pid FROM item") == [(1003,)]
    assert sorted(path.name for path in out.iterdir()) == sorted(sqlite_set.FILES)


def test_the_template_is_not_modified(tmp_path: Path) -> None:
    template = make_template(tmp_path / "template")
    before = {path.name: path.read_bytes() for path in template.iterdir()}
    generate(tmp_path, [track(1)], template=template)
    assert {path.name: path.read_bytes() for path in template.iterdir()} == before


def test_a_template_without_one_of_the_files_is_refused(tmp_path: Path) -> None:
    template = make_template(tmp_path / "template")
    (template / "Extras.itdb").unlink()
    with pytest.raises(FormatError, match=r"no Extras\.itdb"):
        sqlite_writer.read_template(template)


def test_a_template_file_that_is_not_a_database_is_refused(tmp_path: Path) -> None:
    template = make_template(tmp_path / "template")
    (template / "Genius.itdb").write_bytes(b"this is not a database" * 100)
    with pytest.raises(FormatError, match=r"Genius\.itdb: not a readable"):
        sqlite_writer.read_template(template)


def test_table_names_with_quotes_are_handled(tmp_path: Path) -> None:
    template = make_template(tmp_path / "template")
    connection = sqlite3.connect(template / "Extras.itdb")
    connection.execute('CREATE TABLE "odd""name" (x INTEGER)')
    connection.execute('INSERT INTO "odd""name" VALUES (3)')
    connection.commit()
    connection.close()
    out = generate(tmp_path, [track(1)], template=template)
    assert rows(out, "Extras.itdb", 'SELECT COUNT(*) FROM "odd""name"') == [(0,)]
