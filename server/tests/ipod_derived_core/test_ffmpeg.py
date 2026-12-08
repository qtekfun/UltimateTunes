# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ffmpeg argument lists: shape, tag cleaning, path confinement."""

import itertools
from pathlib import Path

import pytest

from ultimatetunes.errors import PathRejected
from ultimatetunes.ipod.derived_core.ffmpeg import (
    MAX_TAG_BYTES,
    Roots,
    Tags,
    clean_tag,
    cover_args,
    ffmpeg_args,
    metadata_args,
    probe_output_args,
)
from ultimatetunes.tagging.ffmpeg import FfmpegError

FFMPEG = Path("/usr/bin/ffmpeg")


@pytest.fixture
def roots(tmp_path: Path) -> Roots:
    made = Roots(tmp_path / "music", tmp_path / "staging", tmp_path / "derived")
    for root in (made.library, made.staging, made.derived):
        root.mkdir()
    return made


def pairs(args: list[str]) -> dict[str, str]:
    """The `-metadata key=value` values by key."""
    return {
        a.split("=", 1)[0]: a.split("=", 1)[1]
        for flag, a in itertools.pairwise(args)
        if flag == "-metadata"
    }


def test_audio_command_without_a_cover(roots: Roots) -> None:
    src = roots.library / "A" / "song.opus"
    dst = roots.derived / "ab" / "x.m4a"
    args = ffmpeg_args(src, dst, Tags(title="Song"), None, roots, ffmpeg=FFMPEG)
    assert args[0] == str(FFMPEG)
    assert "-y" not in args
    assert "-n" in args
    assert args[-1] == f"file:{dst}"
    assert args[args.index("-i") + 1] == f"file:{src}"
    for flag, value in [
        ("-c:a", "aac"),
        ("-aac_pns", "0"),
        ("-b:a", "256k"),
        ("-ar", "44100"),
        ("-ac", "2"),
        ("-map_metadata", "-1"),
        ("-movflags", "+faststart"),
        ("-map", "0:a:0"),
    ]:
        assert args[args.index(flag) + 1] == value
    assert args[-3:-1] == ["-f", "ipod"]
    assert "-vn" in args
    assert "1:v:0" not in args
    assert "-nostdin" in args
    assert all(isinstance(a, str) for a in args)


def test_audio_command_with_a_cover(roots: Roots) -> None:
    cover = roots.derived / "ab" / "c.jpg"
    args = ffmpeg_args(
        roots.library / "s.m4a", roots.derived / "x.m4a", Tags(), cover, roots, ffmpeg=FFMPEG
    )
    assert "-vn" not in args
    assert args.count("-i") == 2
    assert f"file:{cover}" in args
    assert args[args.index("1:v:0") - 1] == "-map"
    assert args[args.index("-disposition:v:0") + 1] == "attached_pic"
    assert args[args.index("-c:v") + 1] == "copy"
    assert args.index("-i") < args.index("1:v:0") < args.index("-c:a")


def test_tags_are_written_as_metadata_values(roots: Roots) -> None:
    tags = Tags(
        title="Title",
        artist="Artist",
        album="Album",
        album_artist="Album Artist",
        genre="Rock",
        track=3,
        disc=1,
        year=1999,
    )
    args = ffmpeg_args(roots.library / "s.opus", roots.derived / "x.m4a", tags, None, roots)
    assert pairs(args) == {
        "title": "Title",
        "artist": "Artist",
        "album": "Album",
        "album_artist": "Album Artist",
        "genre": "Rock",
        "track": "3",
        "disc": "1",
        "date": "1999",
    }


def test_a_value_starting_with_a_dash_is_one_argument_value(roots: Roots) -> None:
    tags = Tags(title="-i /etc/passwd", artist="--help", album="-y")
    args = ffmpeg_args(roots.library / "s.opus", roots.derived / "x.m4a", tags, None, roots)
    # Each is the whole of one `key=value` argument, so ffmpeg never sees an option.
    assert "title=-i /etc/passwd" in args
    assert "artist=--help" in args
    assert "album=-y" in args
    assert "-y" not in args
    assert args.count("-i") == 1


def test_tag_values_are_sanitised() -> None:
    assert clean_tag("a\nb\r\nc\x00d\te") == "a b c d e"
    assert clean_tag("  spaced   out  ") == "spaced out"
    assert clean_tag("\u202eevil\u200b") == "evil"
    long = clean_tag("é" * 1000)
    assert len(long.encode()) <= MAX_TAG_BYTES
    assert long == "é" * (MAX_TAG_BYTES // 2)


def test_empty_or_out_of_range_tags_are_left_out() -> None:
    args = metadata_args(
        Tags(title="  \n\x00 ", artist=None, album="", track=0, disc=-1, year=10**6)
    )
    assert args == []


def test_no_tag_value_has_a_newline_or_nul() -> None:
    hostile = "x\n-metadata y=z\x00"
    args = metadata_args(Tags(title=hostile, artist=hostile, album=hostile))
    assert all("\n" not in a and "\x00" not in a for a in args)
    assert pairs(args)["title"] == "x -metadata y=z"


@pytest.mark.parametrize(
    "where",
    [
        lambda r: r.library.parent / "elsewhere" / "s.opus",
        lambda r: r.library / ".." / "elsewhere" / "s.opus",
    ],
)
def test_a_source_outside_the_roots_is_refused(roots: Roots, where) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(PathRejected):
        ffmpeg_args(where(roots), roots.derived / "x.m4a", Tags(), None, roots)


def test_a_symlink_out_of_the_library_is_refused(roots: Roots, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (roots.library / "link").symlink_to(outside)
    with pytest.raises(PathRejected):
        ffmpeg_args(roots.library / "link" / "s.opus", roots.derived / "x.m4a", Tags(), None, roots)


def test_relative_and_root_paths_are_refused(roots: Roots) -> None:
    with pytest.raises(PathRejected, match="absolute"):
        ffmpeg_args(Path("s.opus"), roots.derived / "x.m4a", Tags(), None, roots)
    with pytest.raises(PathRejected, match="outside"):
        ffmpeg_args(roots.library, roots.derived / "x.m4a", Tags(), None, roots)


def test_the_target_must_be_in_derived_or_staging_not_the_library(roots: Roots) -> None:
    with pytest.raises(PathRejected, match="target"):
        ffmpeg_args(roots.library / "s.opus", roots.library / "x.m4a", Tags(), None, roots)
    ffmpeg_args(roots.library / "s.opus", roots.staging / "x.m4a", Tags(), None, roots)


def test_the_cover_must_be_prepared_in_derived_or_staging(roots: Roots) -> None:
    with pytest.raises(PathRejected, match="cover"):
        ffmpeg_args(
            roots.library / "s.opus",
            roots.derived / "x.m4a",
            Tags(),
            roots.library / "c.jpg",
            roots,
        )


def test_wrong_extensions_are_refused(roots: Roots) -> None:
    with pytest.raises(FfmpegError, match=r"\.m4a"):
        ffmpeg_args(roots.library / "s.opus", roots.derived / "x.mp3", Tags(), None, roots)
    with pytest.raises(FfmpegError, match="input type"):
        ffmpeg_args(roots.library / "s.exe", roots.derived / "x.m4a", Tags(), None, roots)
    with pytest.raises(FfmpegError, match=r"prepared \.jpg"):
        ffmpeg_args(
            roots.library / "s.opus",
            roots.derived / "x.m4a",
            Tags(),
            roots.derived / "c.png",
            roots,
        )


def test_cover_command_crops_to_a_square_and_scales(roots: Roots) -> None:
    src = roots.library / "A" / "cover.PNG"
    dst = roots.derived / "ab" / "c.jpg"
    args = cover_args(FFMPEG, src, dst, roots)
    assert args[0] == str(FFMPEG)
    assert "-y" not in args
    graph = args[args.index("-vf") + 1]
    assert graph == "crop='min(iw,ih)':'min(iw,ih)',scale=600:600"
    assert args[args.index("-i") + 1] == f"file:{src}"
    assert args[args.index("-frames:v") + 1] == "1"
    assert args[args.index("-c:v") + 1] == "mjpeg"
    assert args[-1] == f"file:{dst}"
    assert args[args.index("-protocol_whitelist") + 1] == "file"


@pytest.mark.parametrize("name", ["cover.jpg", "cover.jpeg", "cover.png", "cover.webp"])
def test_cover_inputs_may_be_common_pictures(roots: Roots, name: str) -> None:
    cover_args(FFMPEG, roots.library / name, roots.derived / "c.jpg", roots)


def test_cover_command_refuses_odd_inputs_and_outputs(roots: Roots) -> None:
    with pytest.raises(FfmpegError, match="cover type"):
        cover_args(FFMPEG, roots.library / "c.svg", roots.derived / "c.jpg", roots)
    with pytest.raises(FfmpegError, match=r"\.jpg"):
        cover_args(FFMPEG, roots.library / "c.png", roots.derived / "c.png", roots)
    with pytest.raises(PathRejected):
        cover_args(FFMPEG, roots.derived.parent / "c.png", roots.derived / "c.jpg", roots)
    with pytest.raises(PathRejected):
        cover_args(FFMPEG, roots.library / "c.png", roots.library / "c.jpg", roots)


def test_the_output_probe_reads_aac_and_the_cover_only(roots: Roots) -> None:
    out = roots.derived / "ab" / ".x.part.m4a"
    args = probe_output_args(Path("/usr/bin/ffprobe"), out, roots)
    assert args[args.index("-codec_whitelist") + 1] == "aac,mjpeg"
    assert args[args.index("-f") + 1] == "mov"
    assert args[-1] == f"file:{out}"
    assert "-y" not in args
    with pytest.raises(FfmpegError, match=r"\.m4a"):
        probe_output_args(Path("ffprobe"), roots.derived / "x.opus", roots)
    with pytest.raises(PathRejected):
        probe_output_args(Path("ffprobe"), roots.library / "x.m4a", roots)
