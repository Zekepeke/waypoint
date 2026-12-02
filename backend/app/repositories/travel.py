"""Traveling mode's check-offs and place reviews (Sprint 3, Story 5).

  trips/{tripId}/checkoffs/{scope}__{day}__{activityKey}   scope, day, activityKey, name, checkedAt, checkedBy,
                                                          checkedByUsername
  trips/{tripId}/placeReviews/{activityKey}__{uid}        activityKey, placeName, day, uid, username, stars, text,
                                                          createdAt, updatedAt
  trips/{tripId}/tripReviews/{uid}                        uid, username, stars, text, createdAt, updatedAt: a
                                                          member's rating of the whole trip, given as it ends

`scope` is "group" for the trip's shared plan (anyone on the trip sees it checked off) or a member's uid for their own
plan of a day (personal plans, Story 14: only they see it). Clients get no access to either collection (firestore.rules
has no rule for them, so it's denied); the API filters what each member is sent. Both go away with the trip
(recursive_delete), and a member's own with them when they leave or delete their account (delete_for_user).

A trip holds a few dozen activities, so both collections are read whole and filtered here.
"""

from __future__ import annotations

from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories.trips import TRIPS

CHECKOFFS = "checkoffs"
REVIEWS = "placeReviews"
TRIP_REVIEWS = "tripReviews"
GROUP = "group"
_BATCH = 400  # Firestore caps a batch at 500 writes


def _trip(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id)


def checkoff_ref(db: FirestoreClient, trip_id: str, scope: str, day: int, key: str):  # type: ignore[no-untyped-def]
    return _trip(db, trip_id).collection(CHECKOFFS).document(f"{scope}__{day}__{key}")


def review_ref(db: FirestoreClient, trip_id: str, key: str, uid: str):  # type: ignore[no-untyped-def]
    return _trip(db, trip_id).collection(REVIEWS).document(f"{key}__{uid}")


def _get(ref: Any) -> Optional[dict[str, Any]]:
    snap = ref.get()
    return (snap.to_dict() or {}) if snap.exists else None


def get_checkoff(db: FirestoreClient, trip_id: str, scope: str, day: int, key: str) -> Optional[dict[str, Any]]:
    return _get(checkoff_ref(db, trip_id, scope, day, key))


def list_checkoffs(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    """Every check-off on the trip, the group's and every member's own: callers filter for the member asking."""
    return [snap.to_dict() or {} for snap in _trip(db, trip_id).collection(CHECKOFFS).stream()]


def set_checkoff(db: FirestoreClient, trip_id: str, scope: str, day: int, key: str, data: dict[str, Any]) -> None:
    checkoff_ref(db, trip_id, scope, day, key).set(data)


def delete_checkoff(db: FirestoreClient, trip_id: str, scope: str, day: int, key: str) -> None:
    checkoff_ref(db, trip_id, scope, day, key).delete()  # deleting a missing doc is not an error


def get_review(db: FirestoreClient, trip_id: str, key: str, uid: str) -> Optional[dict[str, Any]]:
    return _get(review_ref(db, trip_id, key, uid))


def list_reviews(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    return [snap.to_dict() or {} for snap in _trip(db, trip_id).collection(REVIEWS).stream()]


def set_review(db: FirestoreClient, trip_id: str, key: str, uid: str, data: dict[str, Any]) -> None:
    review_ref(db, trip_id, key, uid).set(data)


def delete_review(db: FirestoreClient, trip_id: str, key: str, uid: str) -> None:
    review_ref(db, trip_id, key, uid).delete()


def trip_review_ref(db: FirestoreClient, trip_id: str, uid: str):  # type: ignore[no-untyped-def]
    return _trip(db, trip_id).collection(TRIP_REVIEWS).document(uid)


def get_trip_review(db: FirestoreClient, trip_id: str, uid: str) -> Optional[dict[str, Any]]:
    return _get(trip_review_ref(db, trip_id, uid))


def list_trip_reviews(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    return [snap.to_dict() or {} for snap in _trip(db, trip_id).collection(TRIP_REVIEWS).stream()]


def set_trip_review(db: FirestoreClient, trip_id: str, uid: str, data: dict[str, Any]) -> None:
    trip_review_ref(db, trip_id, uid).set(data)


def delete_for_user(db: FirestoreClient, trip_id: str, uid: str) -> int:
    """Delete this member's own check-offs and their reviews on the trip (they left, were removed, or deleted their
    account). The group's check-offs stay: they're the trip's. Safe to repeat; returns how many were deleted."""
    trip = _trip(db, trip_id)
    refs = [
        trip.collection(name).document(snap.id)
        for name, field in ((CHECKOFFS, "scope"), (REVIEWS, "uid"), (TRIP_REVIEWS, "uid"))
        for snap in trip.collection(name).stream()
        if (snap.to_dict() or {}).get(field) == uid
    ]
    for start in range(0, len(refs), _BATCH):
        batch = db.batch()
        for ref in refs[start:start + _BATCH]:
            batch.delete(ref)
        batch.commit()
    return len(refs)
