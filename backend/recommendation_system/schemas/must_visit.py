"""Bodies of POST /locations/must-visit/search and /validate: picking must-visit places for a trip."""

from __future__ import annotations

from typing import Annotated, Optional

from pydantic import Field, StringConstraints, model_validator

from recommendation_system.config import get_recommender_config
from recommendation_system.schemas.common import CamelModel, LatLngOut, PlaceId, TripType
from recommendation_system.schemas.request import StopInput, check_off_path


class MustVisitTripContext(CamelModel):
    """The trip the must-visits are for: the same stops (and road-trip settings) generation will use."""

    trip_type: TripType
    stops: list[StopInput] = Field(min_length=1)
    round_trip: bool = False
    detour_km: Optional[float] = Field(default=None, ge=0)  # preferences.detourKm

    @model_validator(mode="after")
    def _check_stops(self) -> "MustVisitTripContext":
        if self.trip_type == "destination" and len(self.stops) < 1:
            raise ValueError("a destination trip needs at least one stop")
        if self.trip_type == "road_trip" and len(self.stops) < 2:
            raise ValueError("a road trip needs at least two stops")
        if len(self.stops) > get_recommender_config().limits.max_stops:
            raise ValueError("too many stops")
        check_off_path(self.trip_type, self.detour_km)
        return self


class MustVisitSearchRequest(MustVisitTripContext):
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]


class MustVisitOption(CamelModel):
    """A place on the trip the traveler can add as a must-visit."""

    place_id: str
    name: str
    address: Optional[str] = None
    location: LatLngOut
    types: list[str] = Field(default_factory=list)
    primary_type: Optional[str] = None  # what OSM calls it ("attraction", "restaurant")
    hint: str  # where it sits on the trip: "In Barcelona", "Along the route, 12 km off the road"


class MustVisitOutside(CamelModel):
    """A match that isn't on the trip, with why, so the traveler isn't left wondering where it went."""

    place_id: str
    name: str
    address: Optional[str] = None
    reason: str


class MustVisitSearchResponse(CamelModel):
    items: list[MustVisitOption]
    outside: list[MustVisitOutside]


class PickedPlace(CamelModel):
    """A must-visit as the client holds it after picking: where it is, so checking it costs no lookups."""

    place_id: PlaceId
    location: LatLngOut


class MustVisitValidateRequest(MustVisitTripContext):
    places: list[PickedPlace] = Field(default_factory=list, max_length=50)


class MustVisitCheck(CamelModel):
    place_id: str
    ok: bool
    hint: Optional[str] = None  # when ok
    reason: Optional[str] = None  # when not


class MustVisitValidateResponse(CamelModel):
    results: list[MustVisitCheck]


class PlacePhotoOut(CamelModel):
    """GET /locations/place-photo: a real photo of the place, or nulls (the client then shows a map)."""

    image_url: Optional[str] = None
    source: Optional[str] = None  # "wikimedia" | "mapillary"
    credit: Optional[str] = None  # shown with the photo, as its CC BY-SA license requires
    credit_url: Optional[str] = None


MAX_PHOTOS_PER_BATCH = 12


class PhotoPlace(CamelModel):
    name: str = Field(min_length=1, max_length=200)
    place_id: Optional[PlaceId] = None  # with the request's tripId: the found photo is stored on that place
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class PlacePhotosRequest(CamelModel):
    """POST /locations/place-photos: several cards' photos in one request, so a plan's photos don't take every
    connection the browser has to the backend."""

    places: list[PhotoPlace] = Field(min_length=1, max_length=MAX_PHOTOS_PER_BATCH)
    # The trip the places are on: what's found is stored with it, so it opens with its photos next time.
    trip_id: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")


class PlacePhotosResponse(CamelModel):
    photos: list[PlacePhotoOut]  # in the order asked for
