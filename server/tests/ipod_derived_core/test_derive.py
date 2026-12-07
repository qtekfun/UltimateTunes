# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""`derive` with a fake runner (no process), plus one run of the real ffmpeg when installed."""

import hashlib
import json
import shutil
from importlib import resources
from pathlib import Path

import pytest

from tests.ipod_derived_core.fake_runner import FakeRunner
from ultimatetunes.core.clock import FakeClock
from ultimatetunes.errors import PathRejected
from ultimatetunes.ipod.derived_core.derive import (
    DeriveError,
    DeriveJob,
    DeriveSettings,
    derive,
)
from ultimatetunes.ipod.derived_core.ffmpeg import Roots, Tags
from ultimatetunes.ipod.derived_core.layout import derived_rel_path
from ultimatetunes.tagging.ffmpeg import parse_probe, run_process

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


SOURCE = b"pretend this is an opus file" * 100
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()


@pytest.fixture
def settings(tmp_path: Path) -> DeriveSettings:
    roots = Roots(tmp_path / "music", tmp_path / "staging", tmp_path / "derived")
    for root in (roots.library, roots.staging, roots.derived):
        root.mkdir()
    return DeriveSettings(roots, timeout_s=33.0)


@pytest.fixture
def job(settings: DeriveSettings) -> DeriveJob:
    src = settings.roots.library / "Artist" / "song.opus"
    src.parent.mkdir()
    src.write_bytes(SOURCE)
    return DeriveJob("track-1", SOURCE_SHA, src, Tags(title="Song", artist="Artist"))


def leftovers(settings: DeriveSettings) -> list[str]:
    return sorted(
        p.relative_to(settings.roots.derived).as_posix()
        for p in settings.roots.derived.rglob("*")
        if p.is_file()
    )


async def test_derive_writes_verifies_and_moves_into_place(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    runner = FakeRunner()
    result = await derive(job, runner, clock, settings)
    rel = derived_rel_path("track-1", SOURCE_SHA)
    assert result.path == rel
    data = (settings.roots.derived / rel).read_bytes()
    assert (result.size_bytes, result.sha256) == (len(data), hashlib.sha256(data).hexdigest())
    assert result.duration_ms == 200_100
    assert result.finished_at == clock.now()
    assert leftovers(settings) == [rel]  # no temporary file remains
    kinds = [Path(call[0]).name for call in runner.calls]
    assert kinds == ["ffprobe", "ffmpeg", "ffprobe"]
    assert set(runner.timeouts) == {33.0}
    assert not any("-y" in call for call in runner.calls)


async def test_the_cover_is_prepared_then_embedded(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    picture = settings.roots.library / "Artist" / "cover.png"
    picture.write_bytes(b"png")
    runner = FakeRunner()
    result = await derive(
        DeriveJob(job.track_id, job.source_sha256, job.src, job.tags, picture),
        runner,
        clock,
        settings,
    )
    cover_call = next(c for c in runner.calls if "-vf" in c)
    encode_call = next(c for c in runner.calls if "-c:a" in c)
    assert cover_call[cover_call.index("-i") + 1] == f"file:{picture}"
    assert "1:v:0" in encode_call
    assert encode_call.count("-i") == 2
    assert leftovers(settings) == [result.path]  # the prepared cover is removed too


@pytest.mark.parametrize(
    "knobs", [{"cover_returncode": 1}, {"cover_empty": True}, {"raise_on": "cover"}]
)
async def test_a_cover_that_fails_only_drops_the_cover(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock, knobs: dict[str, object]
) -> None:
    picture = settings.roots.library / "cover.png"
    picture.write_bytes(b"png")
    runner = FakeRunner(**knobs)  # type: ignore[arg-type]
    await derive(
        DeriveJob(job.track_id, job.source_sha256, job.src, job.tags, picture),
        runner,
        clock,
        settings,
    )
    encode_call = next(c for c in runner.calls if "-c:a" in c)
    assert "-vn" in encode_call
    assert len(leftovers(settings)) == 1


async def test_a_cover_outside_the_roots_is_refused_loudly(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock, tmp_path: Path
) -> None:
    outside = tmp_path / "elsewhere.png"
    outside.write_bytes(b"png")
    runner = FakeRunner()
    with pytest.raises(PathRejected):
        await derive(
            DeriveJob(job.track_id, job.source_sha256, job.src, job.tags, outside),
            runner,
            clock,
            settings,
        )
    assert not any("-vf" in call for call in runner.calls)
    assert leftovers(settings) == []


async def test_a_changed_source_is_permanent(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    job.src.write_bytes(b"edited")
    runner = FakeRunner()
    with pytest.raises(DeriveError, match="changed") as caught:
        await derive(job, runner, clock, settings)
    assert caught.value.permanent
    assert runner.calls == []


async def test_a_missing_source_is_permanent(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    job.src.unlink()
    with pytest.raises(DeriveError, match="cannot be read") as caught:
        await derive(job, FakeRunner(), clock, settings)
    assert caught.value.permanent


async def test_an_existing_copy_is_reused_without_running_anything(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    first = await derive(job, FakeRunner(), clock, settings)
    runner = FakeRunner()
    second = await derive(job, runner, clock, settings)
    assert runner.calls == []
    assert (second.path, second.sha256, second.size_bytes) == (
        first.path,
        first.sha256,
        first.size_bytes,
    )
    assert second.duration_ms is None


async def test_a_copy_finished_by_another_worker_meanwhile_wins(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    final = settings.roots.derived / derived_rel_path("track-1", SOURCE_SHA)

    def other_worker(_target: Path) -> None:
        final.parent.mkdir(parents=True, exist_ok=True)
        final.write_bytes(b"the other worker's file")

    result = await derive(job, FakeRunner(on_ffmpeg=other_worker), clock, settings)
    assert final.read_bytes() == b"the other worker's file"
    assert result.sha256 == hashlib.sha256(b"the other worker's file").hexdigest()
    assert leftovers(settings) == [result.path]


@pytest.mark.parametrize(
    ("knobs", "message"),
    [
        ({"returncode": 1, "stderr": b"x\nError opening file:/music/Artist/song.opus"}, "exited 1"),
        ({"raise_on": "encode"}, "timed out"),
        ({"write_output": False}, "no output"),
        ({"empty_output": True}, "no output"),
        ({"probe_returncode": 1}, "not a readable AAC"),
        ({"codec": "mp3"}, "not a readable AAC"),
        ({"output_ms": 190_000}, "duration differs"),
        ({"output_ms": 210_000}, "duration differs"),
    ],
)
async def test_failures_are_retryable_and_leave_no_file(
    job: DeriveJob,
    settings: DeriveSettings,
    clock: FakeClock,
    knobs: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(DeriveError, match=message) as caught:
        await derive(job, FakeRunner(**knobs), clock, settings)  # type: ignore[arg-type]
    assert not caught.value.permanent
    assert "/music" not in str(caught.value)
    assert leftovers(settings) == []


async def test_stderr_never_carries_a_path(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    runner = FakeRunner(returncode=1, stderr=b"No such file file:/music/Secret/Name.opus: bad")
    with pytest.raises(DeriveError) as caught:
        await derive(job, runner, clock, settings)
    assert "<file>" in str(caught.value)
    assert "Secret" not in str(caught.value)


@pytest.mark.parametrize(
    ("source_ms", "output_ms"),
    [(None, 200_000), (200_000, None), (None, None), (200_000, 200_999), (200_999, 200_000)],
)
async def test_the_duration_check_needs_both_durations_and_allows_one_second(
    job: DeriveJob,
    settings: DeriveSettings,
    clock: FakeClock,
    source_ms: int | None,
    output_ms: int | None,
) -> None:
    result = await derive(
        job, FakeRunner(source_ms=source_ms, output_ms=output_ms), clock, settings
    )
    assert result.duration_ms == output_ms


async def test_an_unreadable_source_probe_skips_the_duration_check(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    class SourceProbeFails(FakeRunner):
        async def __call__(self, args, timeout_s, /):  # type: ignore[no-untyped-def]
            if Path(args[0]).name == "ffprobe" and ".part." not in args[-1]:
                self.calls.append(list(args))
                return await FakeRunner(probe_returncode=1)(args, timeout_s)
            return await super().__call__(args, timeout_s)

    result = await derive(job, SourceProbeFails(output_ms=5), clock, settings)
    assert result.duration_ms == 5


async def test_a_probe_that_cannot_start_counts_as_unreadable(
    job: DeriveJob, settings: DeriveSettings, clock: FakeClock
) -> None:
    class NoProbe(FakeRunner):
        async def __call__(self, args, timeout_s, /):  # type: ignore[no-untyped-def]
            if Path(args[0]).name == "ffprobe":
                return await run_process(["/nonexistent/ffprobe"], 1)
            return await super().__call__(args, timeout_s)

    with pytest.raises(DeriveError, match="not a readable AAC"):
        await derive(job, NoProbe(), clock, settings)


def test_the_fake_runner_probe_json_is_what_parse_probe_reads() -> None:
    probe = parse_probe(
        json.dumps({"streams": [{"codec_name": "aac", "duration": "1.5"}]}).encode()
    )
    assert (probe.codec, probe.duration_ms) == ("aac", 1500)


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are not installed",
)
async def test_real_ffmpeg_makes_an_ipod_ready_m4a(
    settings: DeriveSettings, clock: FakeClock
) -> None:
    silence = (resources.files("ultimatetunes.worker") / "assets" / "silence.opus").read_bytes()
    src = settings.roots.library / "silence.opus"
    src.write_bytes(silence)
    picture = settings.roots.library / "cover.png"
    make_picture = await run_process(
        [
            shutil.which("ffmpeg") or "",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=800x400",
            "-frames:v",
            "1",
            "-update",
            "1",
            str(picture),
        ],
        30,
    )
    assert make_picture.returncode == 0
    job = DeriveJob(
        "real-1",
        hashlib.sha256(silence).hexdigest(),
        src,
        Tags(title="-Dash", artist="Artist\nTwo", album="Album", track=2, year=2001),
        picture,
    )
    real = DeriveSettings(
        settings.roots,
        ffmpeg=Path(shutil.which("ffmpeg") or ""),
        ffprobe=Path(shutil.which("ffprobe") or ""),
    )
    result = await derive(job, run_process, clock, real)
    out = settings.roots.derived / result.path
    probe = await run_process(
        [
            real.ffprobe.as_posix(),
            "-v",
            "error",
            "-of",
            "json",
            "-show_streams",
            "-show_format",
            str(out),
        ],
        30,
    )
    info = json.loads(probe.stdout)
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (audio["codec_name"], audio["sample_rate"], audio["channels"]) == ("aac", "44100", 2)
    assert (video["codec_name"], video["width"], video["height"]) == ("mjpeg", 600, 600)
    assert video["disposition"]["attached_pic"] == 1
    assert info["format"]["tags"]["title"] == "-Dash"
    assert info["format"]["tags"]["artist"] == "Artist Two"
    assert info["format"]["tags"]["track"] == "2"
    assert result.duration_ms is not None
    assert abs(result.duration_ms - 2000) <= 1000
    assert leftovers(settings) == [result.path]


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg and ffprobe are not installed",
)
@pytest.mark.parametrize("suffix", ["mp3", "flac"])
async def test_the_users_own_files_are_copied_even_with_a_picture_inside(
    settings: DeriveSettings, clock: FakeClock, suffix: str
) -> None:
    ffmpeg = shutil.which("ffmpeg") or ""
    src = settings.roots.library / f"own.{suffix}"
    quiet = [ffmpeg, "-nostdin", "-loglevel", "error"]
    sound = settings.roots.library / f"sound.{suffix}"
    picture = settings.roots.library / "inside.jpg"
    # Three steps, as such a file is made: ffmpeg before 9 writes almost no audio when it is
    # asked for the sound and the picture at once.
    for command in (
        [*quiet, "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(sound)],
        [*quiet, "-f", "lavfi", "-i", "color=red:s=300x300", "-frames:v", "1", str(picture)],
        [
            *quiet,
            *("-i", str(sound), "-i", str(picture), "-map", "0:a", "-map", "1:v"),
            *("-c", "copy", "-disposition:v", "attached_pic", str(src)),
        ],
    ):
        assert (await run_process(command, 30)).returncode == 0
    real = DeriveSettings(
        settings.roots,
        ffmpeg=Path(ffmpeg),
        ffprobe=Path(shutil.which("ffprobe") or ""),
    )
    sha = hashlib.sha256(src.read_bytes()).hexdigest()
    job = DeriveJob(f"own-{suffix}", sha, src, Tags(title="Own"), None)
    result = await derive(job, run_process, clock, real)
    assert (settings.roots.derived / result.path).stat().st_size > 0
    assert result.duration_ms is not None
    assert abs(result.duration_ms - 3000) < 200  # the whole song, not a stump
