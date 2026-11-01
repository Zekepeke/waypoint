from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from google.cloud.firestore import Client as FirestoreClient
from pydantic import BaseModel

from app.dependencies import get_places_service, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.rate_limit import limit_places, limit_places_optional
from app.schemas.places import (
    MultiPointRouteRequest,
    PlaceSearchResult,
    RouteResult,
    RouteTravelTime,
    SwapSuggestion,
    TripRouteResult,
)
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import trips as trips_service
from app.services.places import PlacesService

router = APIRouter(prefix="/places", tags=["places"])


class RouteRequest(BaseModel):
    origin_lat: float
    origin_lng: float
    dest_lat: float
    dest_lng: float


@router.get("/search", response_model=list[PlaceSearchResult])
async def search_places(
    query: str = Query(..., min_length=1, description="Place or city search query"),
    lat: Optional[float] = Query(None, description="Optional center latitude"),
    lng: Optional[float] = Query(None, description="Optional center longitude"),
    _: UserOut = Depends(limit_places),
    places_service: PlacesService = Depends(get_places_service),
) -> list[PlaceSearchResult]:
    """Search OpenStreetMap (via Geoapify) for destinations, attractions, and cities."""
    location = (lat, lng) if lat is not None and lng is not None else None
    return await places_service.search_places(query=query, location=location)


@router.get("/suggestions", response_model=list[SwapSuggestion])
async def get_swap_suggestions(
    stop_name: str = Query(..., min_length=1, description="Name of the current stop"),
    lat: float = Query(..., description="Latitude of the stop"),
    lng: float = Query(..., description="Longitude of the stop"),
    stop_type: Optional[str] = Query(None, description="Category/type of the stop"),
    _: UserOut = Depends(limit_places),
    places_service: PlacesService = Depends(get_places_service),
) -> list[SwapSuggestion]:
    """Get alternative stop recommendations for swapping an itinerary stop."""
    return await places_service.get_swap_suggestions(
        stop_name=stop_name,
        latitude=lat,
        longitude=lng,
        stop_type=stop_type,
    )


@router.post("/travel-time", response_model=Optional[RouteTravelTime])
async def compute_travel_time(
    req: RouteRequest,
    _: UserOut = Depends(limit_places),
    places_service: PlacesService = Depends(get_places_service),
) -> Optional[RouteTravelTime]:
    """Compute drive time and distance between two locations (Mapbox Directions, Geoapify fallback)."""
    return await places_service.calculate_route_travel_time(
        origin_lat=req.origin_lat,
        origin_lng=req.origin_lng,
        dest_lat=req.dest_lat,
        dest_lng=req.dest_lng,
    )


@router.post("/route", response_model=Optional[RouteResult])
async def compute_multi_stop_route(
    req: MultiPointRouteRequest,
    _: UserOut = Depends(limit_places),
    places_service: PlacesService = Depends(get_places_service),
) -> Optional[RouteResult]:
    """Compute driving route, distance, duration, and polyline across multiple stops."""
    return await places_service.calculate_multi_stop_route([(s.latitude, s.longitude) for s in req.stops])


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
async def get_places_trip_route(
    trip: TripOut = Depends(require_trip_role("viewer", trip_id_in="query")),
    caller: UserOut = Depends(limit_places_optional),
    db: FirestoreClient = Depends(get_db),
    places_service: PlacesService = Depends(get_places_service),
) -> TripRouteResult:
    """Get the driving route (Mapbox Directions, Geoapify fallback) using the user's trip ID."""
    return await trips_service.get_trip_route(db, caller, trip.id, places_service, trip=trip)

