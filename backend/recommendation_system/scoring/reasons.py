"""Human-readable "why we picked this" strings (story 6i), most important first."""

from __future__ import annotations

from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate
from recommendation_system.scoring import components


def _short_count(n: int) -> str:
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def build_reasons(
    candidate: Candidate, breakdown: dict[str, float], style_label: Optional[str], config: RecommenderConfig
) -> list[str]:
    s = config.scoring
    place = candidate.place
    reasons: list[str] = []
    if candidate.landmark:
        reasons.append("One of the area's top sights")
    if style_label:
        reasons.append(f"Matches your {style_label} preference")
    if place.rating is not None and place.rating >= s.strong_rating and place.user_rating_count >= s.strong_rating_min_reviews:
        reasons.append(f"{place.rating:.1f}★ from {_short_count(place.user_rating_count)} reviews")
    if candidate.detour_km is not None:
        reasons.append(f"{candidate.detour_km:.0f} km off your route")
    elif breakdown["proximity"] >= 0.75 and candidate.distance_from_center_km is not None:
        reasons.append(f"{candidate.distance_from_center_km:.1f} km from the center")
    return reasons[: s.max_reasons]


def build_meal_reasons(candidate: Candidate, local: set[str], config: RecommenderConfig) -> list[str]:
    s = config.scoring
    place = candidate.place
    reasons: list[str] = []
    if candidate.local_pick:
        reasons.append("A top pick for local food")
    served = sorted(components.cuisines(place, config) & local)
    if served:
        reasons.append(f"Local cuisine: {served[0].removesuffix('_restaurant').replace('_', ' ').title()}")
    if place.rating is not None and place.rating >= s.strong_rating and place.user_rating_count >= s.strong_rating_min_reviews:
        reasons.append(f"{place.rating:.1f}★ from {_short_count(place.user_rating_count)} reviews")
    return reasons[: s.max_reasons]
