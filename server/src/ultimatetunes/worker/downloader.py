# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`Downloader`: fetch the audio of one video into the attempt's staging directory.

`YtDlpDownloader` (`ytdlp.py`) is the real one, `FakeDownloader` (`fake.py`) the test one.
Shape from spike T03c: `download(video_id, job_dir, on_progress)` writes the raw audio
sequentially to `<job_dir>/<video_id>.<ext>.part`, never rewrites it, and renames it to
`<video_id>.<ext>` when complete (same inode, so a reader that has it open keeps reading).
`on_progress` mirrors the contract's `Progress` (contracts/openapi/internal-worker.yaml):
`part_path` and `final_path` from the first report on, the **exact** `expected_size` once known
(never an estimate), `format_id`, `content_type`, `progressive`, and `finished` at the end.
Failures are `DownloadError` with a worker error code from contracts/errors.md. Paths are
relative to the `StagingStore` root.
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from ultimatetunes.core.limits import DownloadLimits
from ultimatetunes.core.storage import StagingStore
from ultimatetunes.errors import WorkerErrorCode
from ultimatetunes.settings import Settings
from ultimatetunes.worker.settings import WorkerSettings

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


@dataclass(frozen=True)
class DownloadProgress:
    downloaded_bytes: int
    expected_size: int | None
    part_path: str
    final_path: str
    finished: bool
    format_id: str
    content_type: str
    progressive: bool


@dataclass(frozen=True)
class DownloadResult:
    final_path: str
    format_id: str
    ext: str
    content_type: str
    size_bytes: int
    duration_ms: int | None


class DownloadError(Exception):
    """A failed job step. `retryable` defaults to the code's rule (contracts/errors.md); the
    worker may only make it stricter (e.g. a yt-dlp usage error is our bug, never retried)."""

    def __init__(self, code: WorkerErrorCode, message: str, *, retryable: bool = True) -> None:
        self.code = code
        self.message = message
        self._retryable = retryable
        super().__init__(f"{code}: {message}")

    @property
    def retryable(self) -> bool:
        return self._retryable and self.code.retryable


ProgressCallback = Callable[[DownloadProgress], Awaitable[None]]


class Downloader(Protocol):
    async def download(
        self,
        video_id: str,
        job_dir: str,
        on_progress: ProgressCallback,
        *,
        cookies: str | None = None,
        episode: DownloadLimits | None = None,
    ) -> DownloadResult:
        """`episode`: the video is a podcast episode with these limits instead of the song
        ones; going over them is `episode_over_limit`, and the file must be WebM or MP4."""
        ...


def check_video_id(video_id: str) -> str:
    """The id rule enforced right before any download (SECURITY.md). A bad id is a bug or
    tampering, never worth a retry: `invalid_video_id` is not retryable."""
    if not VIDEO_ID.fullmatch(video_id):
        raise DownloadError(WorkerErrorCode.INVALID_VIDEO_ID, "invalid video id")
    return video_id


def build_downloader(
    settings: Settings, staging: StagingStore, worker: WorkerSettings | None = None
) -> Downloader:
    """The worker's downloader: yt-dlp, or the fake with `UT_FAKE_YOUTUBE=true` (test stack)."""
    if settings.fake_youtube:
        from ultimatetunes.worker.fake import FakeDownloader  # noqa: PLC0415

        return FakeDownloader(staging)
    from ultimatetunes.worker.ytdlp import YtDlpDownloader  # noqa: PLC0415
    from ultimatetunes.worker.ytdlp_runtime import YtDlpRuntime  # noqa: PLC0415

    worker = worker or WorkerSettings()
    return YtDlpDownloader(staging, worker, YtDlpRuntime(worker))
