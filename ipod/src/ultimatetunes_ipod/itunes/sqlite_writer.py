# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regenerate the SQLite set of `iTunes Library.itlp/` from the tracks and playlists of the CDB.

The `iTunesCDB` is the source of truth: the five databases are rebuilt from the `Track` and
`Playlist` records read out of it (`entries`), never merged with what the device had. The schema
is the vendor's data and is not part of this repository: it is read at run time from a
*template*, the set of the device itself (or of another device of the same model). From the
template come the page size, the auto-vacuum mode, the `user_version`, every `CREATE` statement
(tables, indexes, triggers, views) and the rows of the tables that hold no library data. Columns
the template does not have are skipped, columns the generator does not fill keep the default of
the schema, so a nano 6 and a nano 7 template both work.

`tools/compare_sqlite_set.py` regenerates the set of a real device from its CDB, with that same
set as template, and compares every column. On a nano 6 (1294 tracks, 573 albums, 379 artists)
and on a nano 7 (298 tracks) the schemas, page sizes and `user_version` come out identical, the
files pass `quick_check`, and the columns are as follows.

Copied from the template: `version_info`, `location_kind_map`, `base_location`, `genius_config`,
`category_map`, `db_info` (only `primary_container_pid` is replaced by the master playlist), and
for every container whose name the template knows, its smart rules and flags; `container_ui`
repeats the first row of the template.

Reproduced exactly (nano 6: every row; nano 7: see the notes):

- `item`: pid (the CDB database id as a signed 64-bit integer), title, artist, album, album
  artist, year, track number, `total_time_ms`, the genre, album, artist and track-artist ids,
  `artwork_status`, the physical order, the sort names and the `*_order` columns.
- `album`, `artist`, `track_artist`: the ids (allocated from 101 while the tracks are walked in
  order: album, then artist if new, then track artist if new; an album is a name plus an album
  artist, names compared case-sensitively), names, sort names, ranks, item and album counts,
  the first item of an album, the unknown album of an artist without album name.
- `genre_map`: ids (alphabetical), order and the artist, album and compilation counts.
- `location`: path below the music folder, extension code, kind, size and creation date.
- `item_stats`: played flag, play count, last played, rating.
- `item_to_container`, `container`, `container_ui`, `track_size_calc`.

Ranks. Every `*_order` is the rank, times 100 from 100, of the case-folded sort name among the
distinct ones. The sort name drops a leading article (`articles`, default English and Spanish,
the language of the device the rules were taken from; an opening `¿` or `¡` goes with it). The
album table is the exception on three counts, all measured: names that start with a digit follow
the others, the empty name comes last, and `album.name_order` ranks the name with English
articles only while `sort_order` (and `item.album_order`) use `articles`.

Dates. The CDB stores the wall clock of the device; the set stores seconds since 2001-01-01 UTC.
`offset` is how far the device clock is ahead of UTC. The device applies one offset to all dates
(its current one), not that of each date's season, so a fixed offset is taken.

Not reproducible from the CDB records, and what they are filled with:

- `item.date_modified`: the date added. `item.genius_id` and the Genius tables: 0 and empty
  (the genius ids are random on a device; with 0 nothing refers to a missing row).
- `avformat_info`: the audio analysis. Gapless data and fingerprints are 0, the channel count 0
  (as on the device). The sample rate and bit rate come from `TrackExtras` (read from the `mhit`
  by the caller; 44100 and an estimate from size and duration when absent); the sample count is
  the duration times the rate, a few thousand samples above the decoder's own.
- `item_stats` skip counts and dates: 0. Lyrics, chapters, `store_info`: empty. The tags `Track`
  does not carry (composer, comment, description, release date, disc and track counts, sort
  overrides): empty or 0. `item.chosen_by_auto_fill`: 0.
- A nano 7 written by another tool sorts a few names its own way (`Kid LAROI., The`; articles
  of other languages kept), has a half-written artist row for the last track it added, and has
  `store_info` rows; none of that can be derived and none of it matters to the device.
- Not verified on a device, no sample: audiobooks (every track is a song), videos, user
  playlists (`name_order` follows the categories, dates are `now`, parent 0) and tracks without
  a genre (genre id 0).

`Locations.itdb` is signed by `Locations.itdb.cbk`: `write_locations_book` makes that file.
"""

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import checksum_book
from ultimatetunes_ipod.itunes.entries import Playlist, Track
from ultimatetunes_ipod.itunes.sqlite_set import FILES, LOCATIONS, LOCATIONS_BOOK

ENGLISH_ARTICLES = ("a", "an", "the")
DEFAULT_ARTICLES = (*ENGLISH_ARTICLES, "el", "la", "los", "las", "un", "una")

_CORE_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)
_FIRST_PID = 101
_RANK_STEP = 100
_FILE_LOCATION_TYPE = 0x46494C45  # the four characters "FILE"
_AUDIO_FORMATS = {"MP3": 301, "M4A": 502}
_KIND_NAMES = {"MP3": "MPEG audio file", "M4A": "AAC audio file", "M4P": "Purchased AAC audio file"}
_MUSIC_PREFIX = ":iPod_Control:Music:"
_CATEGORY_DATASET = 5
_OPENING_MARKS = "¿¡"

# Tables whose rows are the device's own and are copied as they are.
_FIXED = (
    ("Library.itdb", "version_info"),
    ("Library.itdb", "location_kind_map"),
    ("Library.itdb", "category_map"),
    ("Locations.itdb", "base_location"),
    ("Genius.itdb", "genius_config"),
)
# Tables read from the template only to serve as a model for the rows made here.
_MODELS = ("container", "db_info", "container_ui")

Row = dict[str, Any]


@dataclass(frozen=True)
class TrackExtras:
    """What the CDB record of a track holds and `Track` does not carry (all optional).

    `artwork_id` is the artwork id of the `mhit`, `sample_rate` its sample rate in hertz and
    `bit_rate` its bit rate in kilobits per second (0: estimate it from size and duration).
    """

    artwork_id: int = 0
    sample_rate: int = 44100
    bit_rate: int = 0


@dataclass(frozen=True)
class TemplateDatabase:
    """What is read from one file of the template set."""

    page_size: int
    auto_vacuum: int
    user_version: int
    schema: tuple[tuple[str, str], ...]  # (type, sql) in creation order
    tables: frozenset[str]
    rows: dict[str, tuple[Row, ...]]  # fixed tables and models


@dataclass(frozen=True)
class Template:
    """The schema and the fixed rows of a device's set."""

    databases: dict[str, TemplateDatabase]

    def rows(self, database: str, table: str) -> tuple[Row, ...]:
        return self.databases[database].rows.get(table, ())


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table_rows(connection: sqlite3.Connection, table: str) -> tuple[Row, ...]:
    # The table name comes from sqlite_master and is quoted; it cannot be a bound parameter.
    query = f"SELECT * FROM {_quote_identifier(table)}"  # noqa: S608  # nosec B608 - quoted
    cursor = connection.execute(query)
    names = [column[0] for column in cursor.description]
    return tuple(dict(zip(names, row, strict=True)) for row in cursor.fetchall())


def _pragma(connection: sqlite3.Connection, name: str) -> int:
    # `name` is one of three constants, never input.
    return int(connection.execute(f"PRAGMA {name}").fetchone()[0])  # nosec B608


def _read_database(path: Path, wanted: frozenset[str]) -> TemplateDatabase:
    uri = f"file:{quote(str(path.resolve()))}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    try:
        master = connection.execute(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL ORDER BY rowid"
        ).fetchall()
        tables = frozenset(name for kind, name, _ in master if kind == "table")
        return TemplateDatabase(
            page_size=_pragma(connection, "page_size"),
            auto_vacuum=_pragma(connection, "auto_vacuum"),
            user_version=_pragma(connection, "user_version"),
            schema=tuple((kind, sql) for kind, _, sql in master),
            tables=tables,
            rows={name: _table_rows(connection, name) for name in sorted(tables & wanted)},
        )
    except sqlite3.DatabaseError as error:
        message = f"{path.name}: not a readable SQLite database ({error})"
        raise FormatError(message) from error
    finally:
        connection.close()


def read_template(template_dir: Path) -> Template:
    """Read the schema and the fixed rows from the `.itlp` folder of a real device."""
    databases: dict[str, TemplateDatabase] = {}
    for name in FILES:
        path = template_dir / name
        if not path.is_file():
            message = f"the template has no {name}"
            raise FormatError(message)
        wanted = {table for database, table in _FIXED if database == name} | set(_MODELS)
        databases[name] = _read_database(path, frozenset(wanted))
    return Template(databases)


def _signed(value: int) -> int:
    """A 64-bit identifier as SQLite stores it (signed)."""
    return value - (1 << 64) if value >= 1 << 63 else value


def _core_time(moment: datetime | None, offset: timedelta) -> int:
    """Seconds since 2001-01-01 UTC of a CDB time, which is the wall clock of the device."""
    if moment is None:
        return 0
    return int((moment - _CORE_EPOCH - offset).total_seconds())


def _sort_name(name: str, articles: Sequence[str]) -> str:
    """The name without its leading article (`The Wall` sorts as `Wall`).

    A Spanish question or exclamation mark in front of the article goes too (`¿La Calle?`).
    """
    bare = name[1:] if name[:1] in _OPENING_MARKS else name
    head, separator, rest = bare.partition(" ")
    if separator and rest and head.casefold() in articles:
        return rest
    return name


def _ranks(names: Iterable[str], *, album: bool = False) -> dict[str, int]:
    """Rank of every case-folded name among the distinct ones, in steps of 100 from 100.

    For albums the names that start with a digit follow the others and the empty name is last.
    """

    def key(folded: str) -> tuple[int, str]:
        if not album:
            return (0, folded)
        return (2 if not folded else int(folded[0].isdigit()), folded)

    keys = sorted({key(name.casefold()) for name in names})
    return {folded: (index + 1) * _RANK_STEP for index, (_, folded) in enumerate(keys)}


@dataclass
class _Group:
    """An album, an artist or a track artist, with the tracks (indexes) it holds."""

    pid: int
    name: str
    sort_name: str
    members: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class _Groups:
    """The groups of every track, in the order the ids were allocated."""

    albums: tuple[_Group, ...]
    artists: tuple[_Group, ...]
    track_artists: tuple[_Group, ...]
    album_of: tuple[_Group, ...]
    artist_of: tuple[_Group, ...]
    track_artist_of: tuple[_Group, ...]


@dataclass(frozen=True)
class _Names:
    """The sort names of every track and the ranks derived from them."""

    title: tuple[str, ...]
    artist: tuple[str, ...]
    album: tuple[str, ...]
    album_artist: tuple[str, ...]
    title_rank: dict[str, int]
    artist_rank: dict[str, int]
    album_rank: dict[str, int]
    album_name_rank: dict[str, int]


def _names(
    tracks: Sequence[Track], album_artists: Sequence[str], articles: Sequence[str]
) -> _Names:
    title = tuple(_sort_name(track.title, articles) for track in tracks)
    artist = tuple(_sort_name(track.artist, articles) for track in tracks)
    album = tuple(_sort_name(track.album, articles) for track in tracks)
    album_artist = tuple(_sort_name(name, articles) for name in album_artists)
    return _Names(
        title=title,
        artist=artist,
        album=album,
        album_artist=album_artist,
        title_rank=_ranks(title),
        artist_rank=_ranks((*artist, *album_artist)),
        album_rank=_ranks(album, album=True),
        album_name_rank=_ranks((_sort_name(t.album, ENGLISH_ARTICLES) for t in tracks), album=True),
    )


def _groups(tracks: Sequence[Track], album_artists: Sequence[str], names: _Names) -> _Groups:
    next_pid = _FIRST_PID
    albums: dict[tuple[str, str], _Group] = {}
    artists: dict[str, _Group] = {}
    track_artists: dict[str, _Group] = {}
    album_of: list[_Group] = []
    artist_of: list[_Group] = []
    track_artist_of: list[_Group] = []
    for index, track in enumerate(tracks):
        album_artist = album_artists[index]
        if (track.album, album_artist) not in albums:
            albums[track.album, album_artist] = _Group(next_pid, track.album, names.album[index])
            next_pid += 1
        if album_artist not in artists:
            artists[album_artist] = _Group(next_pid, album_artist, names.album_artist[index])
            next_pid += 1
        if track.artist not in track_artists:
            track_artists[track.artist] = _Group(next_pid, track.artist, names.artist[index])
            next_pid += 1
        chosen = (
            albums[track.album, album_artist],
            artists[album_artist],
            track_artists[track.artist],
        )
        for group in chosen:
            group.members.append(index)
        album_of.append(chosen[0])
        artist_of.append(chosen[1])
        track_artist_of.append(chosen[2])
    return _Groups(
        tuple(albums.values()),
        tuple(artists.values()),
        tuple(track_artists.values()),
        tuple(album_of),
        tuple(artist_of),
        tuple(track_artist_of),
    )


def _relative_path(location: str) -> str:
    """`F45/SJGQ.mp3` from `:iPod_Control:Music:F45:SJGQ.mp3`."""
    return location.removeprefix(_MUSIC_PREFIX).replace(":", "/")


def _extension_code(path: str) -> int:
    """The extension as four characters (`MP3 `) read as one big-endian number."""
    suffix = path.rpartition(".")[2].upper()[:4].ljust(4)
    return int.from_bytes(suffix.encode("ascii", "replace"), "big")


@dataclass(frozen=True)
class _Settings:
    now: datetime
    offset: timedelta
    articles: Sequence[str]
    extras: Mapping[int, TrackExtras]


def _item_rows(
    tracks: Sequence[Track],
    groups: _Groups,
    names: _Names,
    genre_ids: Mapping[str, int],
    settings: _Settings,
) -> Iterable[Row]:
    for index, track in enumerate(tracks):
        album_artist_rank = names.artist_rank[names.album_artist[index].casefold()]
        genre_id = genre_ids.get(track.genre, 0)
        yield {
            "pid": _signed(track.dbid),
            "media_kind": 1,
            "is_song": 1,
            "date_modified": _core_time(track.date_added, settings.offset),
            "year": track.year,
            "is_compilation": 0,
            "chosen_by_auto_fill": 0,
            "artwork_status": 1 if track.has_artwork else 0,
            "artwork_cache_id": settings.extras.get(track.dbid, TrackExtras()).artwork_id,
            "total_time_ms": float(track.duration_ms),
            "track_number": track.track_number,
            "relative_volume": 0,
            "genre_id": genre_id,
            "album_pid": groups.album_of[index].pid,
            "artist_pid": groups.artist_of[index].pid,
            "title": track.title,
            "artist": track.artist,
            "album": track.album,
            "album_artist": track.album_artist,
            "composer": "",
            "sort_title": names.title[index],
            "sort_artist": names.artist[index],
            "sort_album": names.album[index] or None,
            "sort_album_artist": names.album_artist[index],
            "title_order": names.title_rank[names.title[index].casefold()],
            "artist_order": names.artist_rank[names.artist[index].casefold()],
            "album_order": names.album_rank[names.album[index].casefold()],
            "genre_order": genre_id * _RANK_STEP,
            "composer_order": _RANK_STEP,
            "album_artist_order": album_artist_rank,
            "album_by_artist_order": album_artist_rank,
            "series_name_order": _RANK_STEP,
            "track_artist_pid": groups.track_artist_of[index].pid,
            "physical_order": index,
        }


def _track_rows(
    tracks: Sequence[Track], template: Template, settings: _Settings
) -> dict[str, list[Row]]:
    """The per-track rows of `location`, `item_stats` and `avformat_info`."""
    rows: dict[str, list[Row]] = defaultdict(list)
    kinds = {row["kind"]: row["id"] for row in template.rows("Library.itdb", "location_kind_map")}
    for track in tracks:
        pid = _signed(track.dbid)
        extra = settings.extras.get(track.dbid, TrackExtras())
        path = _relative_path(track.location)
        rows["location"].append(
            {
                "item_pid": pid,
                "sub_id": 0,
                "base_location_id": 1,
                "location_type": _FILE_LOCATION_TYPE,
                "location": path,
                "extension": _extension_code(path),
                "kind_id": kinds.get(_KIND_NAMES.get(track.file_type, ""), 0),
                "date_created": _core_time(track.date_added, settings.offset),
                "file_size": track.size,
            }
        )
        rows["item_stats"].append(
            {
                "item_pid": pid,
                "has_been_played": 1 if track.play_count else 0,
                "date_played": _core_time(track.last_played, settings.offset),
                "play_count_user": track.play_count,
                "play_count_recent": track.play_count,
                "bookmark_time_ms": 0.0,
                "bookmark_time_ms_common": 0.0,
                "user_rating": track.rating,
                "play_count_user_original": track.play_count,
            }
        )
        estimate = track.size * 8 // track.duration_ms if track.duration_ms else 0
        rows["avformat_info"].append(
            {
                "item_pid": pid,
                "sub_id": 0,
                "audio_format": _AUDIO_FORMATS.get(track.file_type, 0),
                "bit_rate": extra.bit_rate or estimate,
                "channels": 0,
                "sample_rate": float(extra.sample_rate),
                "duration": track.duration_ms * extra.sample_rate // 1000,
                "gapless_heuristic_info": 0,
                "gapless_encoding_delay": 0,
                "gapless_encoding_drain": 0,
                "gapless_last_frame_resynch": 0,
                "analysis_inhibit_flags": 0,
                "audio_fingerprint": 0,
                "volume_normalization_energy": 0,
            }
        )
    return rows


def _album_rows(
    tracks: Sequence[Track], groups: _Groups, names: _Names, pids: Sequence[int]
) -> Iterable[Row]:
    for group in groups.albums:
        first = group.members[0]
        yield {
            "pid": group.pid,
            "kind": 2,
            "artwork_status": 1 if any(tracks[i].has_artwork for i in group.members) else 0,
            "artwork_item_pid": pids[first],
            "artist_pid": groups.artist_of[first].pid,
            "user_rating": 0,
            "name": group.name or None,
            "name_order": names.album_name_rank[
                _sort_name(group.name, ENGLISH_ARTICLES).casefold()
            ],
            "all_compilations": 0,
            "season_number": 0,
            "is_unknown": 0 if group.name else 1,
            "has_songs": 1,
            "has_music_videos": 0,
            "sort_order": names.album_rank[group.sort_name.casefold()],
            "artist_order": names.artist_rank[names.album_artist[first].casefold()],
            "has_any_compilations": 0,
            "sort_name": group.sort_name or None,
            "artist_count_calc": 1,
            "has_movies": 0,
            "item_count": len(group.members),
            "min_volume_normalization_energy": 0,
        }


def _artist_rows(groups: _Groups, names: _Names) -> Iterable[Row]:
    for group in groups.artists:
        yield {
            "pid": group.pid,
            "kind": 2,
            "artwork_status": 1,
            "artwork_album_pid": groups.album_of[group.members[0]].pid,
            "name": group.name,
            "name_order": names.artist_rank[group.sort_name.casefold()],
            "sort_name": group.sort_name,
            "is_unknown": 0,
            "has_songs": 1,
            "has_music_videos": 0,
            "has_non_compilation_tracks": 1,
            "album_count": len({groups.album_of[i].pid for i in group.members}),
        }


def _track_artist_rows(groups: _Groups, names: _Names) -> Iterable[Row]:
    for group in groups.track_artists:
        yield {
            "pid": group.pid,
            "name": group.name,
            "name_order": names.artist_rank[group.sort_name.casefold()],
            "sort_name": group.sort_name,
            "has_songs": 1,
            "has_music_videos": 0,
            "has_non_compilation_tracks": 1,
            "is_unknown": 0,
            "album_count": len({groups.album_of[i].pid for i in group.members}),
        }


def _genre_rows(
    tracks: Sequence[Track], groups: _Groups, genre_ids: Mapping[str, int]
) -> Iterable[Row]:
    for genre, genre_id in genre_ids.items():
        members = [i for i, track in enumerate(tracks) if track.genre == genre]
        yield {
            "id": genre_id,
            "genre": genre,
            "genre_order": genre_id,
            "is_unknown": 0,
            "has_music": 1,
            "artist_count_calc": len({groups.track_artist_of[i].pid for i in members}),
            "album_count_calc": len({groups.album_of[i].pid for i in members}),
            "compilation_count_calc": 0,
            "album_artist_count_calc": len({groups.artist_of[i].pid for i in members}),
        }


def _container_rows(
    playlists: Sequence[Playlist],
    template: Template,
    track_index: Mapping[int, int],
    pids: Sequence[int],
    settings: _Settings,
) -> dict[str, list[Row]]:
    """`container`, `container_ui`, `item_to_container` and `db_info`."""
    master = next((playlist for playlist in playlists if playlist.is_master), None)
    if master is None:
        message = "the library has no master playlist"
        raise FormatError(message)
    models = template.rows("Library.itdb", "container")
    by_name = {row["name"]: row for row in models}
    hidden = next((row for row in models if row.get("is_hidden")), {})
    ui_model = next(iter(template.rows("Dynamic.itdb", "container_ui")), {})
    created = _core_time(settings.now, timedelta(0))
    rows: dict[str, list[Row]] = defaultdict(list)
    seen: set[int] = set()
    position = 1
    for playlist in playlists:
        if playlist.persistent_id in seen:  # a nano 7 lists the master in two datasets
            continue
        seen.add(playlist.persistent_id)
        pid = _signed(playlist.persistent_id)
        if playlist.is_master:
            order, base = _RANK_STEP, by_name.get(playlist.name, hidden)
        else:
            position += 1
            order, base = position * _RANK_STEP, by_name.get(playlist.name, {})
        rows["container"].append(
            {
                "distinguished_kind": 0,
                "date_created": created,
                "date_modified": created,
                "parent_pid": 0,
                "media_kinds": 1,
                "is_hidden": 0,
                **base,
                "pid": pid,
                "name": playlist.name,
                "name_order": order,
            }
        )
        rows["container_ui"].append({**ui_model, "container_pid": pid})
        if playlist.dataset_kind == _CATEGORY_DATASET:
            continue
        for place, track_id in enumerate(playlist.track_ids):
            if track_id not in track_index:
                message = f"the playlist {playlist.name!r} lists the unknown track id {track_id}"
                raise FormatError(message)
            rows["item_to_container"].append(
                {
                    "item_pid": pids[track_index[track_id]],
                    "container_pid": pid,
                    "physical_order": place,
                }
            )
    rows["db_info"] = [
        {**row, "primary_container_pid": _signed(master.persistent_id)}
        for row in template.rows("Library.itdb", "db_info")
    ]
    return rows


def _build(
    tracks: Sequence[Track],
    playlists: Sequence[Playlist],
    template: Template,
    settings: _Settings,
) -> dict[str, list[Row]]:
    pids = [_signed(track.dbid) for track in tracks]
    album_artists = [track.album_artist or track.artist for track in tracks]
    names = _names(tracks, album_artists, settings.articles)
    groups = _groups(tracks, album_artists, names)
    genres = sorted({track.genre for track in tracks if track.genre}, key=str.casefold)
    genre_ids = {genre: index + 1 for index, genre in enumerate(genres)}
    track_index = {track.track_id: index for index, track in enumerate(tracks)}

    rows = _track_rows(tracks, template, settings)
    rows["item"] = list(_item_rows(tracks, groups, names, genre_ids, settings))
    rows["album"] = list(_album_rows(tracks, groups, names, pids))
    rows["artist"] = list(_artist_rows(groups, names))
    rows["track_artist"] = list(_track_artist_rows(groups, names))
    rows["genre_map"] = list(_genre_rows(tracks, groups, genre_ids))
    rows["track_size_calc"] = [
        {"pid": 1, "kind": "audio", "size": sum(track.size for track in tracks)},
        {"pid": 2, "kind": "video", "size": 0},
        {"pid": 3, "kind": "music_video", "size": 0},
    ]
    rows.update(_container_rows(playlists, template, track_index, pids, settings))
    for database, table in _FIXED:
        rows[table] = list(template.rows(database, table))
    return rows


def _insert(connection: sqlite3.Connection, table: str, rows: Iterable[Row]) -> None:
    quoted = _quote_identifier(table)
    columns = [row[1] for row in connection.execute(f"PRAGMA table_info({quoted})")]  # nosec B608
    for row in rows:
        used = [column for column in columns if column in row]
        listed = ", ".join(_quote_identifier(name) for name in used)
        marks = ", ".join("?" for _ in used)
        # Table and column names come from the template schema and are quoted.
        statement = f"INSERT INTO {quoted} ({listed}) VALUES ({marks})"  # noqa: S608  # nosec B608
        connection.execute(statement, [row[name] for name in used])


def _write_database(path: Path, spec: TemplateDatabase, rows: Mapping[str, list[Row]]) -> None:
    path.unlink(missing_ok=True)
    connection = sqlite3.connect(path)
    try:
        # Both pragmas only take effect before the first table exists; the values are integers.
        connection.execute(f"PRAGMA page_size = {spec.page_size}")  # nosec B608
        connection.execute(f"PRAGMA auto_vacuum = {spec.auto_vacuum}")  # nosec B608
        for kind, sql in spec.schema:
            if kind == "table":
                connection.execute(sql)
        for table in sorted(spec.tables):
            _insert(connection, table, rows.get(table, ()))
        # Indexes, views and triggers last: the rows above must not fire a trigger.
        for kind, sql in spec.schema:
            if kind != "table":
                connection.execute(sql)
        connection.execute(f"PRAGMA user_version = {spec.user_version}")  # nosec B608
        connection.commit()
    finally:
        connection.close()


def generate_set(  # noqa: PLR0913
    tracks: Sequence[Track],
    playlists: Sequence[Playlist],
    template_dir: Path,
    out_dir: Path,
    *,
    now: datetime,
    offset: timedelta = timedelta(0),
    articles: Sequence[str] = DEFAULT_ARTICLES,
    extras: Mapping[int, TrackExtras] | None = None,
) -> None:
    """Write the five databases of the set into `out_dir`.

    `template_dir` is the `.itlp` folder of a real device (it is only read). `now` dates the
    containers made here, `offset` is the device clock's distance from UTC, `articles` the leading
    words dropped from sort names and `extras` what the `mhit` records hold beyond `Track`
    (keyed by database id). Raises `FormatError` when the template is incomplete or damaged or
    the playlists do not fit the tracks.
    """
    template = read_template(template_dir)
    rows = _build(tracks, playlists, template, _Settings(now, offset, articles, extras or {}))
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        _write_database(out_dir / name, template.databases[name], rows)


def write_locations_book(library_dir: Path, guid: bytes, random: bytes) -> None:
    """Sign `Locations.itdb` of `library_dir`: write `Locations.itdb.cbk` next to it.

    `random` is the 23 bytes the signature carries, chosen by the caller (a source of
    randomness injected from outside keeps the writer testable).
    """
    locations = (library_dir / LOCATIONS).read_bytes()
    (library_dir / LOCATIONS_BOOK).write_bytes(checksum_book.build(locations, guid, random))
