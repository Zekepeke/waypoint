from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


def sync_preferred_airlines(airlines: list[str], airline: Optional[str]) -> tuple[list[str], Optional[str]]:
    """The preferred airlines and the single one older code and saved trips use (the first): either fills the other."""
    airlines = list(dict.fromkeys(a.strip() for a in airlines if a and a.strip()))
    if not airlines and airline and airline.strip():
        airlines = [airline.strip()]
    return airlines, (airlines[0] if airlines else None)


_AIRLINE_WORDS = re.compile(r"\b(airlines?|airways|air lines|inc|co)\b\.?")

NO_ALLOWED_FLIGHT = "Every flight found is on an airline you chose to avoid"
FLIGHTS_OFF = "Flight suggestions are turned off for this trip"
# The airline of a leg Waypoint estimated (no flight found for it): not an airline anyone flies.
ESTIMATED_AIRLINE = "Estimated flight"
# What estimated legs were called before they were marked (trips saved then still hold them): "Waypoint Air WP215".
_LEGACY_ESTIMATED_AIRLINE = "waypoint air"
_LEGACY_ESTIMATED_NUMBER = re.compile(r"^WP\d+$")


# Booking URLs older searches made up for Ignav flights (ignav.com has no such page: it answers 404). Trips saved then
# still hold them; they are dropped on read, and Book asks for a real link (services/flights/booking_links.py).
_MADE_UP_BOOKING_URL = re.compile(r"^https?://(www\.)?ignav\.com/book/", re.IGNORECASE)

_AIRLINE_ALIASES = {"ana": "all nippon"}  # what the trip form offers, as providers name it


def _airline_key(name: str) -> str:
    """"United Airlines", "UNITED" and "United Airlines, Inc." alike: lowercase, without the words around the name."""
    key = " ".join(_AIRLINE_WORDS.sub(" ", name.lower().replace(",", " ")).split())
    return _AIRLINE_ALIASES.get(key, key)


def _avoided(names: Iterable[Optional[str]], codes: Iterable[Optional[str]], avoid: Iterable[str]) -> bool:
    keys = {_airline_key(a) for a in avoid if a and a.strip()}
    keys.discard("")
    if not keys:
        return False
    for name in names:
        key = _airline_key(name or "")
        if key and any(key == k or key.startswith(k + " ") or k.startswith(key + " ") for k in keys):
            return True
    upper = {a.strip().upper() for a in avoid if a and len(a.strip()) == 2}  # an IATA code ("UA")
    return any((c or "").upper() in upper for c in codes if c)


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
    # The flight home, when the search was a round trip (Duffel's second slice): its own segments, so the trip's last
    # day can show when it leaves. Empty for a one-way search, and for options stored before it was kept.
    return_segments: list[FlightSegment] = []
    waypoints: list[dict[str, float]] = []
    booking_url: Optional[str] = None
    is_live: bool = True
    # Set on the way out (FlightRouteResponse.for_traveler): whether it's on one of the traveler's preferred
    # airlines. None when they prefer none.
    preferred: Optional[bool] = None
    provider: Optional[str] = None  # "ignav" or "duffel"; "estimate" for one Waypoint estimated (see `estimated`)
    nearby_origin_used: Optional[str] = None
    nearby_destination_used: Optional[str] = None
    # Waypoint's own estimate, not a fare from a provider: some leg had no flight found (or no price), so its price
    # and times are guesses. Never live, nothing to book.
    estimated: bool = False

    @field_validator("booking_url")
    @classmethod
    def _drop_made_up_booking_url(cls, url: Optional[str]) -> Optional[str]:
        return None if url and _MADE_UP_BOOKING_URL.match(url.strip()) else url

    @model_validator(mode="after")
    def _mark_legacy_estimate(self) -> "FlightRouteResult":
        """A route saved before estimates were marked: its estimated legs are "Waypoint Air" with "WP###" numbers."""
        if not self.estimated and any(
            s.airline.strip().lower() == _LEGACY_ESTIMATED_AIRLINE and _LEGACY_ESTIMATED_NUMBER.match(s.flight_number)
            for s in self.segments
        ):
            self.estimated = True
            self.is_live = False
            self.provider = "estimate"
        return self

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

    def flies_with(self, airlines: Iterable[str]) -> bool:
        """Whether any part of it (the airline sold under, or a connecting segment's) is one of `airlines`."""
        avoid = list(airlines)
        return _avoided([self.airline, *(s.airline for s in self.segments)],
                        [s.airline_code for s in self.segments], avoid)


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
    # Set on the way out, with the traveler's preferred airlines: "chosen" (the chosen flight is on one), "available"
    # (another option is, but the traveler picked this one), "none" (no flight found is). None when they prefer none.
    preferred_match: Optional[str] = None
    # Whether the traveler picked the flight themselves (the select endpoint): a pick is kept as it is. Until then the
    # flight shown is the best on their preferred airlines, when one was found (for_traveler).
    picked: bool = False

    @property
    def booked(self) -> bool:
        """A flight the traveler booked themselves (an imported booking, services/booked_flights.py), not a suggestion:
        shown whatever the trip's flight settings, and never searched over."""
        return self.provider == "booking"

    def for_traveler(self, preferred: Iterable[str], avoided: Iterable[str]) -> "FlightRouteResponse":
        """What the traveler is shown: without flights on airlines they avoid, each option marked for whether it's on
        one they prefer, and whether the chosen flight is (preferred_match). A flight the traveler didn't pick
        themselves is the first option on their preferred airlines, when there is one. Options keep their order
        (picking one counts from it)."""
        shown = self.without_airlines(avoided)
        options, suggestions, flight, match = _mark_preferred(
            shown.flight, shown.options, shown.additional_suggestions, list(preferred), switch=not shown.picked)
        return shown.model_copy(update={"options": options, "additional_suggestions": suggestions, "flight": flight,
                                        "preferred_match": match if shown.has_flight else None})

    def without_airlines(self, airlines: Iterable[str]) -> "FlightRouteResponse":
        """A copy without the flights on these airlines (what is stored stays whole, so changing them needs no new
        search). A chosen flight on one is replaced by the first other option; with none left, there's no flight."""
        avoid = [a for a in airlines if a and a.strip()]
        if not avoid or not self.has_flight or self.booked:
            return self
        options = [o for o in self.options if not o.flies_with(avoid)]
        suggestions = [o for o in self.additional_suggestions if not o.flies_with(avoid)]
        flight = self.flight if self.flight is not None and not self.flight.flies_with(avoid) else None
        flight = flight or (options or suggestions or [None])[0]
        if flight is None:
            return self.model_copy(update={"has_flight": False, "flight": None, "options": [],
                                           "additional_suggestions": [], "fallback_reason": NO_ALLOWED_FLIGHT})
        return self.model_copy(update={"flight": flight, "options": options, "additional_suggestions": suggestions})


class FlightBookingLink(_CamelModel):
    """Where to book a trip's flight (POST /trips/{tripId}/flights/{flightId}/booking-link)."""

    url: str
    # Who sells it ("Frontier", "Expedia"); None for the Google Flights search.
    provider: Optional[str] = None
    # A Google Flights search for the route and date, not a link to this flight: Ignav had none for it.
    fallback: bool = False
    # The link books only the flight out of a round trip (Ignav sells the way home separately, or only the outbound
    # flight's details were known).
    partial: bool = False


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
    preferred_match: Optional[str] = None  # as FlightRouteResponse.preferred_match
    picked: bool = False  # as FlightRouteResponse.picked


class SideTripFlights(_CamelModel):
    """How a destination trip's extra destinations are reached: by flight (every leg has one), or by road when one
    doesn't, with the reason to tell the traveler."""

    mode: str = "flight"  # "flight" or "road"
    note: Optional[str] = None
    signature: str = ""  # what it was searched for: a stored answer is reused only for the same one
    searched_at: Optional[str] = None  # ISO time: an answer of "no flight" is only trusted for a few hours
    legs: list[SideTripLeg] = Field(default_factory=list)
    trip_version: Optional[int] = None  # set when the call changed the trip (a flight picked): its new version

    def for_traveler(self, preferred: Iterable[str], avoided: Iterable[str]) -> "SideTripFlights":
        """FlightRouteResponse.for_traveler, leg by leg."""
        shown = self.without_airlines(avoided)
        prefer = list(preferred)
        legs = []
        for leg in shown.legs:
            options, _, flight, match = _mark_preferred(leg.flight, leg.options, [], prefer, switch=not leg.picked)
            legs.append(leg.model_copy(update={"options": options, "flight": flight,
                                               "preferred_match": match if leg.has_flight else None}))
        return shown.model_copy(update={"legs": legs})

    def without_airlines(self, airlines: Iterable[str]) -> "SideTripFlights":
        """A copy without the flights on these airlines, leg by leg (see FlightRouteResponse.without_airlines). A
        leg only those airlines fly makes the side trips driven, as a leg with no flight at all does."""
        avoid = [a for a in airlines if a and a.strip()]
        if not avoid:
            return self
        legs = []
        for leg in self.legs:
            options = [o for o in leg.options if not o.flies_with(avoid)]
            flight = leg.flight if leg.flight is not None and not leg.flight.flies_with(avoid) else None
            flight = flight or (options or [None])[0]
            legs.append(leg.model_copy(update={
                "options": options, "flight": flight, "has_flight": leg.has_flight and flight is not None,
                "fallback_reason": leg.fallback_reason if flight is not None or not leg.has_flight else NO_ALLOWED_FLIGHT}))
        if self.mode == "flight" and any(leg.has_flight and not new.has_flight for leg, new in zip(self.legs, legs)):
            return self.model_copy(update={"legs": legs, "mode": "road", "note": (
                "Only airlines you chose to avoid fly between your destinations, so the trips to your extra "
                "destinations are driven.")})
        return self.model_copy(update={"legs": legs})


def _mark_preferred(
    flight: Optional[FlightRouteResult], options: list[FlightRouteResult], suggestions: list[FlightRouteResult],
    preferred: list[str], switch: bool = False,
) -> tuple[list[FlightRouteResult], list[FlightRouteResult], Optional[FlightRouteResult], Optional[str]]:
    """Copies of the flights, each marked for whether it's on a preferred airline, and how the chosen one fares. With
    `switch` (the traveler didn't pick the flight), a chosen flight on no preferred airline gives way to the first
    option (the best: options come best first) on the first preferred airline that has one."""
    prefer = [a for a in preferred if a and a.strip()]
    if not prefer:
        return options, suggestions, flight, None

    def mark(f: FlightRouteResult) -> FlightRouteResult:
        return f.model_copy(update={"preferred": f.flies_with(prefer)})

    marked, marked_suggestions = [mark(o) for o in options], [mark(o) for o in suggestions]
    chosen = mark(flight) if flight is not None else None
    if switch and chosen is not None and not chosen.preferred:
        everything = [*marked, *marked_suggestions]
        for airline in prefer:  # the first preferred airline is the traveler's default
            better = next((o for o in everything if o.flies_with([airline])), None)
            if better is not None:
                chosen = better
                break
    if chosen is not None and chosen.preferred:
        match = "chosen"
    elif any(o.preferred for o in [*marked, *marked_suggestions]):
        match = "available"
    else:
        match = "none"
    return marked, marked_suggestions, chosen, match


FlightRouteResult.model_rebuild()


