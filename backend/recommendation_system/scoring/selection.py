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


def limit_categories(scored: list[ScoredCandidate], day_count: int, config: RecommenderConfig) -> None:
    """Few places of the limited categories (scoring.limited_categories: churches, temples, mosques): only the
    famous ones stay eligible, and at most one per `per_days` days of the trip, the most famous first. The rest are
    set below the threshold, so they're neither planned nor suggested. A must-visit and a world-famous one
    (iconic_notability) always stay, and count toward the cap."""
    import math

    for category, limit in config.scoring.limited_categories.items():
        allowed = max(1, math.ceil(max(1, day_count) / limit.per_days))
        places = [sc for sc in scored if sc.category == category and sc.status in ("suggested", "scheduled")]
        kept = sum(1 for sc in places if sc.candidate.must_visit)
        for sc in sorted(places, key=lambda sc: (-sc.place.notability, -sc.score, sc.place.id)):
            if sc.candidate.must_visit:
                continue
            iconic = sc.place.notability >= limit.iconic_notability
            if iconic or (sc.place.notability >= limit.min_notability and kept < allowed):
                kept += 1
            else:
                sc.status = "below_threshold"
