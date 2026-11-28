# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient

from ultimatetunes.app import create_app
from ultimatetunes.core.clock import format_ts
from ultimatetunes.core.services import Services
from ultimatetunes.podcasts.expirer import Expirer, read_policy
from ultimatetunes.podcasts.expiry import MAX_DAYS, Downloaded, Policy, plan
from ultimatetunes.podcasts.settings import PodcastSettings

from .conftest import ANA, BEN, NOW

START = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def day(n: float) -> datetime:
    return START + timedelta(days=n)


def episode(episode_id: str = "e1", **changes: Any) -> Downloaded:
    base = Downloaded(episode_id, f".podcasts/s/{episode_id}", 10, day(0), False, 0, 0, None)
    return replace(base, **changes)


def reasons(episodes: list[Downloaded], policy: Policy, now: datetime) -> dict[str, str]:
    return {e.episode_id: e.reason for e in plan(episodes, policy, now)}


@pytest.mark.parametrize(
    ("changes", "now", "expected"),
    [
        ({"followers": 2, "played_by": 2, "last_played": day(3)}, 10, "played"),
        ({"followers": 2, "played_by": 2, "last_played": day(3)}, 9.9, None),
        ({"followers": 2, "played_by": 1, "last_played": day(3)}, 30, None),
        ({"followers": 0, "played_by": 0}, 30, None),
        # Downloaded again after it was played: the days count from the download.
        (
            {"followers": 1, "played_by": 1, "last_played": day(0), "downloaded_at": day(20)},
            26,
            None,
        ),
        ({}, 90, "age"),
        ({}, 89, None),
        ({"kept": True, "followers": 1, "played_by": 1, "last_played": day(0)}, 400, None),
    ],
)
def test_played_and_age(changes: dict[str, Any], now: float, expected: str | None) -> None:
    found = reasons([episode(**changes)], Policy(), day(now))
    assert found.get("e1") == expected


def test_the_size_limit_frees_the_oldest_first_and_never_a_kept_one() -> None:
    episodes = [
        episode("new", downloaded_at=day(3)),
        episode("kept", downloaded_at=day(0), kept=True),
        episode("old", downloaded_at=day(1)),
        episode("middle", downloaded_at=day(2)),
    ]
    assert reasons(episodes, Policy(max_bytes=25), day(4)) == {"old": "size", "middle": "size"}
    assert reasons(episodes, Policy(max_bytes=40), day(4)) == {}
    # Only kept files left: it stays over.
    assert set(reasons(episodes, Policy(max_bytes=1), day(4))) == {"old", "middle", "new"}


def test_what_expires_anyway_counts_before_the_size_limit() -> None:
    episodes = [episode("aged"), episode("new", downloaded_at=day(95))]
    assert reasons(episodes, Policy(max_bytes=10), day(96)) == {"aged": "age"}


def put(services: Services, key: str, value: str) -> None:
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)", (key, value, NOW)
        )


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ({}, Policy()),
        (
            {"podcast_played_days": "0", "podcast_max_age_days": "30", "podcast_max_bytes": "5"},
            Policy(0, 30, 5),
        ),
        (
            {"podcast_played_days": "x", "podcast_max_age_days": "0", "podcast_max_bytes": "-1"},
            Policy(),
        ),
        (
            {"podcast_played_days": "99999", "podcast_max_age_days": "99999"},
            Policy(MAX_DAYS, MAX_DAYS),
        ),
    ],
)
def test_stored_numbers(services: Services, stored: dict[str, str], expected: Policy) -> None:
    for key, value in stored.items():
        put(services, key, value)
    with services.db.read() as conn:
        assert read_policy(conn) == expected


def add(services: Services, episode_id: str) -> str:
    """A downloaded episode of a show both users follow, with its file."""
    path = f".podcasts/show/{episode_id}"
    target = services.library.local_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x" * 10)
    old = format_ts(services.clock.now() - timedelta(days=200))
    with services.db.transaction() as tx:
        if tx.execute("SELECT 1 FROM podcast_shows WHERE id = 'show'").fetchone() is None:
            tx.execute(
                "INSERT INTO podcast_shows (id, source, title, created_at, updated_at)"
                " VALUES ('show', 'youtube', 'S', ?, ?)",
                (NOW, NOW),
            )
            for user in (ANA, BEN):
                tx.execute(
                    "INSERT INTO podcast_follows (user_id, show_id, created_at, updated_at)"
                    " VALUES (?, 'show', ?, ?)",
                    (user, NOW, NOW),
                )
        tx.execute(
            "INSERT INTO podcast_episodes (id, show_id, title, list_seq, state, path,"
            " content_type, size_bytes, downloaded_at, discovered_at, updated_at)"
            " VALUES (?, 'show', 'E', 1, 'ready', ?, 'audio/webm', 10, ?, ?, ?)",
            (episode_id, path, old, NOW, NOW),
        )
        tx.execute(
            "INSERT INTO jobs (id, kind, episode_id, yt_video_id, state, created_at, updated_at)"
            " VALUES (?, 'episode', ?, 'vid00000001', 'ready', ?, ?)",
            (f"job-{episode_id}", episode_id, NOW, NOW),
        )
    return path


def mark(services: Services, user: str, episode_id: str, *, keep: int = 0) -> None:
    with services.db.transaction() as tx:
        tx.execute(
            "INSERT INTO podcast_progress (user_id, episode_id, played, keep_file, changed_at,"
            " updated_at) VALUES (?, ?, 1, ?, ?, ?)",
            (user, episode_id, keep, NOW, NOW),
        )


def state(services: Services, episode_id: str) -> tuple[str, str | None, int]:
    with services.db.read() as conn:
        row = conn.execute(
            "SELECT state, path FROM podcast_episodes WHERE id = ?", (episode_id,)
        ).fetchone()
        jobs = conn.execute(
            "SELECT COUNT(*) AS n FROM jobs WHERE episode_id = ?", (episode_id,)
        ).fetchone()
    assert row is not None
    assert jobs is not None
    path = None if row["path"] is None else str(row["path"])
    return str(row["state"]), path, int(str(jobs["n"]))


def expirer(services: Services) -> Expirer:
    return Expirer(services.db, services.library, services.clock)


def test_freeing_keeps_the_episode_and_its_progress(services: Services) -> None:
    gone = add(services, "gone")
    kept = add(services, "kept")
    mark(services, ANA, "kept", keep=1)
    freed = expirer(services).run_once()
    assert [(e.episode_id, e.reason) for e in freed] == [("gone", "age")]
    assert state(services, "gone") == ("remote", None, 0)
    assert not services.library.exists(gone)
    assert state(services, "kept") == ("ready", kept, 1)
    assert services.library.exists(kept)
    assert expirer(services).run_once() == []


def test_played_by_every_follower(services: Services) -> None:
    add(services, "e")
    put(services, "podcast_max_age_days", "3650")
    put(services, "podcast_played_days", "0")
    mark(services, ANA, "e")
    assert expirer(services).run_once() == []
    mark(services, BEN, "e")
    assert [e.reason for e in expirer(services).run_once()] == ["played"]


def test_the_stored_size_limit(services: Services) -> None:
    add(services, "e")
    put(services, "podcast_max_age_days", "3650")
    put(services, "podcast_max_bytes", "5")
    assert [e.reason for e in expirer(services).run_once()] == ["size"]


@pytest.mark.parametrize("reason", ["age", "size"])
def test_a_keep_landing_meanwhile_wins(
    services: Services, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    add(services, "e")
    if reason == "size":
        put(services, "podcast_max_age_days", "3650")
        put(services, "podcast_max_bytes", "5")
    real = plan
    calls = 0

    def keep_after_the_first(episodes: list[Downloaded], policy: Policy, now: datetime) -> object:
        nonlocal calls
        found = real(episodes, policy, now)
        calls += 1
        if calls == 1:
            mark(services, ANA, "e", keep=1)
        return found

    monkeypatch.setattr("ultimatetunes.podcasts.expirer.plan", keep_after_the_first)
    assert expirer(services).run_once() == []
    assert state(services, "e")[0] == "ready"


@pytest.mark.parametrize("change", ["path = '.podcasts/show/other'", "state = 'remote'"])
def test_an_episode_changed_meanwhile_is_left(
    services: Services, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    path = add(services, "e")
    real = plan

    def change_after(episodes: list[Downloaded], policy: Policy, now: datetime) -> object:
        found = real(episodes, policy, now)
        with services.db.transaction() as tx:
            tx.execute(f"UPDATE podcast_episodes SET {change} WHERE id = 'e'")  # noqa: S608
        return found

    monkeypatch.setattr("ultimatetunes.podcasts.expirer.plan", change_after)
    assert expirer(services).run_once() == []
    assert services.library.exists(path)


def test_a_file_that_cannot_be_removed_is_left(
    services: Services, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    add(services, "e")

    def refuse(_rel: str) -> None:
        raise OSError

    monkeypatch.setattr(services.library, "delete", refuse)
    assert len(expirer(services).run_once()) == 1
    assert "left on disk" in caplog.text
    assert state(services, "e")[0] == "remote"


@pytest.mark.anyio
async def test_the_loop_goes_on_after_a_failure(
    services: Services, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    task = expirer(services)
    runs = 0
    twice = anyio.Event()

    def run() -> list[object]:
        nonlocal runs
        runs += 1
        if runs == 1:
            raise RuntimeError
        anyio.from_thread.run_sync(twice.set)
        return []

    monkeypatch.setattr(task, "run_once", run)
    async with anyio.create_task_group() as group:
        group.start_soon(task.run_forever, 0)
        with anyio.fail_after(5):
            await twice.wait()
        group.cancel_scope.cancel()
    assert "podcast expiry failed" in caplog.text


@pytest.mark.parametrize("interval", [0.0, 600.0])
def test_the_api_runs_and_stops_the_loop(
    services: Services, monkeypatch: pytest.MonkeyPatch, interval: float
) -> None:
    settings = PodcastSettings(podcast_expiry_interval_s=interval, podcast_refresh_tick_s=0)
    monkeypatch.setattr("ultimatetunes.podcasts.web.podcast_settings", lambda: settings)
    with TestClient(create_app(services=services)) as client:
        assert client.get("/healthz").status_code == 200
