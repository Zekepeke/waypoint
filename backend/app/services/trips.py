from __future__ import annotations

from google.cloud.firestore import Client as FirestoreClient

from app.errors import TripAccessDenied, TripNotFound
from app.repositories import trips as trips_repo
from app.schemas.trips import TripCreate, TripOut
from app.schemas.users import UserOut


def create_trip(
    db: FirestoreClient,
    caller: UserOut,
    payload: TripCreate,
) -> TripOut:
    """Create a new trip owned by the authenticated user."""
    return trips_repo.create_trip(db, caller=caller, payload=payload)


def get_trip(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
) -> TripOut:
    """Fetch trip by ID. Fails with 404 if not found, or 403 if user lacks access."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()

    # Access is allowed if the user is a member or the trip is not private
    if trip.visibility == "private" and caller.uid not in trip.trip_members:
        raise TripAccessDenied()

    return trip


def list_user_trips(
    db: FirestoreClient,
    caller: UserOut,
) -> list[TripOut]:
    """List all trips that the caller owns or is a member of."""
    return trips_repo.list_user_trips(db, caller.uid)


def delete_trip(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
) -> None:
    """Delete a trip. Fails with 404 if not found, or 403 if user lacks access."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()

    if caller.uid not in trip.trip_members:
        raise TripAccessDenied()

    member = trip.trip_members[caller.uid]
    if member.role != "owner" and len(trip.trip_members) > 1:
        raise TripAccessDenied()

    trips_repo.delete_trip(db, trip_id)

