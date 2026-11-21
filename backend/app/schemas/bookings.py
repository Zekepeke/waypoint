"""Imported bookings (Sprint 3 Story 8): a flight, hotel, restaurant or tour confirmation read into bookings for the
traveler to check and correct (app/services/booking_import.py). Nothing here is saved: reading only proposes."""

from __future__ import annotations

import datetime as dt
import re
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from pydantic.alias_generators import to_camel

BookingType = Literal["flight", "hotel", "restaurant", "tour"]
BOOKING_TYPES: tuple[BookingType, ...] = ("flight", "hotel", "restaurant", "tour")

MAX_BOOKINGS = 10
MAX_PASTED_CHARS = 20_000

_CONFIRMATION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-/]{1,38}[A-Za-z0-9]$")
_IATA = re.compile(r"^[A-Z]{3}$")
_FLIGHT_NUMBER = re.compile(r"^[A-Z0-9]{2,3}\s?\d{1,4}[A-Z]?$")  # "AF 7", "B61234", "SSA 118" (an ICAO prefix)


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


def hhmm(value: Optional[str]) -> Optional[str]:
    """"HH:MM" (24-hour), or None for anything that isn't a clock time."""
    if value is None:
        return None
    hours, _, minutes = value.strip().partition(":")
    if not (hours.isdigit() and minutes.isdigit() and int(hours) < 24 and int(minutes) < 60):
        return None
    return f"{int(hours):02d}:{int(minutes):02d}"


class BookingVenue(_CamelModel):
    """Where a booking is. Coordinates (and the place's id) are set only when it was matched to a real place."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    address: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    place_id: Optional[str] = None


class BookedFlight(_CamelModel):
    """A flight booking's own details: which airports, which flight. What isn't printed is left empty. A flight that
    lands on the trip's first day becomes the trip's flight in place of the one suggested (services/booked_flights.py)."""

    from_airport: Optional[str] = None  # IATA ("JFK")
    to_airport: Optional[str] = None
    airline: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]] = None
    flight_number: Optional[str] = None  # "AF 7"

    @field_validator("from_airport", "to_airport", mode="before")
    @classmethod
    def _airport(cls, value: object) -> Optional[str]:
        return iata(value)

    @field_validator("flight_number", mode="before")
    @classmethod
    def _number(cls, value: object) -> Optional[str]:
        """A flight number as printed ("AF 7", "SSA118"); anything else is dropped."""
        number = " ".join(str(value or "").upper().split())
        return number if _FLIGHT_NUMBER.match(number) else None


class FoundBooking(_CamelModel):
    """A booking as the confirmation shows it. Anything it doesn't show is left empty, never guessed: the review step
    asks the traveler for it."""

    type: Optional[BookingType] = None
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    date: Optional[dt.date] = None  # dt.date: a field named `date` hides the type in its own annotation
    start_time: Optional[str] = None  # "HH:MM", local to the place
    end_date: Optional[dt.date] = None  # only when it ends on another day (an overnight flight, a hotel's check-out)
    end_time: Optional[str] = None
    confirmation_number: Optional[str] = None
    venue: Optional[BookingVenue] = None
    notes: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None
    flight: Optional[BookedFlight] = None  # a flight's airports, airline and number

    @field_validator("start_time", "end_time")
    @classmethod
    def _times(cls, value: Optional[str]) -> Optional[str]:
        return hhmm(value)

    @field_validator("confirmation_number")
    @classmethod
    def _confirmation(cls, value: Optional[str]) -> Optional[str]:
        """A booking reference as printed ("ABC123", "4821-993"); anything else (a sentence, a URL) is dropped."""
        if value is None:
            return None
        value = " ".join(value.split())
        return value if _CONFIRMATION.match(value) else None


class BookingPlace(_CamelModel):
    """Where a booking being saved is: a real place, matched when it was read or picked in the review."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    address: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    place_id: Optional[Annotated[str, StringConstraints(max_length=200)]] = None


class BookingCreate(_CamelModel):
    """Body of POST /trips/{tripId}/bookings: a booking the traveler checked in the review. Times are checked by the
    service (invalid_time), so a missing or reversed one gets that code rather than a generic validation error."""

    type: BookingType
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    date: dt.date
    start_time: Optional[str] = None
    end_date: Optional[dt.date] = None
    end_time: Optional[str] = None
    confirmation_number: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]] = None
    venue: BookingPlace
    notes: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]] = None
    flight: Optional[BookedFlight] = None


class BookingsRead(_CamelModel):
    bookings: list[FoundBooking] = Field(default_factory=list)
    # Why less could be read than expected ("Only the start of this long PDF was read.").
    note: Optional[str] = None


class BookingText(_CamelModel):
    """Body of POST /trips/{tripId}/bookings/read for a pasted confirmation email."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PASTED_CHARS)]


def iata(value: object) -> Optional[str]:
    """An airport's IATA code ("CDG"), or None."""
    code = str(value or "").strip().upper()
    return code if _IATA.match(code) else None
