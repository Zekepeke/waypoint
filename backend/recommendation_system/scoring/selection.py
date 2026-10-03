"""Picks the top N eligible places for a stretch of the trip, where N is what the schedule can hold."""

from __future__ import annotations

from collections import Counter

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import ScoredCandidate


def eligible(scored: list[ScoredCandidate]) -> list[ScoredCandidate]:
    """At or above the threshold, best first (scoring already sorted them)."""
    return [sc for sc in scored if sc.status in ("suggested", "scheduled")]


def select_top(
    candidates: list[ScoredCandidate], capacity: int, days: int, config: RecommenderConfig
) -> list[ScoredCandidate]:
    """Greedy pick by effective score with a per-category diversity penalty.

    Effective score = score - penalty * floor(already_picked_in_category / days): each day can
    hold one place of every category before repeats start to cost anything.
    """
    picked: list[ScoredCandidate] = []
    counts: Counter[str] = Counter()
    remaining = list(candidates)
    days = max(1, days)
    penalty = config.selection.diversity_penalty

    while remaining and len(picked) < capacity:
        best = max(remaining, key=lambda sc: (sc.score - penalty * (counts[sc.category] // days), -sc.rank))
        remaining.remove(best)
        picked.append(best)
        counts[best.category] += 1
    return picked
