from __future__ import annotations

import asyncio
import inspect
from functools import partial
from datetime import date, datetime, timezone
import logging
from typing import Annotated, Any, Optional

from pydantic import ValidationError
from fastapi import APIRouter, Body, Depends, Path, Query, Response
from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.dependencies import (
    get_places_service,
    get_weather_service,
    get_wikipedia_service,
    optional_profile,
    require_expected_version,
    require_profile,
    require_trip_role,
)
from app.errors import (
    BudgetTooLow,
    ErrorResponse,
    MustVisitExists,
    MustVisitTooMany,
    PreferencesInvalid,
    StopsInvalid,
    TripTooShort,
    TripNotFound,
)
from app.firebase import get_db
from app.repositories import trip_versions as versions
from app.rate_limit import limit_day_regenerations, limit_generation, limit_places
from app.repositories import trips as trips_repo
from app.schemas.trips import (
    BudgetUpdate,
    DatesUpdate,
    ExcludedLocationsUpdate,
    MustVisitAdd,
    MustVisitList,
    MustVisitPlace,
    MustVisitUpdate,
    PreferencesUpdate,
    StopsUpdate,
    TripOut,
    check_budget,
    check_dates,
)
from app.schemas.users import UserOut
from app.services import pinned_items as pinned_service
from app.services import trip_costs
from app.services.hotels import stay_search
from app.services.places import PlacesService
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import regenerate_day, service
from recommendation_system.api.group_picks import load_new_must_visits
from recommendation_system.api.dependencies import get_photo_finder, get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient
from recommendation_system.places.photos import PlacePhotoFinder
from recommendation_system.schemas import (
    GenerateRequest,
    GenerateResponse,
    RecommendationList,
    RecommendationStatus,
    TripPlanResponse,
)
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.schemas.responses import PlanSaved
from recommendation_system.schemas.request import check_off_path
from recommendation_system.search import off_path_km
from app.schemas.flights import FlightRouteResponse, SideTripFlights
from scheduling.trip_input_adapter import convert_detour_to_km, flight_times_from, trip_json_to_generate_request

from trip_assistant.changes.repository import ChangeStore, FirestoreChangeStore
from app.services.trip_ended import refuse_ended_trip_edits

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/trips", tags=["recommendations"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits


@router.post(
    "/{trip_id}/generate",
    response_model=GenerateResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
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
    When generation fails on our side (the place search or the planner), it's 502 plan_generation_failed and nothing
    is saved: the trip keeps the plan and version it had.
    """
    trip_id = trip.id
    if await service.wait_for_pending_save(trip_id):  # an earlier generation is still saving: its bump comes first
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id) or trip
    versions.check_version(trip.version, expected_version)  # the plan itself is saved, and the version bumped, later
    try:
        from_trip = trip_json_to_generate_request(trip.model_dump(by_alias=True))
    except ValidationError as exc:  # the trip's stops can't make a plan: say so, not a 500
        raise StopsInvalid(str(exc.errors()[0]["msg"]).removeprefix("Value error, ")) from exc
    if payload is None:
        payload = from_trip
    else:  # the trip's own list is the only one planned: a list in the body can't bring back a removed place
        payload = payload.model_copy(update={"must_visit": from_trip.must_visit})

    # The side trips' flights and the trip's own (looked for now if never yet), side by side, then the plan starts
    # after each lands.
    (payload, side_flights), flight_route = await asyncio.gather(
        _with_side_trip_flights(db, trip, payload), _trip_flight_for_plan(db, trip, caller, payload))
    payload = _with_flight_times(trip, payload, flight_route, side_flights)
    # Who's going, how they share rooms and what's priced already: the plan is fitted to each traveler's real share.
    payload = payload.model_copy(update=trip_costs.request_fields(trip, flight_route, side_flights))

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
        pinned=pinned_service.placeable(trip.pinned_items, trip.start_date, trip.end_date),
    )
    response.headers["Server-Timing"] = ", ".join(f"{k};dur={v * 1000:.0f}" for k, v in timings.items())
    # The hotels for every night, looked for as soon as the plan is saved rather than when the page asks.
    stay_search.start_after_generation(db, trip, caller, client, places_service)
    if result.plan is not None:
        # The plan is returned before it is saved; the trip will be at the next version once it is.
        result.plan = result.plan.model_copy(update={"version": trip.version + 1})
    return result


async def _with_side_trip_flights(
    db: FirestoreClient, trip: TripOut, payload: GenerateRequest,
) -> tuple[GenerateRequest, Optional[SideTripFlights]]:
    """A destination trip with extra destinations: are they flown to, or (no flight found) driven? Searches the flights
    (or reuses the stored answer for the same search) and sets how the plan reaches them, with the reason. Also hands
    back the flights, as the traveler sees them, for the plan to start each side trip after its flight lands."""
    if payload.trip_type != "destination" or len(payload.stops) < 2 or not trip.preferences.suggest_transport:
        # (flight suggestions off: no flights are searched; the extras are still reached the usual way, by air)
        return payload.model_copy(update={"additional_mode": "flight", "additional_note": None}), None
    from datetime import timedelta

    from app.services.flights.side_trips import resolve_side_trips

    dates = [payload.start_date + timedelta(days=i) for i in range(payload.day_count)]
    try:
        found = await resolve_side_trips(
            db, trip.id, trip.side_trip_flights, payload.stops[0].name, [s.name for s in payload.stops[1:]], dates,
            getattr(trip.preferences, "preferred_airline", None))
    except TripTooShort:
        return payload, None  # the plan says so, with its own error
    if found is not None:
        found = found.for_traveler(trip.preferences.preferred_airlines, trip.preferences.excluded_airlines)
    if found is None or found.mode == "flight":
        return payload.model_copy(update={"additional_mode": "flight", "additional_note": None}), found
    return payload.model_copy(update={"additional_mode": "road", "additional_note": found.note}), found


async def _trip_flight_for_plan(
    db: FirestoreClient, trip: TripOut, caller: UserOut, payload: GenerateRequest,
) -> Optional[FlightRouteResponse]:
    """The flight the trip shows (the one Waypoint picked, or the traveler's own pick), as the traveler sees it. A
    destination trip whose flight was never looked for has it looked for now, as the planning page would right after,
    so its very first plan already starts after that flight; picking another plans the trip again around it."""
    if payload.trip_type != "destination" or not trip.preferences.suggest_transport:
        return None
    if trip.flight_route is not None:
        return trip.flight_route
    from app.routers.trips import _trip_flight_route

    prefs = trip.preferences
    try:
        found = await _trip_flight_route(False, trip, caller, db)
        return found.for_traveler(prefs.preferred_airlines, prefs.excluded_airlines)
    except Exception as exc:  # no flight to plan around: every day in full, as without one
        logger.warning("Couldn't look up trip %s's flight before planning: %r", trip.id, exc)
        return None


def _with_flight_times(
    trip: TripOut, payload: GenerateRequest, flight_route: Optional[FlightRouteResponse],
    side_flights: Optional[SideTripFlights],
) -> GenerateRequest:
    """When the trip's flights land, so nothing is planned before then (scheduling/flights.py): the trip's own flight
    and each side trip's."""
    if payload.trip_type != "destination" or not trip.preferences.suggest_transport:
        return payload.model_copy(update={"flight_times": None})
    side = side_flights if side_flights is not None else trip.side_trip_flights
    times = flight_times_from(
        flight_route.model_dump(by_alias=True, mode="json") if flight_route is not None else None,
        side.model_dump(by_alias=True, mode="json") if side is not None else None,
        payload.start_date, payload.end_date)
    return payload.model_copy(update={"flight_times": times})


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
    caller: UserOut = Depends(optional_profile),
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
            live=trip_costs.live_costs(trip),  # its budget priced with the trip's flights, hotels and rooms
        )
    except TypeError:
        plan_res = service.get_plan_for_trip(db, trip_id)

    if inspect.isawaitable(plan_res):
        plan_res = await plan_res
    plan_res = plan_res.model_copy(update={
        "version": trip.version,
        "suggestions": service.without_left_out(plan_res.suggestions, trip.preferences.excluded_activities)})
    service.convert_legacy_styles(db, trip, plan_res.days)  # a trip from before derivedStyles gets them now
    from app.services import shared_view

    # Someone not on the trip sees it without its dates (Day 1, Day 2...): see shared_view.
    return shared_view.for_visitor(plan_res, trip) if shared_view.hides_details(trip, caller) else plan_res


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


def get_change_store(db: FirestoreClient = Depends(get_db)) -> ChangeStore:
    """Where a regenerated day is kept as a change set, for Undo (trip_assistant/changes). Its own dependency: the
    assistant's (trip_assistant/api/dependencies.py) imports this module."""
    return FirestoreChangeStore(db)


_REGENERATE_ERRORS: dict[int | str, dict[str, object]] = {
    400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}, 403: {"model": ErrorResponse},
    404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 429: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


@router.post("/{trip_id}/plan/days/{day}/regenerate/preview", response_model=regenerate_day.RegeneratedDayOut,
             responses=_REGENERATE_ERRORS)
async def preview_regenerated_day(
    day: date,
    body: Annotated[Optional[dict[str, Any]], Body()] = None,
    trip: TripOut = Depends(require_trip_role("editor")),
    caller: UserOut = Depends(limit_day_regenerations),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> regenerate_day.RegeneratedDayOut:
    """Plan one stay day again with the traveler's settings for it (pace, indoor only, places or kinds to avoid) and
    return it with its hash and the before/after diff. Writes nothing. Owners and editors only. 400 for what can't be
    regenerated yet (a road trip, a travel day or the way home, a placeholder plan, settings changed since the plan
    was made) and for settings it can't use."""
    parsed = regenerate_day.parse_body(body, regenerate_day.RegenerateDayIn)
    await service.wait_for_pending_save(trip.id)
    return await run_in_threadpool(regenerate_day.preview_day, db, trip, day, parsed, config)


@router.post("/{trip_id}/plan/days/{day}/regenerate/apply", response_model=regenerate_day.RegenerateAppliedOut,
             responses=_REGENERATE_ERRORS)
async def apply_regenerated_day(
    day: date,
    body: Annotated[Optional[dict[str, Any]], Body()] = None,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(limit_day_regenerations),
    db: FirestoreClient = Depends(get_db),
    store: ChangeStore = Depends(get_change_store),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> regenerate_day.RegenerateAppliedOut:
    """Plan the day again from the same inputs as its preview and save it (409 regenerate_preview_changed if it comes
    out different from the preview's hash, 409 trip_conflict if the trip moved past expectedVersion). Saved as an
    applied change set: Undo is POST /trips/{tripId}/assistant/changes/{changeId}/undo. Nothing else changes."""
    parsed = regenerate_day.parse_body(body, regenerate_day.RegenerateApplyIn)
    await service.wait_for_pending_save(trip.id)
    return await run_in_threadpool(regenerate_day.apply_day, db, store, trip, day, parsed,  # type: ignore[arg-type]
                                   expected_version, caller.uid, config)


def _must_visit_errors() -> dict[int | str, dict[str, object]]:
    return {
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    }


@router.get(
    "/{trip_id}/must-visit",
    response_model=MustVisitList,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_must_visit(trip: TripOut = Depends(require_trip_role("viewer"))) -> MustVisitList:
    """The trip's shared must-visit list, each place with who added it (addedBy, addedByUsername, addedAt). Anyone who
    can see the trip. Places added before ids existed carry their place id as `id` and the owner as `addedBy`."""
    return MustVisitList(must_visit=trip.must_visit, version=trip.version)


@router.post(
    "/{trip_id}/must-visit",
    response_model=TripOut,
    status_code=201,
    responses={**_must_visit_errors(), 400: {"model": ErrorResponse}},
)
async def add_must_visit(
    payload: MustVisitAdd,
    trip: TripOut = Depends(require_trip_role("editor")),
    caller: UserOut = Depends(limit_places),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> TripOut:
    """Add one place to the trip's must-visit list. Any owner or editor can (every member can edit today); the place is stored with who added it, and only
    they can remove it. The place is loaded and checked against the trip's stops (422 if it isn't on the trip), and
    one already on the list is 400 must_visit_exists ("Already added by ..."). Needs no expectedVersion: adds don't
    conflict with other edits. The version still moves (the other members' pages are told) and the response is
    the trip at it. It doesn't plan again: generate when you want the plan to follow."""
    trip_id = trip.id
    current = trip.must_visit
    config_max = config.must_visit.max_places
    if any(m.place_id == payload.place_id for m in current):  # the quick no, before any lookup; re-checked when written
        existing = next(m for m in current if m.place_id == payload.place_id)
        raise MustVisitExists(f"Already added by {existing.added_by_username}." if existing.added_by_username else "Already added.")
    if len(current) >= config_max:
        raise MustVisitTooMany(f"A trip can have at most {config_max} must-visit places.")
    # A generation still saving bumps the version first: waited for while the place is looked up (neither needs the
    # other), and before anything is written.
    saved, loaded = await asyncio.gather(
        service.wait_for_pending_save(trip_id),
        load_new_must_visits(trip, [MustVisitPlace(place_id=payload.place_id, name=payload.name)], client, config),
        return_exceptions=True,
    )
    if isinstance(loaded, BaseException):
        raise loaded
    if isinstance(saved, BaseException):  # never raises, but a gather result is typed as if it could
        raise saved
    doc = trips_repo.must_visit_doc(loaded[payload.place_id], caller, datetime.now(timezone.utc))
    updated = await run_in_threadpool(trips_repo.add_must_visit, db, trip_id, doc, caller.uid, config_max)
    if updated is None:
        raise TripNotFound()
    return updated


@router.delete(
    "/{trip_id}/must-visit/{must_visit_id}",
    response_model=TripOut,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
async def remove_must_visit(
    must_visit_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,512}$")],
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Remove a must-visit place you added, or any of them if you own the trip (403 not_your_must_visit otherwise).
    Removing one already gone is not an error. Needs no expectedVersion; the version moves and the response is the
    trip at it. It doesn't plan again."""
    await service.wait_for_pending_save(trip.id)
    updated = await run_in_threadpool(trips_repo.remove_must_visit, db, trip.id, must_visit_id, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


@router.put(
    "/{trip_id}/must-visit",
    response_model=TripOut,
    responses=_must_visit_errors(),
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
    """Replace the trip's whole must-visit list (the trip form's edit mode; the trip assistant). Under the same rules
    as the add and remove routes: places already on the list are kept as stored, new ones are loaded, checked against
    the trip's stops (422 naming the place) and stamped as added by the caller, and leaving out a place someone else
    added is 403 not_your_must_visit. Generate again afterwards."""
    trip_id = trip.id
    await service.wait_for_pending_save(trip_id)  # a generation still saving bumps the version first
    wanted = list({m.place_id: m for m in payload.must_visit}.values())
    max_places = config.must_visit.max_places
    if len(wanted) > max_places:
        raise MustVisitTooMany(f"A trip can have at most {max_places} must-visit places.")

    on_list = {m.place_id for m in trip.must_visit}
    loaded = await load_new_must_visits(trip, [m for m in wanted if m.place_id not in on_list], client, config)
    now = datetime.now(timezone.utc)
    new_docs = {place_id: trips_repo.must_visit_doc(m, caller, now) for place_id, m in loaded.items()}
    updated = await run_in_threadpool(
        trips_repo.set_must_visit, db, trip_id, [m.place_id for m in wanted], new_docs, caller.uid, expected_version,
        max_places)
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
    if {"styles", "tripStyles", "pace"} & changes.keys():  # what suggestions rank this trip's members by
        from app.services import suggestions

        suggestions.mark_stale(db, list(updated.trip_members))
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
