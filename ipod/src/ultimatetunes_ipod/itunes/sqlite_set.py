# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only inspection of the SQLite set in `iTunes Library.itlp/`.

The nano 6 and 7 keep their library twice: the `iTunesCDB` tree and five SQLite files
(`Library.itdb`, `Locations.itdb`, `Dynamic.itdb`, `Extras.itdb`, `Genius.itdb`). Nothing here
writes: every file is opened with `mode=ro&immutable=1`, so no journal or lock file is created on
the device. `Locations.itdb` is signed by `Locations.itdb.cbk` (`checksum_book`).
"""

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import checksum_book
from ultimatetunes_ipod.itunes.checksum_book import BookReport

SET_DIR = "iTunes Library.itlp"
FILES = ("Library.itdb", "Locations.itdb", "Dynamic.itdb", "Extras.itdb", "Genius.itdb")
LOCATIONS = "Locations.itdb"
LOCATIONS_BOOK = "Locations.itdb.cbk"


@dataclass(frozen=True)
class DatabaseReport:
    """What one file of the set holds."""

    name: str
    user_version: int
    schema_version: int
    tables: dict[str, int]  # table name -> row count
    quick_check: tuple[str, ...]  # what `PRAGMA quick_check` said; ("ok",) when sound

    @property
    def healthy(self) -> bool:
        return self.quick_check == ("ok",)

    def rows(self, *names: str) -> int:
        """Row count of the first of `names` that exists in the file, or 0."""
        for name in names:
            if name in self.tables:
                return self.tables[name]
        return 0


@dataclass(frozen=True)
class SetReport:
    databases: dict[str, DatabaseReport]  # only the files that exist

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(name for name in FILES if name not in self.databases)

    @property
    def healthy(self) -> bool:
        return not self.missing and all(db.healthy for db in self.databases.values())


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _count_rows(connection: sqlite3.Connection, table: str) -> int:
    # A table name cannot be a bound parameter; it comes from sqlite_master and is quoted.
    query = f"SELECT COUNT(*) FROM {_quote_identifier(table)}"  # noqa: S608  # nosec B608 - quoted, see above
    return int(connection.execute(query).fetchone()[0])


def inspect_database(path: Path) -> DatabaseReport:
    """Open one file read-only and report its versions, row counts and integrity.

    Raises `FormatError` when the file is not a SQLite database.
    """
    uri = f"file:{quote(str(path.resolve()))}?mode=ro&immutable=1"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as error:
        message = f"{path.name}: cannot be opened ({error})"
        raise FormatError(message) from error
    try:
        user_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        schema_version = int(connection.execute("PRAGMA schema_version").fetchone()[0])
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            )
        ]
        tables = {name: _count_rows(connection, name) for name in names}
        quick_check = tuple(str(row[0]) for row in connection.execute("PRAGMA quick_check"))
    except sqlite3.DatabaseError as error:
        message = f"{path.name}: not a readable SQLite database ({error})"
        raise FormatError(message) from error
    finally:
        connection.close()
    return DatabaseReport(path.name, user_version, schema_version, tables, quick_check)


def inspect_set(library_dir: Path) -> SetReport:
    """Inspect every file of the set that exists in `library_dir` (the `.itlp` folder)."""
    databases = {
        name: inspect_database(library_dir / name)
        for name in FILES
        if (library_dir / name).is_file()
    }
    return SetReport(databases)


def verify_locations(library_dir: Path, guid: bytes) -> BookReport:
    """Check `Locations.itdb` against its checksum book for the device `guid`."""
    try:
        locations = (library_dir / LOCATIONS).read_bytes()
        book = (library_dir / LOCATIONS_BOOK).read_bytes()
    except OSError as error:
        message = f"cannot read the Locations files ({error.strerror})"
        raise FormatError(message) from error
    return checksum_book.check(book, locations, guid)
