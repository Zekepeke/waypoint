"""Steering the plan toward cheaper places when it doesn't fit the budget.

The planner itself is unchanged: expensive places just score lower, by strength * cost / reference (at most
budget.cost_penalty_cap of it), so the same search, sections, pillars and opening-hours checks pick free and
cheap places first. engine.plan tries budget.fit_strengths in turn, weakest first, until the plan fits, so the
plan that fits is the one changed least. Places and meals are measured against the same budget.price_reference_usd,
so a $30 dinner gives way to a $20 one as readily as a $10 ticket to a free sight. Must-visits are never
penalized: the traveler asked for them whatever they cost. Nor are the trip's headline sights (one per day): a
budget a little short shouldn't cost the Colosseum; when nothing else saves enough, the regular plan is kept and
the traveler is told what the trip needs.
"""

from __future__ import annotations

from recommendation_system.budget.pricing import Cost
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import ScoredCandidate


def headline_sights(scored: list[ScoredCandidate], days: int, config: RecommenderConfig) -> set[str]:
    """The trip's best activities, one per day (the Colosseum in Rome): what the trip is for, so fitting saves on
    everything else first. Never meals."""
    meal_categories = set(config.meals.categories)
    best = [sc for sc in scored if sc.status == "suggested" and sc.category not in meal_categories]
    return {sc.place.id for sc in best[:max(1, days)]}


def apply_price_penalty(
    scored: list[ScoredCandidate], costs: dict[str, Cost], strength: float, config: RecommenderConfig,
    protected: frozenset[str] = frozenset(),
) -> None:
    """Lower expensive places' scores and re-rank. Eligibility is left as scoring set it, so a day never runs
    short of places: a paid place can still be planned when nothing cheaper fits. `protected` places (the
    headline sights) keep their scores."""
    b = config.budget
    for sc in scored:
        cost = costs.get(sc.place.id)
        if sc.candidate.must_visit or sc.place.id in protected or cost is None or cost.usd <= 0:
            continue
        penalty = strength * min(b.cost_penalty_cap, cost.usd / b.price_reference_usd)
        sc.score = round(max(0.0, sc.score - penalty), 3)
        sc.breakdown["budget"] = -round(penalty, 3)
    scored.sort(key=lambda sc: (-sc.score, -sc.place.notability, sc.place.id))
    for rank, sc in enumerate(scored, start=1):
        sc.rank = rank


def note_free_places(scored: list[ScoredCandidate], costs: dict[str, Cost], config: RecommenderConfig) -> None:
    """When the plan was fitted to a budget, say so on the free places it leaned on."""
    meal_categories = set(config.meals.categories)
    for sc in scored:
        cost = costs.get(sc.place.id)
        if cost is not None and cost.usd == 0 and sc.category not in meal_categories and sc.status == "scheduled":
            sc.reasons = [*sc.reasons, "Free to visit, which keeps the trip within your budget"]
