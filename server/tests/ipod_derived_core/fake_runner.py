# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A fake `Runner`: no process starts. Like the fake downloader it writes a short generated
file where ffmpeg would, and answers ffprobe with JSON. Knobs make it fail on demand."""

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path

from ultimatetunes.tagging.ffmpeg import FfmpegError, ProcessResult


def generated_audio(seed: str, size: int = 4096) -> bytes:
    """Deterministic bytes that stand in for an encoded file."""
    out = b""
    counter = 0
    while len(out) < size:
        out += hashlib.sha256(f"{seed}:{counter}".encode()).digest()
        counter += 1
    return out[:size]


class FakeRunner:
    def __init__(  # noqa: PLR0913 - keyword-only knobs of a test fake
        self,
        *,
        source_ms: int | None = 200_000,
        output_ms: int | None = 200_100,
        codec: str = "aac",
        returncode: int = 0,
        stderr: bytes = b"",
        write_output: bool = True,
        empty_output: bool = False,
        cover_returncode: int = 0,
        cover_empty: bool = False,
        probe_returncode: int = 0,
        raise_on: str | None = None,
        on_ffmpeg: Callable[[Path], None] | None = None,
    ) -> None:
        self.source_ms = source_ms
        self.output_ms = output_ms
        self.codec = codec
        self.returncode = returncode
        self.stderr = stderr
        self.write_output = write_output
        self.empty_output = empty_output
        self.cover_returncode = cover_returncode
        self.cover_empty = cover_empty
        self.probe_returncode = probe_returncode
        self.raise_on = raise_on
        self.on_ffmpeg = on_ffmpeg
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []

    async def __call__(self, args: Sequence[str], timeout_s: float, /) -> ProcessResult:
        argv = list(args)
        self.calls.append(argv)
        self.timeouts.append(timeout_s)
        kind = Path(argv[0]).name
        if kind == "ffprobe":
            return self._probe(argv)
        if self.raise_on == "cover" and "-vf" in argv:
            raise FfmpegError("ffmpeg timed out after 1 s")
        if self.raise_on == "encode" and "-vf" not in argv:
            raise FfmpegError("ffmpeg timed out after 1 s")
        target = Path(argv[-1].removeprefix("file:"))
        if "-vf" in argv:  # the cover
            if self.cover_returncode == 0:
                self._write(target, b"" if self.cover_empty else generated_audio("cover", 512))
            return ProcessResult(self.cover_returncode, b"", b"")
        if self.on_ffmpeg is not None:
            self.on_ffmpeg(target)
        if self.write_output:
            self._write(target, b"" if self.empty_output else generated_audio(target.name))
        return ProcessResult(self.returncode, b"", self.stderr)

    @staticmethod
    def _write(target: Path, data: bytes) -> None:
        # Like ffmpeg, it does not create directories: the caller must have made them.
        target.write_bytes(data)

    def _probe(self, argv: list[str]) -> ProcessResult:
        if self.probe_returncode != 0:
            return ProcessResult(self.probe_returncode, b"", b"")
        is_output = argv[-1].endswith(".m4a") and ".part." in argv[-1]
        duration = self.output_ms if is_output else self.source_ms
        stream: dict[str, object] = {"codec_name": self.codec if is_output else "opus"}
        if duration is not None:
            stream["duration"] = f"{duration / 1000:.3f}"
        return ProcessResult(0, json.dumps({"streams": [stream], "format": {}}).encode(), b"")
