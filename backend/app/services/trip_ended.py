"""An ended trip can't be changed (POST /trips/{tripId}/end). Every router under /trips takes `refuse_ended_trip_edits`
as a dependency, so a write to an ended trip is refused (409 TRIP_ENDED) before its route runs, whichever route it is:
its plan, places, dates, flights and hotels, its album and journal, personal plans, the assistant's edits, and its
members' ratings, reviews and favorites (frozen with the rest, so every member's Trip Wrapped is made from the same
trip, whoever ended it and whenever they open theirs). New routes are covered without remembering to add a check.

A few writes still go through, as they don't change the trip itself: deleting it, settling up who owes whom (not
what was spent), sharing it (visibility, its description), rating it on Browse Trips and copying it, keeping a traveler's Trip Wrapped, a member leaving, sharing where you are, and talking with the assistant (it can
still answer; its edits can't be applied)."""

import re
from typing import Optional

from fastapi import Request

from app.errors import TripEnded
from app.firebase import FirestoreClient, get_db
from app.repositories import trips as trips_repo

_WRITES = {"POST", "PUT", "PATCH", "DELETE"}
_NOT_TRIPS = {"validate-route"}  # /trips/... writes that aren't about one trip
_TRIP_PATH = re.compile(r"^/trips/(?P<trip_id>[^/]+)(?P<rest>/.*)?$")
# (method, the path after /trips/{tripId}) that an ended trip still takes.
_STILL_ALLOWED: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("DELETE", re.compile(r"^/?$")),
    ("PUT", re.compile(r"^/visibility$")),
    ("PUT", re.compile(r"^/description$")),
    ("PUT", re.compile(r"^/rating$")),  # someone not on the trip rating it on Browse Trips (not its members)
    ("POST", re.compile(r"^/copy$")),
    ("POST", re.compile(r"^/flights/[^/]+/booking-link$")),  # looks a link up; changes nothing
    # Settling up who owes whom after the trip: it records a payment back, not what the trip cost.
    ("POST", re.compile(r"^/settlements$")),
    ("DELETE", re.compile(r"^/settlements/[^/]+$")),
    ("DELETE", re.compile(r"^/members/[^/]+$")),
    ("PUT", re.compile(r"^/location$")),
    ("PUT", re.compile(r"^/wrapped$")),  # a traveler's Trip Wrapped, kept the first time it's made after the trip
    ("DELETE", re.compile(r"^/location$")),
    ("POST", re.compile(r"^/assistant/conversations(/[^/]+/messages)?$")),
    ("PATCH", re.compile(r"^/assistant/conversations/[^/]+$")),
    ("DELETE", re.compile(r"^/assistant/conversations/[^/]+$")),
)


def still_allowed(method: str, rest: str) -> bool:
    return any(method == m and pattern.match(rest) for m, pattern in _STILL_ALLOWED)


def is_ended(db: FirestoreClient, trip_id: str) -> bool:
    """Whether the trip has been ended. One document read (Firestore bills by the document, not its size), only
    for a write an ended trip would refuse; a trip that isn't there is left to its route (404)."""
    trip = trips_repo.get_trip(db, trip_id)
    return trip is not None and getattr(trip, "ended_at", None) is not None


def ended_trip_id(method: str, path: str) -> Optional[str]:
    """The trip a write would change, if it's one an ended trip refuses; None for reads and the allowed writes."""
    if method not in _WRITES:
        return None
    match = _TRIP_PATH.match(path)
    if match is None:
        return None
    rest = match.group("rest") or ""
    if match.group("trip_id") in _NOT_TRIPS or still_allowed(method, rest):
        return None
    return match.group("trip_id")


def refuse_ended_trip_edits(request: Request) -> None:
    """Router dependency: a write to an ended trip is refused (409 TRIP_ENDED). Reads, and the writes an ended trip
    still takes, cost nothing extra: the database is only asked for the others (get_db as the app has it, so tests'
    overrides apply)."""
    trip_id = ended_trip_id(request.method, request.url.path)
    if trip_id is None or "authorization" not in request.headers:
        return  # not signed in: its route refuses it anyway (401), before anything is changed
    db: FirestoreClient = request.app.dependency_overrides.get(get_db, get_db)()
    if is_ended(db, trip_id):
        raise TripEnded()
