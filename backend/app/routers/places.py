from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.dependencies import get_places_service
from app.schemas.places import MultiPointRouteRequest, PlaceSearchResult, RouteResult, RouteTravelTime, SwapSuggestion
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
    places_service: PlacesService = Depends(get_places_service),
) -> list[PlaceSearchResult]:
    """Search Google Places for destinations, attractions, and cities."""
    location = (lat, lng) if lat is not None and lng is not None else None
    return await places_service.search_places(query=query, location=location)


@router.get("/suggestions", response_model=list[SwapSuggestion])
async def get_swap_suggestions(
    stop_name: str = Query(..., min_length=1, description="Name of the current stop"),
    lat: float = Query(..., description="Latitude of the stop"),
    lng: float = Query(..., description="Longitude of the stop"),
    stop_type: Optional[str] = Query(None, description="Category/type of the stop"),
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
    places_service: PlacesService = Depends(get_places_service),
) -> Optional[RouteTravelTime]:
    """Compute drive time and distance between two locations using Routes API."""
    return await places_service.calculate_route_travel_time(
        origin_lat=req.origin_lat,
        origin_lng=req.origin_lng,
        dest_lat=req.dest_lat,
        dest_lng=req.dest_lng,
    )


@router.post("/route", response_model=Optional[RouteResult])
async def compute_multi_stop_route(
    req: MultiPointRouteRequest,
    places_service: PlacesService = Depends(get_places_service),
) -> Optional[RouteResult]:
    """Compute driving route, distance, duration, and polyline across multiple stops."""
    return await places_service.calculate_multi_stop_route([(s.lat, s.lng) for s in req.stops])
