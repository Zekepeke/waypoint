"""A trip's styles worked out from its plan, for a trip made without choosing any: what Browse Trips files it under
(its style filter, Suggested for You). Pure and in memory: counts the plan's visits, no lookups.

Each visit (not a meal, and of a known category) counts toward its category's one style (config inferred_styles). A style makes up at least
MIN_SHARE of the visits to count, and at most MAX_STYLES are kept, the biggest share first. A plan with fewer than
MIN_VISITS visits is too small to say: no styles, rather than a guess.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import Day

MIN_VISITS = 4
MIN_SHARE = 0.25
MAX_STYLES = 3


def derive_styles(days: Iterable[Day], config: RecommenderConfig) -> list[str]:
    counts: Counter[str] = Counter()
    visits = 0
    for day in days:
        for activity in day.activities:
            if activity.is_meal or activity.category not in config.categories:
                continue  # meals and placeholders ("Lunch on the road") say nothing about the trip's kind
            visits += 1
            style = config.inferred_styles.get(activity.category)
            if style:
                counts[style] += 1
    if visits < MIN_VISITS:
        return []
    kept = [(n / visits, style) for style, n in counts.items() if n / visits >= MIN_SHARE]
    kept.sort(key=lambda share_style: (-share_style[0], share_style[1]))
    return [style for _, style in kept[:MAX_STYLES]]
