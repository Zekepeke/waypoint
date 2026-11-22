"""Which places weather matters for, and what a day's weather allows (config `weather:`).

- Needs daylight: parks, nature, beaches and viewpoints (not a visitor center): planned to end daylight_margin_min
  before sunset, on any day whose sunset is known.
- Outdoor: those, plazas, and landmarks whose one-line summary names an outdoor kind (a statue, a bridge). On a
  forecast (or override) day, kept out of its rainy hours, and what a rainy date trades away (stay.py).

Worked out from what the place already has (category, types, summary), so stored pools need no migration. A typical
day (what the date is usually like) never moves or blocks anything: only its sunset is used.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import ScoredCandidate
from recommendation_system.schemas import DayWeather

Window = tuple[int, int]  # minutes after midnight, [start, end)


@lru_cache(maxsize=8)
def _kinds_pattern(kinds: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"\b(" + "|".join(re.escape(k) for k in kinds) + r")\b", re.IGNORECASE)


def _indoor_type(sc: ScoredCandidate, config: RecommenderConfig) -> bool:
    indoor = set(config.weather.indoor_types)
    return sc.place.primary_type in indoor or bool(indoor.intersection(sc.place.types))


def _names_a(sc: ScoredCandidate, kinds: list[str]) -> bool:
    """Whether the place's one-line summary or its name names one of the kinds, as whole words ("Medieval castle in
    Oslo" is Akershus Fortress; a stamp battery has no summary at all)."""
    text = " ".join(t for t in (sc.place.summary, sc.place.name) if t)
    return bool(kinds and text and _kinds_pattern(tuple(kinds)).search(text))


def _kinds_for(sc: ScoredCandidate, config: RecommenderConfig) -> list[str]:
    """The kinds that make a place of this category outdoor: a landmark's, or a museum's open-air ones."""
    rules = config.weather
    if sc.category in rules.outdoor_landmark_categories:
        return rules.outdoor_kinds
    return rules.outdoor_museum_kinds if sc.category == "museum" else []


def needs_daylight(sc: ScoredCandidate, config: RecommenderConfig) -> bool:
    if _indoor_type(sc, config):
        return False
    rules = config.weather
    if sc.category in rules.daylight_categories:
        return True
    kinds = _kinds_for(sc, config)
    return bool(kinds) and _names_a(sc, [k for k in rules.daylight_kinds if k in kinds])


def is_outdoor(sc: ScoredCandidate, config: RecommenderConfig) -> bool:
    rules = config.weather
    if needs_daylight(sc, config):
        return True
    if _indoor_type(sc, config):
        return False
    if sc.category in rules.outdoor_categories:
        return True
    if sc.place.primary_type in rules.outdoor_types or set(rules.outdoor_types).intersection(sc.place.types):
        return True
    return _names_a(sc, _kinds_for(sc, config))


def outdoor_share(places: list[ScoredCandidate], config: RecommenderConfig) -> float:
    return sum(is_outdoor(sc, config) for sc in places) / len(places) if places else 0.0


def is_forecast(weather: Optional[DayWeather]) -> bool:
    """Whether the weather is a forecast (or a developer's override): only those move or block anything."""
    return weather is not None and weather.source in ("forecast", "override")


def rain_chance(weather: Optional[DayWeather]) -> float:
    if weather is None:
        return 0.0
    chance = weather.max_precipitation_chance
    return float(chance if chance is not None else weather.precipitation_likelihood or 0.0)


def rainy_windows(weather: Optional[DayWeather]) -> list[Window]:
    """The day's rainy hours as windows, merged; none unless the weather is a forecast."""
    if not is_forecast(weather):
        return []
    windows: list[Window] = []
    for hour in sorted(set(weather.rainy_hours)):  # type: ignore[union-attr]
        if windows and windows[-1][1] == hour * 60:
            windows[-1] = (windows[-1][0], hour * 60 + 60)
        else:
            windows.append((hour * 60, hour * 60 + 60))
    return windows


def _clock_minutes(value: Optional[str]) -> Optional[int]:
    """"2026-12-19T16:31" (or "16:31") as minutes after midnight."""
    if not value:
        return None
    clock = value.split("T")[-1]
    try:
        hours, minutes = clock.split(":")[:2]
        return int(hours) * 60 + int(minutes)
    except ValueError:
        return None


def sunset_minutes(weather: Optional[DayWeather]) -> Optional[int]:
    return _clock_minutes(weather.sunset) if weather is not None else None
