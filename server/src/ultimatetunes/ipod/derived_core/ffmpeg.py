# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The ffmpeg command lines of the derived copy (argument lists only, never a shell).

- Audio: ffmpeg's **native** `aac` encoder at 256 kbit/s, stereo, 44.1 kHz, in an Apple-style
  MP4 (`-f ipod`, `.m4a`) with `+faststart`. The source is opened like every other ffmpeg
  input of the project (`tagging.ffmpeg.input_args`: a forced demuxer and whitelists, local
  files only), and its own metadata is dropped (`-map_metadata -1`); ours is written with
  `-metadata`.
- **No perceptual noise substitution** (`-aac_pns 0`): the encoder has it on by default and an
  iPod nano plays the substituted bands as audible glitches.
- Tags are values of `key=value` arguments, so a value that starts with `-` can never be read
  as an option. They are cleaned anyway: control characters (newlines, NUL) become spaces and
  the length is capped; a value that ends up empty is left out.
- Cover: prepared separately (`cover_args`: crop-centre to a square, scale to 600x600, JPEG),
  then attached as the cover picture. Without a cover the command has `-vn`.
- Nothing is overwritten: no `-y`; the caller writes a temporary name and renames it.
- Every path must be absolute and inside the library, staging or derived root (checked after
  resolving symlinks, then by `check_relative`, the floor of all stores).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from ultimatetunes.core.storage import check_relative
from ultimatetunes.errors import PathRejected
from ultimatetunes.paths.sanitize import truncate_utf8
from ultimatetunes.tagging.ffmpeg import DEMUXERS, FfmpegError, input_args

BITRATE = "256k"
SAMPLE_RATE = "44100"
CHANNELS = "2"
COVER_SIZE = 600
MAX_TAG_BYTES = 255
MAX_NUMBER = 9999
COVER_DEMUXER = "image2"
# Everything the library scanner takes (`library.scan.FORMATS`): the user's own MP3 and FLAC too.
SOURCE_DEMUXERS = {**DEMUXERS, "mp3": "mp3", "flac": "flac"}
# Pictures a library cover may be (extension -> accepted); the demuxer is forced to image2.
COVER_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp"})
_COVER_DECODERS = "mjpeg,png,webp"
_BASE = ("-nostdin", "-hide_banner", "-loglevel", "error", "-n")
_LOCAL_ONLY = ("-protocol_whitelist", "file")


@dataclass(frozen=True)
class Roots:
    """The three directories ffmpeg may touch."""

    library: Path
    staging: Path
    derived: Path


@dataclass(frozen=True)
class Tags:
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    genre: str | None = None
    track: int | None = None
    disc: int | None = None
    year: int | None = None


def clean_tag(value: str) -> str:
    """One line, no control characters, at most `MAX_TAG_BYTES` of UTF-8."""
    flat = " ".join("".join(" " if not ch.isprintable() else ch for ch in value).split())
    return truncate_utf8(flat, MAX_TAG_BYTES).strip()


def metadata_args(tags: Tags) -> list[str]:
    """`-metadata key=value` pairs for the tags that have a usable value."""
    texts = {
        "title": tags.title,
        "artist": tags.artist,
        "album": tags.album,
        "album_artist": tags.album_artist,
        "genre": tags.genre,
    }
    numbers = {"track": tags.track, "disc": tags.disc, "date": tags.year}
    pairs: list[tuple[str, str]] = []
    for key, text in texts.items():
        if text is not None and (cleaned := clean_tag(text)):
            pairs.append((key, cleaned))
    for key, number in numbers.items():
        if number is not None and 0 < number <= MAX_NUMBER:
            pairs.append((key, str(number)))
    return [arg for key, value in pairs for arg in ("-metadata", f"{key}={value}")]


def _inside(path: Path, roots: Iterable[Path], what: str) -> Path:
    if not path.is_absolute():
        raise PathRejected(f"the {what} path must be absolute")
    resolved = path.resolve()
    for root in roots:
        base = root.resolve()
        if resolved.is_relative_to(base) and resolved != base:
            check_relative(resolved.relative_to(base).as_posix())
            return resolved
    raise PathRejected(f"the {what} path is outside the allowed directories")


def _file(path: Path) -> str:
    return f"file:{path}"


def _picture(path: Path) -> list[str]:
    suffix = path.suffix.lstrip(".").lower()
    if suffix not in COVER_EXTENSIONS:
        raise FfmpegError(f"unexpected cover type {path.suffix[:16]!r}")
    return [
        "-f",
        COVER_DEMUXER,
        "-format_whitelist",
        COVER_DEMUXER,
        "-codec_whitelist",
        _COVER_DECODERS,
        *_LOCAL_ONLY,
        "-i",
        _file(path),
    ]


def cover_args(ffmpeg: Path, src: Path, dst: Path, roots: Roots) -> list[str]:
    """Crop-centre `src` to a square and scale it to 600x600 as one JPEG at `dst` (a `.jpg`)."""
    source = _inside(src, (roots.library, roots.staging), "cover source")
    target = _inside(dst, (roots.derived, roots.staging), "cover target")
    if target.suffix != ".jpg":
        raise FfmpegError("the prepared cover must be a .jpg")
    square = "crop='min(iw,ih)':'min(iw,ih)'"
    return [
        str(ffmpeg),
        *_BASE,
        *_picture(source),
        "-vf",
        f"{square},scale={COVER_SIZE}:{COVER_SIZE}",
        "-frames:v",
        "1",
        "-update",
        "1",
        "-q:v",
        "2",
        "-c:v",
        "mjpeg",
        "-f",
        COVER_DEMUXER,
        _file(target),
    ]


def probe_output_args(ffprobe: Path, path: Path, roots: Roots) -> list[str]:
    """ffprobe of a finished copy: the MP4 demuxer only, with the AAC and cover decoders the
    copy holds (`tagging.ffmpeg.probe_args` would refuse the cover picture's codec)."""
    target = _inside(path, (roots.derived, roots.staging), "probe target")
    if target.suffix != ".m4a":
        raise FfmpegError("only an .m4a copy is probed")
    return [
        str(ffprobe),
        "-v",
        "error",
        "-of",
        "json",
        "-select_streams",
        "a:0",
        "-show_streams",
        "-show_format",
        "-f",
        "mov",
        "-format_whitelist",
        "mov",
        "-codec_whitelist",
        "aac,mjpeg",
        *_LOCAL_ONLY,
        _file(target),
    ]


def _with_dash_i(args: list[str]) -> list[str]:
    return [*args[:-1], "-i", args[-1]]


def ffmpeg_args(  # noqa: PLR0913 - the inputs of one command line
    src: Path,
    dst: Path,
    tags: Tags,
    cover: Path | None,
    roots: Roots,
    *,
    ffmpeg: Path = Path("ffmpeg"),
) -> list[str]:
    """The command that makes the M4A at `dst` from `src`. `cover` is a prepared square JPEG
    (`cover_args`) or None."""
    source = _inside(src, (roots.library, roots.staging), "source")
    target = _inside(dst, (roots.derived, roots.staging), "target")
    if target.suffix != ".m4a":
        raise FfmpegError("the derived copy must be an .m4a")
    args = [str(ffmpeg), *_BASE, *_with_dash_i(input_args(source, SOURCE_DEMUXERS))]
    if cover is None:
        args += ["-map", "0:a:0", "-vn"]
    else:
        picture = _inside(cover, (roots.derived, roots.staging), "cover")
        if picture.suffix != ".jpg":
            raise FfmpegError("the cover must be a prepared .jpg")
        args += [
            *_picture(picture),
            "-map",
            "0:a:0",
            "-map",
            "1:v:0",
            "-c:v",
            "copy",
            "-disposition:v:0",
            "attached_pic",
        ]
    return [
        *args,
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-c:a",
        "aac",
        "-aac_pns",
        "0",
        "-b:a",
        BITRATE,
        "-ar",
        SAMPLE_RATE,
        "-ac",
        CHANNELS,
        *metadata_args(tags),
        "-movflags",
        "+faststart",
        "-f",
        "ipod",
        _file(target),
    ]
