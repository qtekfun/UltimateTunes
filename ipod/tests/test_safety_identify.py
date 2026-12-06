# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""identify(): what is accepted and every reason it refuses, on synthetic volumes."""

import sqlite3
from pathlib import Path

import pytest

from tests.safety_volume import GUID, GUID_TEXT, make_sqlite, make_volume, sealed, template
from ultimatetunes_ipod import hashab
from ultimatetunes_ipod.itunes import container
from ultimatetunes_ipod.itunes.container import SignatureStatus
from ultimatetunes_ipod.safety import Model, Unsupported, identify

CDB = "iPod_Control/iTunes/iTunesCDB"
SET = "iPod_Control/iTunes/iTunes Library.itlp"
SIG = slice(0xAB, 0xAB + hashab.SIGNATURE_SIZE)


def refusal(root: Path) -> str:
    with pytest.raises(Unsupported) as caught:
        identify(root)
    return caught.value.reason


@pytest.mark.parametrize(("generation", "model"), [(6, Model.NANO_6), (7, Model.NANO_7)])
def test_a_nano_6_or_7_is_accepted(tmp_path: Path, generation: int, model: Model) -> None:
    info = identify(make_volume(tmp_path, generation=generation))
    assert info.model is model
    assert info.schema == ((1, 115) if generation == 6 else (1, 111))
    assert info.signature is SignatureStatus.VALID
    assert info.guid == GUID


def test_the_guid_never_shows_in_repr_str_or_format(tmp_path: Path) -> None:
    info = identify(make_volume(tmp_path))
    for text in (repr(info), str(info), f"{info}", f"{info!r}"):
        assert GUID_TEXT not in text
        assert "guid=<hidden>" in text


def test_a_file_signed_the_legacy_way_is_accepted(tmp_path: Path) -> None:
    data = bytearray(sealed())
    random = hashab.recover_random(bytes(data[SIG]))
    data[SIG] = bytes(hashab.SIGNATURE_SIZE)
    data[SIG] = hashab.calc_hashab(container._digest(bytes(data), 4), GUID, random)
    assert container.check_signature(bytes(data), GUID) is SignatureStatus.LEGACY_SCHEME_4
    info = identify(make_volume(tmp_path, cdb=bytes(data)))
    assert info.signature is SignatureStatus.LEGACY_SCHEME_4


def test_a_missing_or_unreadable_sysinfo_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    sysinfo = root / "iPod_Control/Device/SysInfo"
    sysinfo.write_text("ModelFamily: iPod Nano\n", encoding="utf-8")  # no GUID
    assert "SysInfo" in refusal(root)
    sysinfo.unlink()
    assert "SysInfo" in refusal(root)
    sysinfo.mkdir()
    assert "SysInfo" in refusal(root)


@pytest.mark.parametrize(
    ("family", "generation"),
    [
        ("iPod Classic", "7th Gen"),
        ("iPod Nano", "5th Gen"),
        ("iPod Nano", "8th Gen"),
        ("iPod Nano", "Special"),
    ],
)
def test_other_models_are_refused(tmp_path: Path, family: str, generation: str) -> None:
    root = make_volume(tmp_path, generation=7)
    sysinfo = root / "iPod_Control/Device/SysInfo"
    text = sysinfo.read_text(encoding="utf-8")
    text = text.replace("iPod Nano", family).replace("7th Gen", generation)
    sysinfo.write_text(text, encoding="utf-8")
    assert "not a nano 6 or 7" in refusal(root)


def test_a_layout_without_the_library_set_or_the_cdb_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    (root / CDB).unlink()
    assert "lacks" in refusal(root)
    (root / CDB).write_bytes(sealed())
    for item in (root / SET).iterdir():
        item.unlink()
    (root / SET).rmdir()
    assert "lacks" in refusal(root)


def test_an_incomplete_or_unreadable_sqlite_set_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    (root / SET / "Extras.itdb").unlink()
    assert "incomplete" in refusal(root)
    (root / SET / "Extras.itdb").write_bytes(b"this is not a database" * 50)
    assert "unreadable" in refusal(root)


def test_an_unknown_schema_version_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    library = root / SET / "Library.itdb"
    library.unlink()
    make_sqlite(library, version=(1, 999))
    assert "unknown library schema" in refusal(root)
    library.unlink()
    make_sqlite(library, version=(1, 111))  # the other model's version is not accepted either
    assert "unknown library schema" in refusal(root)


def test_a_library_without_a_single_version_row_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    library = root / SET / "Library.itdb"
    library.unlink()
    make_sqlite(library, version=None)
    assert "version_info" in refusal(root)
    library.unlink()
    make_sqlite(library, version=(1, 115))
    connection = sqlite3.connect(library)
    connection.execute("INSERT INTO version_info VALUES (2, 1, 115)")
    connection.commit()
    connection.close()
    assert "2 rows" in refusal(root)


def test_a_cdb_that_is_not_a_valid_container_is_refused(tmp_path: Path) -> None:
    assert "cannot be read" in refusal(make_volume(tmp_path, cdb=b"not a database"))


def test_a_cdb_with_a_bad_absent_or_unsupported_signature_is_refused(tmp_path: Path) -> None:
    root = make_volume(tmp_path)
    good = sealed()
    broken = bytearray(good)
    broken[-1] ^= 1
    (root / CDB).write_bytes(bytes(broken))
    assert refusal(root) == "iTunesCDB signature is invalid"
    unsigned = bytearray(good)
    unsigned[SIG] = bytes(hashab.SIGNATURE_SIZE)
    (root / CDB).write_bytes(bytes(unsigned))
    assert refusal(root) == "iTunesCDB signature is absent"
    other_scheme = bytearray(good)
    other_scheme[0x30] = 1
    (root / CDB).write_bytes(bytes(other_scheme))
    assert refusal(root) == "iTunesCDB signature is unsupported"


def test_a_cdb_signed_for_another_device_is_refused(tmp_path: Path) -> None:
    other = container.seal(template(), b"mhsd" + bytes(10), bytes(8), bytes(range(23)))
    assert refusal(make_volume(tmp_path, cdb=other)) == "iTunesCDB signature is invalid"


def test_an_unreadable_cdb_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = make_volume(tmp_path)

    def broken(self: Path) -> bytes:
        raise OSError(5, "input/output error")

    monkeypatch.setattr(Path, "read_bytes", broken)
    assert "cannot be read" in refusal(root)
