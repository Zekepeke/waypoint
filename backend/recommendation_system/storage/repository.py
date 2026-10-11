"""Firestore persistence for recommendations. Only this module touches the database.

Layout (the trip doc itself is owned elsewhere and never written here):
  trips/{tripId}/recommendations/{placeId}  every scored place, same shape scheduled or not
  trips/{tripId}/days/{YYYY-MM-DD}          the generated day plans
  trips/{tripId}/generation/latest          run metadata; status "complete" marks a usable pool

Place data comes from OpenStreetMap (ODbL) and Wikidata (CC0), both of which may be stored
indefinitely (OSM requires attribution where it is shown). Every recommendation stores fetchedAt
so stale data (closed places, changed hours) can be refreshed later.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Optional

from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore import CollectionReference, DocumentReference

from recommendation_system.schemas import Day, GenerateRequest, Recommendation

TRIPS = "trips"
RECOMMENDATIONS = "recommendations"
DAYS = "days"
GENERATION = "generation"
LATEST = "latest"

_BATCH_LIMIT = 450  # Firestore caps a batch at 500 writes


def _trip(db: FirestoreClient, trip_id: str) -> DocumentReference:
    return db.collection(TRIPS).document(trip_id)


def _latest_ref(db: FirestoreClient, trip_id: str) -> DocumentReference:
    return _trip(db, trip_id).collection(GENERATION).document(LATEST)


def _write_all(db: FirestoreClient, ops: Iterable[tuple[str, DocumentReference, Optional[dict[str, Any]]]]) -> None:
    batch = db.batch()
    pending = 0
    for op, ref, data in ops:
        if op == "delete":
            batch.delete(ref)
        else:
            batch.set(ref, data)
        pending += 1
        if pending >= _BATCH_LIMIT:
            batch.commit()
            batch = db.batch()
            pending = 0
    if pending:
        batch.commit()


def _deletes(collection: CollectionReference) -> Iterable[tuple[str, DocumentReference, None]]:
    for ref in collection.list_documents():
        yield ("delete", ref, None)


def recommendation_to_doc(rec: Recommendation) -> dict[str, Any]:
    data = rec.model_dump(by_alias=True, mode="json")
    data["fetchedAt"] = rec.fetched_at  # keep as a Firestore timestamp, not a string
    return data


def save_generation(
    db: FirestoreClient,
    trip_id: str,
    *,
    request: GenerateRequest,
    recommendations: list[Recommendation],
    days: list[Day],
    metadata: dict[str, Any],
    generated_at: datetime,
) -> None:
    """Replace the trip's recommendations and days. Not atomic past 500 writes, so generation/latest
    is flipped to "writing" first and to "complete" last; readers only trust "complete"."""
    trip = _trip(db, trip_id)
    latest = _latest_ref(db, trip_id)
    latest.set({"status": "writing", "updatedAt": generated_at}, merge=True)

    recs = trip.collection(RECOMMENDATIONS)
    day_col = trip.collection(DAYS)
    new_rec_ids = {r.place_id for r in recommendations}
    new_day_ids = {d.date.isoformat() for d in days}

    def ops() -> Iterable[tuple[str, DocumentReference, Optional[dict[str, Any]]]]:
        for op in _deletes(recs):
            if op[1].id not in new_rec_ids:
                yield op
        for op in _deletes(day_col):
            if op[1].id not in new_day_ids:
                yield op
        for rec in recommendations:
            yield ("set", recs.document(rec.place_id), recommendation_to_doc(rec))
        for day in days:
            yield ("set", day_col.document(day.date.isoformat()), day.model_dump(by_alias=True, mode="json"))

    _write_all(db, ops())
    latest.set({
        **metadata,
        "status": "complete",
        "generatedAt": generated_at,
        "updatedAt": generated_at,
        "request": request.model_dump(by_alias=True, mode="json"),
    })


def load_latest(db: FirestoreClient, trip_id: str) -> Optional[dict[str, Any]]:
    snap = _latest_ref(db, trip_id).get()
    if not snap.exists:
        return None
    data = snap.to_dict() or {}
    return data if data.get("status") == "complete" else None


def load_recommendations(db: FirestoreClient, trip_id: str) -> list[Recommendation]:
    docs = _trip(db, trip_id).collection(RECOMMENDATIONS).stream()
    recs = [Recommendation.model_validate(doc.to_dict()) for doc in docs]
    return sorted(recs, key=lambda r: r.rank)


def load_days(db: FirestoreClient, trip_id: str) -> list[Day]:
    docs = _trip(db, trip_id).collection(DAYS).stream()
    return sorted((Day.model_validate(doc.to_dict()) for doc in docs), key=lambda d: d.date)


def save_plan_edits(db: FirestoreClient, trip_id: str, days: list[Day], recommendations: list[Recommendation]) -> None:
    """Write the traveler's edited days and the recommendations whose status changed with them. The day
    documents already exist (edits never add or remove days), so generation/latest is left alone."""
    trip = _trip(db, trip_id)

    def ops() -> Iterable[tuple[str, DocumentReference, Optional[dict[str, Any]]]]:
        for day in days:
            yield ("set", trip.collection(DAYS).document(day.date.isoformat()), day.model_dump(by_alias=True, mode="json"))
        for rec in recommendations:
            yield ("set", trip.collection(RECOMMENDATIONS).document(rec.place_id), recommendation_to_doc(rec))

    _write_all(db, ops())
