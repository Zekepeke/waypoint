from __future__ import annotations

import inspect
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import get_weather_service, get_wikipedia_service, optional_profile, require_profile
from app.errors import ErrorResponse, TripAccessDenied, TripNotFound
from app.firebase import get_db
from app.rate_limit import limit_generation
from app.repositories import trips as trips_repo
from app.schemas.users import UserOut
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import (
    GenerateRequest,
    GenerateResponse,
    RecommendationList,
    RecommendationStatus,
    TripId,
    TripPlanResponse,
)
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
    payload: Optional[GenerateRequest] = None,
    caller: UserOut = Depends(limit_generation),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
) -> GenerateResponse:
    """Search, score and schedule the trip, replacing any earlier generation for it.

    If payload is omitted, the stored trip data in Firestore is used to construct the request.
    With refreshSearch false (the default), a stored search for the same stops/styles is
    reused and only scoring + scheduling re-run.
    """
    if payload is None:
        trip = trips_repo.get_trip(db, trip_id)
        if trip is None:
            raise TripNotFound()
        payload = trip_json_to_generate_request(trip.model_dump(by_alias=True))

    try:
        return await service.generate_for_trip(
            db,
            trip_id,
            payload,
            client,
            config,
            weather_service=weather_service,
            wikipedia_service=wikipedia_service,
        )
    except TypeError:
        return await service.generate_for_trip(db, trip_id, payload, client, config)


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
    trip = trips_repo.get_trip(db, trip_id)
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
    return service.list_recommendations(db, trip_id, status, limit)
