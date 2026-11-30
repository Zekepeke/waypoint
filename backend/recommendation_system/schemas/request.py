"""Body of POST /trips/{tripId}/generate."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import Field, field_validator, model_validator

from recommendation_system.config import get_recommender_config
from recommendation_system.schemas.common import (
    CamelModel,
    Pace,
    PlaceId,
    RouteStyle,
    ShortText,
    StopFrequency,
    TripType,
)


def check_off_path(trip_type: TripType, detour_km: Optional[float]) -> None:
    """preferences.detourKm must be within off_path's bounds for the trip type: a sane amount of surroundings,
    not half a country (every extra km is more area for the same searches)."""
    if detour_km is None:
        return
    allowed = get_recommender_config().off_path.of(trip_type)
    if not allowed.min_km <= detour_km <= allowed.max_km:
        what = "off the route" if trip_type == "road_trip" else "outside the destination"
        raise ValueError(f"detourKm (how far {what} the trip may go) must be between {allowed.min_km:g} and "
                         f"{allowed.max_km:g} km for a {trip_type.replace('_', ' ')} trip")


class StopInput(CamelModel):
    """A stop the user picked from GET /locations/autocomplete. The place ID is the source of
    truth; free text is never re-interpreted, so "Barcelona" can't turn into a stadium."""

    place_id: PlaceId
    name: ShortText  # the option's name as shown to the user, e.g. "Barcelona"


class MustVisitInput(CamelModel):
    """A specific place (sight, restaurant, shop...) the traveler wants on the trip no matter what,
    picked from POST /locations/must-visit/search. It must lie inside the trip: the destination, or
    near enough to a road trip's route (must_visit.road_trip_off_route, scaled to the drive's length)."""

    place_id: PlaceId
    name: ShortText


class TripPreferences(CamelModel):
    """What the user can tune today. Every day is a full day with breakfast, lunch and dinner;
    pace only sets how many activities fit in it."""

    # Validated against the styles in defaults.yaml, so a new style is a config-only change.
    styles: list[str] = Field(default_factory=list)
    pace: Pace = "moderate"
    # How far off the trip the traveler will go, km: off the route on a road trip, past the destination's bounds
    # on a destination trip. Bounds and default per trip type in off_path (checked by GenerateRequest).
    detour_km: Optional[float] = Field(default=None, ge=0)
    # The range the trip's must-visits were picked under, when detourKm has since been narrowed: they stay on the
    # trip (search/must_visit.py) while suggestions follow detourKm.
    must_visit_detour_km: Optional[float] = Field(default=None, ge=0)
    # Road trips only:
    max_drive_hours_per_day: Optional[float] = Field(default=None, gt=0, le=16)
    stop_frequency: StopFrequency = "some"  # how often to stop on driving days
    route_style: RouteStyle = "fastest"  # "scenic": the route with the most to see, if not much slower
    # What each traveler means to spend on the trip, USD: getting there (flight or fuel), their share of a room, food
    # and activities. The plan is fitted to it (budget/fit.py). None: planned without a budget.
    budget_usd: Optional[float] = Field(default=None, gt=0, le=1_000_000)
    excluded_places: list[StopInput] = Field(default_factory=list)
    excluded_styles: list[str] = Field(default_factory=list)
    # Single places left out by id and name, nothing around them (excluded_places are areas too).
    excluded_activities: list[StopInput] = Field(default_factory=list)
    suggest_hotels: bool = True
    suggest_transport: bool = True

    @field_validator("styles")
    @classmethod
    def _known_styles(cls, value: list[str]) -> list[str]:
        known = get_recommender_config().styles
        unknown = [s for s in value if s not in known]
        if unknown:
            raise ValueError(f"unknown styles {unknown}; expected any of {sorted(known)}")
        return list(dict.fromkeys(value))

    @field_validator("excluded_styles")
    @classmethod
    def _known_excluded_styles(cls, value: list[str]) -> list[str]:
        known = get_recommender_config().styles
        unknown = [s for s in value if s not in known]
        if unknown:
            raise ValueError(f"unknown excluded styles {unknown}; expected any of {sorted(known)}")
        return list(dict.fromkeys(value))

    @field_validator("excluded_places", "excluded_activities")
    @classmethod
    def _dedupe_excluded_places(cls, value: list[StopInput]) -> list[StopInput]:
        return list({e.place_id: e for e in value}.values())


class LegFlightTime(CamelModel):
    """When a side trip's flight lands (local time where it lands): its leg's index, as in the plan's legs."""

    index: int = Field(ge=0)
    arrive_at: datetime


class FlightTimes(CamelModel):
    """When the trip's flights land, in local time where they land (as airlines give it, with no time zone). The days
    are planned around them (scheduling/flights.py): nothing before the traveler has landed. Absent when the trip has no
    flight (none found, flights switched off, a road trip): every day is then a full day, as before."""

    arrive_at: Optional[datetime] = None  # the flight there, at the main destination
    legs: list[LegFlightTime] = Field(default_factory=list)  # the side trips' flights


class GenerateRequest(CamelModel):
    trip_type: TripType
    start_date: date
    end_date: date
    stops: list[StopInput] = Field(min_length=1)
    round_trip: bool = False
    preferences: TripPreferences = Field(default_factory=TripPreferences)
    must_visit: list[MustVisitInput] = Field(default_factory=list)
    excluded_places: list[StopInput] = Field(default_factory=list)
    excluded_styles: list[str] = Field(default_factory=list)
    suggest_hotels: bool = True
    suggest_transport: bool = True
    # Destination trips: the city the traveler flies from, picked like a stop. Only used to price the flight;
    # never searched.
    departure: Optional[StopInput] = None
    real_flight_cost_usd: Optional[float] = None
    # Who is going and how they share rooms (app/services/rooms.py), so lodging is a room's price split among the
    # people in it (budget/lodging.py). Fares are per traveler, so they don't change with these.
    travelers: int = Field(default=1, ge=1, le=100)
    rooms: int = Field(default=1, ge=1, le=100)
    # The side trips' legs' real fares, in leg order (None: that leg has none), used in place of their share of the
    # distance estimate. Empty: estimated.
    real_side_trip_fares_usd: list[Optional[float]] = Field(default_factory=list)
    # One room's real price over the nights that have a hotel price (the trip's picked hotels), and the nights that
    # don't (estimated). None: lodging is estimated.
    real_room_stay_usd: Optional[float] = Field(default=None, gt=0)
    unpriced_nights: int = Field(default=0, ge=0)
    # Destination trips with more than one stop: the first is the main destination (the hub); the rest are side trips
    # from it. How they are reached: "flight" (the default), or "road" when no flight was found for one of them, in
    # which case the side trips are driven and `additional_note` tells the traveler why.
    additional_mode: Literal["flight", "road"] = "flight"
    additional_note: Optional[str] = Field(default=None, max_length=500)
    # When the trip's flights land (destination trips with a flight on the trip): never part of the search, so a new
    # flight re-plans from the stored pool.
    flight_times: Optional[FlightTimes] = None
    refresh_search: bool = False

    @field_validator("must_visit")
    @classmethod
    def _dedupe_must_visit(cls, value: list[MustVisitInput]) -> list[MustVisitInput]:
        return list({m.place_id: m for m in value}.values())

    @field_validator("excluded_places")
    @classmethod
    def _dedupe_req_excluded_places(cls, value: list[StopInput]) -> list[StopInput]:
        return list({e.place_id: e for e in value}.values())

    @model_validator(mode="after")
    def _check_shape(self) -> "GenerateRequest":
        limits = get_recommender_config().limits
        if self.trip_type == "road_trip" and self.round_trip and len(self.stops) > 1 \
                and self.stops[-1].place_id == self.stops[0].place_id:
            # The trip form lists the way home as a last stop; a round trip already drives back to the start.
            self.stops = self.stops[:-1]
        if self.end_date < self.start_date:
            raise ValueError("endDate must be on or after startDate")
        if self.day_count > limits.max_trip_days:
            raise ValueError(f"trips are limited to {limits.max_trip_days} days")
        if self.trip_type == "destination" and len(self.stops) < 1:
            raise ValueError("a destination trip needs at least one stop")
        if self.trip_type == "road_trip" and len(self.stops) < (1 if self.round_trip else 2):
            # A round trip may name only where it starts: the destination is then chosen for it.
            raise ValueError("a road trip needs at least two stops" if not self.round_trip
                             else "a round trip needs a starting place")
        if len(self.stops) > limits.max_stops:
            raise ValueError(f"trips are limited to {limits.max_stops} stops")
        check_off_path(self.trip_type, self.preferences.detour_km)
        max_must_visit = get_recommender_config().must_visit.max_places
        if len(self.must_visit) > max_must_visit:
            raise ValueError(f"trips are limited to {max_must_visit} must-visit places")
        return self

    @property
    def day_count(self) -> int:
        return (self.end_date - self.start_date).days + 1
