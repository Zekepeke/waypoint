from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints
from pydantic.alias_generators import to_camel

TripType = Literal["destination", "road_trip"]
Pace = Literal["relaxed", "moderate", "packed"]
StopFrequency = Literal["few", "some", "many"]
RouteStyle = Literal["fastest", "scenic"]
RecommendationStatus = Literal["scheduled", "suggested", "below_threshold"]
# explore: a day at a place; transit: a day on the road; departure: a destination trip's last day, only the way home
# (the flight home, and the flight back from the last extra destination when that is the same day).
DayKind = Literal["explore", "transit", "departure"]

# Firestore doc ids: no "/", not "." or "..", not __.*__.
TripId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
# Place IDs (Geoapify place ids, "wd_Q48435", "osm_n123"): URL-safe characters only, since they go into a
# request path and a Firestore document id.
PlaceId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,512}$")]


class CamelModel(BaseModel):
    """snake_case in Python, camelCase on the wire and in Firestore."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class LatLngOut(CamelModel):
    lat: float
    lng: float
