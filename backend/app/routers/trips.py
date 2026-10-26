from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from google.cloud.firestore import Client as FirestoreClient
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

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
from app.schemas.flights import FlightRouteResponse
from app.schemas.places import TripRouteResult
from app.services.duffel import get_destination_flight_route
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
    "/flight-route",
    response_model=FlightRouteResponse,
    summary="Get live flight route between departure city and destination using Ignav (Duffel fallback)",
)
async def get_flight_route_preview(
    origin: Annotated[Optional[str], Query(description="Departure city name")] = None,
    destination: Annotated[Optional[str], Query(description="Destination city name")] = None,
    departure_date: Annotated[Optional[date], Query(description="Departure date (YYYY-MM-DD)")] = None,
    return_date: Annotated[Optional[date], Query(description="Return date (YYYY-MM-DD)")] = None,
    airline: Annotated[Optional[str], Query(description="Preferred airline")] = None,
) -> FlightRouteResponse:
    """Fetch live flight route, options and waypoints for destination trips via 2-tier Ignav/Duffel system."""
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
            opts = getattr(flight, "options", None) or [flight]
            suggs = getattr(flight, "additional_suggestions", None) or (opts[1:] if len(opts) > 1 else [])
            return FlightRouteResponse(
                has_flight=True,
                flight=flight,
                options=opts,
                additional_suggestions=suggs,
                provider=flight.provider or "duffel",
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No live flights found or unconfigured")
    except Exception as exc:
        logger.warning("Error fetching flight route preview: %r", exc)
        return FlightRouteResponse(has_flight=False, fallback_reason=str(exc))


class FlightSelectRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    option_index: int = Field(default=0, ge=0)


@router.get(
    "/{trip_id}/flight-route",
    response_model=FlightRouteResponse,
    summary="Get live flight route for a saved destination trip",
)
async def get_trip_flight_route(
    trip_id: Annotated[str, Path(description="Trip ID")],
    refresh: Annotated[bool, Query(description="Force re-querying flight providers instead of cached trip plan")] = False,
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> FlightRouteResponse:
    """Fetch live flight route, airport locations and waypoints for a saved destination trip.
    Checks the trip plan first to avoid redundant external API calls unless refresh=true."""
    try:
        trip = trips_service.get_trip(db, caller, trip_id)
        if trip.trip_type != "destination":
            return FlightRouteResponse(has_flight=False, fallback_reason="Trip is not a destination trip")

        # 1. Check if flight options are already saved in the trip plan
        if not refresh:
            try:
                doc = db.collection("trips").document(trip_id).get()
                if doc.exists:
                    data = doc.to_dict() or {}
                    stored_flight = data.get("flightRoute")
                    if stored_flight and isinstance(stored_flight, dict) and stored_flight.get("hasFlight"):
                        logger.info("Serving stored flight route & options for trip %s from trip plan", trip_id)
                        return FlightRouteResponse.model_validate(stored_flight)
            except Exception as read_err:
                logger.warning("Failed reading cached flightRoute for trip %s: %r", trip_id, read_err)

        departure = trip.starting_city or getattr(trip.preferences, "starting_city", None)
        destination = trip.primary_destination or trip.ending_city or (trip.stops[0].name if trip.stops else None)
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
            opts = getattr(flight, "options", None) or [flight]
            suggs = getattr(flight, "additional_suggestions", None) or (opts[1:] if len(opts) > 1 else [])
            resp = FlightRouteResponse(
                has_flight=True,
                flight=flight,
                options=opts,
                additional_suggestions=suggs,
                provider=flight.provider or "duffel",
            )
            # Store flight options and additional suggestions into the trip plan
            try:
                db.collection("trips").document(trip_id).set(
                    {"flightRoute": resp.model_dump(by_alias=True, mode="json")},
                    merge=True,
                )
                logger.info("Persisted flight options into trip plan for %s", trip_id)
            except Exception as store_err:
                logger.warning("Could not persist flightRoute into trip plan for %s: %r", trip_id, store_err)

            return resp
        return FlightRouteResponse(has_flight=False, fallback_reason="No live flights found or unconfigured")
    except Exception as exc:
        logger.warning("Error fetching trip flight route for %s: %r", trip_id, exc)
        return FlightRouteResponse(has_flight=False, fallback_reason=str(exc))


@router.put(
    "/{trip_id}/flight-route/select",
    response_model=FlightRouteResponse,
    summary="Select active flight option in trip plan",
)
async def select_trip_flight_option(
    trip_id: Annotated[str, Path(description="Trip ID")],
    payload: FlightSelectRequest,
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> FlightRouteResponse:
    """Update active flight option in the trip plan."""
    trips_service.get_trip(db, caller, trip_id)
    doc = db.collection("trips").document(trip_id).get()
    if not doc.exists:
        raise HTTPException(status_code=404, detail="Trip not found")
    data = doc.to_dict() or {}
    stored_flight = data.get("flightRoute")
    if not stored_flight or not isinstance(stored_flight, dict):
        raise HTTPException(status_code=400, detail="No flight options stored for this trip")

    flight_resp = FlightRouteResponse.model_validate(stored_flight)
    if not flight_resp.options or payload.option_index >= len(flight_resp.options):
        raise HTTPException(status_code=400, detail="Option index out of range")

    chosen = flight_resp.options[payload.option_index]
    flight_resp.flight = chosen
    flight_resp.additional_suggestions = [
        opt for idx, opt in enumerate(flight_resp.options) if idx != payload.option_index
    ]

    db.collection("trips").document(trip_id).set(
        {"flightRoute": flight_resp.model_dump(by_alias=True, mode="json")},
        merge=True,
    )
    return flight_resp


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


