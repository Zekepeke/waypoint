"""Saving and removing imported bookings (Sprint 3 Story 8). A booking the traveler checked in the review is saved as
a pinned item of kind "booking" (services/pinned_items.py), so it gets everything a pinned event does: one transaction
with the trip's version check and bump, its stop put into its day at its time with what it overlaps moved out of the
way, refused when it overlaps another pinned item or a must-visit, kept when the plan is made again, flagged when the
trip's dates move away from it, and left out of a shared view and of copies (they're the members' own).

A pinned item is one slot on one day; a booking's slot is:

  restaurant, tour   its booked times
  flight             departure to arrival; an overnight one, departure to the end of its day (it lands the next)
  hotel              check-in, for CHECK_IN_MIN (staying the night isn't a stop that fills the evening)

The booking as made (its type, confirmation number, address, notes, when it ends on a later day, and a flight's
airports and number) is kept on the item (`booking`) for its card. A flight landing on the trip's first day also
becomes the trip's flight in place of the one suggested (services/booked_flights.py).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import AlreadyPinned, PinnedInvalidTime
from app.schemas.bookings import BookingCreate, hhmm
from app.schemas.pinned_items import (
    PinnedBooking,
    PinnedItemAdded,
    PinnedItemCreate,
    PinnedItemRemoved,
    PinnedSourceRef,
    PinnedVenue,
)
from app.services import booked_flights, pinned_items
from recommendation_system.config import RecommenderConfig
from recommendation_system.scheduling.pinned import END_OF_DAY, minutes
from recommendation_system.scheduling.timing import clock

CHECK_IN_MIN = 30
PROVIDER = "booking"  # sourceRef.provider of an imported booking

ALREADY_SAVED = "This booking is already in your plan."


def _day(value: date) -> str:
    return f"{value:%a} {value:%b} {value.day}"  # "Tue Nov 3"


def slot(body: BookingCreate) -> tuple[str, str, list[str]]:
    """The booking's start and end on its day in the plan, and what to tell the traveler about it. PinnedInvalidTime
    when its times can't be a slot."""
    start, end = hhmm(body.start_time), hhmm(body.end_time)
    labels = {"flight": ("departure", "arrival"), "hotel": ("check-in", "check-out")}.get(body.type, ("start", "end"))
    if start is None:
        raise PinnedInvalidTime(f"Give the {labels[0]} time (HH:MM).")
    if body.end_date is not None and body.end_date < body.date:
        raise PinnedInvalidTime(f"The {labels[1]} date is before the {labels[0]} date.")
    later_day = body.end_date is not None and body.end_date > body.date

    if body.type == "hotel":
        if minutes(start) >= END_OF_DAY:
            raise PinnedInvalidTime("Check-in has to be before midnight.")
        return start, clock(min(END_OF_DAY, minutes(start) + CHECK_IN_MIN)), []

    if end is None:
        raise PinnedInvalidTime(f"Give the {labels[1]} time (HH:MM).")
    if later_day:
        if body.type != "flight":
            raise PinnedInvalidTime(f"A {body.type} booking starts and ends on the same day.")
        if minutes(start) >= END_OF_DAY:
            raise PinnedInvalidTime("The departure has to be before midnight.")
        assert body.end_date is not None
        return start, clock(END_OF_DAY), [
            f"{body.title} lands on {_day(body.end_date)} at {end}: only its departure day is planned around it."]
    if minutes(end) <= minutes(start):
        raise PinnedInvalidTime(f"{body.title} ends at {end}, before it starts at {start}.")
    return start, end, []


def _source(body: BookingCreate, start: str) -> Optional[PinnedSourceRef]:
    """The booking's identity, so it isn't saved twice: its confirmation number with when it starts (a round trip's
    two flights share one number). None without a number: nothing to tell two of them apart by."""
    if not body.confirmation_number:
        return None
    return PinnedSourceRef(provider=PROVIDER, id=f"{body.type}:{body.confirmation_number}:{body.date}:{start}"[:200])


def save_booking(
    db: FirestoreClient, trip_id: str, body: BookingCreate, *, caller_uid: str, expected_version: int,
    config: RecommenderConfig, now: Optional[datetime] = None,
) -> PinnedItemAdded:
    """Pin the booking at its slot (see the module doc). Nothing is saved when it can't go in as asked: a 422 that
    says why (outside_trip_dates, invalid_time, pinned_overlap, must_visit_overlap, venue_unreachable), or a 400
    already_pinned for one saved before."""
    start, end, notes = slot(body)
    item = PinnedItemCreate(
        title=body.title, date=body.date, start_time=start, end_time=end,
        venue=PinnedVenue(name=body.venue.name, lat=body.venue.lat, lng=body.venue.lng, place_id=body.venue.place_id),
        kind="booking", source_ref=_source(body, start),
        booking=PinnedBooking(
            type=body.type, confirmation_number=body.confirmation_number or None, address=body.venue.address,
            notes=body.notes or None, end_date=body.end_date if body.end_date != body.date else None,
            end_time=hhmm(body.end_time), flight=body.flight if body.type == "flight" else None),
    )
    try:
        added = pinned_items.add_pinned_item(db, trip_id, item, caller_uid=caller_uid,
                                             expected_version=expected_version, config=config, now=now,
                                             flight_route=booked_flights.flight_route(body))
    except AlreadyPinned as exc:
        raise AlreadyPinned(ALREADY_SAVED) from exc
    added.warnings = [*notes, *added.warnings]
    return added


def remove_booking(
    db: FirestoreClient, trip_id: str, item_id: str, *, caller_uid: str, expected_version: int,
    config: RecommenderConfig,
) -> PinnedItemRemoved:
    """Take an imported booking and its stop out, and put back what it made way for where that still fits (listed
    in `restored`, each with why not when it couldn't go back). Only a booking: a pinned event is
    pinned_item_not_found here."""
    return pinned_items.remove_pinned_item(db, trip_id, item_id, caller_uid=caller_uid,
                                           expected_version=expected_version, kind="booking", config=config)
