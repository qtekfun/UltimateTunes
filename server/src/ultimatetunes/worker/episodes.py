# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Podcast episodes on the worker (contracts/openapi/internal-worker.yaml, "Podcast episodes"):
`registerEpisode`, then a **copy** of the staging file to the reserved path, never a move and
never a changed byte: listeners keep reading the staging file until the api deletes it.
"""

import anyio

from ultimatetunes.core.limits import DownloadLimits
from ultimatetunes.core.storage import LibraryStore, StagingStore
from ultimatetunes.errors import WorkerErrorCode
from ultimatetunes.library.register import file_sha256
from ultimatetunes.worker.client import ClaimedJob, WorkerApi
from ultimatetunes.worker.downloader import DownloadError, DownloadResult

CONTENT_TYPES = ("audio/webm", "audio/mp4")


def episode_limits(job: ClaimedJob) -> DownloadLimits | None:
    """The limits of an episode job, which replace the song ones; None for a song job."""
    if job.kind != "episode":
        return None
    changes = {
        "max_track_duration_s": job.max_duration_s,
        "max_download_bytes": job.max_bytes,
    }
    return DownloadLimits().model_copy(update={k: v for k, v in changes.items() if v})


def _copy(library: LibraryStore, staging: StagingStore, src: str, dst: str, sha: str) -> None:
    if library.exists(dst):
        if file_sha256(library, dst) == sha:
            return  # an earlier attempt copied it and died before `complete`
        # `registerEpisode` accepted it only because this job had put it there.
        library.delete(dst)
    library.import_file(staging, src, dst)


async def archive_episode(
    job: ClaimedJob,
    download: DownloadResult,
    api: WorkerApi,
    staging: StagingStore,
    library: LibraryStore,
) -> str:
    """Registers the downloaded episode and copies it into the library; its path."""
    if download.content_type not in CONTENT_TYPES:
        raise DownloadError(
            WorkerErrorCode.FORMAT_UNAVAILABLE, "an episode must be WebM or MP4", retryable=False
        )
    try:
        sha = await anyio.to_thread.run_sync(file_sha256, staging, download.final_path)
        path = await api.register_episode(
            {
                "jobId": job.job_id,
                "leaseId": job.lease_id,
                "episodeId": job.episode_id,
                "stagingPath": download.final_path,
                "file": {
                    "contentType": download.content_type,
                    "formatId": download.format_id,
                    "sizeBytes": download.size_bytes,
                    "durationMs": download.duration_ms or 0,
                    "sha256": sha,
                },
                "publishedAt": None,
            }
        )
        await anyio.to_thread.run_sync(_copy, library, staging, download.final_path, path, sha)
    except OSError as exc:
        raise DownloadError(WorkerErrorCode.STORAGE_ERROR, exc.strerror or "I/O error") from exc
    return path
