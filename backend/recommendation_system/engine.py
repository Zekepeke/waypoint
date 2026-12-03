"""The pipeline: search -> score -> allocate days -> schedule. No Firestore here (see api/service.py)."""

from __future__ import annotations

import asyncio
import functools
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional, Sequence

from recommendation_system import budget, search
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate, Place, ResolvedStop, ScoredCandidate, SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.scheduling import PlanContext, plan_road_trip, plan_stay
from recommendation_system.scheduling.pinned import FixedBlock, blocks_by_day, is_venue, skipped_meal_warnings
from recommendation_system.scheduling.flights import arrivals, transit_title
from recommendation_system.scheduling.hub_trip import departure_day, plan_hub_trip, transit_days
from recommendation_system.schemas import (
    BudgetSummary,
    Counts,
    Day,
    GenerateRequest,
    LatLngOut,
    LegOut,
    MustVisitResult,
    Recommendation,
    StopOut,
    TransportCost,
)
from recommendation_system.schemas import DayWeather
from recommendation_system.schemas.conversion import to_recommendation
from recommendation_system.scheduling.timing import sunday_weekday
from recommendation_system.scoring import eligible, limit_categories, score_candidates


# Each stop's weather by date (stop index -> date -> weather), and how generate() asks for it once the stops are known.
WeatherByStop = dict[int, dict[date, DayWeather]]
WeatherFetch = Callable[[SearchPool], Awaitable[WeatherByStop]]


def allocate_destination_days(total_days: int, num_stops: int) -> list[int]:
    """Allocate trip days across destination stops so that every additional stop
    gets time for activities (>= 1 day), and the final destination has the most amount of days."""
    if num_stops <= 1:
        return [total_days]

    k = num_stops - 1
    if total_days <= num_stops:
        alloc = [1] * min(total_days, num_stops)
        while len(alloc) < num_stops:
            alloc.append(0)
        return alloc

    d_add = max(1, total_days // (k + 2))
    d_final = total_days - (k * d_add)
    while d_final <= d_add and d_add > 1:
        d_add -= 1
        d_final = total_days - (k * d_add)

    return [d_add] * k + [d_final]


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
    budget: Optional[BudgetSummary] = None  # what the plan costs one traveler, against their budget
    transit_per_day: float = 0.0  # getting around a destination each day, kept to re-add the plan up after edits
    must_visit_results: list[MustVisitResult] = field(default_factory=list)  # what became of each must-visit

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


@functools.lru_cache(maxsize=64)
def _usual_periods(hours: str) -> Optional[tuple[dict[str, Any], ...]]:
    periods = parse_opening_hours(hours)
    return tuple(periods) if periods else None


def give_usual_hours(candidates: list[Candidate], config: RecommenderConfig) -> None:
    """Places with no opening hours of their own get their kind's usual hours (config usual_hours) to be scheduled
    by: a museum isn't visited at 8 AM or 9 PM just because nobody recorded when it opens."""
    for c in candidates:
        hours = config.usual_hours.get(c.category)
        if hours and not c.place.opening_periods:
            usual = _usual_periods(hours)
            c.place.usual_periods = list(usual) if usual else None


async def generate(
    request: GenerateRequest,
    client: PlacesClient,
    config: RecommenderConfig,
    pool: Optional[SearchPool] = None,
    now: Optional[datetime] = None,
    pinned: Sequence[FixedBlock] = (),
    weather: Optional[WeatherFetch] = None,
) -> GenerationResult:
    """Full pipeline. Pass `pool` to re-plan from a stored search (no Places calls). The departure city, which
    only prices the flight, is looked up alongside the search. `pinned`: the trip's pinned items in its dates, which
    stay days plan around (day_clock.py); they never change the search. `weather`: each stop's weather by date, asked
    for once the stops are known (the pool is built) and before planning; never part of the search or a score."""
    departure = budget.resolve_departure(request, client, config)
    excluded_places = list(request.excluded_places) + list(request.preferences.excluded_places)
    # Looked up alongside the search, which waits for them only when it picks a place by itself (a round trip's
    # destination or way home, a city on the way): never an excluded one.
    excluded = asyncio.ensure_future(search.resolve_excluded_areas(excluded_places, client, config))
    if pool is None:
        avoid = search.PlacesToAvoid.of(excluded_places, excluded)
        pool, resolved, areas = await asyncio.gather(search.build_pool(request, client, config, avoid), departure, excluded)
    else:
        resolved, areas = await asyncio.gather(departure, excluded)
    weather_by_stop = await weather(pool) if weather is not None else {}
    return plan(request, pool, config, now, resolved, areas, pinned, weather_by_stop)


def plan(
    request: GenerateRequest, pool: SearchPool, config: RecommenderConfig, now: Optional[datetime] = None,
    departure: Optional[ResolvedStop] = None, excluded_areas: Optional[list[search.ExcludedArea]] = None,
    pinned: Sequence[FixedBlock] = (),
    weather_by_stop: Optional[WeatherByStop] = None,
) -> GenerationResult:
    """Plan the trip, then fit it to the budget: while it costs more than preferences.budgetUsd, plan again
    with expensive places scoring lower, a step stronger each time (budget.fit_strengths). Each pass is pure
    CPU (tens of ms). When even the cheapest plan doesn't fit, the trip isn't cut down on the traveler's behalf
    (design doc: suggest a budget increase or cheaper choices): the regular plan is kept, and the response says
    what the cheapest version would cost."""
    now = now or datetime.now(timezone.utc)
    transport = budget.transport_cost(request, pool, departure, config)
    transit = budget.local_transit_per_day(request, pool, config)
    limit = request.preferences.budget_usd
    # What the trip leaves out (travel or hotel suggestions off), estimated so its cost still counts them.
    estimated_transport = budget.transport_estimate(request, pool, departure, config)
    per_night = budget.lodging_per_night(pool, config)
    # Each traveler's share of a room, the same in every attempt: fitting counts it but can't change it, so a trip
    # whose hotel takes much of the budget spends less on paid stops.
    lodging = budget.lodging_for(per_night, max(0, (request.end_date - request.start_date).days), request.travelers,
                                 request.rooms, request.real_room_stay_usd, request.unpriced_nights)

    def finished(result: GenerationResult) -> GenerationResult:
        result.budget = budget.with_estimates(result.budget, estimated_transport, per_night, result.days)
        return result

    weather_by_stop = weather_by_stop or {}
    result = _plan_once(request, pool, config, now, transport, transit, 0.0, excluded_areas or [], pinned, lodging,
                        weather_by_stop)
    if limit is None or result.budget is None or result.budget.total_usd <= limit:
        return finished(result)
    cheapest = result.budget.total_usd
    for strength in config.budget.fit_strengths:
        attempt = _plan_once(request, pool, config, now, transport, transit, strength, excluded_areas or [], pinned,
                             lodging, weather_by_stop)
        if attempt.budget is None:
            continue
        if attempt.budget.total_usd <= limit:
            return finished(attempt)
        cheapest = min(cheapest, attempt.budget.total_usd)
    result.budget = budget.summarize(result.days, transport, limit, transit, cheapest_plan_usd=cheapest,
                                     lodging=lodging, travelers=request.travelers, rooms=request.rooms)
    return finished(result)


def _is_candidate_excluded(
    candidate: Candidate,
    excluded_ids: set[str],
    excluded_names: set[str],
    explicit_stop_ids: set[str],
    explicit_stop_names: set[str],
    pool_stops: list[ResolvedStop],
) -> bool:
    place = candidate.place
    # If the user specifically excluded this place ID (and it's not the chosen stop itself)
    if place.id in excluded_ids and place.id not in explicit_stop_ids:
        return True
    if place.wikidata and place.wikidata in excluded_ids and place.wikidata not in explicit_stop_ids:
        return True

    # Check if this candidate belongs to an explicitly chosen stop on the trip
    is_at_explicit_stop = False
    if candidate.stop_index is not None and 0 <= candidate.stop_index < len(pool_stops):
        stop = pool_stops[candidate.stop_index]
        if stop.place_id in explicit_stop_ids or stop.name.strip().lower() in explicit_stop_names:
            is_at_explicit_stop = True

    # If it is at an explicitly chosen stop, allow activities at that stop unless the place itself is excluded
    if is_at_explicit_stop:
        return (
            place.name.strip().lower() in excluded_names
            and place.name.strip().lower() not in explicit_stop_names
        )

    # For detours (segment == "route") or other unselected areas:
    p_name = place.name.strip().lower()
    if p_name in excluded_names:
        return True
    if place.town and place.town.strip().lower() in excluded_names:
        return True
    return False


def _is_candidate_style_excluded(
    candidate: Candidate,
    excluded_categories: set[str],
    excluded_types: set[str],
    meal_categories: set[str],
) -> bool:
    if candidate.must_visit:
        return False
    if candidate.category in meal_categories:
        return False
    if candidate.category in excluded_categories:
        return True
    place = candidate.place
    if place.primary_type and place.primary_type in excluded_types:
        return True
    if place.types and any(t in excluded_types for t in place.types):
        return True
    return False


def _plan_once(
    request: GenerateRequest, pool: SearchPool, config: RecommenderConfig, now: datetime,
    transport: TransportCost, transit: float, strength: float, excluded_areas: list[search.ExcludedArea],
    pinned: Sequence[FixedBlock] = (), lodging: Optional[budget.Lodging] = None,
    weather_by_stop: Optional[WeatherByStop] = None,
) -> GenerationResult:
    ctx = PlanContext.for_request(request, config)
    ctx.fixed_blocks = blocks_by_day(pinned)
    ctx.weather_by_stop = dict(weather_by_stop or {})
    warnings = list(pool.warnings)

    excluded_ids: set[str] = set()
    excluded_names: set[str] = set()
    for p in list(request.excluded_places) + list(request.preferences.excluded_places):
        if p.place_id:
            excluded_ids.add(p.place_id)
        if p.name:
            excluded_names.add(p.name.strip().lower())

    explicit_stop_ids = {s.place_id for s in request.stops}
    explicit_stop_names = {s.name.strip().lower() for s in request.stops}
    # Single places taken out of the trip: those places only, by id (or Wikidata id) or name; not their towns.
    left_out = request.preferences.excluded_activities
    left_out_ids = {p.place_id for p in left_out if p.place_id}
    left_out_names = {p.name.strip().lower() for p in left_out if p.name}

    excluded_style_names = set(request.excluded_styles) | set(request.preferences.excluded_styles)
    excluded_categories: set[str] = set()
    excluded_types: set[str] = set()
    for s_name in excluded_style_names:
        s_cfg = config.styles.get(s_name)
        if s_cfg:
            for cat_name in s_cfg.categories:
                excluded_categories.add(cat_name)
                cat_cfg = config.categories.get(cat_name)
                if cat_cfg:
                    excluded_types.update(cat_cfg.types)

    meal_categories = set(config.meals.categories)
    # Kinds of place that take no time (lodging: where the traveler sleeps, not a sight) are never scored, so never
    # scheduled or suggested: a famous hotel the landmark search finds (Hotel Arts, W Barcelona) would otherwise be a
    # 0-minute visit that no edit can save. Road trips pick overnight hotels from pool.candidates themselves.
    not_visited = {name for name, cat in config.categories.items() if cat.duration_min <= 0}

    area_keep = frozenset(explicit_stop_ids)
    road_trip = request.trip_type == "road_trip"
    candidates = [
        c for c in pool.candidates
        if (c.must_visit or c.category not in not_visited)
        and (c.must_visit or not (excluded_areas and search.in_excluded_area(c.place.location, excluded_areas, area_keep)))
        and (c.must_visit or not (c.place.id in left_out_ids or (c.place.wikidata or "") in left_out_ids
                                  or c.place.name.strip().lower() in left_out_names))
        # A road trip's starting city is where the traveler already is: only breakfast is planned there.
        and (c.must_visit or c.category in meal_categories or not (road_trip and c.segment == "start"))
        # A pinned item's venue is never also a visit or a meal, on any day: its pinned stop is the visit (a
        # must-visit is the traveler's own choice and stays).
        and (c.must_visit or not (pinned and any(is_venue(c.place.id, c.place.name, c.place.location, b)
                                                for b in pinned)))
        and (
            not (excluded_ids or excluded_names)
            or not _is_candidate_excluded(
                c, excluded_ids, excluded_names, explicit_stop_ids, explicit_stop_names, pool.stops
            )
        )
        and (
            not (excluded_categories or excluded_types)
            or not _is_candidate_style_excluded(
                c, excluded_categories, excluded_types, meal_categories
            )
        )
    ]
    give_usual_hours(candidates, config)
    scored = score_candidates(candidates, search.effective_styles(request, config), config)
    limit_categories(scored, request.day_count, config)  # only a few churches and temples, the famous ones
    costs = {sc.place.id: budget.place_cost(sc.place, sc.category, config) for sc in scored}
    if strength > 0:
        protected = frozenset(budget.headline_sights(scored, request.day_count, config))
        budget.apply_price_penalty(scored, costs, strength, config, protected)
    segments = _Segments(scored, ctx)

    dates = [request.start_date + timedelta(days=i) for i in range(request.day_count)]
    # Nothing planned before the traveler lands: days still in the air, and a late start on the day they land
    # (scheduling/flights.py). None of either without flight times.
    landed = arrivals(request, dates, config)
    ctx.day_starts, ctx.in_transit = landed.starts, landed.in_transit

    if request.trip_type == "destination":
        num_stops = len(pool.stops)
        top_k = config.road_trip.attractiveness_top_k
        attractiveness = {
            i: round(sum(sc.score for sc in segments.activities(f"stop:{i}")[:top_k]), 3)
            for i in range(num_stops)
        }
        home = request.departure.name.split(",")[0].strip() if request.departure and request.departure.name else None
        if num_stops <= 1:
            # The days at the destination, then a last day that is only the way home (a day trip has just its day).
            stay_dates = dates[:-1] if len(dates) > 1 else dates
            stop_days = {0: len(stay_dates)}
            # The days spent getting there first, then the days at the destination from the day the traveler lands.
            days = transit_days(stay_dates, ctx, 0, 0, transit_title(home, pool.stops[0].name))
            days += plan_stay(
                [d for d in stay_dates if d not in ctx.in_transit], pool.stops[0], pool.bubbles,
                segments.activities("stop:0"), segments.meals("stop:0"), ctx, len(days)
            )
            if len(dates) > 1:
                days.append(departure_day(dates[-1], len(days), pool.stops[0].name, home))
            legs: list[LegOut] = []
        else:
            # The main destination first, a side trip to each extra, and the day home (scheduling/hub_trip.py).
            days, legs, stop_days = plan_hub_trip(
                pool, dates, segments.activities, segments.meals, ctx, request.additional_mode, home)
            if request.additional_note:
                warnings.append(request.additional_note)
    else:
        if getattr(pool, "order", None) is not None:
            order = pool.order
            spots = pool.spots if pool.spots is not None else []
            destination = pool.destination
        else:
            order, spots, destination = search.road_trip_roles(len(pool.stops), request.round_trip)
        days, legs, stop_days, attractiveness = plan_road_trip(pool, order, spots, destination, dates, segments,
                                                               ctx, warnings)

    for sc in scored:
        if sc.candidate.must_visit and sc.status != "scheduled" and sc.place.id not in ctx.used_meals:
            warnings.append(f"Couldn't fit {sc.place.name} into your plan: it isn't open while you're nearby. "
                            "Try other dates or a slower pace.")
    must_visit_results = _must_visit_results(request, pool, scored, days, dates)
    warnings += [f"Couldn't fit {r.name} into your plan: {r.reason_text}" for r in must_visit_results
                 if r.status == "unscheduled" and r.reason in ("not_found", "is_area", "outside_trip")]
    warnings += _crowded_must_visit_days(days, request, ctx)
    # Meals a stay day had no time for around its pinned items (travel days get theirs put in after planning).
    warnings += [w for d in days if d.kind == "explore" and d.date in ctx.fixed_blocks
                 for w in skipped_meal_warnings(d, ctx.fixed_blocks[d.date], config)]
    if strength > 0:
        budget.note_free_places(scored, costs, config)
    _price_days(days, scored, pool, config)
    counts = Counts(total=len(scored))
    for sc in scored:
        setattr(counts, sc.status, getattr(counts, sc.status) + 1)
    stops = [
        StopOut(index=s.index, query=s.query, name=s.name, place_id=s.place_id,
                location=LatLngOut(lat=s.location.lat, lng=s.location.lng), radius_km=round(s.radius_km, 2),
                bubbles=s.bubble_count, days=stop_days.get(s.index, 0), attractiveness=attractiveness.get(s.index, 0.0),
                country_code=s.country_code)
        for s in pool.stops
    ]
    recommendations = []
    for sc in scored:
        rec = to_recommendation(sc, now)
        cost = costs[sc.place.id]
        rec.estimated_cost_usd, rec.cost_note = cost.usd, cost.note
        recommendations.append(rec)
    summary = budget.summarize(days, transport, request.preferences.budget_usd, transit, fitted=strength > 0,
                               lodging=lodging, travelers=request.travelers, rooms=request.rooms)
    return GenerationResult(stops=stops, legs=legs, days=days, recommendations=recommendations,
                            counts=counts, places_requests=pool.places_requests, pool=pool, warnings=warnings,
                            budget=summary, transit_per_day=transit, must_visit_results=must_visit_results)


def _open_some_time(place: Place, day: date) -> bool:
    """Whether the place is open for any half hour of the day (a place with no hours is always open)."""
    weekday = sunday_weekday(day)
    return any(place.is_open_for(weekday, start, start + 30) for start in range(0, 24 * 60 - 30 + 1, 30))


def _must_visit_results(
    request: GenerateRequest, pool: SearchPool, scored: list[ScoredCandidate], days: list[Day], dates: list[date],
) -> list[MustVisitResult]:
    """One result per must-visit the trip has, in the trip's order: on the itinerary, or why not. The reasons are the
    planner's own facts: the search left it out (not found, a town or region, off the trip), it is closed on every
    day of the trip, or it was open but no day had room."""
    skipped = {skip.place_id: skip for skip in pool.must_visit_skips}
    planned = {a.place_id for d in days for a in d.activities if a.place_id}
    places = {sc.place.id: sc.place for sc in scored if sc.candidate.must_visit}
    results: list[MustVisitResult] = []
    for wanted in request.must_visit:
        if wanted.place_id in skipped:
            results.append(MustVisitResult.unscheduled(wanted.place_id, wanted.name, skipped[wanted.place_id].code))  # type: ignore[arg-type]
        elif pool.must_visit_ids.get(wanted.place_id, wanted.place_id) in planned:
            results.append(MustVisitResult.scheduled(
                wanted.place_id, wanted.name, pool.must_visit_ids.get(wanted.place_id, wanted.place_id)))
        else:
            place = places.get(pool.must_visit_ids.get(wanted.place_id, wanted.place_id))
            closed = place is not None and not any(_open_some_time(place, d) for d in dates)
            results.append(MustVisitResult.unscheduled(
                wanted.place_id, wanted.name, "closed_on_trip_dates" if closed else "no_room"))
    return results


def _crowded_must_visit_days(days: list[Day], request: GenerateRequest, ctx: PlanContext) -> list[str]:
    """Must-visits are always kept, even past the pace's activities a day: a note for each day where they are.
    Only explore days: pace doesn't set how many stops a driving day makes."""
    notes: list[str] = []
    for day in (d for d in days if d.kind == "explore"):
        count = sum(1 for a in day.activities if a.must_visit and not a.is_meal)
        if count > ctx.activities_per_day:
            notes.append(f"Day {day.day_index + 1} has {count} of your must-visit places, more than a "
                         f"{request.preferences.pace} pace's {ctx.activities_per_day} activities a day. They're all "
                         "kept, so that day will be busier.")
    return notes


def _price_days(days: list[Day], scored: list[ScoredCandidate], pool: SearchPool, config: RecommenderConfig) -> None:
    """Every visit's estimated cost. Placeholder meals are priced in the country of the day's stop."""
    places: dict[str, Place] = {sc.place.id: sc.place for sc in scored}
    countries = {s.index: s.country_code for s in pool.stops}
    fallback = pool.stops[0].country_code if pool.stops else None
    for day in days:
        country = countries.get(day.stop_index) if day.stop_index is not None else None
        for activity in day.activities:
            place = places.get(activity.place_id) if activity.place_id else None
            budget.price_activity(activity, place, country or fallback, config)
