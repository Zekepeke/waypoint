from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AirportLocation(_CamelModel):
    iata: str
    name: str
    latitude: float
    longitude: float
    city_name: Optional[str] = None


class FlightSegment(_CamelModel):
    origin: AirportLocation
    destination: AirportLocation
    airline: str
    airline_code: Optional[str] = None
    flight_number: str
    departing_at: str
    arriving_at: str
    duration: str


class FlightRouteResult(_CamelModel):
    id: Optional[str] = None
    origin_airport: AirportLocation
    destination_airport: AirportLocation
    airline: str
    flight_number: str
    price_usd: Optional[float] = None
    price_formatted: Optional[str] = None
    duration_text: str
    stops: int
    segments: list[FlightSegment] = []
    waypoints: list[dict[str, float]] = []
    booking_url: Optional[str] = None
    is_live: bool = True
    provider: Optional[str] = None  # "ignav" or "duffel"
    nearby_origin_used: Optional[str] = None
    nearby_destination_used: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _ensure_flight_id(cls, data: Any) -> Any:
        if isinstance(data, dict):
            flight_id = data.get("id") or data.get("flightId") or data.get("flight_id")
            if not flight_id:
                fn = (data.get("flightNumber") or data.get("flight_number") or "").strip().replace(" ", "").upper()
                orig = data.get("originAirport") or data.get("origin_airport") or {}
                dest = data.get("destinationAirport") or data.get("destination_airport") or {}
                orig_iata = orig.get("iata", "") if isinstance(orig, dict) else getattr(orig, "iata", "")
                dest_iata = dest.get("iata", "") if isinstance(dest, dict) else getattr(dest, "iata", "")
                if orig_iata and dest_iata and fn:
                    flight_id = f"{orig_iata}_{dest_iata}_{fn}".upper()
                elif fn:
                    flight_id = fn
            if flight_id:
                data["id"] = flight_id
        return data


class FlightRouteResponse(_CamelModel):
    has_flight: bool
    flight: Optional[FlightRouteResult] = None
    options: list[FlightRouteResult] = Field(default_factory=list)
    additional_suggestions: list[FlightRouteResult] = Field(default_factory=list)
    provider: Optional[str] = None
    fallback_reason: Optional[str] = None
    nearby_origin_used: Optional[str] = None
    nearby_destination_used: Optional[str] = None
    # Set only on responses that changed the trip (select, refresh): the trip's version afterwards. Never stored.
    trip_version: Optional[int] = None


class SideTripLeg(_CamelModel):
    """One flight of a destination trip's side trips: the round trip from the main destination to a single extra
    destination, or one hop of a chain that ends back at the main destination."""

    index: int  # in the loop main destination -> extra 1 -> ... -> extra n -> main destination
    kind: str  # "round_trip" or "one_way"
    origin: str
    destination: str
    depart_date: str
    return_date: Optional[str] = None  # round trips only
    has_flight: bool = False
    flight: Optional[FlightRouteResult] = None
    options: list[FlightRouteResult] = Field(default_factory=list)
    provider: Optional[str] = None
    fallback_reason: Optional[str] = None


class SideTripFlights(_CamelModel):
    """How a destination trip's extra destinations are reached: by flight (every leg has one), or by road when one
    doesn't, with the reason to tell the traveler."""

    mode: str = "flight"  # "flight" or "road"
    note: Optional[str] = None
    signature: str = ""  # what it was searched for: a stored answer is reused only for the same one
    searched_at: Optional[str] = None  # ISO time: an answer of "no flight" is only trusted for a few hours
    legs: list[SideTripLeg] = Field(default_factory=list)


FlightRouteResult.model_rebuild()


