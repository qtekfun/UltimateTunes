# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recognise a mounted iPod nano 6 or 7, or refuse it with a reason.

Nothing here writes. A volume is accepted only when every check passes: a readable `SysInfo`
that names a nano 6 or 7, the expected layout, a SQLite set that is whole, sound and of a schema
version seen on that model, and an `iTunesCDB` that carries a signature this package can verify
for the device (the vendor's, or the older scheme-4 one that is still readable).

The schema versions below come from real devices (docs/spikes/T53.md); a new firmware that changes
them is refused until someone checks it on hardware and adds it.
"""

import re
import sqlite3
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from urllib.parse import quote

from ultimatetunes_ipod.device import parse_sysinfo
from ultimatetunes_ipod.errors import FormatError
from ultimatetunes_ipod.itunes import container, sqlite_set
from ultimatetunes_ipod.itunes.container import SignatureStatus
from ultimatetunes_ipod.safety import layout
from ultimatetunes_ipod.safety.errors import Unsupported

_GENERATION = re.compile(r"^\s*(\d+)(?:st|nd|rd|th)\b", re.IGNORECASE)
_ACCEPTED = (SignatureStatus.VALID, SignatureStatus.LEGACY_SCHEME_4)


class Model(Enum):
    NANO_6 = 6
    NANO_7 = 7


# (major, minor) of the single row of `version_info` in Library.itdb, per model.
SCHEMAS: dict[Model, frozenset[tuple[int, int]]] = {
    Model.NANO_6: frozenset({(1, 115)}),
    Model.NANO_7: frozenset({(1, 111)}),
}


@dataclass(frozen=True)
class DeviceInfo:
    """What was learned about the device. The GUID (its serial) is kept out of `repr` and `str`."""

    model: Model
    model_number: str
    capacity: str
    schema: tuple[int, int]
    signature: SignatureStatus
    guid: bytes = field(repr=False)

    def __repr__(self) -> str:
        return (
            f"DeviceInfo(model={self.model.name}, model_number={self.model_number!r}, "
            f"capacity={self.capacity!r}, schema={self.schema}, "
            f"signature={self.signature.value}, guid=<hidden>)"
        )

    __str__ = __repr__


def _read_schema(path: Path) -> tuple[int, int]:
    uri = f"file:{quote(str(path.resolve()))}?mode=ro&immutable=1"
    try:
        connection = sqlite3.connect(uri, uri=True)
        try:
            rows = connection.execute("SELECT major, minor FROM version_info").fetchall()
        finally:
            connection.close()
    except sqlite3.Error as error:
        message = f"Library.itdb has no readable version_info ({error})"
        raise Unsupported(message) from error
    if len(rows) != 1:
        message = f"Library.itdb version_info has {len(rows)} rows, expected 1"
        raise Unsupported(message)
    return int(rows[0][0]), int(rows[0][1])


def identify(volume_root: Path) -> DeviceInfo:
    """Check that `volume_root` is an iPod nano 6 or 7 this package may write to.

    Raises `Unsupported` with the reason otherwise.
    """
    try:
        text = (volume_root / layout.SYSINFO).read_text(encoding="utf-8", errors="replace")
        sysinfo = parse_sysinfo(text)
    except (OSError, FormatError) as error:
        message = f"no usable Device/SysInfo ({error})"
        raise Unsupported(message) from error
    generation = _GENERATION.match(sysinfo.generation)
    number = int(generation.group(1)) if generation else 0
    if "nano" not in sysinfo.family.lower() or number not in {m.value for m in Model}:
        message = f"not a nano 6 or 7 ({sysinfo.family!r}, {sysinfo.generation!r})"
        raise Unsupported(message)
    model = Model(number)

    library = volume_root / layout.LIBRARY_DIR
    cdb_path = volume_root / layout.ITUNES_CDB
    if not library.is_dir() or not cdb_path.is_file():
        message = "the iTunes folder lacks the library set or iTunesCDB"
        raise Unsupported(message)
    try:
        report = sqlite_set.inspect_set(library)
    except FormatError as error:
        message = f"the SQLite set is unreadable ({error})"
        raise Unsupported(message) from error
    if not report.healthy:
        bad = [name for name, db in report.databases.items() if not db.healthy]
        message = f"the SQLite set is incomplete or damaged (missing {report.missing}, bad {bad})"
        raise Unsupported(message)
    schema = _read_schema(library / "Library.itdb")
    if schema not in SCHEMAS[model]:
        message = f"unknown library schema {schema} for {model.name}"
        raise Unsupported(message)

    try:
        signature = container.check_signature(cdb_path.read_bytes(), sysinfo.guid)
    except (OSError, FormatError) as error:
        message = f"iTunesCDB cannot be read ({error})"
        raise Unsupported(message) from error
    if signature not in _ACCEPTED:
        message = f"iTunesCDB signature is {signature.value}"
        raise Unsupported(message)
    return DeviceInfo(
        model=model,
        model_number=sysinfo.model_number,
        capacity=sysinfo.capacity,
        schema=schema,
        signature=signature,
        guid=sysinfo.guid,
    )
