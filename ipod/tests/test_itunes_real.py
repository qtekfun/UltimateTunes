# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SQLite set and the artwork of real devices. Local and opt-in: nothing here may be committed.

Set `UT_IPOD_REAL_DIRS` to colon-separated folders, each holding the `Artwork`, `Device` and
`iTunes` folders of a device (the content of `iPod_Control`, or the folder that has it). The GUID
is read from `Device/SysInfo` and never printed.
"""

import os
from pathlib import Path

import pytest

from ultimatetunes_ipod.device import parse_sysinfo
from ultimatetunes_ipod.itunes import artwork, sqlite_set

DIRS = [Path(item) for item in os.environ.get("UT_IPOD_REAL_DIRS", "").split(":") if item]

pytestmark = pytest.mark.skipif(not DIRS, reason="UT_IPOD_REAL_DIRS is not set")


def control(root: Path) -> Path:
    return root / "iPod_Control" if (root / "iPod_Control").is_dir() else root


@pytest.mark.parametrize("root", DIRS, ids=lambda root: f"device-{DIRS.index(root)}")
def test_the_sqlite_set_is_sound_and_locations_is_signed(root: Path) -> None:
    base = control(root)
    library = base / "iTunes" / sqlite_set.SET_DIR
    report = sqlite_set.inspect_set(library)
    assert report.missing == ()
    for database in report.databases.values():
        assert database.quick_check == ("ok",), database.name
    sysinfo = base / "Device" / "SysInfo"
    if not sysinfo.is_file():
        pytest.skip("this copy has no Device/SysInfo, so there is no GUID to verify Locations")
    guid = parse_sysinfo(sysinfo.read_text(encoding="utf-8")).guid
    book = sqlite_set.verify_locations(library, guid)
    assert book.ok, book


@pytest.mark.parametrize("root", DIRS, ids=lambda root: f"device-{DIRS.index(root)}")
def test_every_artwork_reference_resolves(root: Path) -> None:
    folder = control(root) / "Artwork"
    report = artwork.read(folder)
    assert report.image_count > 0
    checks = artwork.check_files(report, folder)
    if not any(check.present for check in checks):
        pytest.skip("this copy has the ArtworkDB but not the .ithmb files")
    for check in checks:
        assert check.ok, f"F{check.format_id}_1.ithmb"
