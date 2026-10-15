"""Scores every candidate 0-5 against the trip's preferences.

score = 5 * sum(weight_i * component_i), with the components in components.py. Activities use
scoring.weights; meal spots use meal_scoring.weights, which favor the area's own food over
chains (defaults.yaml).
"""

from __future__ import annotations

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate, ScoredCandidate
from recommendation_system.scoring import components
from recommendation_system.scoring.reasons import build_meal_reasons, build_reasons


def score_candidates(
    candidates: list[Candidate], styles: list[str], config: RecommenderConfig
) -> list[ScoredCandidate]:
    """Scores, statuses (suggested / below_threshold) and ranks every candidate, best first.

    "suggested" here means "eligible"; scheduling later promotes some of them to "scheduled".
    An activity matching none of the chosen styles is never eligible (scoring.require_style_match),
    unless it's one of the place's headline sights. Must-visits are always eligible, whatever their score.
    """
    s = config.scoring
    weights = s.weights.model_dump()
    meal_categories = set(config.meals.categories)
    local = components.local_cuisines(candidates, config)
    chains = components.chain_names(candidates, config)
    scored: list[ScoredCandidate] = []

    for candidate in candidates:
        if candidate.category in meal_categories:
            scored.append(_score_meal(candidate, local.get(candidate.segment, set()), chains, config, styles))
            continue
        style, style_label = components.style_match(candidate, styles, config)
        breakdown = {
            "style": style,
            "notability": components.notability(candidate, s.notability_cap),
            "prominence": components.prominence(candidate, config),
            "completeness": components.completeness(candidate),
            "proximity": components.proximity(candidate),
            "quality": components.quality(candidate, config),
        }
        score = 5 * sum(weights[k] * v for k, v in breakdown.items())
        breakdown = _shown(breakdown, weights)
        # Headline sights are always in play; other activities must match a chosen style.
        matches = style > 0 or candidate.landmark or not s.require_style_match
        eligible = candidate.must_visit or (score >= s.threshold and matches)
        scored.append(ScoredCandidate(
            candidate=candidate,
            score=round(score, 3),
            breakdown={k: round(v, 3) for k, v in breakdown.items()},
            reasons=build_reasons(candidate, breakdown, style_label, config, styles),
            status="suggested" if eligible else "below_threshold",
        ))

    ranked = sorted(scored, key=lambda sc: (-sc.score, -sc.place.notability, sc.place.id))
    for rank, sc in enumerate(ranked, start=1):
        sc.rank = rank
    return ranked


def _shown(breakdown: dict[str, float], weights: dict[str, float]) -> dict[str, float]:
    """The breakdown without zero-weight components (ratings, until a source has them): they're constants."""
    return {k: v for k, v in breakdown.items() if weights[k] > 0}


def _score_meal(candidate: Candidate, local: set[str], chains: set[str], config: RecommenderConfig,
                styles: list[str]) -> ScoredCandidate:
    """Meals are always planned, whatever the styles, so only the meal threshold decides eligibility."""
    m = config.meal_scoring
    breakdown = {
        "local_cuisine": components.local_cuisine(candidate, local, config),
        "notability": components.notability(candidate, m.notability_cap),
        "completeness": components.meal_completeness(candidate),
        "independent": components.independent(candidate, chains),
        "proximity": components.proximity(candidate),
        "quality": components.meal_quality(candidate, config),
    }
    weights = m.weights.model_dump()
    score = 5 * sum(weights[k] * v for k, v in breakdown.items())
    breakdown = _shown(breakdown, weights)
    return ScoredCandidate(
        candidate=candidate,
        score=round(score, 3),
        breakdown={k: round(v, 3) for k, v in breakdown.items()},
        reasons=build_meal_reasons(candidate, local, config, styles),
        status="suggested" if candidate.must_visit or score >= m.threshold else "below_threshold",
    )
