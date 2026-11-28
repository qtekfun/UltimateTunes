# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Expiry rules of downloaded episodes (docs/podcasts.md, "Expiry"). Pure: no database, no
files, no clock of its own. `expirer` applies them. Critical module: 100 % covered.

A file someone keeps is never freed. Otherwise it is freed:
- `played`: every follower of the show has played it, `played_days` ago. A show nobody follows
  has no such moment: only the two rules below free its episodes.
- `age`: it was downloaded `max_age_days` ago.
- `size`: what is left is over `max_bytes`; the oldest downloads go until it is not. Kept files
  count towards the total, so it can stay over.

`played_days` counts from the later of the last follower's mark and the download: an episode
downloaded again after it was played is not freed under the listener's feet.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

DEFAULT_PLAYED_DAYS = 7
DEFAULT_MAX_AGE_DAYS = 90
MAX_DAYS = 3650

Reason = Literal["played", "age", "size"]


@dataclass(frozen=True)
class Policy:
    """The admin's numbers. `max_bytes` None: no size limit."""

    played_days: int = DEFAULT_PLAYED_DAYS
    max_age_days: int = DEFAULT_MAX_AGE_DAYS
    max_bytes: int | None = None


@dataclass(frozen=True)
class Downloaded:
    """A downloaded episode, as the rules see it. `played_by`: how many of its show's
    `followers` have it as played; `last_played`: the newest of those marks."""

    episode_id: str
    path: str
    size_bytes: int
    downloaded_at: datetime
    kept: bool
    followers: int
    played_by: int
    last_played: datetime | None


@dataclass(frozen=True)
class Expired:
    episode_id: str
    path: str
    size_bytes: int
    reason: Reason


def reason_of(episode: Downloaded, policy: Policy, now: datetime) -> Reason | None:
    """Why this file goes on its own account (`played` or `age`), or None."""
    if episode.kept:
        return None
    everyone = episode.followers > 0 and episode.played_by >= episode.followers
    if everyone and episode.last_played is not None:
        since = max(episode.last_played, episode.downloaded_at)
        if now - since >= timedelta(days=policy.played_days):
            return "played"
    if now - episode.downloaded_at >= timedelta(days=policy.max_age_days):
        return "age"
    return None


def plan(episodes: Iterable[Downloaded], policy: Policy, now: datetime) -> list[Expired]:
    """The files to free now, oldest download first."""
    oldest_first = sorted(episodes, key=lambda e: (e.downloaded_at, e.episode_id))
    reasons: dict[str, Reason] = {}
    for episode in oldest_first:
        reason = reason_of(episode, policy, now)
        if reason is not None:
            reasons[episode.episode_id] = reason
    if policy.max_bytes is not None:
        total = sum(e.size_bytes for e in oldest_first if e.episode_id not in reasons)
        for episode in oldest_first:
            if total <= policy.max_bytes:
                break
            if episode.kept or episode.episode_id in reasons:
                continue
            reasons[episode.episode_id] = "size"
            total -= episode.size_bytes
    return [
        Expired(e.episode_id, e.path, e.size_bytes, reasons[e.episode_id])
        for e in oldest_first
        if e.episode_id in reasons
    ]
