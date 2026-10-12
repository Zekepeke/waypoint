"""Human-readable "why we picked this" strings (story 6i), most important first."""

from __future__ import annotations

from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate
from recommendation_system.scoring import components


MUST_VISIT_REASON = "On your must-visit list"


def _names(names: tuple[str, ...]) -> str:
    """'the Pietà', 'A and B', 'A, B and 2 more'."""
    if len(names) <= 2:
        return " and ".join(names)
    return f"{names[0]}, {names[1]} and {len(names) - 2} more"


def build_reasons(
    candidate: Candidate, breakdown: dict[str, float], style_label: Optional[str], config: RecommenderConfig
) -> list[str]:
    s = config.scoring
    place = candidate.place
    reasons: list[str] = []
    if candidate.must_visit:
        reasons.append(MUST_VISIT_REASON)
    if candidate.landmark:
        reasons.append("One of the area's top sights")
    if place.includes:
        reasons.append(f"Includes {_names(place.includes)}")
    if style_label:
        reasons.append(f"Matches your {style_label} preference")
    if place.notability >= s.strong_notability and not candidate.landmark:
        reasons.append("Widely known beyond the area")
    if candidate.detour_km is not None:
        reasons.append(f"{candidate.detour_km:.0f} km off your route")
    elif breakdown.get("proximity", 0) >= 0.75 and candidate.distance_from_center_km is not None:
        reasons.append(f"{candidate.distance_from_center_km:.1f} km from the center")
    return reasons[: s.max_reasons]


def build_meal_reasons(candidate: Candidate, local: set[str], config: RecommenderConfig) -> list[str]:
    s = config.scoring
    place = candidate.place
    reasons: list[str] = []
    if candidate.must_visit:
        reasons.append(MUST_VISIT_REASON)
    if place.notability > 0:
        reasons.append("A well-known local spot")
    served = sorted(components.cuisines(place, config) & local)
    if served:
        reasons.append(f"Local cuisine: {served[0].removesuffix('_restaurant').replace('_', ' ').title()}")
    if not place.brand and components.meal_completeness(candidate) == 1.0:
        reasons.append("Independent, with listed hours and website")
    return reasons[: s.max_reasons]
