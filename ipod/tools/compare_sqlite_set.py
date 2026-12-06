# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate the SQLite set of a real device from its `iTunesCDB` and compare it with the real one.

usage: compare_sqlite_set.py <folder with iTunesCDB and `iTunes Library.itlp`> [--examples N]

The set the device already has is used as the template, then the set is rebuilt from the CDB into a
temporary folder and compared table by table: rows are matched on the key of the table and every
column is compared. The output says, per table, how many rows each side has and, per column, how
many matched rows differ, with a few examples. It prints titles and paths of the device: keep the
output local.
"""

import argparse
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ultimatetunes_ipod.itunes import container, entries, sqlite_set, sqlite_writer, tree

KEYS: dict[str, tuple[str, ...]] = {
    "item": ("pid",),
    "avformat_info": ("item_pid", "sub_id"),
    "album": ("pid",),
    "artist": ("pid",),
    "track_artist": ("pid",),
    "composer": ("pid",),
    "genre_map": ("id",),
    "container": ("pid",),
    "item_to_container": ("item_pid", "container_pid"),
    "track_size_calc": ("pid",),
    "db_info": ("pid",),
    "version_info": ("id",),
    "location_kind_map": ("id",),
    "category_map": ("id",),
    "store_info": ("item_pid",),
    "location": ("item_pid", "sub_id"),
    "base_location": ("id",),
    "item_stats": ("item_pid",),
    "container_ui": ("container_pid",),
    "rental_info": ("item_pid",),
    "chapter": ("item_pid",),
    "lyrics": ("item_pid",),
    "genius_config": ("id",),
    "genius_metadata": ("genius_id",),
    "genius_similarities": ("genius_id",),
}
ARTWORK_ID_OFFSET = 0x160
BIT_RATE_OFFSET = 0x30
SAMPLE_RATE_OFFSET = 0x3C


def read_extras(
    tree_bytes: bytes, tracks: tuple[entries.Track, ...]
) -> dict[int, sqlite_writer.TrackExtras]:
    """What `Track` does not keep, read from the raw `mhit` records."""
    found = next(d for d in tree.datasets(tree_bytes) if d.kind == entries.TRACKS_KIND)
    outer = tree.chunk_at(tree_bytes, found.offset)
    offset = found.offset + outer.header_len
    offset += int.from_bytes(tree_bytes[offset + 4 : offset + 8], "little")
    result: dict[int, sqlite_writer.TrackExtras] = {}

    def word(at: int) -> int:
        return int.from_bytes(tree_bytes[at : at + 4], "little")

    for track in tracks:
        chunk = tree.chunk_at(tree_bytes, offset)
        result[track.dbid] = sqlite_writer.TrackExtras(
            artwork_id=word(offset + ARTWORK_ID_OFFSET),
            sample_rate=word(offset + SAMPLE_RATE_OFFSET) >> 16,
            bit_rate=word(offset + BIT_RATE_OFFSET),
        )
        offset += chunk.total_len
    return result


def table_rows(path: Path, table: str) -> dict[tuple[Any, ...], dict[str, Any]]:
    connection = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        cursor = connection.execute(f'SELECT * FROM "{table}"')  # noqa: S608  # nosec B608
        names = [column[0] for column in cursor.description]
        keys = KEYS.get(table, (names[0],))
        rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    finally:
        connection.close()
    return {tuple(row[key] for key in keys): row for row in rows}


def table_names(path: Path) -> list[str]:
    connection = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        return [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            )
        ]
    finally:
        connection.close()


def schema(path: Path) -> tuple[dict[str, str | None], dict[str, int]]:
    connection = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        statements = dict(
            connection.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")
        )
        pragmas = {
            name: int(connection.execute(f"PRAGMA {name}").fetchone()[0])  # nosec B608
            for name in ("page_size", "auto_vacuum", "user_version")
        }
    finally:
        connection.close()
    return statements, pragmas


def compare_schema(real: Path, made: Path) -> None:
    (real_sql, real_pragmas), (made_sql, made_pragmas) = schema(real), schema(made)
    print(
        "  schema identical:",
        real_sql == made_sql,
        "| pragmas identical:",
        real_pragmas == made_pragmas,
        real_pragmas,
    )


def compare_table(real: Path, made: Path, table: str, examples: int) -> None:
    left, right = table_rows(real, table), table_rows(made, table)
    print(f"  {table}: real {len(left)} rows, generated {len(right)}")
    only_real, only_made = left.keys() - right.keys(), right.keys() - left.keys()
    if only_real or only_made:
        print(f"    keys only in real: {len(only_real)} {sorted(only_real, key=repr)[:2]}")
        print(f"    keys only in generated: {len(only_made)} {sorted(only_made, key=repr)[:2]}")
    common = sorted(left.keys() & right.keys(), key=repr)
    if not common:
        return
    for column in left[common[0]]:
        if column not in right[common[0]]:
            print(f"    column {column}: absent from the generated table")
            continue
        different = [k for k in common if left[k][column] != right[k][column]]
        if different:
            shown = ", ".join(
                f"{left[k][column]!r} != {right[k][column]!r}" for k in different[:examples]
            )
            print(f"    column {column}: {len(different)}/{len(common)} differ, e.g. {shown}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", type=Path)
    parser.add_argument("--examples", type=int, default=2)
    parser.add_argument("--offset", type=float, default=0.0, help="device clock offset, hours")
    parser.add_argument(
        "--articles", default=",".join(sqlite_writer.DEFAULT_ARTICLES), help="comma separated"
    )
    parser.add_argument("--no-extras", action="store_true", help="do not read the raw records")
    args = parser.parse_args()
    library = args.device / sqlite_set.SET_DIR
    body = container.body((args.device / "iTunesCDB").read_bytes())
    tracks, playlists = entries.read_tracks(body), entries.read_playlists(body)
    with tempfile.TemporaryDirectory(prefix="ut-compare-") as scratch:
        made = Path(scratch)
        sqlite_writer.generate_set(
            tracks,
            playlists,
            library,
            made,
            now=datetime.now(UTC),
            articles=tuple(args.articles.split(",")),
            extras={} if args.no_extras else read_extras(body, tracks),
            offset=timedelta(hours=args.offset),
        )
        report = sqlite_set.inspect_set(made)
        print("generated set healthy:", report.healthy)
        for name in sqlite_set.FILES:
            print(name)
            compare_schema(library / name, made / name)
            real_tables, made_tables = (
                set(table_names(library / name)),
                set(table_names(made / name)),
            )
            if real_tables != made_tables:
                print("  tables differ:", real_tables ^ made_tables)
            for table in sorted(real_tables & made_tables):
                compare_table(library / name, made / name, table, args.examples)
    return 0


if __name__ == "__main__":
    sys.exit(main())
