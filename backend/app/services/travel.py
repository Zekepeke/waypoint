"""Traveling mode (Sprint 3, Story 5): a trip is planned, then started, then lived day by day until it's completed.

  planning   -> traveling   POST /trips/{id}/start (owners and editors): opens on day 1
  traveling  -> traveling   POST /trips/{id}/travel/days/{day}/finish (any member): that day is locked, the next opens
  traveling  -> completed   finishing the last day (or the owner's POST /trips/{id}/end, ending it early)

The state lives on the trip doc, written as versioned edits (repositories/trip_versions.py) so two members finishing
the same day can't both go through: `finishedAt` (when it was started; the name predates traveling mode, and the
album, journal and copies already key off it), `currentDay`, `completedDays` and `endedAt` (completed: from then on
app/services/trip_ended.py refuses changes). TripOut.status reads the three states off those fields.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from google.cloud.firestore import Client as FirestoreClient

from app.errors import DayNotCurrent, TripAlreadyStarted, TripEnded, TripNotFound, TripNotTraveling
from app.repositories import trip_versions as versions, trips as trips_repo
from app.schemas.trips import TripOut
from app.schemas.users import UserOut


def total_days(trip: TripOut) -> int:
    """How many days the trip has, first and last included (as its album and calendar count them)."""
    return max(1, (trip.end_date - trip.start_date).days + 1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def started_fields(uid: str, now: datetime) -> dict[str, Any]:
    """What starting the trip writes: it's traveling, on day 1, no day finished yet."""
    return {"finishedAt": now, "finishedBy": uid, "currentDay": 1, "completedDays": {}}


def planning_fields() -> dict[str, Any]:
    """What taking a started trip back to planning writes: its days start over when it's started again."""
    return {"finishedAt": None, "finishedBy": None, "currentDay": None, "completedDays": {}}


def _reload(db: FirestoreClient, trip_id: str) -> TripOut:
    updated = trips_repo.get_trip(db, trip_id)
    if updated is None:
        raise TripNotFound()
    return updated


def start_trip(db: FirestoreClient, trip: TripOut, caller: UserOut, expected_version: int) -> TripOut:
    """Start the trip (owners and editors; the route checks the role): it opens on day 1. 409
    TRIP_ALREADY_STARTED once it's traveling, TRIP_ENDED once it's completed."""

    def apply(_t: Any, _ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("endedAt"):
            raise TripEnded()
        if data.get("finishedAt"):
            raise TripAlreadyStarted()  # started meanwhile, by someone else
        return started_fields(caller.uid, _now())

    versions.mutate_trip(db, trip.id, expected_version, caller.uid, apply, label="Started the trip")
    return _reload(db, trip.id)


def finish_day(db: FirestoreClient, trip: TripOut, caller: UserOut, day: int, expected_version: int) -> TripOut:
    """Finish the trip's current day (any member): it's locked and the trip moves on to the next one, or, on its
    last day, is completed. 409 DAY_NOT_CURRENT for any other day (someone else finished it first, or the page is
    behind), TRIP_NOT_TRAVELING before the trip has started."""
    last = total_days(trip)

    def apply(_t: Any, _ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("endedAt"):
            raise TripEnded()
        if not data.get("finishedAt"):
            raise TripNotTraveling()
        current = data.get("currentDay") or 1
        if day != current:
            raise DayNotCurrent()
        now = _now()
        completed = dict(data.get("completedDays") or {})
        completed[str(day)] = {"at": now, "by": caller.uid}
        if day >= last:
            return {"completedDays": completed, "currentDay": day, "endedAt": now, "endedBy": caller.uid}
        return {"completedDays": completed, "currentDay": day + 1}

    label = "Finished the trip" if day >= last else f"Finished day {day}"
    versions.mutate_trip(db, trip.id, expected_version, caller.uid, apply, label=label)
    return _reload(db, trip.id)
