"""Time and travel helpers. Times are minutes after midnight."""

from __future__ import annotations

import math
from datetime import date
from typing import Optional, Sequence

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, ScoredCandidate
from recommendation_system.schemas import Activity, LatLngOut


def clock(minutes: int) -> str:
    minutes = max(0, min(minutes, 24 * 60 - 1))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def round_up(minutes: float, step: int) -> int:
    return int(math.ceil(minutes / step) * step) if step > 0 else int(math.ceil(minutes))


def travel_minutes(a: LatLng, b: LatLng, config: RecommenderConfig) -> int:
    """Estimated door-to-door time: walking for short hops, city driving otherwise. A Routes
    matrix-backed estimate (story 6f) can replace this without touching the callers."""
    t = config.travel
    km = geo.haversine_km(a, b) * t.detour_factor
    if km < 0.05:
        return 0
    speed = t.walk_kmh if km <= t.walk_max_km else t.city_drive_kmh
    return round_up(km / speed * 60, t.round_to_min)


def detour_minutes(sc: ScoredCandidate, config: RecommenderConfig) -> int:
    """One-way time from the route to a place along it."""
    km = (sc.candidate.detour_km or 0) * config.travel.detour_factor
    return round_up(km / config.travel.city_drive_kmh * 60, config.travel.round_to_min)


def visit_minutes(sc: ScoredCandidate, config: RecommenderConfig) -> int:
    """How long seeing the place takes, by what it is (config visit_minutes: a statue is seen in minutes, a castle
    takes an hour and a half). A world-famous one (strong_notability Wikipedia editions) is given at least its
    category's time: the Statue of Liberty is a statue, but not a quarter-hour stop."""
    place = sc.place
    minutes = config.visit_minutes(sc.category, place.primary_type, place.summary, place.name)
    if place.notability >= config.scoring.strong_notability:
        minutes = max(minutes, config.duration_of(sc.category))
    return minutes


def sunday_weekday(d: date) -> int:
    """Opening periods number days 0 = Sunday; Python's weekday() is 0 = Monday."""
    return (d.weekday() + 1) % 7


def earliest_open(sc: ScoredCandidate, day: date, t: int, duration: int, latest_end: int, step: int,
                  blocked: Sequence[tuple[int, int]] = ()) -> Optional[int]:
    """First start >= t at which the place is open for the whole visit, finishing by latest_end, and the visit
    overlaps none of the `blocked` windows (an outdoor place in the day's rainy hours: weather_rules.py)."""
    wday = sunday_weekday(day)
    start = t
    while start + duration <= latest_end:
        clash = next((end for begin, end in blocked if start < end and begin < start + duration), None)
        if clash is not None:
            start = round_up(clash, step)  # after the rain
            continue
        if sc.place.is_open_for(wday, start, start + duration):
            return start
        start = round_up(start + 1, step)
    return None


def nearest_neighbor_order(items: list[ScoredCandidate]) -> list[ScoredCandidate]:
    """Start at the best-ranked place, then always go to the closest remaining one."""
    if not items:
        return []
    remaining = sorted(items, key=lambda sc: sc.rank)
    route = [remaining.pop(0)]
    while remaining:
        here = route[-1].place.location
        nxt = min(remaining, key=lambda sc: geo.haversine_km(here, sc.place.location))
        remaining.remove(nxt)
        route.append(nxt)
    return route


def to_activity(sc: ScoredCandidate, start: int, end: int, travel: int, is_meal: bool = False) -> Activity:
    return Activity(
        place_id=sc.place.id,
        name=sc.place.name,
        category=sc.category,
        start_time=clock(start),
        end_time=clock(end),
        is_meal=is_meal,
        travel_minutes_from_previous=travel,
        score=sc.score,
        reasons=sc.reasons,
        location=LatLngOut(lat=sc.place.location.lat, lng=sc.place.location.lng),
        rating=sc.place.rating,  # None with open data (no ratings source yet)
        user_rating_count=sc.place.user_rating_count,
        image_url=sc.place.image_url,  # Wikimedia Commons photo, when Wikipedia has one
        image_credit=sc.place.image_credit,
        image_credit_url=sc.place.image_credit_url,
        photo_checked=sc.place.photo_checked,
        must_visit=sc.candidate.must_visit,
        types=list(sc.place.types),
        primary_type=sc.place.primary_type,
        address=sc.place.address,
        website=sc.place.website,
        phone=sc.place.phone,
        opening_hours=sc.place.opening_hours,
        hours_source=sc.place.hours_source,
        summary=sc.place.summary,
    )


def placeholder_meal(name: str, start: int, end: int) -> Activity:
    return Activity(name=name, category="meal", start_time=clock(start), end_time=clock(end), is_meal=True)
