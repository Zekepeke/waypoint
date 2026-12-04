"""A listed trip's published copy: what Browse Trips shows once the trip's own planning is done.

While a trip is being planned, a listed one is listed as it is: Browse Trips shows the plan as its owner works on it.
When its planning is finished (POST /trips/{id}/start, or PUT .../finished), the trip goes on to be lived (checked off
day by day, its album and journal, ended), and none of that is for Browse Trips. So the trip is copied as it was
planned into a separate published trip, and that copy is what's listed from then on:

  original   publishedAs: the copy's id. Keeps the owner's choices (isPublic, isSharedOnHomepage) as they set them,
             and its own link; it's no longer listed itself (browse_index.is_listed, and the listing's query).
  copy       publishedFrom: the original's id. Public and listed, with the original's name, description and ratings
             (Browse ratings follow the listing), and the same owner, so it's still theirs on its card. Never shown in
             the owner's My Trips: it's managed from the original (its Share settings).

Its owner's choices still decide it: unlisting the original (or making it private) unlists the copy, and listing it
again lists the copy. Finishing the planning again (after taking the trip back to planning) publishes the plan as
it is then, in place of the earlier copy (its ratings carried over). Deleting the trip deletes its copy too.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories import trips as trips_repo
from app.repositories import users as users_repo
from app.repositories.trips import TRIPS
from app.schemas.trips import TripOut

logger = logging.getLogger(__name__)

RATINGS = "ratings"


def _owner_uid(trip: TripOut) -> Optional[str]:
    return next((uid for uid, m in trip.trip_members.items() if m.role == "owner"), None)


def wants_listing(trip: TripOut) -> bool:
    """The owner has the trip listed in Browse Trips (public, and listed)."""
    return bool(trip.is_public and trip.is_shared_on_homepage)


def publish(db: FirestoreClient, trip_id: str) -> Optional[str]:
    """Copy a listed trip whose planning is finished into its published copy, and list that instead (replacing an
    earlier copy, its ratings carried over). The copy's id; None when there's nothing to publish (not listed, still
    being planned, a published copy itself, or gone)."""
    from app.services import trip_copies

    trip = trips_repo.get_trip(db, trip_id)
    if trip is None or trip.published_from or trip.finished_at is None or not wants_listing(trip):
        return None
    owner_uid = _owner_uid(trip)
    owner = users_repo.get_user(db, owner_uid) if owner_uid else None
    if owner is None:
        return None
    previous = trips_repo.get_trip(db, trip.published_as) if trip.published_as else None

    prefs = trip.preferences
    copy, _planned = trip_copies.copy_trip(
        db, owner, trip, start_date=trip.start_date, end_date=trip.end_date,
        suggest_hotels=getattr(prefs, "suggest_hotels", True) is not False,
        suggest_transport=getattr(prefs, "suggest_transport", True) is not False,
    )
    ratings_from = previous or trip  # Browse ratings belong to the listing: they follow it to the new copy
    copy_ref = db.collection(TRIPS).document(copy.id)
    copy_ref.update({
        "name": trip.name,  # the trip itself, not "(copy)"
        "visibility": "public",
        "isPublic": True,
        "isSharedOnHomepage": True,
        "publishedFrom": trip.id,
        "copiedFrom": None,
        "ratingSum": ratings_from.rating_sum,
        "ratingCount": ratings_from.rating_count,
    })
    source_ratings = db.collection(TRIPS).document(ratings_from.id).collection(RATINGS)
    for snap in source_ratings.stream():
        copy_ref.collection(RATINGS).document(snap.id).set(snap.to_dict() or {})
    db.collection(TRIPS).document(trip.id).update({"publishedAs": copy.id})
    if previous is not None:
        trips_repo.delete_trip(db, previous.id)  # out of Browse Trips; the new copy stands in for it
    trips_repo._index_changed(db, trip.id)  # the original out of the listing
    trips_repo._index_changed(db, copy.id)  # the copy in
    logger.info("published trip=%s as=%s (replacing %s)", trip.id, copy.id, previous.id if previous else None)
    return copy.id


def publish_quietly(db: FirestoreClient, trip_id: str) -> None:
    """publish, for the moment a trip's planning is finished: the trip starts either way, and a copy that couldn't
    be made is logged (the trip stays listed as it is until it's made)."""
    try:
        publish(db, trip_id)
    except Exception as exc:  # publishing must never stop the trip from starting
        logger.warning("Could not publish listed trip %s: %r", trip_id, exc)


def listing_changed(db: FirestoreClient, trip: TripOut) -> bool:
    """The owner changed the trip's sharing (PUT .../visibility, `trip` as it is now): its published copy follows
    it (listed when the trip is, unlisted when it isn't); or, for a listed trip already being lived that has none
    yet, one is made. Whether the trip itself changed (it was published: read it again)."""
    if trip.published_from:
        return False
    if trip.published_as:
        listed = wants_listing(trip)
        update: dict[str, Any] = {"isSharedOnHomepage": listed, "isPublic": listed,
                                  "visibility": "public" if listed else "private"}
        copy_ref = db.collection(TRIPS).document(trip.published_as)
        if copy_ref.get().exists:
            copy_ref.update(update)
            trips_repo._index_changed(db, trip.published_as)
            return False
    if trip.finished_at is not None and wants_listing(trip):
        return publish(db, trip.id) is not None
    return False


def delete_published(db: FirestoreClient, trip: Optional[TripOut]) -> None:
    """Deleting a trip deletes its published copy (managed from it, the owner has no other way to)."""
    if trip is not None and trip.published_as:
        trips_repo.delete_trip(db, trip.published_as)
