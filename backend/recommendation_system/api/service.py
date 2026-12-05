"""Glue between the route, the engine and Firestore: decides whether a stored search can be reused."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Awaitable, Iterable, Optional, Sequence, Union

from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

if TYPE_CHECKING:
    from app.schemas.trips import TripOut

from app.errors import (
    LocationNotAnArea,
    LocationNotFound,
    MustVisitIsArea,
    MustVisitNotFound,
    MustVisitOutsideTrip,
    PlanGenerationFailed,
    RecommendationsNotGenerated,
    RouteNotComputable,
    RouteNotDrivable,
    TripNotFound,
    TripTooShort,
)
from app.repositories import trip_history as history
from app.repositories import trip_versions as versions
from app.repositories.trips import TRIPS
from app.services.weather import WeatherService, in_forecast_range
from app.services.wikipedia import WikipediaService
from app.config import get_settings
from recommendation_system import engine, search
from recommendation_system.api import capacity
from recommendation_system.budget import LiveCosts, lodging_for, side_trips_with_fares, summarize, with_estimates
from recommendation_system.budget.summary import daily_cost_usd, plan_is_priced, total_cost_usd
from recommendation_system.trip_styles import derive_styles
from recommendation_system.config import RecommenderConfig, get_recommender_config, get_recommender_settings
from recommendation_system.domain import Bubble, LatLng, MustVisitSkip, ResolvedStop, RouteLeg, SearchPool
from recommendation_system.engine import GenerationResult
from recommendation_system.places import PlacesClient
from recommendation_system.places import unsuitable
from recommendation_system.places.details import WikiDetailsClient, fill_plan_details
from recommendation_system.places.http import shared_http
from recommendation_system.places.photos import PlacePhotoFinder
from recommendation_system.places.wikimedia import direct_commons_urls
from recommendation_system.schemas import (
    Activity,
    BudgetSummary,
    Day,
    GenerateRequest,
    GenerateResponse,
    LatLngOut,
    LegOut,
    MustVisitResult,
    Recommendation,
    RecommendationList,
    StopOut,
    TransportCost,
    TripPlanResponse,
)
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.scheduling.pinned import FixedBlock, dropped_meal_warnings, km_from_plan, place_pinned
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.search import search_fingerprint, searched_activity_types
from recommendation_system.storage import repository as repo

logger = logging.getLogger(__name__)

# Longest the weather, or place details missing from a saved plan, may hold up a plan read (seconds).
WEATHER_BUDGET_S = 2.5
# Weather the planner uses (rain, daylight): asked for before planning, so it waits at most this long for it.
WEATHER_PLAN_BUDGET_S = 4.0
# Longest weather, photos and place details may hold up a generation's response (seconds). Generation's target is
# 5 s end to end, and search alone takes up to 4.25 s. Whatever isn't in by then keeps going after the response
# and is in the saved plan, which the planning page fetches right after showing the one it was handed.
ENRICH_BUDGET_S = 1.2
# Photos looked up while generating: every scheduled visit, then the best suggestions (what the plan page shows
# first; frontend PREFETCHED_SUGGESTIONS). The rest are looked up when their cards come into view.
PHOTO_SUGGESTIONS = 6
# Card photos looked up while a plan is generated: its first days' visits only, the ones opened first. The plan page
# asks for the rest as they're viewed (and slowly in the background), so a long trip isn't hundreds of lookups at once.
PHOTO_DAYS_AT_GENERATION = 2
# The API answers generate before the plan is saved (saving ~1,000 places takes a second or two) and every read or
# write of the plan waits for it (wait_for_pending_save). That works because the backend is one process; with
# several workers, a request could reach one that isn't holding the save, so set this False there. Tests set it
# False too: their event loop ends with each request.
DEFER_SAVES = True
# How long a request waits for a trip's unsaved plan at most (seconds).
SAVE_WAIT_S = 30.0
# Longest the save waits for weather, photos and details after the response (seconds; reads and edits of the plan
# wait for the save). Weather and details still missing then are filled when the plan is read (get_plan_for_trip);
# photos found later are stored onto the saved plan as they come in, as POST /locations/place-photos stores them.
SAVE_ENRICH_WAIT_S = 3.0
# Late photo and detail stores still running, kept so they aren't garbage collected mid-way.
_late_stores: set["asyncio.Task[None]"] = set()


@dataclass
class _PendingSave:
    task: "asyncio.Task[None]"
    done: threading.Event


_pending_saves: dict[str, _PendingSave] = {}

# Generation errors that are the traveler's to fix (each a 422 saying what to change). Any other failure is ours.
_TRAVELERS_TO_FIX = (LocationNotFound, LocationNotAnArea, RouteNotDrivable, RouteNotComputable, MustVisitNotFound,
                     MustVisitOutsideTrip, MustVisitIsArea, TripTooShort)


def _track_save(trip_id: str, task: "asyncio.Task[None]") -> None:
    pending = _PendingSave(task, threading.Event())
    _pending_saves[trip_id] = pending

    def finished(_: "asyncio.Task[None]") -> None:
        pending.done.set()
        if _pending_saves.get(trip_id) is pending:
            del _pending_saves[trip_id]

    task.add_done_callback(finished)


async def wait_for_pending_save(trip_id: str) -> bool:
    """Wait until the trip's latest generation is saved (immediate when nothing is pending). Never raises: a
    failed save was logged where it failed. True if there was a save to wait for (the trip's version moved with it)."""
    pending = _pending_saves.get(trip_id)
    if pending is None:
        return False
    if pending.task.get_loop() is asyncio.get_running_loop():
        await asyncio.wait({pending.task}, timeout=SAVE_WAIT_S)
    else:
        await asyncio.to_thread(pending.done.wait, SAVE_WAIT_S)
    return True


def wait_for_pending_save_sync(trip_id: str) -> None:
    """wait_for_pending_save for code running in a worker thread."""
    pending = _pending_saves.get(trip_id)
    if pending is not None:
        pending.done.wait(SAVE_WAIT_S)


async def flush_pending_saves() -> None:
    """Let every unsaved plan finish saving (on shutdown)."""
    tasks = [p.task for p in _pending_saves.values() if p.task.get_loop() is asyncio.get_running_loop()]
    if tasks:
        await asyncio.wait(tasks, timeout=SAVE_WAIT_S)


def stored_stops(latest: dict[str, Any]) -> list[ResolvedStop]:
    """The plan's stops as generation/latest keeps them."""
    return [
        ResolvedStop(index=s["index"], query=s["query"], name=s["name"], place_id=s.get("placeId"),
                     location=LatLng(s["location"]["lat"], s["location"]["lng"]), radius_km=s["radiusKm"],
                     bubble_count=s.get("bubbles", 0), country_code=s.get("countryCode"))
        for s in latest.get("stops", [])
    ]


def stored_bubbles(latest: dict[str, Any]) -> list[Bubble]:
    """The search bubbles generation/latest keeps (each stop's areas, which days' sections are made of)."""
    return [Bubble(b["index"], b["stopIndex"], LatLng(b["lat"], b["lng"]), b["radiusKm"])
            for b in latest.get("bubbles", [])]


def _stored_pool(
    db: FirestoreClient, trip_id: str, fingerprint: str, activity_types: list[str],
) -> Optional[tuple[SearchPool, list[str]]]:
    """The trip's stored search, with the activity types it asked for, if it covers this request: the same
    fingerprint, and every activity type the request's styles need already searched. Narrowing the styles (or
    going back to ones searched before) re-plans from it; a style that needs new types searches again."""
    latest = repo.load_latest(db, trip_id)
    if not latest or latest.get("searchFingerprint") != fingerprint:
        return None
    searched = latest.get("searchedActivityTypes")
    if searched is None or not set(activity_types) <= set(searched):
        return None
    if "mustVisitPlaceIds" not in latest and (latest.get("request") or {}).get("mustVisit"):
        return None  # searched before the planner kept which place each must-visit became: search once more
    stops = stored_stops(latest)
    legs = [RouteLeg(distance_km=l["distanceKm"], duration_min=l["durationMin"]) for l in latest.get("routeLegs", [])]
    bubbles = stored_bubbles(latest)
    candidates = [candidate_from_recommendation(r) for r in repo.load_recommendations(db, trip_id)]
    # The must-visits the search had to leave out stay left out while the search is reused (a trip's stops and
    # distances are part of the fingerprint, so what made them unusable hasn't changed).
    skips = [MustVisitSkip(k["placeId"], k["name"], k["code"], k["message"]) for k in latest.get("mustVisitSkips") or []]
    route = latest.get("routeOrder")  # a round trip's loop or anchor route: re-planning keeps the order it searched
    pool = SearchPool(stops=stops, legs=legs, candidates=candidates, bubbles=bubbles, places_requests=0,
                      order=route.get("order") if route else None, spots=route.get("spots") if route else None,
                      destination=route.get("destination") if route else None,
                      user_stops=route.get("userStops") if route else None,
                      must_visit_skips=skips, must_visit_ids=dict(latest.get("mustVisitPlaceIds") or {}))
    return pool, list(searched)


async def _went_somewhere_excluded(
    pool: SearchPool, request: GenerateRequest, client: PlacesClient, config: RecommenderConfig,
) -> bool:
    """Whether a stored road-trip search picked a stop by itself (a round trip's destination or way home, a city on
    the way: every stop after the traveler's own) that is now excluded. Excluding a place later then searches again;
    the traveler's own stops are theirs to keep."""
    picked = pool.stops[len(request.stops):]
    excluded = list(request.excluded_places) + list(request.preferences.excluded_places)
    if not picked or not excluded:
        return False
    avoid = search.PlacesToAvoid.of(excluded, search.resolve_excluded_areas(excluded, client, config))
    areas = await avoid.resolved_areas()
    return any(s.place_id in avoid.ids or s.name.strip().lower() in avoid.names
               or search.in_excluded_area(s.location, areas) for s in picked)


def _suggestion_photos_before(db: FirestoreClient, trip_id: str) -> dict[str, dict[str, Any]]:
    """The photos the trip's last plan had for its suggested places (place id -> photo fields): those suggested again
    keep theirs rather than being looked up again. One read; none when there's no plan (or it can't be read)."""
    try:
        latest = repo.load_latest(db, trip_id)
    except Exception as exc:
        logger.warning("Couldn't read trip %s's last suggestions: %r", trip_id, exc)
        return {}
    return {p["placeId"]: p for p in (latest or {}).get("suggestedPlaces") or []
            if p.get("placeId") and (p.get("imageUrl") or p.get("photoChecked"))}


async def _find_suggestion_photos(places: list[dict[str, Any]], finder: PlacePhotoFinder) -> dict[str, dict[str, Any]]:
    """A photo for each suggested place that has none yet, set on it (as stored with the plan) and returned as stored
    in pool/photos (repo.photo_fields) by place id, for when the plan is saved before they're in. A lookup that failed
    (not one that found nothing) is left for the planning page to try again."""
    found: dict[str, dict[str, Any]] = {}

    async def one(place: dict[str, Any]) -> None:
        try:
            photo, settled = await finder.find_settled(place["name"], LatLng(place["latitude"], place["longitude"]))
        except Exception:
            return
        if not settled:
            return
        fields = repo.photo_fields(photo.url if photo else None, photo.credit if photo else None,
                                   photo.credit_url if photo else None)
        place.update(fields)
        found[place["placeId"]] = fields

    await asyncio.gather(*(one(p) for p in places if not (p.get("imageUrl") or p.get("photoChecked"))))
    return found


async def suggested_places_for(result: GenerationResult, request: GenerateRequest, client: PlacesClient,
                               config: RecommenderConfig) -> Optional[list[dict[str, Any]]]:
    """The places suggested for the trip to add (search/suggested_places.py), as stored with the plan: around all its
    places (the traveler's and any the planner added) and, on a road trip, along its road and around each night's
    town. None when the stored list covers none of the trip; never fails the generation."""
    from recommendation_system.search.suggested_places import road_trip_path, suggest_places

    try:
        stops = [s.location for s in result.pool.stops]
        excluded = list(request.excluded_places) + list(request.preferences.excluded_places)
        # started now, looked at only if the list covers the trip (a task, so it may go unread)
        areas = asyncio.ensure_future(search.resolve_excluded_areas(excluded, client, config)) if excluded else None
        avoid = search.PlacesToAvoid.of(excluded, areas)
        if request.trip_type == "road_trip":
            nights = [LatLng(d.overnight_location.lat, d.overnight_location.lng)
                      for d in result.days if d.overnight_location is not None]
            route = road_trip_path(stops, result.pool.order, result.days)
            found = await suggest_places("road_trip", stops, client, config, route=route, excluded=avoid,
                                         nights=nights)
        else:
            found = await suggest_places("destination", stops, client, config, excluded=avoid)
    except Exception as exc:
        logger.warning("Finding suggested places failed: %r", exc)
        return None
    return None if found is None else [s.to_json() for s in found]


def _metadata(result: GenerationResult, fingerprint: str, config: RecommenderConfig, reused: bool,
              activity_types: list[str]) -> dict[str, Any]:
    return {
        "configVersion": config.version,
        "searchFingerprint": fingerprint,
        # What the pool's activity searches asked for, so later style changes know whether it covers them.
        "searchedActivityTypes": activity_types,
        "reusedSearchPool": reused,
        "placesRequests": result.places_requests,
        "stops": [s.model_dump(by_alias=True, mode="json") for s in result.stops],
        "legs": [l.model_dump(by_alias=True, mode="json") for l in result.legs],
        # Unrounded legs and the bubble grid, needed to re-plan from this pool.
        "routeLegs": [{"distanceKm": l.distance_km, "durationMin": l.duration_min} for l in result.pool.legs],
        "bubbles": [{"index": b.index, "stopIndex": b.stop_index, "lat": b.center.lat, "lng": b.center.lng,
                     "radiusKm": b.radius_km} for b in result.pool.bubbles],
        # The order the road trip drives its stops in (a loop, or via a return anchor), which re-planning needs.
        "routeOrder": ({"order": result.pool.order, "spots": result.pool.spots, "destination": result.pool.destination,
                        "userStops": result.pool.user_stops} if result.pool.order is not None else None),
        "counts": result.counts.model_dump(by_alias=True),
        "warnings": result.warnings,
        # What became of each must-visit, replaced by every generation; the skips are what a reused search remembers.
        "mustVisitResults": [r.model_dump(by_alias=True, mode="json") for r in result.must_visit_results],
        "mustVisitPlaceIds": dict(result.pool.must_visit_ids),
        "mustVisitSkips": [{"placeId": k.place_id, "name": k.name, "code": k.code, "message": k.message}
                           for k in result.pool.must_visit_skips],
        # What the plan cost when generated; get_plan adds the plan up again from these after the traveler's edits.
        "budget": result.budget.model_dump(by_alias=True, mode="json") if result.budget else None,
        "transitPerDayUsd": result.transit_per_day,
    }


async def generate_for_trip(
    db: FirestoreClient,
    trip_id: str,
    request: GenerateRequest,
    client: PlacesClient,
    config: RecommenderConfig,
    weather_service: Optional[WeatherService] = None,
    wikipedia_service: Optional[WikipediaService] = None,
    now: Optional[datetime] = None,
    timings: Optional[dict[str, float]] = None,
    updated_by: Optional[str] = None,
    photo_finder: Optional[PlacePhotoFinder] = None,
    defer_save: bool = False,
    include_plan: bool = False,
    pinned: Sequence[FixedBlock] = (),
) -> GenerateResponse:
    """Generate the trip's plan and save it.

    With defer_save, it answers as soon as the plan is made and weather, photos and details are in (or
    ENRICH_BUDGET_S has passed): the rest of those and the save carry on afterwards, and wait_for_pending_save
    waits for them. Otherwise it returns once everything is saved. include_plan adds `plan`: exactly what GET /plan
    returns for it, so the client needn't read it back. `timings`, if given, gets each phase's seconds (sent as
    Server-Timing). `pinned`: the trip's pinned items inside its dates, each put into its day at its time after
    planning (_with_pinned)."""
    now = now or datetime.now(timezone.utc)
    timings = timings if timings is not None else {}
    clock = time.perf_counter()

    def lap(phase: str) -> None:
        nonlocal clock
        timings[phase] = time.perf_counter() - clock
        clock = time.perf_counter()

    await wait_for_pending_save(trip_id)  # an earlier generation still saving: re-plan from what it saves
    fingerprint = search_fingerprint(request, config)
    activity_types = searched_activity_types(request, config)
    await run_in_threadpool(unsuitable.known_gone.refresh, db)  # places found gone since, never picked again
    stored = None if request.refresh_search else await run_in_threadpool(
        _stored_pool, db, trip_id, fingerprint, activity_types)
    if stored and request.trip_type == "road_trip" and await _went_somewhere_excluded(stored[0], request, client, config):
        stored = None  # it picked a stop the traveler has since excluded: search again, without it
    pool = stored[0] if stored else None
    reused = pool is not None
    if stored:  # the stored pool still holds everything it searched for, so later style changes can use it all
        activity_types = stored[1]
    else:  # a fresh search: past the day's Geoapify budget, only cities whose searches are stored (else 503)
        await capacity.check(db, request, get_settings().geoapify_daily_budget)
    lap("stored_pool")

    try:
        result = await engine.generate(request, client, config, pool=pool, now=now, pinned=pinned,
                                       weather=_weather_for_planning(weather_service, request, now))
    except _TRAVELERS_TO_FIX:
        raise  # a 422 that says what to change
    except Exception as exc:
        # Our side failed (the place search, a data source, the planner). Nothing has been written yet, so the plan
        # the trip had stays as it was; the traveler is told to try again rather than handed a made-up plan.
        logger.exception("Generating trip %s's plan failed", trip_id)
        raise PlanGenerationFailed() from exc
    _with_pinned(result, pinned, config)
    if not reused:
        capacity.remember(db, request, result.pool.stops, now)
    lap("search_and_plan")
    # The places worth adding as stops of their own, worked out from the plan's places and nights (distances over the
    # stored list in memory, no searches) and stored with it: the planning page has them at once, with their photos
    # (kept from the last plan where it suggested them too, else looked up below with the plan's own).
    suggested = await suggested_places_for(result, request, client, config)
    if suggested:
        repo.with_photos(suggested, await run_in_threadpool(_suggestion_photos_before, db, trip_id))
    lap("suggested_places")

    # Weather, photos and place details touch different fields and different services: fetched side by side.
    async def weather() -> None:
        if weather_service is None or not weather_service.is_configured():
            return
        try:
            await weather_service.enrich_days(
                days=result.days, stops=result.stops, is_road_trip=(request.trip_type == "road_trip"),
                today=now.date())
        except Exception as w_exc:
            logger.warning("Weather enrichment failed: %r", w_exc)

    async def wikipedia_photos() -> None:
        if wikipedia_service is None or not getattr(wikipedia_service, "enabled", False):
            return
        try:
            await wikipedia_service.enrich_days(days=result.days, stops=result.stops)
            await wikipedia_service.enrich_recommendations(result.recommendations)
        except Exception as wiki_exc:
            logger.warning("Wikipedia photo enrichment failed: %s", wiki_exc)

    details = asyncio.ensure_future(_fill_details(result.days, result.recommendations, db=db, config=config))

    async def place_photos() -> dict[str, dict[str, Any]]:
        # Pictures only once the places are chosen and their details are in: one burst of Wikimedia requests at a
        # time, not the details, image links and photo searches together (Wikimedia throttles a server per burst).
        await asyncio.wait({details})
        await _direct_images(result.days, result.recommendations)
        if photo_finder is None:
            return {}
        found = await _find_plan_photos(result.days, result.recommendations, photo_finder)
        # then the suggested places' (stored with the plan when found before it's saved, else on their own)
        return {**found, **await _find_suggestion_photos(suggested or [], photo_finder)}

    photos = asyncio.ensure_future(place_photos())
    others = [asyncio.ensure_future(t) for t in (weather(), wikipedia_photos())]
    enrichment = {photos, details, *others}
    metadata = _metadata(result, fingerprint, config, reused, activity_types)
    metadata["suggestedPlaces"] = suggested

    def save_now() -> "asyncio.Future[None]":
        # Copied on this thread, so enrichment still running can't change the plan while it's written out.
        days = [d.model_copy(deep=True) for d in result.days]
        recs = [r.model_copy(deep=True) for r in result.recommendations]
        saved = {**metadata, "suggestedPlaces": [dict(p) for p in suggested] if suggested is not None else None}

        def save_and_bump() -> None:
            try:  # the version this plan replaces, kept in the trip's history before it's overwritten
                history.save_current(db, trip_id)
            except Exception:
                logger.exception("Couldn't keep trip %s's version before saving its new plan", trip_id)
            repo.save_generation(db, trip_id, request=request, recommendations=recs, days=days,
                                 metadata=saved, generated_at=now)
            # Only now is the plan complete for anyone reading it, so this is when other members' pages are told.
            # The styles its plan shows go with it, for Browse Trips (a trip made without choosing any).
            from app.services.trip_preview import map_points

            try:
                versions.bump_version(db, trip_id, updated_by, fields={
                    "derivedStyles": derive_styles(days, config),
                    "mapPoints": map_points(saved, request.round_trip),  # where it goes, for Browse Trips' map
                    # What it spends a day, for recommending trips that cost about what this traveler's do.
                    "dailyCostUsd": daily_cost_usd(days, result.transit_per_day),
                    # What it comes to for one traveler, flights and places to stay included: matched by it.
                    "costUsd": total_cost_usd(result.budget),
                }, label="Planned the itinerary")
            except TripNotFound:  # deleted while it was being planned: nobody is left to tell
                logger.info("Trip %s was deleted while its plan was being made", trip_id)
            except Exception:
                logger.exception("Couldn't bump trip %s's version after saving its plan", trip_id)

        return asyncio.ensure_future(run_in_threadpool(save_and_bump))

    async def save_later() -> None:
        await asyncio.wait(enrichment, timeout=SAVE_ENRICH_WAIT_S)
        for task in others:
            task.cancel()  # filled when the plan is read instead
        details_saved = details.done()
        started = time.perf_counter()
        try:
            await save_now()
        except Exception:
            logger.exception("Saving the generated plan for trip %s failed", trip_id)
            photos.cancel()
            details.cancel()
            return
        logger.info("Saved trip %s's plan in %.2fs", trip_id, time.perf_counter() - started)
        late: list[Awaitable[None]] = []
        if not photos.done():
            late.append(_store_late_photos(db, trip_id, photos))
        if not details_saved:
            late.append(_store_late_details(db, trip_id, details, result.days, result.recommendations))
        if late:
            store = asyncio.create_task(_gather_quietly(late))
            _late_stores.add(store)
            store.add_done_callback(_late_stores.discard)

    if defer_save:
        await asyncio.wait(enrichment, timeout=ENRICH_BUDGET_S)
        complete = all(t.done() for t in enrichment)
        lap("enrich")
        # Built now, before the enrichment still going changes anything under it.
        response = _generate_response(trip_id, now, config, reused, result, metadata, include_plan, complete)
        _track_save(trip_id, asyncio.create_task(save_later()))
    else:
        await asyncio.gather(*enrichment)
        lap("enrich")
        await save_now()
        lap("save")
        response = _generate_response(trip_id, now, config, reused, result, metadata, include_plan, True)
    logger.info("Generated trip %s: %s", trip_id, ", ".join(f"{k} {v:.2f}s" for k, v in timings.items()))
    return response


def _weather_for_planning(
    weather_service: Optional[WeatherService], request: GenerateRequest, now: datetime,
) -> Optional[engine.WeatherFetch]:
    """Each of the pool's stops' weather on the trip's dates, for the planner (engine.generate asks once the stops are
    known). Capped at WEATHER_PLAN_BUDGET_S; if it fails or runs long the trip is planned without weather, exactly as
    before weather was used. Weather never changes the search or a place's score."""
    if weather_service is None or not weather_service.is_configured():
        return None
    dates = [request.start_date + timedelta(days=i) for i in range(request.day_count)]

    async def fetch(pool: SearchPool) -> engine.WeatherByStop:
        stops = [StopOut(index=s.index, query=s.query, name=s.name, location=LatLngOut(lat=s.location.lat,
                         lng=s.location.lng), radius_km=s.radius_km) for s in pool.stops]
        try:
            return await asyncio.wait_for(weather_service.weather_by_stop(stops, dates, now.date()),
                                          WEATHER_PLAN_BUDGET_S)
        except Exception as exc:
            logger.warning("Weather for planning failed or ran long; planning without it: %r", exc)
            return {}

    return fetch


def _with_pinned(result: GenerationResult, pinned: Sequence[FixedBlock], config: RecommenderConfig) -> None:
    """Pinned items on the plan's travel days (driving, transit, the way home), which the planner doesn't walk with a
    day clock: each goes into its day at its time as adding it did (scheduling/pinned.py), the places it overlaps back
    to the suggestions, and a must-visit it overlaps makes way, with a warning. Stay days already have theirs (the
    planner plans around them), and items whose day the plan doesn't have are left for the traveler (flagged)."""
    if not pinned:
        return
    days = {d.date: i for i, d in enumerate(result.days)}
    by_id = {r.place_id: r for r in result.recommendations}
    for block in sorted(pinned, key=lambda b: (b.day, b.start)):
        i = days.get(block.day)
        if i is None or any(a.pinned_id == block.pinned_id for a in result.days[i].activities):
            continue
        before = result.days[i - 1] if i > 0 else None
        after = result.days[i + 1] if i + 1 < len(result.days) else None
        away = km_from_plan(result.days[i], block, before, after)
        placement = place_pinned(result.days[i], block, config, must_visit="make_way", away_km=away)
        result.days[i] = placement.day
        result.warnings.extend(placement.warnings + dropped_meal_warnings(placement, block, config))
        for d in placement.displaced:
            rec = by_id.get(d.activity.place_id or "")
            if rec is not None and d.reason != "meal_moved":
                rec.status, rec.scheduled_date = "suggested", None


def _store_in_background(trip_id: str, store: Any, *args: Any) -> None:
    """Run a store (a repository write) after the response, in a worker thread; it only saves time later, so a
    failure is logged, never raised."""
    async def run() -> None:
        try:
            await run_in_threadpool(store, *args)
        except Exception as exc:
            logger.warning("Background store for trip %s failed: %r", trip_id, exc)

    task = asyncio.get_running_loop().create_task(run())
    _late_stores.add(task)
    task.add_done_callback(_late_stores.discard)


async def _gather_quietly(steps: list[Awaitable[None]]) -> None:
    await asyncio.gather(*steps, return_exceptions=True)


def _details_found(days: list[Day], places: Iterable[Recommendation]) -> dict[str, dict[str, Any]]:
    """The details (about, website, article, summary) the places and the plan's visits now have, by place id, for
    repo.save_place_details (which stores only what's still missing)."""
    found: dict[str, dict[str, Any]] = {}
    for place in [*places, *(a for d in days for a in d.activities if a.place_id)]:
        fields = {"about": place.about, "website": place.website, "wikipediaUrl": place.wikipedia_url,
                  "summary": place.summary}
        entry = found.setdefault(place.place_id or "", {})
        for k, v in fields.items():
            if v is not None:
                entry.setdefault(k, v)
    found.pop("", None)
    return {pid: fields for pid, fields in found.items() if fields}


def _weather_filled(days: list[Day]) -> int:
    """How much weather the days carry (days, hourly forecasts, forecasts in place of typical days, visits): it grows
    when a read fills some in."""
    return sum((d.weather is not None) + bool(d.weather and d.weather.hourly_forecast)
               + bool(d.weather and d.weather.source == "forecast")
               + (d.transit_weather is not None) + sum(a.weather is not None for a in d.activities) for d in days)


async def _store_late_details(db: FirestoreClient, trip_id: str, details: "asyncio.Future[None]",
                              days: list[Day], recommendations: list[Recommendation]) -> None:
    """Place details that came in after the plan was saved, stored onto it (only where still missing)."""
    try:
        await details
        found = _details_found(days, (r for r in recommendations if r.status in ("scheduled", "suggested")))
        if found:
            await run_in_threadpool(repo.save_place_details, db, trip_id, found)
    except Exception as exc:  # the plan page fills in what's missing when it reads the plan
        logger.warning("Storing late place details for trip %s failed: %r", trip_id, exc)


async def _store_late_photos(db: FirestoreClient, trip_id: str,
                             photos: "asyncio.Future[dict[str, dict[str, Any]]]") -> None:
    try:
        found = await photos
        if found:
            await run_in_threadpool(repo.save_place_photos, db, trip_id, found)
    except Exception as exc:  # the plan page looks up whatever is missing
        logger.warning("Storing late photos for trip %s failed: %r", trip_id, exc)


def _generate_response(trip_id: str, now: datetime, config: RecommenderConfig, reused: bool,
                       result: GenerationResult, metadata: dict[str, Any], include_plan: bool,
                       complete: bool) -> GenerateResponse:
    response = GenerateResponse(
        trip_id=trip_id, generated_at=now, config_version=config.version, reused_search_pool=reused,
        places_requests=result.places_requests, stops=result.stops, legs=result.legs, days=result.days,
        counts=result.counts, suggestions=result.suggestions(config.selection.suggestions_in_response),
        warnings=result.warnings, budget=result.budget, must_visit_results=result.must_visit_results,
    )
    if include_plan:
        suggested = sorted((r for r in result.recommendations if r.status == "suggested"), key=lambda r: r.rank)
        response.plan = plan_response(trip_id, {**metadata, "generatedAt": now}, result.days, suggested,
                                      status="complete" if complete else "enriching")
    return response.model_copy(deep=True)


async def _find_plan_photos(days: list[Day], recommendations: list[Recommendation],
                            finder: PlacePhotoFinder) -> dict[str, dict[str, Any]]:
    """A photo for each visit of the first PHOTO_DAYS_AT_GENERATION days and the best suggestions that lack one
    (places/photos.py), set on the visits
    and recommendations in place as POST /locations/place-photos would store them. Scheduled visits are asked for
    first. A lookup that failed (not one that found nothing) is left for the plan page to try again. Returns what
    was found, as stored (repo.photo_fields) by place id."""
    wanted: dict[str, tuple[str, LatLngOut]] = {}
    for day in days[:PHOTO_DAYS_AT_GENERATION]:
        for act in day.activities:
            if act.place_id and act.location and not act.image_url and not act.photo_checked:
                wanted.setdefault(act.place_id, (act.name, act.location))
    suggested = sorted((r for r in recommendations if r.status == "suggested"), key=lambda r: r.rank)
    for rec in suggested[:PHOTO_SUGGESTIONS]:
        if not rec.image_url and not rec.photo_checked:
            wanted.setdefault(rec.place_id, (rec.name, rec.location))
    if not wanted:
        return {}
    found: dict[str, dict[str, Any]] = {}

    async def one(place_id: str, name: str, at: LatLngOut) -> None:
        try:
            photo, settled = await finder.find_settled(name, LatLng(at.lat, at.lng))
        except Exception:
            return
        if not settled:
            return
        found[place_id] = repo.photo_fields(photo.url if photo else None, photo.credit if photo else None,
                                            photo.credit_url if photo else None)
        fields = {"image_url": photo.url if photo else None, "image_credit": photo.credit if photo else None,
                  "image_credit_url": photo.credit_url if photo else None, "photo_checked": True}
        targets: list[Union[Activity, Recommendation]] = [
            a for d in days for a in d.activities if a.place_id == place_id and not a.image_url]
        targets += [r for r in recommendations if r.place_id == place_id and not r.image_url]
        for target in targets:
            for field, value in fields.items():
                setattr(target, field, value)

    await asyncio.gather(*(one(pid, name, at) for pid, (name, at) in wanted.items()))
    return found


async def _direct_images(days: list[Day], recommendations: list[Recommendation]) -> None:
    """Point the plan's Wikipedia images (Special:FilePath links, two uncacheable redirects each) straight at the
    same files on Wikimedia's CDN, for the places the plan chose and its first suggestions, and drop images deleted from Commons (the
    card then finds a photo of the place or shows a map, as it would after the broken image). Never fails: a link
    it can't look up still works, just slower."""
    shown: list[Union[Activity, Recommendation]] = [a for d in days for a in d.activities if a.image_url]
    # The places the plan chose (and the first suggestions), not every suggestion: those resolve when shown.
    suggested = sorted((r for r in recommendations if r.image_url and r.status == "suggested"), key=lambda r: r.rank)
    shown += [r for r in recommendations if r.image_url and r.status == "scheduled"] + suggested[:PHOTO_SUGGESTIONS]
    try:
        direct = await direct_commons_urls(shared_http(), get_recommender_settings().wikimedia_user_agent,
                                           [p.image_url for p in shown if p.image_url])
    except Exception as exc:
        logger.warning("Resolving Wikipedia image links failed: %r", exc)
        return
    for place in shown:
        if place.image_url in direct:
            place.image_url = direct[place.image_url]


def plan_response(trip_id: str, latest: Optional[dict[str, Any]], days: list[Day],
                  suggestions: list[Recommendation], status: Optional[str] = None,
                  live: Optional[LiveCosts] = None) -> TripPlanResponse:
    """The plan as GET /plan returns it, from generation/latest's metadata, the day plans and the suggestions.
    `live`: the trip's picks, which its budget is priced with (current_budget)."""
    if latest is None:
        if not days:
            return TripPlanResponse(trip_id=trip_id, status="not_generated")
        return TripPlanResponse(trip_id=trip_id, status="complete", days=days, suggestions=suggestions)
    return TripPlanResponse(
        trip_id=trip_id,
        generated_at=latest.get("generatedAt"),
        status=status or latest.get("status", "complete"),
        days=days,
        legs=[LegOut.model_validate(l) for l in latest.get("legs", [])],
        stops=[StopOut.model_validate(s) for s in latest.get("stops", [])],
        suggestions=suggestions,
        warnings=list(latest.get("warnings") or []),
        must_visit_results=[MustVisitResult.model_validate(r) for r in latest.get("mustVisitResults") or []],
        budget=current_budget(latest, days, live),
    )


async def _fill_details(days: list[Day], recommendations: list[Recommendation], *, db: Optional[FirestoreClient] = None,
                        config: Optional[RecommenderConfig] = None) -> None:
    """What each place is, its website and article (places/details.py); never fails the request. Then any place its
    article shows gone ("was a restaurant", "has since closed") is left out of the plan and remembered as gone, so
    later plans don't pick it (places/unsuitable.py)."""
    started = time.perf_counter()
    try:
        client = WikiDetailsClient(shared_http(), get_recommender_settings().wikimedia_user_agent)
        await fill_plan_details(days, recommendations, client)
        dropped = unsuitable.drop_from_plan(days, recommendations, config or get_recommender_config(), db)
        if dropped:
            logger.info("Left out of the plan, gone or blocked: %s", ", ".join(dropped))
    except Exception as exc:
        logger.warning("Place details lookup failed: %r", exc)
    logger.info("Place details took %.2fs", time.perf_counter() - started)


def _extract_excluded_from_request(req_dict: dict[str, Any]) -> tuple[set[str], set[str]]:
    ex_places = req_dict.get("excludedPlaces", []) or req_dict.get("preferences", {}).get("excludedPlaces", []) or []
    # and the single places taken out of the trip
    ex_places = [*ex_places, *((req_dict.get("preferences") or {}).get("excludedActivities") or [])]
    ids: set[str] = set()
    names: set[str] = set()
    for p in ex_places:
        if isinstance(p, dict):
            pid = p.get("placeId") or p.get("place_id")
            name = p.get("name")
            if pid:
                ids.add(str(pid))
            if name:
                names.add(str(name).strip().lower())
    return ids, names


def without_left_out(places: list[Recommendation], left_out: Iterable[Any]) -> list[Recommendation]:
    """`places` less the activities the traveler took out of the trip since its plan was made (excluding one only
    saves it to the trip's preferences.excludedActivities, without planning again): by id, Wikidata id or name."""
    ids = {getattr(p, "place_id", None) for p in left_out} - {None}
    names = {(getattr(p, "name", "") or "").strip().lower() for p in left_out} - {""}
    if not ids and not names:
        return places
    return [r for r in places if r.place_id not in ids and (not r.wikidata or r.wikidata not in ids)
            and r.name.strip().lower() not in names]


def list_recommendations(
    db: FirestoreClient, trip_id: str, status: Optional[str], limit: int
) -> RecommendationList:
    latest = repo.load_latest(db, trip_id)
    if latest is None:
        raise RecommendationsNotGenerated()
    recs = repo.load_recommendations(db, trip_id)
    ids, names = _extract_excluded_from_request(latest.get("request", {}))
    if ids or names:
        recs = [
            r for r in recs
            if r.place_id not in ids
            and (not r.wikidata or r.wikidata not in ids)
            and r.name.strip().lower() not in names
            and (not r.town or r.town.strip().lower() not in names)
        ]
    if status:
        recs = [r for r in recs if r.status == status]
    return RecommendationList(trip_id=trip_id, generated_at=latest["generatedAt"], items=recs[:limit])


def current_budget(latest: Optional[dict[str, Any]], days: list[Day],
                   live: Optional[LiveCosts] = None) -> Optional[BudgetSummary]:
    """The plan's cost per traveler as it stands now: the visits' own estimates (edits included), getting there and
    a share of a room, against the budget it was generated for. `live`: what the trip has picked since (its flight
    and side-trip fares, its hotels, who's going and how they share rooms, app/services/trip_costs.live_costs),
    priced in place of what the plan was generated with. None for plans generated before costs were estimated."""
    stored = (latest or {}).get("budget")
    if not stored or any(a.estimated_cost_usd is None for d in days for a in d.activities if a.place_id or a.is_meal):
        return None
    generated = BudgetSummary.model_validate(stored)
    transport = generated.transport
    travelers, rooms = generated.travelers, generated.rooms
    room_stay = generated.lodging_room_usd if generated.lodging_included else None
    unpriced = 0
    if live is not None:
        travelers, rooms = live.travelers, live.rooms
        room_stay, unpriced = live.room_stay_usd, live.unpriced_nights
        transport = _live_transport(transport, live)
    nights = max(0, len(days) - 1)
    lodging = lodging_for(generated.lodging_per_night_usd, nights, travelers, rooms, room_stay, unpriced)
    # The cheapest plan was worked out with the transport and lodging of the time: it moves as they have.
    cheapest = generated.cheapest_plan_usd
    if cheapest is not None:
        was = generated.transport.usd + (generated.lodging_usd or 0.0)
        cheapest = round(cheapest + transport.usd + (lodging.per_traveler_usd if lodging else 0.0) - was, 2)
    current = summarize(days, transport, generated.budget_usd, float(latest.get("transitPerDayUsd") or 0.0),
                        cheapest_plan_usd=cheapest, fitted=generated.fitted,
                        lodging=lodging, travelers=travelers, rooms=rooms)
    return with_estimates(current, generated.transport_estimate, generated.lodging_per_night_usd, days)


def _live_from_doc(trip_id: str, data: Optional[dict[str, Any]]) -> Optional[LiveCosts]:
    """The trip's picks from its stored document (None if it can't be read as a trip: priced as generated)."""
    if not data:
        return None
    try:
        from app.schemas.trips import TripOut
        from app.services.trip_costs import live_costs

        return live_costs(TripOut.model_validate({**data, "id": trip_id}))
    except Exception:  # a partial or odd document prices the plan as it was generated, not fail the save
        logger.debug("Couldn't read trip %s's picks for its budget", trip_id, exc_info=True)
        return None


def _live_for(db: FirestoreClient, trip_id: str) -> Optional[LiveCosts]:
    snap = db.collection(TRIPS).document(trip_id).get()
    return _live_from_doc(trip_id, snap.to_dict() if snap.exists else None)


def _live_transport(transport: TransportCost, live: LiveCosts) -> TransportCost:
    """Getting there with the trip's real fares now: the flight's fare for the way there and back (else what the
    plan had), and the side trips' fares where their legs have one (else the estimate's share)."""
    if transport.kind == "none" and transport.side_trips_usd <= 0:
        return transport  # travel isn't suggested: nothing priced here
    side_now = transport.side_trips_usd
    home = transport.usd - side_now
    if live.home_fare_usd is not None and live.home_fare_usd > 0 and transport.kind != "none":
        home = live.home_fare_usd
    estimate = transport.side_trips_estimate_usd if transport.side_trips_estimate_usd is not None else side_now
    side = side_trips_with_fares(estimate, live.side_fares_usd) if live.side_fares_usd else side_now
    if home == transport.usd - side_now and side == side_now:
        return transport
    update: dict[str, Any] = {"usd": round(home + side, 2), "side_trips_usd": side}
    if side != estimate:
        update["side_trips_estimate_usd"] = estimate
    return transport.model_copy(update=update)


def _changed_days(stored: list[Day], edited: list[Day]) -> list[Day]:
    """The edited days whose visits differ from the stored ones (which place, in what order, at what times)."""
    def visits(day: Day) -> list[tuple[Optional[str], str, str, str]]:
        return [(a.place_id, a.name, a.start_time, a.end_time) for a in day.activities]

    before = {d.date: visits(d) for d in stored}
    return [d for d in edited if before.get(d.date) != visits(d)]


def convert_legacy_styles(db: FirestoreClient, trip: "TripOut", days: list[Day]) -> None:
    """A trip read with its plan that's missing what it keeps about it (derived_styles, map_points or daily_cost_usd
    None: planned before they were kept): store them in the background, after the response. Trips that have them all
    are left alone (and a plan without costs never gets a daily cost, so it isn't tried again for that)."""
    missing_cost = (trip.daily_cost_usd is None or trip.cost_usd is None) and plan_is_priced(days)
    if (trip.derived_styles is not None and trip.map_points is not None and not missing_cost) or not days:
        return
    from recommendation_system.config import get_recommender_config

    asyncio.get_running_loop().run_in_executor(
        None, remember_trip_styles, db, trip.id, [d.model_copy(deep=True) for d in days], get_recommender_config(),
        bool(trip.round_trip or trip.is_round_trip))


def remember_trip_styles(
    db: FirestoreClient, trip_id: str, days: list[Day], config: RecommenderConfig, round_trip: bool = False,
) -> None:
    """Store what a legacy trip's plan shows (its styles, and its map points from the stored plan's stops), when its
    plan is read. Derived data, not an edit: no version bump, no updatedAt. Best effort: the next read tries again."""
    from app.services.trip_preview import map_points

    try:
        fields: dict[str, Any] = {"derivedStyles": derive_styles(days, config)}
        latest = repo.load_latest(db, trip_id)
        if latest:
            fields["mapPoints"] = map_points(latest, round_trip)
            cost = daily_cost_usd(days, float(latest.get("transitPerDayUsd") or 0.0))
            if cost is not None:
                fields["dailyCostUsd"] = cost
            total = total_cost_usd(current_budget(latest, days, _live_for(db, trip_id)))
            if total is not None:
                fields["costUsd"] = total
        db.collection(TRIPS).document(trip_id).update(fields)
        from app.services import browse_index

        browse_index.trip_changed(db, trip_id)  # its card shows them too
    except Exception as exc:
        logger.warning("Couldn't store trip %s's styles: %r", trip_id, exc)


def save_plan_edits(
    db: FirestoreClient, trip_id: str, edit: PlanEditRequest, config: RecommenderConfig,
    *, expected_version: int, updated_by: str,
) -> tuple[list[Day], int]:
    """Apply the traveler's edits (scheduling/edits.py) to the stored plan and save them, with the new version of
    the trip. The plan is read, edited and written in one transaction with the version check and bump, so an edit
    made on an older version (TripConflict) never overwrites a newer plan."""
    latest = repo.load_latest(db, trip_id)
    if latest is None:
        raise RecommendationsNotGenerated()
    transit_per_day = float(latest.get("transitPerDayUsd") or 0.0)
    saved: list[Day] = []

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        stored = repo.load_days(db, trip_id, transaction)
        days, changed = apply_plan_edits(stored, repo.load_recommendations(db, trip_id, None, transaction),
                                         edit, config)
        # Only the days whose visits moved are written; the rest are already stored as they are.
        repo.queue_plan_edits(db, transaction, trip_id, _changed_days(stored, days), changed)
        saved[:] = days
        # The plan's styles and what it spends a day, as edited.
        return {"derivedStyles": derive_styles(days, config), "dailyCostUsd": daily_cost_usd(days, transit_per_day),
                "costUsd": total_cost_usd(current_budget(latest, days, _live_from_doc(trip_id, data)))}

    version = versions.mutate_trip(db, trip_id, expected_version, updated_by, apply)
    return saved, version


async def get_plan_for_trip(
    db: FirestoreClient,
    trip_id: str,
    weather_service: Optional[WeatherService] = None,
    wikipedia_service: Optional[WikipediaService] = None,
    live: Optional[LiveCosts] = None,
) -> TripPlanResponse:
    started = time.perf_counter()
    filled: list[str] = []
    await wait_for_pending_save(trip_id)
    # Three independent reads, side by side. The pool (its chunks and the photos found since the last generation, one
    # query) is read once: the suggestions come from it, and so does the details fill below.
    latest, days, pool = await asyncio.gather(
        asyncio.to_thread(repo.load_latest, db, trip_id),
        asyncio.to_thread(repo.load_days, db, trip_id),
        asyncio.to_thread(repo.read_pool, db, trip_id),
    )
    pool.apply_photos(days)
    suggestions = pool.places("suggested")
    if latest:
        ids, names = _extract_excluded_from_request(latest.get("request", {}))
        if ids or names:
            suggestions = [
                s for s in suggestions
                if s.place_id not in ids
                and (not s.wikidata or s.wikidata not in ids)
                and s.name.strip().lower() not in names
                and (not s.town or s.town.strip().lower() not in names)
            ]
    stops = [StopOut.model_validate(s) for s in (latest.get("stops", []) if latest else [])]

    if days and weather_service is not None and weather_service.is_configured():
        today = datetime.now(timezone.utc).date()
        needs_weather = any(
            (d.date - today).days >= 0
            and (
                d.weather is None
                or not d.weather.hourly_forecast
                or any(a.weather is None for a in d.activities if a.start_time)
                # stored as typical, and now the forecast reaches it
                or (d.weather.source == "typical" and in_forecast_range(d.date, today))
            )
            for d in days
        )
        if needs_weather:
            filled.append("weather")
            had = _weather_filled(days)
            try:
                is_road = bool(latest and latest.get("request", {}).get("tripType") == "road_trip")
                await asyncio.wait_for(weather_service.enrich_days(
                    days=days,
                    stops=stops,
                    is_road_trip=is_road,
                    today=today,
                ), WEATHER_BUDGET_S)
            except Exception as w_exc:
                logger.warning("Weather enrichment on get_plan failed or ran long: %r", w_exc)
            # Keep what came back with the trip, so the next read doesn't ask Open-Meteo again. Only when something
            # came back: storing reads every day document again.
            if _weather_filled(days) > had:
                _store_in_background(trip_id, repo.save_day_weather, db, trip_id,
                                     [d.model_copy(deep=True) for d in days])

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

    missing_act_ids = {a.place_id for d in days for a in d.activities if a.place_id and a.about is None}
    missing_sug = any(s.about is None for s in suggestions)
    if missing_act_ids or missing_sug:
        # Plans saved before places carried their details: only needed places are read.
        filled.append("details")
        recs = pool.places()
        by_id = {r.place_id: r for r in recs}
        try:  # capped like the weather: whatever is still missing is looked up on the next read
            await asyncio.wait_for(_fill_details(days, recs, db=db), WEATHER_BUDGET_S)
        except asyncio.TimeoutError:
            logger.warning("Place details for trip %s ran long; showing what came back", trip_id)
        suggestions = [by_id.get(s.place_id, s) for s in suggestions]
        # Stored with the plan, so the next read doesn't look them up (and read every place) again.
        found = _details_found(days, (r for r in recs if r.status in ("scheduled", "suggested")))
        if found:
            _store_in_background(trip_id, repo.save_place_details, db, trip_id, found)

    # Places found gone or blocked since this plan was made aren't shown (places/unsuitable.py): trips planned before
    # a rule existed lose them too. The stored plan keeps them; the next edit or generation leaves them out.
    unsuitable.drop_from_plan(days, suggestions, get_recommender_config(), None)
    logger.info("Read trip %s's plan in %.2fs%s", trip_id, time.perf_counter() - started,
                f" (filled in {', '.join(filled)})" if filled else "")
    return plan_response(trip_id, latest, days, suggestions, live=live)
