# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which derived copies to delete to stay under a byte budget (pure, no IO).

Least recently used first. Two kinds of copy are never chosen: one used within the grace
period (`min_age`, so a copy a sync is about to download is not deleted under it) and one with
an active lease. The copies kept for those reasons still count toward the total, so the plan
reaches the budget only when the protected copies fit in it (`Plan.within_budget`). Nothing
is chosen once the total is within budget: the plan deletes as little as it can.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Candidate:
    """A ready copy: its key, its size and when it was last asked for."""

    track_id: str
    source_sha256: str
    size_bytes: int
    last_used_at: datetime
    leased: bool = False


@dataclass(frozen=True)
class Plan:
    evict: tuple[Candidate, ...]
    total_before: int
    total_after: int
    within_budget: bool


def plan_eviction(
    candidates: Iterable[Candidate],
    *,
    budget_bytes: int,
    min_age: timedelta,
    now: datetime,
) -> Plan:
    if budget_bytes < 0 or min_age < timedelta(0):
        raise ValueError("the budget and the grace period cannot be negative")
    rows = list(candidates)
    if any(row.size_bytes < 0 for row in rows):
        raise ValueError("sizes cannot be negative")
    total = sum(row.size_bytes for row in rows)
    chosen: list[Candidate] = []
    # Oldest use first; among equals the biggest (fewer deletions), then the key (stable).
    order = sorted(
        (row for row in rows if not row.leased and now - row.last_used_at >= min_age),
        key=lambda row: (row.last_used_at, -row.size_bytes, row.track_id, row.source_sha256),
    )
    remaining = total
    for row in order:
        if remaining <= budget_bytes:
            break
        chosen.append(row)
        remaining -= row.size_bytes
    return Plan(tuple(chosen), total, remaining, remaining <= budget_bytes)
