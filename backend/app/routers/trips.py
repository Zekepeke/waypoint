from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, Response, status
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import (
    get_places_service,
    get_weather_service,
    get_wikipedia_service,
    optional_profile,
    require_expected_version,
    require_profile,
    require_trip_role,
)
from app.errors import ErrorResponse
from app.firebase import get_db
from app.rate_limit import limit_location_reads, limit_location_updates, limit_places_optional
from app.schemas.flights import FlightRouteResponse
from app.schemas.members import InviteCreate, InviteOut, TripMembersOut
from app.schemas.places import TripRouteResult
from app.services.duffel import get_destination_flight_route
from app.schemas.trips import (
    BrowseTripOut,
    LocationUpdate,
    MemberLocation,
    NameUpdate,
    RoadTripRouteValidationRequest,
    RoadTripRouteValidationResponse,
    TripCreate,
    TripOut,
    VisibilityUpdate,
)
from app.schemas.users import UserOut
from app.services import members as members_service, trips as trips_service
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


@router.get(
    "/browse",
    response_model=list[BrowseTripOut],
    responses={
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def browse_trips(
    limit: Annotated[int, Query(ge=1, le=100)] = 60,
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
) -> list[BrowseTripOut]:
    """Public trips their owners listed in Browse Trips, newest first. Open to everyone, signed in or not."""
    return trips_service.list_browse_trips(db, limit)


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
    trip: TripOut = Depends(require_trip_role("viewer", trip_id_in="query")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback) using trip_id query parameter."""
    return await trips_service.get_trip_route(db, caller, trip.id, places_service, trip=trip)


@router.get(
    "/flight-route",
    response_model=FlightRouteResponse,
    summary="Get live flight route between departure city and destination using Duffel Air",
)
async def get_flight_route_preview(
    origin: Annotated[Optional[str], Query(description="Departure city name")] = None,
    destination: Annotated[Optional[str], Query(description="Destination city name")] = None,
    departure_date: Annotated[Optional[date], Query(description="Departure date (YYYY-MM-DD)")] = None,
    return_date: Annotated[Optional[date], Query(description="Return date (YYYY-MM-DD)")] = None,
    airline: Annotated[Optional[str], Query(description="Preferred airline")] = None,
) -> FlightRouteResponse:
    """Fetch live flight route and waypoints for destination trips via Duffel (falls back to mock if unconfigured/failed)."""
    if not origin or not destination:
        return FlightRouteResponse(has_flight=False, fallback_reason="Origin or destination city missing")

    try:
        flight = await get_destination_flight_route(
            departure_city=origin,
            destination_city=destination,
            departure_date=departure_date,
            return_date=return_date,
            preferred_airline=airline,
        )
        if flight:
            return FlightRouteResponse(has_flight=True, flight=flight)
        return FlightRouteResponse(has_flight=False, fallback_reason="No live flights found or Duffel unconfigured")
    except Exception as exc:
        logger.warning("Error fetching flight route preview: %r", exc)
        return FlightRouteResponse(has_flight=False, fallback_reason=str(exc))


@router.get(
    "/{trip_id}/flight-route",
    response_model=FlightRouteResponse,
    summary="Get live flight route for a saved destination trip",
)
async def get_trip_flight_route(
    trip_id: Annotated[str, Path(description="Trip ID")],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> FlightRouteResponse:
    """Fetch live flight route, airport locations and waypoints for a saved destination trip."""
    try:
        trip = trips_service.get_trip(db, caller, trip_id)
        if trip.trip_type != "destination":
            return FlightRouteResponse(has_flight=False, fallback_reason="Trip is not a destination trip")
        departure = trip.starting_city or getattr(trip.preferences, "starting_city", None)
        destination = trip.ending_city or (trip.stops[0].name if trip.stops else None)
        if not departure or not destination:
            return FlightRouteResponse(has_flight=False, fallback_reason="Departure or destination city missing")
        airline = getattr(trip.preferences, "preferred_airline", None)

        flight = await get_destination_flight_route(
            departure_city=departure,
            destination_city=destination,
            departure_date=trip.start_date,
            return_date=trip.end_date,
            preferred_airline=airline,
        )
        if flight:
            return FlightRouteResponse(has_flight=True, flight=flight)
        return FlightRouteResponse(has_flight=False, fallback_reason="No live flights found or Duffel unconfigured")
    except Exception as exc:
        logger.warning("Error fetching trip flight route for %s: %r", trip_id, exc)
        return FlightRouteResponse(has_flight=False, fallback_reason=str(exc))


@router.get(
    "/{trip_id}",
    response_model=TripOut,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_trip(trip: TripOut = Depends(require_trip_role("viewer"))) -> TripOut:
    """Fetch details of a specific trip. Members, and anyone at all if the trip is public or link-shared."""
    return trip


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
    payload: NameUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Rename the trip (1-100 characters). Owners and editors only. 409 trip_conflict if the trip is no longer at
    expectedVersion."""
    recommender_service.wait_for_pending_save_sync(trip.id)  # a generation still saving bumps the version first
    return trips_service.rename_trip(db, caller, trip.id, payload.name, expected_version)


@router.put(
    "/{trip_id}/visibility",
    response_model=TripOut,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def set_trip_visibility(
    trip_id: Annotated[str, Path()],
    payload: VisibilityUpdate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Let anyone with the trip's link view it (read-only), or make it private again; optionally list it in
    Browse Trips. Owners only."""
    return trips_service.set_trip_public(db, caller, trip_id, payload.is_public, payload.is_listed)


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
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
    weather_service: WeatherService = Depends(get_weather_service),
    wikipedia_service: WikipediaService = Depends(get_wikipedia_service),
) -> TripWorkspace:
    """The trip, its plan (as GET /trips/{id}/plan) and, for road trips, its route (as GET /trips/{id}/route) in one
    round trip: what the planning page needs to show a trip. The trip and plan are read side by side."""
    # require_trip_role has already failed the request with a 404/403, so no plan data goes to someone who can't
    # see it.
    trip_id = trip.id
    if await recommender_service.wait_for_pending_save(trip_id):  # a generation just saved: the version moved with it
        trip = await asyncio.to_thread(trips_service.get_trip, db, caller, trip_id)
    plan = await recommender_service.get_plan_for_trip(
        db, trip_id, weather_service=weather_service, wikipedia_service=wikipedia_service)
    plan = plan.model_copy(update={"version": trip.version})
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
    trip: TripOut = Depends(require_trip_role("viewer")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback) using trip_id path parameter."""
    return await trips_service.get_trip_route(db, caller, trip.id, places_service, trip=trip)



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
    trip: TripOut = Depends(require_trip_role("owner")),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Delete a trip by ID. Owners only."""
    trips_service.delete_trip(db, trip.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_MEMBER_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member, or owner_only on owner-only routes."},
    404: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


@router.get("/{trip_id}/members", response_model=TripMembersOut, responses=_MEMBER_ERRORS)
def list_trip_members(
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
) -> TripMembersOut:
    """The trip's members (owner first) and its pending invites. Members only."""
    return members_service.list_members(db, trip)


@router.delete("/{trip_id}/members/{user_id}", response_model=TripOut, responses=_MEMBER_ERRORS)
def remove_trip_member(
    user_id: Annotated[str, Path()],
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Remove a collaborator, or leave the trip yourself. Owners can remove anyone but an owner. Removing someone
    who isn't a member is not an error: it just cancels their pending invite."""
    return trips_service.remove_trip_member(db, caller, trip, user_id)


@router.post(
    "/{trip_id}/invites",
    response_model=InviteOut,
    status_code=201,
    responses={**_MEMBER_ERRORS, 400: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def invite_to_trip(
    payload: InviteCreate,
    trip: TripOut = Depends(require_trip_role("owner")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> InviteOut:
    """Invite a user to join the trip as an editor. Owners only. Inviting again replaces the earlier invite."""
    return members_service.invite_user(db, caller, trip, payload.uid)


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


