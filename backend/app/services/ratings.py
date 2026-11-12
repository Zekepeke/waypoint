"""Travelers rating the trips shared in Browse Trips (curated and community), from 1 to 5 stars in half stars.

  trips/{tripId}/ratings/{uid}    stars, updatedAt
  trips/{tripId}                  ratingSum, ratingCount  (so a listing shows the average without reading ratings)

One rating per traveler per trip; rating again replaces it. Saved in a transaction with the trip's totals, so two
ratings at once can't lose one. Neither the trip's version nor its updatedAt changes: a rating isn't an edit (the
trip's members aren't told it changed), and Browse Trips lists by updatedAt, so a rating mustn't reorder it.

Only a trip that's public can be rated, by someone signed in who isn't on it (its own people don't rate it).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import RatingNotAllowed, TripNotFound
from app.repositories.trips import TRIPS
from app.schemas.trips import TripOut
from app.schemas.users import UserOut

RATINGS = "ratings"
MIN_STARS = 1.0
MAX_STARS = 5.0


def valid_stars(stars: float) -> bool:
    """1 to 5, in half stars."""
    return MIN_STARS <= stars <= MAX_STARS and (stars * 2).is_integer()


@dataclass(frozen=True)
class Totals:
    sum: float
    count: int

    @property
    def average(self) -> Optional[float]:
        return round(self.sum / self.count, 1) if self.count else None


def with_rating(totals: Totals, previous: Optional[float], stars: float) -> Totals:
    """The trip's totals once a traveler rates it `stars`, replacing their `previous` rating if they had one."""
    if previous is None:
        return Totals(totals.sum + stars, totals.count + 1)
    return Totals(totals.sum - previous + stars, totals.count)


def check_can_rate(trip: TripOut, caller: UserOut) -> None:
    if not caller.uid or caller.uid == "guest":
        raise RatingNotAllowed("Sign in to rate trips.")
    if caller.uid in trip.trip_members:
        raise RatingNotAllowed("You can't rate a trip you're on.")
    if not trip.is_public:
        raise RatingNotAllowed("Only trips that are shared can be rated.")


def my_rating(db: FirestoreClient, trip_id: str, uid: str) -> Optional[float]:
    snap = db.collection(TRIPS).document(trip_id).collection(RATINGS).document(uid).get()
    stars = (snap.to_dict() or {}).get("stars") if snap.exists else None
    return float(stars) if isinstance(stars, (int, float)) else None


def rate(db: FirestoreClient, trip: TripOut, caller: UserOut, stars: float) -> Totals:
    """Save the caller's rating of the trip and return its new totals."""
    check_can_rate(trip, caller)
    trip_ref = db.collection(TRIPS).document(trip.id)
    rating_ref = trip_ref.collection(RATINGS).document(caller.uid)

    @firestore.transactional
    def save(transaction: firestore.Transaction) -> Totals:
        trip_snap = trip_ref.get(transaction=transaction)
        if not trip_snap.exists:
            raise TripNotFound()
        data = trip_snap.to_dict() or {}
        rating_snap = rating_ref.get(transaction=transaction)
        previous = (rating_snap.to_dict() or {}).get("stars") if rating_snap.exists else None
        totals = with_rating(Totals(float(data.get("ratingSum") or 0.0), int(data.get("ratingCount") or 0)),
                             float(previous) if isinstance(previous, (int, float)) else None, stars)
        transaction.set(rating_ref, {"stars": stars, "updatedAt": datetime.now(timezone.utc)})
        # Only the totals: not updatedAt or the version (see the module docstring).
        transaction.update(trip_ref, {"ratingSum": totals.sum, "ratingCount": totals.count})
        return totals

    totals = save(db.transaction())
    from app.services import browse_index

    browse_index.rating_changed(db, trip, totals.average, totals.count)  # its card and preview, in the background
    return totals
