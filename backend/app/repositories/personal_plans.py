"""Members' private plans for a trip day (Story 14).

  trips/{tripId}/personalPlans/{uid}_{YYYY-MM-DD}   uid, dayId, stopName, activities, updatedAt

Nothing here touches the trip doc, the days, the pool or live/state: a personal plan is not part of the trip's
version, so writing one can't conflict with anyone. Clients get no access to it (firestore.rules denies the path);
the API reads it only for the caller's own uid. It goes away with the trip (recursive_delete) and, per member, with
delete_for_user when someone leaves, is removed, or deletes their account.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter

from app.repositories.trips import TRIPS
from recommendation_system.schemas import Activity, Day
from recommendation_system.storage.repository import DAYS

PERSONAL_PLANS = "personalPlans"
_BATCH = 400  # Firestore caps a batch at 500 writes


def _col(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id).collection(PERSONAL_PLANS)


def plan_ref(db: FirestoreClient, trip_id: str, uid: str, day: date):  # type: ignore[no-untyped-def]
    return _col(db, trip_id).document(f"{uid}_{day.isoformat()}")


def to_doc(uid: str, day: date, stop_name: str, activities: list[Activity], now: datetime) -> dict[str, Any]:
    return {
        "uid": uid,
        "dayId": day.isoformat(),
        "stopName": stop_name,
        "activities": [a.model_dump(by_alias=True, mode="json") for a in activities],
        "updatedAt": now,
    }


def load_group_day(db: FirestoreClient, trip_id: str, day: date, transaction: Any = None) -> Optional[Day]:
    """The group's stored day, or None when the trip has no such day (read-only)."""
    snap = db.collection(TRIPS).document(trip_id).collection(DAYS).document(day.isoformat()).get(
        transaction=transaction)
    return Day.model_validate(snap.to_dict()) if snap.exists else None


def list_for_user(db: FirestoreClient, trip_id: str, uid: str) -> list[dict[str, Any]]:
    """This user's plan docs on the trip, by day. The query is on the stored uid, so another member's can't match."""
    docs = (snap.to_dict() or {} for snap in _col(db, trip_id).where(filter=FieldFilter("uid", "==", uid)).stream())
    return sorted((d for d in docs if d.get("uid") == uid), key=lambda d: d.get("dayId", ""))


def get(db: FirestoreClient, trip_id: str, uid: str, day: date) -> Optional[dict[str, Any]]:
    snap = plan_ref(db, trip_id, uid, day).get()
    data = snap.to_dict() if snap.exists else None
    return data if data and data.get("uid") == uid else None


def delete(db: FirestoreClient, trip_id: str, uid: str, day: date) -> None:
    plan_ref(db, trip_id, uid, day).delete()  # deleting a missing doc is not an error


def delete_for_user(db: FirestoreClient, trip_id: str, uid: str) -> int:
    """Delete every personal plan this user has on the trip (they left, were removed, or deleted their account).
    Safe to repeat. Returns how many were deleted."""
    refs = [snap.reference for snap in _col(db, trip_id).where(filter=FieldFilter("uid", "==", uid)).stream()]
    for start in range(0, len(refs), _BATCH):
        batch = db.batch()
        for ref in refs[start:start + _BATCH]:
            batch.delete(ref)
        batch.commit()
    return len(refs)


def now() -> datetime:
    return datetime.now(timezone.utc)
