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

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Iterable, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore import CollectionReference, DocumentReference, Transaction
from google.cloud.firestore_v1.base_query import FieldFilter

from recommendation_system.schemas import Day, GenerateRequest, Recommendation

TRIPS = "trips"
RECOMMENDATIONS = "recommendations"
DAYS = "days"
GENERATION = "generation"
LATEST = "latest"

# Firestore caps a batch at 500 writes, but big batches commit slowly (every field of every place is indexed):
# a plan's ~1,000 places took 5.4 s as batches of 450, 3.8 s as batches of 50 and 2.8 s as batches of 25.
_BATCH_LIMIT = 25
_PARALLEL_COMMITS = 32


def _trip(db: FirestoreClient, trip_id: str) -> DocumentReference:
    return db.collection(TRIPS).document(trip_id)


def _latest_ref(db: FirestoreClient, trip_id: str) -> DocumentReference:
    return _trip(db, trip_id).collection(GENERATION).document(LATEST)


def _write_all(db: FirestoreClient, ops: Iterable[tuple[str, DocumentReference, Optional[dict[str, Any]]]]) -> None:
    """Commit the writes in batches, several at once: no document appears in two of them, so their order doesn't
    matter, and a plan's ~1,000 places would otherwise be several round trips back to back."""
    batches = []
    batch = db.batch()
    pending = 0
    for op, ref, data in ops:
        if op == "delete":
            batch.delete(ref)
        else:
            batch.set(ref, data)
        pending += 1
        if pending >= _BATCH_LIMIT:
            batches.append(batch)
            batch = db.batch()
            pending = 0
    if pending:
        batches.append(batch)
    if len(batches) <= 1:
        for b in batches:
            b.commit()
        return
    with ThreadPoolExecutor(max_workers=min(_PARALLEL_COMMITS, len(batches))) as pool:
        for future in [pool.submit(b.commit) for b in batches]:
            future.result()  # re-raises a failed commit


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
    recs = trip.collection(RECOMMENDATIONS)
    day_col = trip.collection(DAYS)
    new_rec_ids = {r.place_id for r in recommendations}
    new_day_ids = {d.date.isoformat() for d in days}

    # The "writing" marker and listing what's there now are independent round trips: done side by side.
    with ThreadPoolExecutor(max_workers=3) as pool:
        marked = pool.submit(latest.set, {"status": "writing", "updatedAt": generated_at}, merge=True)
        old_recs = pool.submit(lambda: list(_deletes(recs)))
        old_days = pool.submit(lambda: list(_deletes(day_col)))
        marked.result()
        stale = [op for op in old_recs.result() if op[1].id not in new_rec_ids]
        stale += [op for op in old_days.result() if op[1].id not in new_day_ids]

    def ops() -> Iterable[tuple[str, DocumentReference, Optional[dict[str, Any]]]]:
        yield from stale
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


def load_recommendations(
    db: FirestoreClient, trip_id: str, status: Optional[str] = None, transaction: Optional[Transaction] = None
) -> list[Recommendation]:
    """The trip's scored places in rank order; with a status, only those (one query, not all ~1,000 places).
    Given a transaction, the read is part of it."""
    collection = _trip(db, trip_id).collection(RECOMMENDATIONS)
    query = collection.where(filter=FieldFilter("status", "==", status)) if status else collection
    docs = query.stream(transaction=transaction)
    recs = [Recommendation.model_validate(doc.to_dict()) for doc in docs]
    return sorted(recs, key=lambda r: r.rank)


def load_recommendation(db: FirestoreClient, trip_id: str, place_id: str) -> Optional[Recommendation]:
    """One of the trip's scored places (one document read), or None."""
    snap = _trip(db, trip_id).collection(RECOMMENDATIONS).document(place_id).get()
    return Recommendation.model_validate(snap.to_dict()) if snap.exists else None


def load_days(db: FirestoreClient, trip_id: str, transaction: Optional[Transaction] = None) -> list[Day]:
    docs = _trip(db, trip_id).collection(DAYS).stream(transaction=transaction)
    return sorted((Day.model_validate(doc.to_dict()) for doc in docs), key=lambda d: d.date)


def queue_plan_edits(
    db: FirestoreClient, transaction: Transaction, trip_id: str, days: list[Day], recommendations: list[Recommendation]
) -> None:
    """Queue, on the transaction, the traveler's edited days and the recommendations whose status changed with
    them. The day documents already exist (edits never add or remove days), so generation/latest is left alone.
    The trip version is bumped by the same transaction (repositories/trip_versions.py)."""
    trip = _trip(db, trip_id)
    for day in days:
        transaction.set(trip.collection(DAYS).document(day.date.isoformat()), day.model_dump(by_alias=True, mode="json"))
    for rec in recommendations:
        transaction.set(trip.collection(RECOMMENDATIONS).document(rec.place_id), recommendation_to_doc(rec))


def photo_fields(image_url: Optional[str], credit: Optional[str], credit_url: Optional[str]) -> dict[str, Any]:
    """What's stored for a place's found photo (or, with no url, that there is none: the card shows a map)."""
    return {"imageUrl": image_url, "imageCredit": credit, "imageCreditUrl": credit_url, "photoChecked": True}


def save_place_photos(db: FirestoreClient, trip_id: str, photos: dict[str, dict[str, Any]]) -> int:
    """Store photos found for the trip's places (place id -> photo_fields), on its recommendations and on the plan's
    visits, so the trip opens with them next time instead of looking them up again. A place that already has its
    own image keeps it, unless that's a Mapillary link (they're signed and expire) and a fresh one came in. Day
    documents are updated in a transaction, so an itinerary edit saved at the same moment is never overwritten.
    Returns how many visits and recommendations were updated."""
    if not photos:
        return 0
    trip = _trip(db, trip_id)
    updated = 0

    def keep(current: dict[str, Any], new: dict[str, Any]) -> bool:
        """Whether a place's stored photo stays: any it has, except an expired Mapillary link with a fresh one."""
        if not (current.get("photoChecked") or current.get("imageUrl")):
            return False
        fresh = new.get("imageUrl")
        expired = "Mapillary" in str(current.get("imageCredit") or "") and fresh and fresh != current.get("imageUrl")
        return not expired

    # Recommendations: only ones that exist (the plan may have been generated again since the page loaded).
    refs = [trip.collection(RECOMMENDATIONS).document(pid) for pid in photos]
    batch = db.batch()
    for snap in db.get_all(refs):
        data = snap.to_dict() if snap.exists else None
        if data is None or keep(data, photos[snap.id]):
            continue
        batch.update(snap.reference, photos[snap.id])
        updated += 1
    if updated:
        batch.commit()

    @firestore.transactional
    def update_days(transaction: firestore.Transaction) -> int:
        changed: list[tuple[DocumentReference, dict[str, Any]]] = []
        for snap in trip.collection(DAYS).stream(transaction=transaction):
            day = snap.to_dict() or {}
            touched = False
            for activity in day.get("activities") or []:
                found = photos.get(activity.get("placeId") or "")
                if found is None or keep(activity, found):
                    continue
                activity.update(found)
                touched = True
            if touched:
                changed.append((snap.reference, day))
        for ref, day in changed:
            transaction.set(ref, day)
        return sum(1 for _ in changed)

    return updated + update_days(db.transaction())


DETAIL_FIELDS = ("about", "website", "wikipediaUrl", "summary")


def save_place_details(db: FirestoreClient, trip_id: str, found: dict[str, dict[str, Any]]) -> int:
    """Store what each place is (details.py's about/website/wikipediaUrl/summary, by place id) on the trip's
    recommendations and the plan's visits, filling only what's still missing, so nothing the plan already shows
    changes. Day documents are updated in a transaction, as in save_place_photos. Returns how many documents
    changed."""
    if not found:
        return 0
    trip = _trip(db, trip_id)

    def missing(current: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in values.items() if k in DETAIL_FIELDS and v is not None and not current.get(k)}

    refs = [trip.collection(RECOMMENDATIONS).document(pid) for pid in found]
    batch = db.batch()
    updated = 0
    for snap in db.get_all(refs):
        data = snap.to_dict() if snap.exists else None
        fields = missing(data, found[snap.id]) if data is not None else {}
        if fields:
            batch.update(snap.reference, fields)
            updated += 1
    if updated:
        batch.commit()

    @firestore.transactional
    def update_days(transaction: firestore.Transaction) -> int:
        changed: list[tuple[DocumentReference, dict[str, Any]]] = []
        for snap in trip.collection(DAYS).stream(transaction=transaction):
            day = snap.to_dict() or {}
            touched = False
            for activity in day.get("activities") or []:
                fields = missing(activity, found.get(activity.get("placeId") or "") or {})
                if fields:
                    activity.update(fields)
                    touched = True
            if touched:
                changed.append((snap.reference, day))
        for ref, day in changed:
            transaction.set(ref, day)
        return len(changed)

    return updated + update_days(db.transaction())


def save_day_weather(db: FirestoreClient, trip_id: str, days: list[Day]) -> int:
    """Store weather a plan read filled in (Open-Meteo forecasts) on the trip's day documents, so the next read
    shows it without asking again. Only weather still missing is filled: a day's own and driving-day weather, and
    each visit's (matched by place, name and start time); nothing else on the day changes, and it's done in a
    transaction, so an itinerary edit saved at the same moment is never overwritten. Returns days changed."""
    by_date = {d.date.isoformat(): d for d in days}
    trip = _trip(db, trip_id)

    def dump(value: Any) -> Optional[dict[str, Any]]:
        return value.model_dump(by_alias=True, mode="json") if value is not None else None

    @firestore.transactional
    def update_days(transaction: firestore.Transaction) -> int:
        changed: list[tuple[DocumentReference, dict[str, Any]]] = []
        for snap in trip.collection(DAYS).stream(transaction=transaction):
            filled = by_date.get(snap.id)
            stored = snap.to_dict() or {}
            if filled is None:
                continue
            touched = False
            for field, value in (("weather", filled.weather), ("transitWeather", filled.transit_weather)):
                current = stored.get(field)
                new = dump(value)
                if new and (not current or (field == "weather" and not current.get("hourlyForecast")
                                            and new.get("hourlyForecast"))):
                    stored[field] = new
                    touched = True
            weather_by_visit = {(a.place_id, a.name, a.start_time): dump(a.weather)
                                for a in filled.activities if a.weather is not None}
            for activity in stored.get("activities") or []:
                found = weather_by_visit.get((activity.get("placeId"), activity.get("name"), activity.get("startTime")))
                if found and not activity.get("weather"):
                    activity["weather"] = found
                    touched = True
            if touched:
                changed.append((snap.reference, stored))
        for ref, day in changed:
            transaction.set(ref, day)
        return len(changed)

    return update_days(db.transaction())
