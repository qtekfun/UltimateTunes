# SPDX-FileCopyrightText: 2026 UltimateTunes contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Eviction: least recently used first, never inside the grace period or leased, and the total
ends under the budget whenever the protected copies allow it (seeded random cases)."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from ultimatetunes.ipod.derived_core.eviction import Candidate, plan_eviction

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
GRACE = timedelta(hours=1)


def cand(name: str, size: int, age_h: float, *, leased: bool = False) -> Candidate:
    return Candidate(name, "a" * 64, size, NOW - timedelta(hours=age_h), leased)


def names(plan_evict: tuple[Candidate, ...]) -> list[str]:
    return [c.track_id for c in plan_evict]


def test_nothing_to_do_within_budget() -> None:
    plan = plan_eviction(
        [cand("a", 10, 5), cand("b", 10, 9)], budget_bytes=20, min_age=GRACE, now=NOW
    )
    assert (plan.evict, plan.total_before, plan.total_after, plan.within_budget) == (
        (),
        20,
        20,
        True,
    )


def test_no_candidates_is_an_empty_plan() -> None:
    plan = plan_eviction([], budget_bytes=0, min_age=GRACE, now=NOW)
    assert (plan.evict, plan.total_after, plan.within_budget) == ((), 0, True)


def test_least_recently_used_goes_first_and_it_stops_at_the_budget() -> None:
    rows = [cand("new", 10, 2), cand("old", 10, 30), cand("mid", 10, 10)]
    plan = plan_eviction(rows, budget_bytes=20, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["old"]
    assert (plan.total_before, plan.total_after, plan.within_budget) == (30, 20, True)
    plan = plan_eviction(rows, budget_bytes=5, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["old", "mid", "new"]
    assert (plan.total_after, plan.within_budget) == (0, True)


def test_equal_use_prefers_the_bigger_then_the_key() -> None:
    rows = [cand("b", 10, 5), cand("a", 10, 5), cand("big", 50, 5)]
    plan = plan_eviction(rows, budget_bytes=20, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["big"]
    plan = plan_eviction(rows[:2], budget_bytes=10, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["a"]
    twin = [Candidate("a", "b" * 64, 10, NOW - timedelta(hours=5)), cand("a", 10, 5)]
    plan = plan_eviction(twin, budget_bytes=10, min_age=GRACE, now=NOW)
    assert [c.source_sha256 for c in plan.evict] == ["a" * 64]


def test_a_copy_used_within_the_grace_period_is_never_chosen() -> None:
    rows = [cand("fresh", 100, 0.5), cand("old", 10, 20)]
    plan = plan_eviction(rows, budget_bytes=0, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["old"]
    assert (plan.total_after, plan.within_budget) == (100, False)


def test_the_grace_boundary_is_inclusive_of_old_enough() -> None:
    plan = plan_eviction([cand("edge", 10, 1)], budget_bytes=0, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["edge"]
    plan = plan_eviction([cand("edge", 10, 0.99)], budget_bytes=0, min_age=GRACE, now=NOW)
    assert plan.evict == ()


def test_a_leased_copy_is_never_chosen() -> None:
    rows = [cand("held", 100, 99, leased=True), cand("free", 10, 20)]
    plan = plan_eviction(rows, budget_bytes=0, min_age=GRACE, now=NOW)
    assert names(plan.evict) == ["free"]
    assert (plan.total_after, plan.within_budget) == (100, False)


@pytest.mark.parametrize(
    ("budget", "grace", "size"),
    [(-1, GRACE, 1), (0, timedelta(seconds=-1), 1), (0, GRACE, -1)],
)
def test_negative_inputs_are_refused(budget: int, grace: timedelta, size: int) -> None:
    with pytest.raises(ValueError, match="negative"):
        plan_eviction([cand("a", size, 5)], budget_bytes=budget, min_age=grace, now=NOW)


def random_case(rng: random.Random) -> tuple[list[Candidate], int, timedelta]:
    rows = [
        Candidate(
            f"t{i}",
            f"{rng.randrange(16):x}" * 64,
            rng.choice([0, 1, 5, 100, rng.randrange(10_000)]),
            NOW - timedelta(minutes=rng.randrange(0, 3000)),
            rng.random() < 0.15,
        )
        for i in range(rng.randrange(0, 40))
    ]
    return rows, rng.randrange(0, 20_000), timedelta(minutes=rng.randrange(0, 600))


def test_properties_over_random_cases() -> None:
    rng = random.Random(61)  # noqa: S311 - seeded: a failure reproduces
    for _ in range(2000):
        rows, budget, grace = random_case(rng)
        plan = plan_eviction(rows, budget_bytes=budget, min_age=grace, now=NOW)
        chosen = set(plan.evict)
        protected = [r for r in rows if r.leased or NOW - r.last_used_at < grace]
        protected_total = sum(r.size_bytes for r in protected)
        total = sum(r.size_bytes for r in rows)
        assert plan.total_before == total
        assert plan.total_after == total - sum(r.size_bytes for r in chosen)
        assert len(chosen) == len(plan.evict)  # no copy chosen twice
        assert chosen <= set(rows)
        assert not chosen & set(protected)
        # Under budget whenever the protected copies fit in it.
        if protected_total <= budget:
            assert plan.total_after <= budget
            assert plan.within_budget
        assert plan.within_budget == (plan.total_after <= budget)
        # As little as possible: dropping the last chosen copy would leave it over budget.
        if plan.evict:
            assert plan.total_after + plan.evict[-1].size_bytes > budget
        # Least recently used first: nothing kept and evictable is older than what was evicted.
        kept = [r for r in rows if r not in chosen and r not in protected]
        if plan.evict and kept:
            assert max(c.last_used_at for c in plan.evict) <= min(r.last_used_at for r in kept)
        # With every copy evictable and a budget of 0 everything goes.
    everything = [cand(f"t{i}", 7, 5 + i) for i in range(10)]
    assert len(plan_eviction(everything, budget_bytes=0, min_age=GRACE, now=NOW).evict) == 10
