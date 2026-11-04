from __future__ import annotations

import inspect
from functools import partial
from typing import Annotated, Optional

from pydantic import ValidationError
from fastapi import APIRouter, Depends, Query, Response
from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.dependencies import (
    get_places_service,
    get_weather_service,
    get_wikipedia_service,
    require_expected_version,
    require_profile,
    require_trip_role,
)
from app.errors import (
    BudgetTooLow,
    ErrorResponse,
    MustVisitTooMany,
    PreferencesInvalid,
    StopsInvalid,
    TripTooShort,
    TripNotFound,
)
from app.firebase import get_db
from app.repositories import trip_versions as versions
from app.rate_limit import limit_generation, limit_places
from app.repositories import trips as trips_repo
from app.schemas.trips import (
    BudgetUpdate,
    DatesUpdate,
    ExcludedLocationsUpdate,
    LatLngIn,
    MustVisitPlace,
    MustVisitUpdate,
    PreferencesUpdate,
    StopsUpdate,
    TripOut,
    check_budget,
    check_dates,
)
from app.schemas.users import UserOut
from app.services.hotels import stay_search
from app.services.places import PlacesService
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_photo_finder, get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient
from recommendation_system.places.photos import PlacePhotoFinder
from recommendation_system.schemas import (
    Day,
    GenerateRequest,
    GenerateResponse,
    MustVisitInput,
    RecommendationList,
    RecommendationStatus,
    TripPlanResponse,
)
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.schemas.responses import PlanSaved
from recommendation_system.schemas.request import check_off_path
from recommendation_system.search import off_path_km
from recommendation_system.search.must_visit import build_trip_area, check_on_trip, load_must_visits
from scheduling.trip_input_adapter import convert_detour_to_km, trip_json_to_generate_request

router = APIRouter(prefix="/trips", tags=["recommendations"])


@router.post(
    "/{trip_id}/generate",
    response_model=GenerateResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def generate(
    response: Response,
    payload: Optional[GenerateRequest] = None,
    include_plan: Annotated[bool, Query(alias="includePlan")] = False,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(limit_generation),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
    photo_finder: PlacePhotoFinder = Depends(get_photo_finder),
    places_service: PlacesService = Depends(get_places_service),
) -> GenerateResponse:
    """Search, score and schedule the trip, replacing any earlier generation for it.

    Owners and editors only; expectedVersion must be the trip's current version (409 trip_conflict if not), and
    the version is bumped once the plan is saved. If payload is omitted, the stored trip data in Firestore is used to construct the request.
    With refreshSearch false (the default), a stored search for the same stops/styles is
    reused and only scoring + scheduling re-run. Photos for the plan's cards are found and stored with it.
    With includePlan=true the response also carries `plan`, exactly what GET /plan would return next.
    It answers before the plan is saved; reads and edits of the plan wait for the save.
    """
    trip_id = trip.id
    if await service.wait_for_pending_save(trip_id):  # an earlier generation is still saving: its bump comes first
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id) or trip
    versions.check_version(trip.version, expected_version)  # the plan itself is saved, and the version bumped, later
    if payload is None:
        try:
            payload = trip_json_to_generate_request(trip.model_dump(by_alias=True))
        except ValidationError as exc:  # the trip's stops can't make a plan: say so, not a 500
            raise StopsInvalid(str(exc.errors()[0]["msg"]).removeprefix("Value error, ")) from exc

    payload = await _with_side_trip_flights(db, trip, payload)

    timings: dict[str, float] = {}
    result = await service.generate_for_trip(
        db,
        trip_id,
        payload,
        client,
        config,
        weather_service=weather_service,
        wikipedia_service=wikipedia_service,
        timings=timings,
        updated_by=caller.uid,
        photo_finder=photo_finder,
        defer_save=service.DEFER_SAVES,
        include_plan=include_plan,
    )
    response.headers["Server-Timing"] = ", ".join(f"{k};dur={v * 1000:.0f}" for k, v in timings.items())
    # The hotels for every night, looked for as soon as the plan is saved rather than when the page asks.
    stay_search.start_after_generation(db, trip, caller, client, places_service)
    if result.plan is not None:
        # The plan is returned before it is saved; the trip will be at the next version once it is.
        result.plan = result.plan.model_copy(update={"version": trip.version + 1})
    return result


async def _with_side_trip_flights(db: FirestoreClient, trip: TripOut, payload: GenerateRequest) -> GenerateRequest:
    """A destination trip with extra destinations: are they flown to, or (no flight found) driven? Searches the flights
    (or reuses the stored answer for the same search) and sets how the plan reaches them, with the reason."""
    if payload.trip_type != "destination" or len(payload.stops) < 2 or not trip.preferences.suggest_transport:
        # (flight suggestions off: no flights are searched; the extras are still reached the usual way, by air)
        return payload.model_copy(update={"additional_mode": "flight", "additional_note": None})
    from datetime import timedelta

    from app.services.flights.side_trips import resolve_side_trips

    dates = [payload.start_date + timedelta(days=i) for i in range(payload.day_count)]
    try:
        found = await resolve_side_trips(
            db, trip.id, trip.side_trip_flights, payload.stops[0].name, [s.name for s in payload.stops[1:]], dates,
            getattr(trip.preferences, "preferred_airline", None))
    except TripTooShort:
        return payload  # the plan says so, with its own error
    if found is not None:
        found = found.for_traveler(trip.preferences.preferred_airlines, trip.preferences.excluded_airlines)
    if found is None or found.mode == "flight":
        return payload.model_copy(update={"additional_mode": "flight", "additional_note": None})
    return payload.model_copy(update={"additional_mode": "road", "additional_note": found.note})


@router.get(
    "/{trip_id}/plan",
    response_model=TripPlanResponse,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_plan(
    trip: TripOut = Depends(require_trip_role("viewer")),
    db: FirestoreClient = Depends(get_db),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
) -> TripPlanResponse:
    """Fetch the scheduled daily itinerary, driving legs, and suggestions for the planning page. Members, and
    anyone at all if the trip is public or link-shared."""
    trip_id = trip.id
    if await service.wait_for_pending_save(trip_id):  # a generation just saved: the trip's version moved with it
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id) or trip
    try:
        plan_res = service.get_plan_for_trip(
            db,
            trip_id,
            weather_service=weather_service,
            wikipedia_service=wikipedia_service,
        )
    except TypeError:
        plan_res = service.get_plan_for_trip(db, trip_id)

    if inspect.isawaitable(plan_res):
        plan_res = await plan_res
    return plan_res.model_copy(update={
        "version": trip.version,
        "suggestions": service.without_left_out(plan_res.suggestions, trip.preferences.excluded_activities)})


@router.get(
    "/{trip_id}/recommendations",
    response_model=RecommendationList,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_recommendations(
    status: Optional[RecommendationStatus] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
) -> RecommendationList:
    """Every scored place for the trip in rank order; filter by status (e.g. "suggested" for the panel). Members
    only."""
    service.wait_for_pending_save_sync(trip.id)
    found = service.list_recommendations(db, trip.id, status, limit)
    return found.model_copy(update={"items": service.without_left_out(found.items, trip.preferences.excluded_activities)})


@router.put(
    "/{trip_id}/plan/days",
    response_model=PlanSaved,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def edit_plan_days(
    payload: PlanEditRequest,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PlanSaved:
    """Save the traveler's own changes to the plan (409 trip_conflict if the trip changed since expectedVersion): visits reordered (within or across days), added from the
    trip's scored places, removed, or retimed. Every day is sent, in order; places are named by id only and
    rebuilt from the trip's stored data. Owners and editors only. Generating again replaces these edits."""
    await service.wait_for_pending_save(trip.id)
    days, version = await run_in_threadpool(
        partial(service.save_plan_edits, db, trip.id, payload, config,
                expected_version=expected_version, updated_by=caller.uid))
    return PlanSaved(days=days, version=version)


@router.put(
    "/{trip_id}/must-visit",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_must_visit(
    payload: MustVisitUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(limit_places),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> TripOut:
    """Replace the trip's must-visit places. Places new to the list are loaded and checked against the trip's
    stops (422 naming the place if it isn't on the trip) and stored with OpenStreetMap's name, address and
    location, not the client's; places already on it are kept as stored. Generate again afterwards."""
    trip_id = trip.id
    await service.wait_for_pending_save(trip_id)  # a generation still saving bumps the version first
    wanted = list({m.place_id: m for m in payload.must_visit}.values())
    if len(wanted) > config.must_visit.max_places:
        raise MustVisitTooMany(f"A trip can have at most {config.must_visit.max_places} must-visit places.")

    current = {m.place_id: m for m in trip.must_visit}
    new = [m for m in wanted if m.place_id not in current]
    loaded: dict[str, MustVisitPlace] = {}
    if new:  # one place lookup each (cached for a day); places already on the list cost nothing
        request = trip_json_to_generate_request({**trip.model_dump(by_alias=True), "mustVisit": []})
        area = await build_trip_area(request.trip_type, request.stops, request.round_trip,
                                     request.preferences.detour_km, client, config)
        places = await load_must_visits([MustVisitInput(place_id=m.place_id, name=m.name) for m in new],
                                        client, config, [])
        check_on_trip(places, area, config)
        for m, p in zip(new, places):
            # Stored under the id it was picked by (its OSM element), which place lookups resolve again.
            loaded[m.place_id] = MustVisitPlace(
                place_id=m.place_id, name=p.name, address=p.address,
                location=LatLngIn(lat=p.location.lat, lng=p.location.lng), types=list(p.types),
                primary_type=p.primary_type, added_by=caller.uid)
    stored = [current.get(m.place_id) or loaded[m.place_id] for m in wanted]
    updated = await run_in_threadpool(
        trips_repo.set_must_visit, db, trip_id, stored, caller.uid, expected_version)
    if updated is None:
        raise TripNotFound()
    return updated


@router.put(
    "/{trip_id}/budget",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_budget(
    payload: BudgetUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Change the trip's budget (one traveler, USD). Owners and editors only. Generate again afterwards: a budget
    isn't part of the search, so that only re-plans (no new place lookups)."""
    await service.wait_for_pending_save(trip.id)
    try:
        check_budget(payload.budget, trip.start_date, trip.end_date)
    except ValueError as exc:
        raise BudgetTooLow(str(exc)) from exc
    updated = await run_in_threadpool(
        trips_repo.set_budget, db, trip.id, payload.budget, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


@router.put(
    "/{trip_id}/dates",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_dates(
    payload: DatesUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Change the trip's start and end dates. Owners and editors only. Generate again afterwards: dates
    aren't part of the search fingerprint, so that only re-plans from the stored search pool."""
    check_dates(payload.start_date, payload.end_date)
    await service.wait_for_pending_save(trip.id)
    updated = await run_in_threadpool(
        trips_repo.set_dates, db, trip.id, payload.start_date, payload.end_date, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated



@router.put(
    "/{trip_id}/stops",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_stops(
    payload: StopsUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> TripOut:
    """Replace a road trip's stops, start to end (a destination trip is planned around its one destination). Owners
    and editors only. Generate again afterwards: new stops search again, and generating checks each stop is a real
    town or area and that the days cover the driving (422 naming the problem)."""
    await service.wait_for_pending_save(trip.id)
    if trip.trip_type == "destination":
        raise StopsInvalid("A destination trip is planned around one destination; only road trips have stops.")
    if len(payload.stops) > config.limits.max_stops:
        raise StopsInvalid(f"A trip can have at most {config.limits.max_stops} stops.")
    if len({s.place_id for s in payload.stops}) != len(payload.stops):
        raise StopsInvalid("A stop is in the list twice.")
    updated = await run_in_threadpool(
        trips_repo.set_stops, db, trip.id, payload.stops, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


@router.put(
    "/{trip_id}/preferences",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_preferences(
    payload: PreferencesUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> TripOut:
    """Change the trip's pace, styles, off-path distance (km) or its other preferences (accommodations, airline,
    activities, requests, daily driving distance). Owners and editors only. Generate again
    afterwards: a new pace, or styles the stored search already covers, re-plan from it; a new distance, or a style
    needing place types it never asked for, searches again. Narrowing the distance keeps the trip's must-visits:
    the range they were picked under is kept as preferences.mustVisitDetourKm."""
    await service.wait_for_pending_save(trip.id)
    changes: dict[str, object] = {}
    if payload.pace is not None:
        changes["pace"] = payload.pace
    if payload.styles is not None:
        changes["styles"] = changes["tripStyles"] = payload.styles
    if payload.accommodations is not None:
        changes["accommodations"] = payload.accommodations
    if payload.activities is not None:
        changes["activities"] = payload.activities
    # Optional values: sent as null to clear them, left out to keep them.
    for field, stored in (("preferred_airline", "preferredAirline"), ("activity_requests", "activityRequests"),
                          ("accommodation_requests", "accommodationRequests"),
                          ("daily_driving_distance", "dailyDrivingDistance")):
        if field in payload.model_fields_set:
            changes[stored] = getattr(payload, field)
    if payload.suggest_hotels is not None:
        changes["suggestHotels"] = payload.suggest_hotels
    if payload.suggest_transport is not None:
        changes["suggestTransport"] = payload.suggest_transport
    if payload.excluded_locations is not None:
        changes["excludedLocations"] = [p.model_dump(by_alias=True) for p in payload.excluded_locations]
    if payload.excluded_styles is not None:
        changes["excludedStyles"] = payload.excluded_styles
    if payload.excluded_accommodations is not None:
        changes["excludedAccommodations"] = payload.excluded_accommodations
    if payload.excluded_activities is not None:
        changes["excludedActivities"] = [p.model_dump(by_alias=True) for p in payload.excluded_activities]
    if payload.preferred_airlines is not None or "preferred_airline" in payload.model_fields_set:
        # Several now; a client that sends only the one replaces the list with it.
        from app.schemas.flights import sync_preferred_airlines
        changes["preferredAirlines"], changes["preferredAirline"] = sync_preferred_airlines(
            payload.preferred_airlines if payload.preferred_airlines is not None else [], payload.preferred_airline)
    if payload.excluded_airlines is not None:
        changes["excludedAirlines"] = list(dict.fromkeys(a.strip() for a in payload.excluded_airlines if a.strip()))
    if payload.detour_km is not None:
        try:
            check_off_path(trip.trip_type, payload.detour_km)
        except ValueError as exc:
            raise PreferencesInvalid(str(exc)) from exc
        changes["detourKm"] = payload.detour_km
        changes["maxOffPathMiles"] = round(payload.detour_km / 1.60934)
        current = trip.preferences
        detour = convert_detour_to_km(current.detour_km, current.max_off_path_miles, trip.trip_type)
        picked_under = max(off_path_km(trip.trip_type, detour, config), current.must_visit_detour_km or 0)
        if trip.must_visit and payload.detour_km < picked_under:
            changes["mustVisitDetourKm"] = picked_under
        elif current.must_visit_detour_km is not None:
            changes["mustVisitDetourKm"] = None  # the new distance covers them again (or there are none)

    updated = await run_in_threadpool(
        trips_repo.set_preferences, db, trip.id, changes, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


@router.put(
    "/{trip_id}/excluded-locations",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def set_excluded_locations(
    payload: ExcludedLocationsUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Replace the trip's excluded locations. Owners and editors only. Regenerate afterwards."""
    await service.wait_for_pending_save(trip.id)
    updated = await run_in_threadpool(
        trips_repo.set_excluded_locations, db, trip.id, payload.excluded_locations, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated
