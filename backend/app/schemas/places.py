from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class SwapSuggestion(_CamelModel):
    """An alternative stop suggestion returned for itinerary customization."""

    id: str
    name: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    image_url: Optional[str] = None
    description: Optional[str] = None
    travel_time: Optional[str] = None
    match_label: Optional[str] = None
    rating: Optional[float] = None


class TripLocation(_CamelModel):
    """A scheduled stop along an itinerary route."""

    id: str
    name: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    image_url: Optional[str] = None
    description: Optional[str] = None
    nights: Optional[int] = None
    type: Optional[str] = None
    status: Optional[str] = None
    suggestions: Optional[list[SwapSuggestion]] = None


class PlaceSearchResult(_CamelModel):
    """Summary of a place search result (OpenStreetMap via Geoapify)."""

    id: str
    name: str
    formatted_address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    image_url: Optional[str] = None
    description: Optional[str] = None
    types: list[str] = []
    rating: Optional[float] = None


class RouteTravelTime(_CamelModel):
    """Drive distance and duration for a route."""

    origin_name: Optional[str] = None
    destination_name: Optional[str] = None
    distance_meters: int
    duration_seconds: int
    duration_text: str
    distance_text: str
    overview_polyline: Optional[str] = None
    points: list[dict[str, float]] = []


class RouteStopInput(_CamelModel):
    latitude: float
    longitude: float
    name: Optional[str] = None


class MultiPointRouteRequest(_CamelModel):
    stops: list[RouteStopInput]


class RouteResult(_CamelModel):
    distance_meters: int
    duration_seconds: int
    duration_text: str
    distance_text: str
    overview_polyline: Optional[str] = None
    points: list[dict[str, float]] = []


class TripRouteStop(_CamelModel):
    name: str
    place_id: Optional[str] = None
    latitude: float
    longitude: float


class TripRouteResult(RouteResult):
    trip_id: str
    stops: list[TripRouteStop] = []

