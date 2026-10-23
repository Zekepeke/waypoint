from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, Response, status
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import (
    get_places_service,
    get_weather_service,
    get_wikipedia_service,
    optional_profile,
    require_profile,
)
from app.errors import ErrorResponse
from app.firebase import get_db
from app.rate_limit import limit_location_reads, limit_location_updates, limit_places_optional
from app.schemas.places import TripRouteResult
from app.schemas.trips import (
    AddTripMemberRequest,
    LocationUpdate,
    MemberLocation,
    NameUpdate,
    RoadTripRouteValidationRequest,
    RoadTripRouteValidationResponse,
    TripCreate,
    TripOut,
)
from app.schemas.users import UserOut
from app.services import trips as trips_service
from app.schemas.workspace import TripWorkspace
from app.services.places import PlacesService
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api import service as recommender_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post(
    "",
    response_model=TripOut,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def create_trip(
    payload: TripCreate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripOut:
    """Create a new trip owned by the authenticated user."""
    return await trips_service.create_trip(db, caller, payload, places_service)


@router.get(
    "",
    response_model=list[TripOut],
    responses={
        401: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_trips(
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> list[TripOut]:
    """List all trips that the caller owns or belongs to."""
    return trips_service.list_user_trips(db, caller)


@router.post(
    "/validate-route",
    response_model=RoadTripRouteValidationResponse,
    responses={
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def validate_road_trip_route(
    payload: RoadTripRouteValidationRequest,
    places_service: PlacesService = Depends(get_places_service),
) -> RoadTripRouteValidationResponse:
    """Validate that a road trip's destinations and stops have a drivable route between them."""
    return await trips_service.validate_road_trip_route(payload, places_service)


@router.get(
    "/route",
    response_model=TripRouteResult,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_trip_route_query(
    trip_id: Annotated[str, Query(description="The user's trip ID to calculate route for")],
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback) using trip_id query parameter."""
    return await trips_service.get_trip_route(db, caller, trip_id, places_service)


@router.get(
    "/{trip_id}",
    response_model=TripOut,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_trip(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Fetch details of a specific trip."""
    return trips_service.get_trip(db, caller, trip_id)


@router.put(
    "/{trip_id}/name",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def rename_trip(
    trip_id: Annotated[str, Path()],
    payload: NameUpdate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Rename the trip (1-100 characters). Owners and editors only."""
    return trips_service.rename_trip(db, caller, trip_id, payload.name)


@router.get(
    "/{trip_id}/workspace",
    response_model=TripWorkspace,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_trip_workspace(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
) -> TripWorkspace:
    """The trip, its plan (as GET /trips/{id}/plan) and, for road trips, its route (as GET /trips/{id}/route) in one
    round trip: what the planning page needs to show a trip. The trip and plan are read side by side."""
    # A 404/403 from the trip read fails the whole request, so no plan data goes to someone who can't see it.
    trip, plan = await asyncio.gather(
        asyncio.to_thread(trips_service.get_trip, db, caller, trip_id),
        recommender_service.get_plan_for_trip(
            db, trip_id, weather_service=weather_service, wikipedia_service=wikipedia_service),
    )
    route: Optional[TripRouteResult] = None
    if trip.trip_type != "destination" and len(plan.stops or trip.stops) >= 2:
        try:
            route = await trips_service.get_trip_route(db, caller, trip_id, places_service, trip=trip)
        except Exception as exc:  # the page draws the plan without the route line, as when GET /route fails
            logger.warning("No route for trip %s's workspace: %r", trip_id, exc)
    return TripWorkspace(trip=trip, plan=plan, route=route)


@router.get(
    "/{trip_id}/route",
    response_model=TripRouteResult,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_trip_route_path(
    trip_id: Annotated[str, Path(description="The user's trip ID to calculate route for")],
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback) using trip_id path parameter."""
    return await trips_service.get_trip_route(db, caller, trip_id, places_service)



@router.delete(
    "/{trip_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def delete_trip(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Delete a trip by ID."""
    trips_service.delete_trip(db, caller, trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{trip_id}/members",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def add_trip_member(
    trip_id: Annotated[str, Path()],
    payload: AddTripMemberRequest,
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Add a collaborator (editor or viewer) to the trip. Owners only."""
    return trips_service.add_trip_member(db, caller, trip_id, payload)


@router.delete(
    "/{trip_id}/members/{user_id}",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def remove_trip_member(
    trip_id: Annotated[str, Path()],
    user_id: Annotated[str, Path()],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Remove a collaborator from the trip. Owners can remove anyone; members can remove themselves."""
    return trips_service.remove_trip_member(db, caller, trip_id, user_id)


@router.put(
    "/{trip_id}/location",
    response_model=MemberLocation,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def share_location(
    trip_id: Annotated[str, Path()],
    payload: LocationUpdate,
    caller: UserOut = Depends(limit_location_updates),
    db: FirestoreClient = Depends(get_db),
) -> MemberLocation:
    """Share the caller's current position with the trip's members (turns sharing on). Members only."""
    return trips_service.share_location(db, caller, trip_id, payload)


@router.delete(
    "/{trip_id}/location",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def stop_sharing_location(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Stop sharing the caller's location with this trip and delete their last position. Members only."""
    trips_service.stop_sharing_location(db, caller, trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{trip_id}/locations",
    response_model=list[MemberLocation],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def list_shared_locations(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(limit_location_reads),
    db: FirestoreClient = Depends(get_db),
) -> list[MemberLocation]:
    """Last shared position of every member sharing their location, with when it was sent. Members only."""
    return trips_service.list_shared_locations(db, caller, trip_id)


