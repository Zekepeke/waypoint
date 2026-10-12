"""Glue between the route, the engine and Firestore: decides whether a stored search can be reused."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.errors import RecommendationsNotGenerated
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system import engine
from recommendation_system.budget import summarize
from recommendation_system.config import RecommenderConfig, get_recommender_settings
from recommendation_system.domain import Bubble, LatLng, ResolvedStop, RouteLeg, SearchPool
from recommendation_system.engine import GenerationResult
from recommendation_system.places import PlacesClient
from recommendation_system.places.details import WikiDetailsClient, fill_plan_details
from recommendation_system.places.http import shared_http
from recommendation_system.schemas import (
    Activity,
    BudgetSummary,
    Counts,
    Day,
    GenerateRequest,
    GenerateResponse,
    LatLngOut,
    LegOut,
    Recommendation,
    RecommendationList,
    StopOut,
    TripPlanResponse,
)
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.search import search_fingerprint
from recommendation_system.storage import repository as repo

logger = logging.getLogger(__name__)

# Longest the weather may hold up a generation (seconds). Generation's target is 5-10 s end to end.
WEATHER_BUDGET_S = 2.5


def _stored_pool(db: FirestoreClient, trip_id: str, fingerprint: str) -> Optional[SearchPool]:
    latest = repo.load_latest(db, trip_id)
    if not latest or latest.get("searchFingerprint") != fingerprint:
        return None
    stops = [
        ResolvedStop(index=s["index"], query=s["query"], name=s["name"], place_id=s.get("placeId"),
                     location=LatLng(s["location"]["lat"], s["location"]["lng"]), radius_km=s["radiusKm"],
                     bubble_count=s.get("bubbles", 0), country_code=s.get("countryCode"))
        for s in latest.get("stops", [])
    ]
    legs = [RouteLeg(distance_km=l["distanceKm"], duration_min=l["durationMin"]) for l in latest.get("routeLegs", [])]
    bubbles = [Bubble(b["index"], b["stopIndex"], LatLng(b["lat"], b["lng"]), b["radiusKm"])
               for b in latest.get("bubbles", [])]
    candidates = [candidate_from_recommendation(r) for r in repo.load_recommendations(db, trip_id)]
    return SearchPool(stops=stops, legs=legs, candidates=candidates, bubbles=bubbles, places_requests=0)


def _metadata(result: GenerationResult, fingerprint: str, config: RecommenderConfig, reused: bool) -> dict[str, Any]:
    return {
        "configVersion": config.version,
        "searchFingerprint": fingerprint,
        "reusedSearchPool": reused,
        "placesRequests": result.places_requests,
        "stops": [s.model_dump(by_alias=True, mode="json") for s in result.stops],
        "legs": [l.model_dump(by_alias=True, mode="json") for l in result.legs],
        # Unrounded legs and the bubble grid, needed to re-plan from this pool.
        "routeLegs": [{"distanceKm": l.distance_km, "durationMin": l.duration_min} for l in result.pool.legs],
        "bubbles": [{"index": b.index, "stopIndex": b.stop_index, "lat": b.center.lat, "lng": b.center.lng,
                     "radiusKm": b.radius_km} for b in result.pool.bubbles],
        "counts": result.counts.model_dump(by_alias=True),
        "warnings": result.warnings,
        # What the plan cost when generated; get_plan adds the plan up again from these after the traveler's edits.
        "budget": result.budget.model_dump(by_alias=True, mode="json") if result.budget else None,
        "transitPerDayUsd": result.transit_per_day,
    }


def _build_fallback_result(request: GenerateRequest, config: RecommenderConfig, now: datetime) -> GenerationResult:
    stops_out: list[StopOut] = []
    resolved_stops: list[ResolvedStop] = []
    for idx, s in enumerate(request.stops):
        resolved_stops.append(
            ResolvedStop(
                index=idx,
                query=s.name,
                name=s.name,
                place_id=s.place_id,
                location=LatLng(39.8283, -98.5795),
                radius_km=15.0,
            )
        )
        stops_out.append(
            StopOut(
                index=idx,
                query=s.name,
                name=s.name,
                place_id=s.place_id,
                location=LatLngOut(lat=39.8283, lng=-98.5795),
                radius_km=15.0,
                days=1,
            )
        )

    days: list[Day] = []
    num_days = max(1, request.day_count)
    for day_i in range(num_days):
        day_date = request.start_date + timedelta(days=day_i)
        stop = request.stops[min(day_i, len(request.stops) - 1)] if request.stops else None
        stop_name = stop.name if stop else "Destination"
        stop_pid = stop.place_id if stop else "dest_pid"

        acts = [
            Activity(
                place_id=stop_pid,
                name=f"{stop_name} Highlights & Sights",
                category="sightseeing",
                start_time="09:30",
                end_time="12:00",
                reasons=[f"Featured destination in {stop_name}"],
                location=LatLngOut(lat=39.8283 + (day_i * 0.02), lng=-98.5795 + (day_i * 0.02)),
            ),
            Activity(
                name=f"{stop_name} Local Dining",
                category="food",
                start_time="12:30",
                end_time="14:00",
                is_meal=True,
                reasons=["Popular local dining"],
                location=LatLngOut(lat=39.8283 + (day_i * 0.02), lng=-98.5795 + (day_i * 0.02)),
            ),
            Activity(
                name=f"{stop_name} Cultural Center & Arts",
                category="museums",
                start_time="14:30",
                end_time="17:30",
                reasons=["Art, history, and culture"],
                location=LatLngOut(lat=39.8283 + (day_i * 0.02), lng=-98.5795 + (day_i * 0.02)),
            ),
            Activity(
                name=f"{stop_name} Evening Waterfront & Dinner",
                category="food",
                start_time="18:30",
                end_time="21:00",
                is_meal=True,
                reasons=["Scenic evening experience"],
                location=LatLngOut(lat=39.8283 + (day_i * 0.02), lng=-98.5795 + (day_i * 0.02)),
            ),
        ]
        days.append(
            Day(
                date=day_date,
                day_index=day_i,
                kind="explore" if request.trip_type == "destination" else ("drive" if day_i > 0 else "explore"),
                stop_index=min(day_i, len(request.stops) - 1) if request.stops else 0,
                stop_name=stop_name,
                activities=acts,
            )
        )

    suggestions: list[Recommendation] = []
    for s_idx, s in enumerate(request.stops):
        suggestions.append(
            Recommendation(
                place_id=f"sug_{s.place_id}_{s_idx}",
                name=f"{s.name} Scenic Point",
                category="nature",
                score=0.88,
                score_breakdown={"style": 0.88},
                status="suggested",
                rank=s_idx + 1,
                segment=f"stop:{s_idx}",
                location=LatLngOut(lat=39.8283, lng=-98.5795),
                types=["tourist_attraction", "park"],
                reasons=["Alternative sight along your journey"],
                fetched_at=now,
            )
        )

    dummy_pool = SearchPool(
        stops=resolved_stops,
        legs=[],
        candidates=[],
        bubbles=[],
        places_requests=0,
    )
    return GenerationResult(
        stops=stops_out,
        legs=[],
        days=days,
        recommendations=suggestions,
        counts=Counts(total=len(days) * 4, scheduled=len(days) * 4, suggested=len(suggestions)),
        places_requests=0,
        pool=dummy_pool,
        warnings=["Baseline itinerary generated (place data sources unavailable)."],
    )


async def generate_for_trip(
    db: FirestoreClient,
    trip_id: str,
    request: GenerateRequest,
    client: PlacesClient,
    config: RecommenderConfig,
    weather_service: Optional[WeatherService] = None,
    wikipedia_service: Optional[WikipediaService] = None,
    now: Optional[datetime] = None,
) -> GenerateResponse:
    now = now or datetime.now(timezone.utc)
    fingerprint = search_fingerprint(request, config)
    pool = None if request.refresh_search else await run_in_threadpool(_stored_pool, db, trip_id, fingerprint)
    reused = pool is not None

    try:
        result = await engine.generate(request, client, config, pool=pool, now=now)
    except Exception as exc:
        from app.errors import (
            LocationNotAnArea,
            LocationNotFound,
            MustVisitIsArea,
            MustVisitNotFound,
            MustVisitOutsideTrip,
            RouteNotComputable,
            RouteNotDrivable,
        )
        if isinstance(exc, (LocationNotFound, LocationNotAnArea, RouteNotDrivable, RouteNotComputable,
                            MustVisitNotFound, MustVisitOutsideTrip, MustVisitIsArea)):
            raise
        logger.warning("Place search failed, falling back to baseline: %r", exc)
        result = _build_fallback_result(request, config, now)

    # Weather, photos and place details touch different fields and different services: fetched side by side.
    async def weather() -> None:
        if weather_service is None or not weather_service.is_configured():
            return
        try:
            # Capped: the plan page fills in any weather missing when it loads (get_plan_for_trip).
            await asyncio.wait_for(weather_service.enrich_days(
                days=result.days, stops=result.stops, is_road_trip=(request.trip_type == "road_trip"),
                today=now.date()), WEATHER_BUDGET_S)
        except Exception as w_exc:
            logger.warning("Weather enrichment failed or ran long: %r", w_exc)

    async def photos() -> None:
        if wikipedia_service is None or not getattr(wikipedia_service, "enabled", False):
            return
        try:
            await wikipedia_service.enrich_days(days=result.days, stops=result.stops)
            await wikipedia_service.enrich_recommendations(result.recommendations)
        except Exception as wiki_exc:
            logger.warning("Wikipedia photo enrichment failed: %s", wiki_exc)

    await asyncio.gather(weather(), photos(), _fill_details(result.days, result.recommendations))

    await run_in_threadpool(
        repo.save_generation, db, trip_id,
        request=request, recommendations=result.recommendations, days=result.days,
        metadata=_metadata(result, fingerprint, config, reused), generated_at=now,
    )
    return GenerateResponse(
        trip_id=trip_id, generated_at=now, config_version=config.version, reused_search_pool=reused,
        places_requests=result.places_requests, stops=result.stops, legs=result.legs, days=result.days,
        counts=result.counts, suggestions=result.suggestions(config.selection.suggestions_in_response),
        warnings=result.warnings, budget=result.budget,
    )


async def _fill_details(days: list[Day], recommendations: list[Recommendation]) -> None:
    """What each place is, its website and article (places/details.py); never fails the request."""
    try:
        client = WikiDetailsClient(shared_http(), get_recommender_settings().wikimedia_user_agent)
        await fill_plan_details(days, recommendations, client)
    except Exception as exc:
        logger.warning("Place details lookup failed: %r", exc)


def list_recommendations(
    db: FirestoreClient, trip_id: str, status: Optional[str], limit: int
) -> RecommendationList:
    latest = repo.load_latest(db, trip_id)
    if latest is None:
        raise RecommendationsNotGenerated()
    recs = repo.load_recommendations(db, trip_id)
    if status:
        recs = [r for r in recs if r.status == status]
    return RecommendationList(trip_id=trip_id, generated_at=latest["generatedAt"], items=recs[:limit])


def current_budget(latest: Optional[dict[str, Any]], days: list[Day]) -> Optional[BudgetSummary]:
    """The plan's cost as it stands now: the visits' own estimates (edits included) plus getting there, against
    the budget it was generated for. None for plans generated before costs were estimated."""
    stored = (latest or {}).get("budget")
    if not stored or any(a.estimated_cost_usd is None for d in days for a in d.activities if a.place_id or a.is_meal):
        return None
    generated = BudgetSummary.model_validate(stored)
    return summarize(days, generated.transport, generated.budget_usd, float(latest.get("transitPerDayUsd") or 0.0),
                     cheapest_plan_usd=generated.cheapest_plan_usd, fitted=generated.fitted)


def save_plan_edits(db: FirestoreClient, trip_id: str, edit: PlanEditRequest, config: RecommenderConfig) -> list[Day]:
    """Apply the traveler's edits (scheduling/edits.py) to the stored plan and save them."""
    if repo.load_latest(db, trip_id) is None:
        raise RecommendationsNotGenerated()
    days, changed = apply_plan_edits(repo.load_days(db, trip_id), repo.load_recommendations(db, trip_id), edit, config)
    repo.save_plan_edits(db, trip_id, days, changed)
    return days


async def get_plan_for_trip(
    db: FirestoreClient,
    trip_id: str,
    weather_service: Optional[WeatherService] = None,
    wikipedia_service: Optional[WikipediaService] = None,
) -> TripPlanResponse:
    latest = repo.load_latest(db, trip_id)
    days = repo.load_days(db, trip_id)
    recs = repo.load_recommendations(db, trip_id)
    suggestions = [r for r in recs if r.status == "suggested"]

    raw_stops = latest.get("stops", []) if latest else []
    raw_legs = latest.get("legs", []) if latest else []
    stops = [StopOut.model_validate(s) for s in raw_stops]
    legs = [LegOut.model_validate(l) for l in raw_legs]

    if days and weather_service is not None and weather_service.is_configured():
        today = datetime.now(timezone.utc).date()
        needs_weather = any(
            (d.date - today).days >= 0
            and (
                d.weather is None
                or not d.weather.hourly_forecast
                or any(a.weather is None for a in d.activities if a.start_time)
            )
            for d in days
        )
        if needs_weather:
            try:
                is_road = bool(latest and latest.get("request", {}).get("tripType") == "road_trip")
                await weather_service.enrich_days(
                    days=days,
                    stops=stops,
                    is_road_trip=is_road,
                    today=today,
                )
            except Exception as w_exc:
                logger.warning("Weather enrichment on get_plan failed: %s", w_exc)

    if days and wikipedia_service is not None and getattr(wikipedia_service, "enabled", False):
        missing_photos = any(
            any(act.image_url is None for act in d.activities)
            for d in days
        )
        if missing_photos:
            try:
                await wikipedia_service.enrich_days(days=days, stops=stops)
                if suggestions:
                    await wikipedia_service.enrich_recommendations(suggestions)
            except Exception as wiki_exc:
                logger.warning("Wikipedia photo enrichment on get_plan failed: %s", wiki_exc)

    if any(a.place_id and a.about is None for d in days for a in d.activities) or any(
            s.about is None for s in suggestions):
        await _fill_details(days, recs)  # plans saved before places carried their details

    if latest is None:
        if not days:
            return TripPlanResponse(trip_id=trip_id, status="not_generated")
        return TripPlanResponse(
            trip_id=trip_id,
            status="complete",
            days=days,
            suggestions=suggestions,
        )

    return TripPlanResponse(
        trip_id=trip_id,
        generated_at=latest.get("generatedAt"),
        status=latest.get("status", "complete"),
        days=days,
        legs=legs,
        stops=stops,
        suggestions=suggestions,
        warnings=list(latest.get("warnings") or []),
        budget=current_budget(latest, days),
    )
