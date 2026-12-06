# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A synthetic iPod volume for the safety tests: made-up SysInfo, tiny databases, no real bytes."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from ultimatetunes_ipod.itunes import container, sqlite_set

GUID = bytes.fromhex("0123456789abcdef")  # made up
GUID_TEXT = "0123456789abcdef"
RANDOM = bytes(range(23))
TREE = b"mhsd" + bytes(200)
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

SCHEMA = {6: (1, 115), 7: (1, 111)}

SYSINFO = (
    "ModelNumStr: xA000\n"
    "pszSerialNumber: MADEUP0000\n"
    "FirewireGuid: 0x{guid}\n"
    "ModelFamily: {family}\n"
    "Generation: {generation}\n"
    "Capacity: 8GB\n"
)


def clock() -> datetime:
    return NOW


def template() -> bytes:
    header = bytearray(container.HEADER_LEN)
    header[:4] = b"mhbd"
    header[4:8] = container.HEADER_LEN.to_bytes(4, "little")
    header[0x10:0x14] = (0x73).to_bytes(4, "little")
    header[0x18:0x20] = b"\x07" * 8
    return bytes(header)


def sealed(tree: bytes = TREE) -> bytes:
    return container.seal(template(), tree, GUID, RANDOM)


def make_sqlite(path: Path, *, version: tuple[int, int] | None, marker: int = 0) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE item (pid INTEGER)")
    connection.execute("INSERT INTO item VALUES (?)", (marker,))
    if version is not None:
        connection.execute("CREATE TABLE version_info (id INTEGER, major INTEGER, minor INTEGER)")
        connection.execute("INSERT INTO version_info VALUES (1, ?, ?)", version)
    connection.commit()
    connection.close()


def make_volume(
    root: Path,
    *,
    generation: int = 6,
    family: str = "iPod Nano",
    cdb: bytes | None = None,
) -> Path:
    """A volume with everything a sync touches, plus files it must leave alone."""
    control = root / "iPod_Control"
    for folder in ("Device", "iTunes/iTunes Library.itlp", "Artwork", "Music/F00"):
        (control / folder).mkdir(parents=True, exist_ok=True)
    text = SYSINFO.format(guid=GUID_TEXT, family=family, generation=f"{generation}th Gen")
    (control / "Device/SysInfo").write_text(text, encoding="utf-8")
    (control / "Device/Preferences").write_bytes(b"prefs")
    library = control / "iTunes/iTunes Library.itlp"
    for index, name in enumerate(sqlite_set.FILES):
        make_sqlite(
            library / name,
            version=SCHEMA[generation] if name == "Library.itdb" else None,
            marker=index,
        )
    (library / sqlite_set.LOCATIONS_BOOK).write_bytes(b"old-cbk")
    (control / "iTunes/iTunesCDB").write_bytes(sealed() if cdb is None else cdb)
    (control / "iTunes/iTunesDB").write_bytes(b"old-itunesdb")
    (control / "iTunes/Play Counts").write_bytes(b"old-counts")
    (control / "iTunes/iTunesControl").write_bytes(b"control")
    (control / "Artwork/ArtworkDB").write_bytes(b"old-artworkdb")
    (control / "Artwork/F1073_1.ithmb").write_bytes(b"old-image-a")
    (control / "Music/F00/OLDONE.m4a").write_bytes(b"old-song")
    return root


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
