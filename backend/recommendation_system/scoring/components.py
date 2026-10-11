"""Each scoring component maps a candidate to [0, 1]. Add a new signal here (e.g. weather, story 6h),
give it a weight in defaults.yaml (scoring.weights), and add it to the breakdown in scorer.py.

The data is open (OpenStreetMap + Wikipedia/Wikidata), so fame is measured by Wikipedia coverage
(notability) and care by how well a place is documented (completeness), not by stars and reviews.
`quality` still reads ratings for when a ratings source is plugged in; without one it is a constant."""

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
    """Rating pulled toward prior_mean when there are few reviews (just prior_mean without ratings)."""
    s = config.scoring
    rating = place.rating if place.rating is not None else s.prior_mean
    votes = place.user_rating_count
    return (votes * rating + s.prior_votes * s.prior_mean) / (votes + s.prior_votes)


def quality(candidate: Candidate, config: RecommenderConfig) -> float:
    """Bayesian-averaged rating, 1-5 mapped onto 0-1."""
    return min(1.0, max(0.0, (_bayes_rating(candidate.place, config) - 1) / 4))


def notability(candidate: Candidate, cap: int) -> float:
    """How famous: Wikipedia language editions covering it, log-scaled, 1 at `cap` and above."""
    return min(1.0, math.log1p(candidate.place.notability) / math.log1p(cap))


def completeness(candidate: Candidate) -> float:
    """How well documented in open data: hours, website, a Wikidata entry, a photo. Established places
    that welcome visitors tend to have them; a plaque or a closed-down shop rarely does."""
    place = candidate.place
    return sum(map(bool, (place.opening_periods, place.website, place.wikidata, place.image_url))) / 4


def meal_completeness(candidate: Candidate) -> float:
    """Restaurants rarely have Wikidata entries or photos, so: hours, website, and a known cuisine."""
    place = candidate.place
    has_cuisine = any(t.endswith("_restaurant") and t != "restaurant" for t in place.types)
    return sum(map(bool, (place.opening_periods, place.website, has_cuisine))) / 3


def prominence(candidate: Candidate, config: RecommenderConfig) -> float:
    """Is this one of the place's famous sights? Strongest evidence: the landmark search returned it."""
    p = config.scoring.prominence
    if candidate.landmark:
        return p.landmark_search
    if "tourist_attraction" in candidate.place.types:
        return p.tourist_attraction_type
    return 0.0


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
    """Per segment, the local cuisines its meal spots serve: those of the segment's country in
    sources.local_cuisines that some spot there serves. Barcelona -> {"tapas_restaurant", "catalan_restaurant"}."""
    result: dict[str, set[str]] = {}
    for c in candidates:
        local = {f"{x}_restaurant" for x in config.sources.local_cuisines.get(c.place.country_code or "", [])}
        found = cuisines(c.place, config) & local
        if found:
            result.setdefault(c.segment, set()).update(found)
    return result


def _name_key(name: str) -> str:
    return " ".join(name.casefold().split())


def chain_names(candidates: list[Candidate], config: RecommenderConfig) -> set[str]:
    """Names that show up as several separate places in the pool: chains, not local spots (branches that
    OSM tags with a brand are caught by independent() directly)."""
    counts = Counter(_name_key(c.place.name) for c in candidates)
    return {name for name, n in counts.items() if n >= config.meal_scoring.chain_min_branches}


def meal_quality(candidate: Candidate, config: RecommenderConfig) -> float:
    """Bayesian rating with the 4-5 band stretched: quality_floor and below is 0, a perfect 5 is 1."""
    floor = config.meal_scoring.quality_floor
    return min(1.0, max(0.0, (_bayes_rating(candidate.place, config) - floor) / (5 - floor)))


def local_cuisine(candidate: Candidate, local: set[str], config: RecommenderConfig) -> float:
    return 1.0 if cuisines(candidate.place, config) & local else 0.0


def independent(candidate: Candidate, chains: set[str]) -> float:
    if candidate.place.brand:
        return 0.0
    return 0.0 if _name_key(candidate.place.name) in chains else 1.0
