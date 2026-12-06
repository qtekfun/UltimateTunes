# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SQLite set inspector, on tiny databases made in the test (made-up GUID)."""

import sqlite3
from pathlib import Path

import pytest

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import checksum_book, sqlite_set
from ultimatetunes_ipod.itunes.sqlite_set import DatabaseReport, SetReport

GUID = bytes.fromhex("0123456789abcdef")  # made up
RANDOM = bytes(range(23))


def make_db(path: Path, statements: list[str], user_version: int = 0) -> Path:
    connection = sqlite3.connect(path)
    for statement in statements:
        connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {user_version}")
    connection.commit()
    connection.close()
    return path


def make_set(folder: Path, names: tuple[str, ...] = sqlite_set.FILES) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        make_db(folder / name, ["CREATE TABLE item (pid INTEGER)", "INSERT INTO item VALUES (1)"])
    return folder


def test_a_database_reports_versions_row_counts_and_a_clean_check(tmp_path: Path) -> None:
    path = make_db(
        tmp_path / "Library.itdb",
        [
            "CREATE TABLE item (pid INTEGER PRIMARY KEY)",
            "CREATE TABLE album (pid INTEGER)",
            'CREATE TABLE "odd""name" (x INTEGER)',
            "INSERT INTO item VALUES (1), (2), (3)",
            'INSERT INTO "odd""name" VALUES (7)',
        ],
        user_version=26,
    )
    report = sqlite_set.inspect_database(path)
    assert report.name == "Library.itdb"
    assert report.user_version == 26
    assert report.schema_version > 0
    assert report.tables == {"album": 0, 'odd"name': 1, "item": 3}
    assert report.quick_check == ("ok",)
    assert report.healthy
    assert report.rows("track", "item") == 3
    assert report.rows("track") == 0


def test_inspection_leaves_the_file_and_its_folder_untouched(tmp_path: Path) -> None:
    path = make_db(tmp_path / "Dynamic.itdb", ["CREATE TABLE item_stats (pid INTEGER)"])
    path.chmod(0o444)
    before = path.read_bytes()
    assert sqlite_set.inspect_database(path).tables == {"item_stats": 0}
    assert path.read_bytes() == before
    assert [entry.name for entry in tmp_path.iterdir()] == ["Dynamic.itdb"]


def test_a_path_with_special_characters_is_opened(tmp_path: Path) -> None:
    folder = tmp_path / "iTunes Library.itlp" / "a#b?c"
    folder.mkdir(parents=True)
    path = make_db(folder / "Locations.itdb", ["CREATE TABLE location (pid INTEGER)"])
    assert sqlite_set.inspect_database(path).tables == {"location": 0}


def test_a_file_that_is_not_a_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "Library.itdb"
    path.write_bytes(b"this is not a database" * 100)
    with pytest.raises(FormatError, match=r"Library\.itdb"):
        sqlite_set.inspect_database(path)


def test_a_missing_database_is_refused(tmp_path: Path) -> None:
    with pytest.raises(FormatError, match="cannot be opened"):
        sqlite_set.inspect_database(tmp_path / "nowhere.itdb")


def test_a_damaged_index_is_reported_by_the_quick_check(tmp_path: Path) -> None:
    path = make_db(
        tmp_path / "Library.itdb",
        [
            "CREATE TABLE item (pid INTEGER, title TEXT)",
            "CREATE INDEX item_title ON item (title)",
            "WITH RECURSIVE c(n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM c WHERE n < 399) "
            "INSERT INTO item SELECT n, printf('title number %05d', n) FROM c",
        ],
    )
    page_size = 4096
    data = bytearray(path.read_bytes())
    last = len(data) // page_size - 1
    for offset in range(last * page_size + 64, (last + 1) * page_size, 7):
        data[offset] ^= 0xFF
    path.write_bytes(bytes(data))
    report = sqlite_set.inspect_database(path)
    assert not report.healthy
    assert "page" in report.quick_check[0]


def test_the_set_lists_what_is_there_and_what_is_missing(tmp_path: Path) -> None:
    full = sqlite_set.inspect_set(make_set(tmp_path / "full"))
    assert tuple(full.databases) == sqlite_set.FILES
    assert full.missing == ()
    assert full.healthy

    partial = sqlite_set.inspect_set(make_set(tmp_path / "partial", ("Library.itdb",)))
    assert tuple(partial.databases) == ("Library.itdb",)
    assert partial.missing == ("Locations.itdb", "Dynamic.itdb", "Extras.itdb", "Genius.itdb")
    assert not partial.healthy


def test_an_unhealthy_file_makes_the_set_unhealthy() -> None:
    sick = DatabaseReport("Library.itdb", 0, 1, {}, ("row 1 missing from index x",))
    report = SetReport({name: DatabaseReport(name, 0, 1, {}, ("ok",)) for name in sqlite_set.FILES})
    assert report.healthy
    assert not SetReport({**report.databases, "Library.itdb": sick}).healthy


def make_locations(folder: Path, guid: bytes = GUID) -> None:
    make_db(
        folder / "Locations.itdb",
        [
            "CREATE TABLE location (pid INTEGER, path TEXT)",
            "WITH RECURSIVE c(n) AS (SELECT 0 UNION ALL SELECT n + 1 FROM c WHERE n < 149) "
            "INSERT INTO location SELECT n, printf('F00/%04d.mp3', n) FROM c",
        ],
    )
    locations = (folder / "Locations.itdb").read_bytes()
    assert len(locations) > checksum_book.BLOCK_SIZE  # several blocks
    (folder / "Locations.itdb.cbk").write_bytes(checksum_book.build(locations, guid, RANDOM))


def test_locations_verifies_against_its_checksum_book(tmp_path: Path) -> None:
    make_locations(tmp_path)
    assert sqlite_set.verify_locations(tmp_path, GUID).ok


def test_locations_with_another_guid_fails_the_signature_only(tmp_path: Path) -> None:
    make_locations(tmp_path)
    report = sqlite_set.verify_locations(tmp_path, bytes.fromhex("fedcba9876543210"))
    assert report.blocks_match
    assert report.top_hash_matches
    assert not report.signature_valid


def test_an_edited_locations_file_fails_the_block_hashes(tmp_path: Path) -> None:
    make_locations(tmp_path)
    path = tmp_path / "Locations.itdb"
    data = bytearray(path.read_bytes())
    data[2000] ^= 1
    path.write_bytes(bytes(data))
    report = sqlite_set.verify_locations(tmp_path, GUID)
    assert not report.blocks_match
    assert not report.ok


def test_a_missing_checksum_book_is_refused(tmp_path: Path) -> None:
    make_locations(tmp_path)
    (tmp_path / "Locations.itdb.cbk").unlink()
    with pytest.raises(FormatError, match="Locations"):
        sqlite_set.verify_locations(tmp_path, GUID)
