"""Pinned items (Story 10): things at a fixed time on a trip day, like an event's tickets. Kept on the trip doc as
trip.pinnedItems, never in the must-visit list or the search fingerprint: pinning one never searches again. Each one
the plan has room for is also a stop in its day (source "pinned", services/pinned_items.py)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from app.schemas.bookings import BookedFlight, BookingType
from recommendation_system.schemas import Activity, Day

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PinnedKind = Literal["event", "booking"]  # "booking": imported from a confirmation (app/services/bookings.py)


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class PinnedVenue(_CamelModel):
    name: Title
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    place_id: Optional[str] = None  # the provider's venue id when known (never one of the trip's own place ids)


class PinnedSourceRef(_CamelModel):
    """Where the item came from, e.g. a Ticketmaster event (its id and page)."""

    provider: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    url: Optional[Annotated[str, StringConstraints(max_length=2000)]] = None


class PinnedBooking(_CamelModel):
    """What a booking imported from a confirmation adds to its pinned item (Sprint 3 Story 8). The item's own date and
    times are its slot in the plan; these are the booking as made, for its card."""

    type: BookingType
    confirmation_number: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    # When it ends, as booked, when that's another day (an overnight flight's arrival, a hotel's check-out).
    end_date: Optional[date] = None
    end_time: Optional[str] = None
    flight: Optional[BookedFlight] = None  # a flight's airports, airline and number


class MadeWay(_CamelModel):
    """A stop or meal a booking made way for when it was saved, as it was then, so removing the booking can put it
    back (services/pinned_items.restore_made_way). `moved_start`/`moved_end`: where a moved meal went."""

    date: date
    activity: Activity
    reason: Literal["suggested", "meal_moved", "meal_dropped"]
    moved_start: Optional[str] = None
    moved_end: Optional[str] = None
    was_pillar: bool = False  # it was its day's main event


class PinnedItem(_CamelModel):
    id: str
    title: Title
    date: date
    start_time: str  # "HH:MM", local to the venue
    end_time: str
    timezone: Optional[str] = None  # the venue's IANA zone, e.g. "America/Chicago"
    venue: PinnedVenue
    kind: PinnedKind = "event"
    source_ref: Optional[PinnedSourceRef] = None
    booking: Optional[PinnedBooking] = None  # set on a "booking"
    # A booking's: what it made way for, and the plan that was (generation/latest's generatedAt). Removing it puts
    # them back only while the plan is still that one.
    made_way: list[MadeWay] = Field(default_factory=list)
    plan_generated_at: Optional[str] = None
    # A flight booking that became the trip's flight (flightRoute) in place of the one suggested, which removing it
    # brings back (services/booked_flights.py).
    replaces_flight: bool = False
    added_by: str
    added_at: datetime
    # Outside the trip's dates since they last changed: kept (and shown) for the traveler to decide, never placed.
    flagged: bool = False


class PinnedItemCreate(_CamelModel):
    """Body of POST /trips/{tripId}/pinned-items. Times are checked by the route (invalid_time), not here, so a
    missing or reversed time gets that code rather than a generic validation error."""

    title: Title
    date: date
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    timezone: Optional[Annotated[str, StringConstraints(max_length=64)]] = None
    venue: PinnedVenue
    kind: PinnedKind = "event"
    source_ref: Optional[PinnedSourceRef] = None
    booking: Optional[PinnedBooking] = None


class DisplacedStop(_CamelModel):
    """A stop the pinned item made way for. "suggested": back in the suggestions (it overlapped, or was the same venue);
    "meal_moved": a meal moved to `newStartTime`-`newEndTime` within its window; "meal_dropped": no room for it."""

    place_id: Optional[str] = None
    name: str
    start_time: str
    end_time: str
    reason: Literal["suggested", "meal_moved", "meal_dropped"]
    new_start_time: Optional[str] = None
    new_end_time: Optional[str] = None


class PinnedItemAdded(_CamelModel):
    item: PinnedItem
    version: int
    day: Optional[Day] = None  # the item's day as saved, when the trip has a plan with that day
    displaced: list[DisplacedStop] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    replaced_flight: bool = False  # a flight booking that became the trip's flight in place of the one suggested


class RestoredStop(_CamelModel):
    """A stop or meal a removed booking had made way for: put back at its time, or why it wasn't."""

    place_id: Optional[str] = None
    name: str
    date: date
    start_time: str
    end_time: str
    restored: bool
    why_not: Optional[str] = None


class PinnedItemRemoved(_CamelModel):
    version: int
    day: Optional[Day] = None
    restored: list[RestoredStop] = Field(default_factory=list)  # a booking's, when it made way for anything
    flight_restored: bool = False  # the suggested flight is the trip's flight again (a booked flight removed)
