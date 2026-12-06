# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The artwork writer against the files of real devices. Local and opt-in; nothing is committed.

Set `UT_IPOD_REAL_DIRS` to colon-separated folders, each holding an `Artwork` folder (or an
`iPod_Control` that has one) with the `ArtworkDB` and the `F*_1.ithmb` files of a nano 6 or 7.
Nothing is written to those folders: every change is made in memory.
"""

import os
import struct
from pathlib import Path

import pytest

from tests.test_artwork_writer import gradient
from ultimatetunes_ipod.itunes import artwork
from ultimatetunes_ipod.itunes import artwork_writer as writer
from ultimatetunes_ipod.itunes.artwork_writer import NANO6, NANO7, ArtworkStore, Model

DIRS = [Path(item) for item in os.environ.get("UT_IPOD_REAL_DIRS", "").split(":") if item]

pytestmark = pytest.mark.skipif(not DIRS, reason="UT_IPOD_REAL_DIRS is not set")

SAMPLES = 20


def artwork_folder(root: Path) -> Path:
    base = root / "iPod_Control" if (root / "iPod_Control").is_dir() else root
    return base / "Artwork"


def model_of(folder: Path) -> Model:
    ids = {entry.format_id for entry in artwork.read(folder).declared_formats}
    for model in (NANO6, NANO7):
        if ids == {fmt.format_id for fmt in model.formats}:
            return model
    pytest.skip("this is neither a nano 6 nor a nano 7 ArtworkDB")


def loaded(folder: Path, model: Model) -> ArtworkStore:
    if not all((folder / fmt.file_name).is_file() for fmt in model.formats):
        pytest.skip("this copy has the ArtworkDB but not every .ithmb file")
    return ArtworkStore.load(model, folder)


def images_of(database: bytes) -> list[bytes]:
    found, position = [], 0
    while (start := database.find(b"mhii", position)) >= 0:
        total = struct.unpack_from("<I", database, start + 8)[0]
        found.append(database[start : start + total])
        position = start + total
    return found


@pytest.fixture(params=DIRS, ids=lambda root: f"device-{DIRS.index(root)}")
def folder(request: pytest.FixtureRequest) -> Path:
    path = artwork_folder(request.param)
    if not (path / "ArtworkDB").is_file():
        pytest.skip("no ArtworkDB here")
    return path


def test_a_no_op_rewrite_is_byte_identical(folder: Path) -> None:
    data = (folder / "ArtworkDB").read_bytes()
    assert writer.rewrite_database(data) == data


def test_real_thumbnails_survive_decode_then_encode(folder: Path) -> None:
    model = model_of(folder)
    for fmt in model.formats:
        path = folder / fmt.file_name
        if not path.is_file():
            continue
        data = path.read_bytes()
        slots = len(data) // fmt.size
        assert len(data) == slots * fmt.size
        pad = fmt.stride - 2 * fmt.width
        for slot in range(0, slots, max(1, slots // SAMPLES)):
            original = data[slot * fmt.size : (slot + 1) * fmt.size]
            again = writer.encode_thumbnail(fmt, writer.decode_thumbnail(fmt, original))
            # the pixels are identical; the padding of a row is zero in what this writes, and a
            # device may have put other bytes there
            visible = [
                slice(y * fmt.stride, y * fmt.stride + 2 * fmt.width) for y in range(fmt.height)
            ]
            assert [again[s] for s in visible] == [original[s] for s in visible]
            if pad == 0:
                assert again == original


def test_an_added_image_reads_back_and_has_the_structure_of_a_real_one(folder: Path) -> None:
    model = model_of(folder)
    store = loaded(folder, model)
    before = store.serialise()
    existing = artwork.parse(before.files["ArtworkDB"])
    new_id = store.add(gradient(400, 300), 0x1122334455667788)
    after = store.serialise()
    assert after.changed == set(after.files)
    report = artwork.parse(after.files["ArtworkDB"])
    assert report.image_count == existing.image_count + 1
    mine = {t.format_id: t for t in report.thumbnails if t.image_id == new_id}
    assert set(mine) == {fmt.format_id for fmt in model.formats}
    for fmt in model.formats:
        thumbnail = mine[fmt.format_id]
        assert (thumbnail.offset, thumbnail.size) == (len(before.files[fmt.file_name]), fmt.size)
        assert (thumbnail.width, thumbnail.height) == (fmt.width, fmt.height)
        assert after.files[fmt.file_name][: thumbnail.offset] == before.files[fmt.file_name]
        stored = after.files[fmt.file_name][thumbnail.offset : thumbnail.offset + fmt.size]
        assert writer.encode_thumbnail(fmt, writer.decode_thumbnail(fmt, stored)) == stored
    # the image it adds has the bytes of a real one, but for the fields that belong to one image
    new_image = images_of(after.files["ArtworkDB"])[-1]
    peers = [
        image
        for image in images_of(before.files["ArtworkDB"])
        if len(image) == len(new_image)
        and image[0x3C:0x40] == new_image[0x3C:0x40]
        and image[0x48:0x58] == new_image[0x48:0x58]
    ]
    assert peers, "no real image of this device has the layout of the one written"
    # the fields that belong to one image: its id, the track database id, the size of the source,
    # the number of tracks, and the offset of each thumbnail in its file
    allowed = {0x10, 0x14, 0x18, 0x30, 0x38}
    allowed |= {0x98 + n * 164 + 0x18 + 0x14 for n in range(len(model.formats))}
    # a real image that is not letterboxed differs from the new one in those fields only
    assert any(
        {o // 4 * 4 for o in range(len(new_image)) if new_image[o] != peer[o]} <= allowed
        for peer in peers
    )


def test_removing_the_image_that_was_added_gives_the_files_back(folder: Path) -> None:
    model = model_of(folder)
    store = loaded(folder, model)
    before = store.serialise()
    store.remove(store.add(gradient(64, 64)))
    after = store.serialise()
    for name, data in before.files.items():
        if name != "ArtworkDB":
            assert after.files[name] == data
    original = bytearray(before.files["ArtworkDB"])
    restored = bytearray(after.files["ArtworkDB"])
    assert (
        struct.unpack_from("<I", restored, 0x1C)[0]
        == struct.unpack_from("<I", original, 0x1C)[0] + 1
    )
    restored[0x1C:0x20] = original[0x1C:0x20]
    assert restored == original


def test_removing_a_real_image_from_the_middle_keeps_the_others(folder: Path) -> None:
    model = model_of(folder)
    store = loaded(folder, model)
    ids = store.image_ids
    victim, keeper = ids[len(ids) // 3], ids[-1]
    kept = {fmt.format_id: store.thumbnail_bytes(keeper, fmt.format_id) for fmt in model.formats}
    store.remove(victim)
    reread = ArtworkStore.parse(
        model,
        store.serialise().files["ArtworkDB"],
        {fmt.format_id: store.serialise().files[fmt.file_name] for fmt in model.formats},
    )
    assert victim not in reread.image_ids
    for fmt in model.formats:
        assert reread.thumbnail_bytes(keeper, fmt.format_id) == kept[fmt.format_id]
