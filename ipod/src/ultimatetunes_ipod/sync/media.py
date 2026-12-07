# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The cover of a derived copy as raw pixels, through ffmpeg (decoding a JPEG is not ours to do).

The server embeds a 600 by 600 cover in every copy (T61), so the picture is asked at that size
and is already square; a copy with no cover gives `None` and its track simply has no artwork.
"""

import subprocess  # nosec B404 - ffmpeg is run with an argument list, never a shell
from collections.abc import Callable, Sequence
from pathlib import Path

from ultimatetunes_ipod.itunes.artwork_writer import RawImage

SIZE = 600
_TIMEOUT_S = 120.0

Runner = Callable[[Sequence[str], float], tuple[int, bytes]]


def run(args: Sequence[str], timeout_s: float) -> tuple[int, bytes]:
    """Runs a command given as an argument list and returns its status and standard output."""
    try:
        done = subprocess.run(  # noqa: S603  # nosec B603 - an argument list, never a shell
            list(args), capture_output=True, timeout=timeout_s, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return 1, b""
    return done.returncode, done.stdout


def cover(path: Path, runner: Runner = run, ffmpeg: str = "ffmpeg") -> RawImage | None:
    """The embedded cover of `path`, or None when it has none or ffmpeg cannot read it."""
    status, pixels = runner(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-i",
            f"file:{path}",
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-vf",
            f"scale={SIZE}:{SIZE}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        _TIMEOUT_S,
    )
    if status != 0 or len(pixels) != SIZE * SIZE * 3:
        return None
    return RawImage(SIZE, SIZE, pixels)
