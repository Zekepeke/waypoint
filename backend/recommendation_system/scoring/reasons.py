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
    candidate: Candidate, breakdown: dict[str, float], style_label: Optional[str], config: RecommenderConfig,
    styles: Optional[list[str]] = None,
) -> list[str]:
    """Most important first. The first is always how the place lines up with the traveler's preferences (the
    planner shows it next to the place's score), so it's never cut by max_reasons."""
    s = config.scoring
    place = candidate.place
    if candidate.must_visit:
        preference = MUST_VISIT_REASON
    elif style_label:
        preference = f"Matches your {style_label} preference"
    elif candidate.landmark and styles:
        preference = "One of the area's top sights, outside the styles you picked"
    elif candidate.landmark:
        preference = "One of the area's top sights"
    else:
        preference = "Fits the trip you described"
    reasons: list[str] = [preference]
    if candidate.landmark and not preference.startswith("One of the area's top sights"):
        reasons.append("One of the area's top sights")
    if place.includes:
        reasons.append(f"Includes {_names(place.includes)}")
    if place.notability >= s.strong_notability and not candidate.landmark:
        reasons.append("Widely known beyond the area")
    if candidate.detour_km is not None:
        reasons.append(f"{candidate.detour_km:.0f} km off your route")
    elif breakdown.get("proximity", 0) >= 0.75 and candidate.distance_from_center_km is not None:
        reasons.append(f"{candidate.distance_from_center_km:.1f} km from the center")
    return reasons[: s.max_reasons]


def build_meal_reasons(candidate: Candidate, local: set[str], config: RecommenderConfig,
                       styles: Optional[list[str]] = None) -> list[str]:
    """Most important first; the first is always how the spot lines up with the traveler's preferences. Meals
    are planned on every trip, so a meal spot matches the food preference when it was picked, and is otherwise
    a meal stop."""
    s = config.scoring
    place = candidate.place
    served = sorted(components.cuisines(place, config) & local)
    cuisine = served[0].removesuffix("_restaurant").replace("_", " ").title() if served else None
    if candidate.must_visit:
        preference = MUST_VISIT_REASON
    elif styles and "food" in styles and "food" in config.styles:
        preference = f"Matches your {config.styles['food'].label} preference"
    else:
        preference = "Planned as a meal stop"
    if cuisine and not candidate.must_visit:
        preference += f": local {cuisine} cuisine"
    reasons: list[str] = [preference]
    if place.notability > 0:
        reasons.append("A well-known local spot")
    if not place.brand and components.meal_completeness(candidate) == 1.0:
        reasons.append("Independent, with listed hours and website")
    return reasons[: s.max_reasons]
