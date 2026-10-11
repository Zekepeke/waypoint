"""The pipeline: search -> score -> allocate days -> schedule. No Firestore here (see api/service.py)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from recommendation_system import search
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import ScoredCandidate, SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.scheduling import PlanContext, plan_road_trip, plan_stay
from recommendation_system.schemas import Counts, Day, GenerateRequest, LatLngOut, LegOut, Recommendation, StopOut
from recommendation_system.schemas.conversion import to_recommendation
from recommendation_system.scoring import eligible, score_candidates


@dataclass
class GenerationResult:
    stops: list[StopOut]
    legs: list[LegOut]
    days: list[Day]
    recommendations: list[Recommendation]  # every scored place, in rank order
    counts: Counts
    places_requests: int
    pool: SearchPool  # what was searched, kept so it can be stored and re-planned later
    warnings: list[str] = field(default_factory=list)

    def suggestions(self, limit: int) -> list[Recommendation]:
        return [r for r in self.recommendations if r.status == "suggested"][:limit]


class _Segments:
    """Eligible places grouped by trip segment ("stop:1", "route", "start", "end"), split into activities and meals."""

    def __init__(self, scored: list[ScoredCandidate], ctx: PlanContext) -> None:
        meal_categories = set(ctx.config.meals.categories)
        self._by_name: dict[str, tuple[list[ScoredCandidate], list[ScoredCandidate]]] = {}
        for sc in eligible(scored):
            acts, meals = self._by_name.setdefault(sc.candidate.segment, ([], []))
            (meals if sc.category in meal_categories else acts).append(sc)

    def activities(self, name: str) -> list[ScoredCandidate]:
        return self._by_name.get(name, ([], []))[0]

    def meals(self, name: str) -> list[ScoredCandidate]:
        return self._by_name.get(name, ([], []))[1]


async def generate(
    request: GenerateRequest,
    client: PlacesClient,
    config: RecommenderConfig,
    pool: Optional[SearchPool] = None,
    now: Optional[datetime] = None,
) -> GenerationResult:
    """Full pipeline. Pass `pool` to re-plan from a stored search (no Places calls)."""
    if pool is None:
        pool = await search.build_pool(request, client, config)
    return plan(request, pool, config, now)


def plan(
    request: GenerateRequest, pool: SearchPool, config: RecommenderConfig, now: Optional[datetime] = None
) -> GenerationResult:
    now = now or datetime.now(timezone.utc)
    ctx = PlanContext.for_request(request, config)
    warnings = list(pool.warnings)
    scored = score_candidates(pool.candidates, search.effective_styles(request, config), config)
    segments = _Segments(scored, ctx)

    dates = [request.start_date + timedelta(days=i) for i in range(request.day_count)]

    if request.trip_type == "destination":
        stop_days = {0: len(dates)}
        top_k = config.road_trip.attractiveness_top_k
        attractiveness = {0: round(sum(sc.score for sc in segments.activities("stop:0")[:top_k]), 3)}
        days = plan_stay(dates, pool.stops[0], pool.bubbles, segments.activities("stop:0"),
                         segments.meals("stop:0"), ctx, 0)
        legs: list[LegOut] = []
    else:
        order, spots, destination = search.road_trip_roles(len(pool.stops), request.round_trip)
        days, legs, stop_days, attractiveness = plan_road_trip(pool, order, spots, destination, dates, segments,
                                                               ctx, warnings)

    for sc in scored:
        if sc.candidate.must_visit and sc.status != "scheduled" and sc.place.id not in ctx.used_meals:
            warnings.append(f"Couldn't fit {sc.place.name} into your plan: it isn't open while you're nearby. "
                            "Try other dates or a slower pace.")
    counts = Counts(total=len(scored))
    for sc in scored:
        setattr(counts, sc.status, getattr(counts, sc.status) + 1)
    stops = [
        StopOut(index=s.index, query=s.query, name=s.name, place_id=s.place_id,
                location=LatLngOut(lat=s.location.lat, lng=s.location.lng), radius_km=round(s.radius_km, 2),
                bubbles=s.bubble_count, days=stop_days.get(s.index, 0), attractiveness=attractiveness.get(s.index, 0.0))
        for s in pool.stops
    ]
    return GenerationResult(stops=stops, legs=legs, days=days,
                            recommendations=[to_recommendation(sc, now) for sc in scored],
                            counts=counts, places_requests=pool.places_requests, pool=pool, warnings=warnings)
