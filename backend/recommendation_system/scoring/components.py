"""Each scoring component maps a candidate to [0, 1]. Add a new signal here (e.g. weather, story 6h),
give it a weight in defaults.yaml (scoring.weights), and add it to the breakdown in scorer.py."""

from __future__ import annotations

import math
from collections import Counter
from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate, Place


def style_match(candidate: Candidate, styles: list[str], config: RecommenderConfig) -> tuple[float, Optional[str]]:
    """(affinity, label of the style that matched best). Primary-type matches beat secondary ones."""
    place = candidate.place
    best, best_label = 0.0, None
    for style in styles:
        style_cfg = config.styles[style]
        types = {t for c in style_cfg.categories for t in config.categories[c].types}
        if place.primary_type in types:
            affinity = config.scoring.primary_type_affinity
        elif types.intersection(place.types):
            affinity = config.scoring.secondary_type_affinity
        else:
            continue
        if affinity > best:
            best, best_label = affinity, style_cfg.label
    return best, best_label


def _bayes_rating(place: Place, config: RecommenderConfig) -> float:
    """Rating pulled toward prior_mean when there are few reviews."""
    s = config.scoring
    rating = place.rating if place.rating is not None else s.prior_mean
    votes = place.user_rating_count
    return (votes * rating + s.prior_votes * s.prior_mean) / (votes + s.prior_votes)


def quality(candidate: Candidate, config: RecommenderConfig) -> float:
    """Bayesian-averaged rating, 1-5 mapped onto 0-1."""
    return min(1.0, max(0.0, (_bayes_rating(candidate.place, config) - 1) / 4))


def prominence(candidate: Candidate, config: RecommenderConfig) -> float:
    """Is this one of the place's famous sights? Strongest evidence: a "top attractions" search returned it."""
    p = config.scoring.prominence
    if candidate.landmark:
        return p.landmark_search
    if "tourist_attraction" in candidate.place.types:
        return p.tourist_attraction_type
    return 0.0


def popularity(candidate: Candidate, config: RecommenderConfig) -> float:
    cap = config.scoring.popularity_cap_reviews
    return min(1.0, math.log1p(candidate.place.user_rating_count) / math.log1p(cap))


def proximity(candidate: Candidate) -> float:
    """1 at the stop's center (or on the route), falling to 0 at the edge of the searched area."""
    radius = candidate.area_radius_km or 0
    if radius <= 0:
        return 1.0
    distance = candidate.detour_km if candidate.leg_index is not None else candidate.distance_from_center_km
    return min(1.0, max(0.0, 1 - (distance or 0) / radius))



# --- Meal spots (scoring.meal_scoring) ---

def cuisines(place: Place, config: RecommenderConfig) -> set[str]:
    """The cuisine types a place serves: "spanish_restaurant", but not plain "restaurant" or "cafe"."""
    generic = set(config.meal_scoring.generic_types)
    types = [*place.types, place.primary_type] if place.primary_type else list(place.types)
    return {t for t in types if t.endswith("_restaurant") and t not in generic}


def local_cuisines(candidates: list[Candidate], config: RecommenderConfig) -> dict[str, set[str]]:
    """Per segment, the cuisines its local picks have in common (at least local_cuisine_min_share of
    the picks that name a cuisine, and at least two of them). Barcelona -> {"spanish_restaurant", ...}."""
    m = config.meal_scoring
    served: dict[str, list[set[str]]] = {}
    for c in candidates:
        found = cuisines(c.place, config) if c.local_pick else set()
        if found:
            served.setdefault(c.segment, []).append(found)
    result: dict[str, set[str]] = {}
    for segment, picks in served.items():
        counts = Counter(t for found in picks for t in found)
        common = [t for t, n in counts.most_common() if n >= 2 and n / len(picks) >= m.local_cuisine_min_share]
        result[segment] = set(common[: m.max_local_cuisines])
    return result


def _name_key(name: str) -> str:
    return " ".join(name.casefold().split())


def chain_names(candidates: list[Candidate], config: RecommenderConfig) -> set[str]:
    """Names that show up as several separate places in the pool: chains, not local spots."""
    counts = Counter(_name_key(c.place.name) for c in candidates)
    return {name for name, n in counts.items() if n >= config.meal_scoring.chain_min_branches}


def meal_quality(candidate: Candidate, config: RecommenderConfig) -> float:
    """Bayesian rating with the 4-5 band stretched: quality_floor and below is 0, a perfect 5 is 1."""
    floor = config.meal_scoring.quality_floor
    return min(1.0, max(0.0, (_bayes_rating(candidate.place, config) - floor) / (5 - floor)))


def meal_popularity(candidate: Candidate, config: RecommenderConfig) -> float:
    cap = config.meal_scoring.popularity_cap_reviews
    return min(1.0, math.log1p(candidate.place.user_rating_count) / math.log1p(cap))


def local_cuisine(candidate: Candidate, local: set[str], config: RecommenderConfig) -> float:
    return 1.0 if cuisines(candidate.place, config) & local else 0.0


def independent(candidate: Candidate, chains: set[str]) -> float:
    return 0.0 if _name_key(candidate.place.name) in chains else 1.0
