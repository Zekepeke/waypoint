from __future__ import annotations

import inspect
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, Response
from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.dependencies import get_weather_service, get_wikipedia_service, optional_profile, require_profile
from app.errors import BudgetTooLow, ErrorResponse, MustVisitTooMany, TripAccessDenied, TripNotFound
from app.firebase import get_db
from app.rate_limit import limit_generation, limit_places
from app.repositories import trips as trips_repo
from app.schemas.trips import (
    BudgetUpdate,
    DatesUpdate,
    LatLngIn,
    MustVisitPlace,
    MustVisitUpdate,
    TripOut,
    check_budget,
    check_dates,
)
from app.schemas.users import UserOut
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
    TripId,
    TripPlanResponse,
)
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.search.must_visit import build_trip_area, check_on_trip, load_must_visits
from scheduling.trip_input_adapter import trip_json_to_generate_request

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
    trip_id: Annotated[TripId, Path()],
    response: Response,
    payload: Optional[GenerateRequest] = None,
    include_plan: Annotated[bool, Query(alias="includePlan")] = False,
    caller: UserOut = Depends(limit_generation),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
    photo_finder: PlacePhotoFinder = Depends(get_photo_finder),
) -> GenerateResponse:
    """Search, score and schedule the trip, replacing any earlier generation for it.

    If payload is omitted, the stored trip data in Firestore is used to construct the request.
    With refreshSearch false (the default), a stored search for the same stops/styles is
    reused and only scoring + scheduling re-run. Photos for the plan's cards are found and stored with it.
    With includePlan=true the response also carries `plan`, exactly what GET /plan would return next.
    It answers before the plan is saved; reads and edits of the plan wait for the save.
    """
    if payload is None:
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
        if trip is None:
            raise TripNotFound()
        payload = trip_json_to_generate_request(trip.model_dump(by_alias=True))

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
        photo_finder=photo_finder,
        defer_save=service.DEFER_SAVES,
        include_plan=include_plan,
    )
    response.headers["Server-Timing"] = ", ".join(f"{k};dur={v * 1000:.0f}" for k, v in timings.items())
    return result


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
    trip_id: Annotated[TripId, Path()],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
) -> TripPlanResponse:
    """Fetch the scheduled daily itinerary, driving legs, and suggestions for the planning page."""
    trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
    if trip is None:
        raise TripNotFound()

    if (
        not trip.is_public
        and trip.visibility == "private"
        and caller.uid not in trip.trip_members
        and caller.uid not in trip.shared_user_ids
    ):
        raise TripAccessDenied()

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
    return plan_res


@router.get(
    "/{trip_id}/recommendations",
    response_model=RecommendationList,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_recommendations(
    trip_id: Annotated[TripId, Path()],
    status: Optional[RecommendationStatus] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    _: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> RecommendationList:
    """Every scored place for the trip in rank order; filter by status (e.g. "suggested" for the panel)."""
    service.wait_for_pending_save_sync(trip_id)
    return service.list_recommendations(db, trip_id, status, limit)


EDITOR_ROLES = ("owner", "editor")


@router.put(
    "/{trip_id}/plan/days",
    response_model=list[Day],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def edit_plan_days(
    trip_id: Annotated[TripId, Path()],
    payload: PlanEditRequest,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> list[Day]:
    """Save the traveler's own changes to the plan: visits reordered (within or across days), added from the
    trip's scored places, removed, or retimed. Every day is sent, in order; places are named by id only and
    rebuilt from the trip's stored data. Owners and editors only. Generating again replaces these edits."""
    await service.wait_for_pending_save(trip_id)
    trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
    if trip is None:
        raise TripNotFound()
    member = trip.trip_members.get(caller.uid)
    if member is None or member.role not in EDITOR_ROLES:
        raise TripAccessDenied()
    return await run_in_threadpool(service.save_plan_edits, db, trip_id, payload, config)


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
    trip_id: Annotated[TripId, Path()],
    payload: MustVisitUpdate,
    caller: UserOut = Depends(limit_places),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> TripOut:
    """Replace the trip's must-visit places. Places new to the list are loaded and checked against the trip's
    stops (422 naming the place if it isn't on the trip) and stored with OpenStreetMap's name, address and
    location, not the client's; places already on it are kept as stored. Generate again afterwards."""
    trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
    if trip is None:
        raise TripNotFound()
    member = trip.trip_members.get(caller.uid)
    if member is None or member.role not in EDITOR_ROLES:
        raise TripAccessDenied()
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
    updated = await run_in_threadpool(trips_repo.set_must_visit, db, trip_id, stored, caller.uid)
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
    trip_id: Annotated[TripId, Path()],
    payload: BudgetUpdate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Change the trip's budget (one traveler, USD). Owners and editors only. Generate again afterwards: a budget
    isn't part of the search, so that only re-plans (no new place lookups)."""
    trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
    if trip is None:
        raise TripNotFound()
    member = trip.trip_members.get(caller.uid)
    if member is None or member.role not in EDITOR_ROLES:
        raise TripAccessDenied()
    try:
        check_budget(payload.budget, trip.start_date, trip.end_date)
    except ValueError as exc:
        raise BudgetTooLow(str(exc)) from exc
    updated = await run_in_threadpool(trips_repo.set_budget, db, trip_id, payload.budget)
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
    trip_id: Annotated[TripId, Path()],
    payload: DatesUpdate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Change the trip's start and end dates. Owners and editors only. Generate again afterwards: dates
    aren't part of the search fingerprint, so that only re-plans from the stored search pool."""
    trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
    if trip is None:
        raise TripNotFound()
    member = trip.trip_members.get(caller.uid)
    if member is None or member.role not in EDITOR_ROLES:
        raise TripAccessDenied()
    check_dates(payload.start_date, payload.end_date)
    updated = await run_in_threadpool(trips_repo.set_dates, db, trip_id, payload.start_date, payload.end_date)
    if updated is None:
        raise TripNotFound()
    return updated

