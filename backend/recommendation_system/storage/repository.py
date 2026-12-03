"""Firestore persistence for recommendations. Only this module touches the database.

Layout (the trip doc itself is owned elsewhere and never written here):
  trips/{tripId}/pool/{0..7}                every scored place (~1,000 a plan), in 8 chunk documents
  trips/{tripId}/pool/photos                photos the plan page found since the last generation, by place id
  trips/{tripId}/days/{YYYY-MM-DD}          the generated day plans
  trips/{tripId}/generation/latest          run metadata; status "complete" marks a usable pool

The pool is kept in a few documents rather than one per place because Firestore bills per document: reading a
plan's places is 8 reads, not ~1,000, and a generation writes 8 documents, not ~1,000. A place lives in chunk
crc32(place id) % 8, so a lookup by id reads only its chunk. Each chunk holds its places as zlib-compressed JSON in
one bytes field (~60 KB for a typical plan; a bytes field is one index entry, so the 40,000-entries-a-document
limit and slow indexing of every place's fields don't apply). Every change to a chunk is a read-modify-write
inside a transaction, so two updates at once (a photo batch and an itinerary edit) can't undo each other.

Photos the plan page looks up as cards scroll into view (POST /locations/place-photos, a dozen places a request,
dozens of requests a plan) are not written into the chunks or the days: that was a transaction reading the chunks
and every day for each dozen photos (~10-20 reads each, ~500 for a plan scrolled through). Each batch is instead
one blind merge into pool/photos (a map of place id -> photo fields; no read), which every full read of the pool
gets in the same query (one more document) and lays over the places and the plan's visits (Pool.photos,
apply_photos). The next generation folds it into the new chunks and days and clears what it folded, so it never
holds more than one plan's photos.

Trips planned before this kept one document per place (trips/{tripId}/recommendations/{placeId}). They're still
read from there until their first full read copies them into the pool; those old documents are then no longer read
(scripts/drop_legacy_recommendations.py removes them).

Place data comes from OpenStreetMap (ODbL) and Wikidata (CC0), both of which may be stored
indefinitely (OSM requires attribution where it is shown). Every recommendation stores fetchedAt
so stale data (closed places, changed hours) can be refreshed later.
"""

from __future__ import annotations

import json
import logging
import weakref
import zlib
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Optional, Union

from google.api_core import exceptions as gcp_exceptions

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore import CollectionReference, DocumentReference, Transaction, WriteBatch
from google.cloud.firestore_v1.field_path import FieldPath

from recommendation_system.schemas import Activity, Day, GenerateRequest, Recommendation

logger = logging.getLogger(__name__)

TRIPS = "trips"
RECOMMENDATIONS = "recommendations"  # the per-place layout of trips planned before the pool (read until copied)
POOL = "pool"
POOL_CHUNKS = 8
PHOTOS = "photos"  # pool/photos: the photo overlay (see above); the chunks are pool/0..7
# Firestore's limit is 1 MiB a document; a chunk this big means a plan far bigger than any seen (logged, not fatal).
_CHUNK_WARN_BYTES = 900_000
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


def generated_at(db: FirestoreClient, trip_id: str, transaction: Optional[Transaction] = None) -> Optional[str]:
    """When the trip's plan was last generated (generation/latest's generatedAt, ISO), or None before its first. An
    edit to the plan leaves it as it is, so it tells whether the plan is still the one made then."""
    snap = _latest_ref(db, trip_id).get(transaction=transaction)
    value = (snap.to_dict() or {}).get("generatedAt") if snap.exists else None
    return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value else None)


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


# ---- the place pool --------------------------------------------------------------------------------------------

def chunk_of(place_id: str) -> int:
    return zlib.crc32(place_id.encode()) % POOL_CHUNKS


def _pool_ref(db: FirestoreClient, trip_id: str, chunk: int) -> DocumentReference:
    return _trip(db, trip_id).collection(POOL).document(str(chunk))


def _pack(recs: Iterable[Recommendation]) -> dict[str, Any]:
    places = [r.model_dump(by_alias=True, mode="json") for r in recs]
    data = zlib.compress(json.dumps(places, separators=(",", ":"), ensure_ascii=False).encode(), 6)
    if len(data) > _CHUNK_WARN_BYTES:
        logger.error("A pool chunk is %d bytes compressed (%d places); Firestore's limit is 1 MiB", len(data),
                     len(places))
    return {"places": data, "count": len(places)}


def _unpack(doc: Optional[dict[str, Any]]) -> list[Recommendation]:
    raw = (doc or {}).get("places")
    if not raw:
        return []
    return [Recommendation.model_validate(p) for p in json.loads(zlib.decompress(bytes(raw)))]


def _chunks(recs: Iterable[Recommendation]) -> dict[int, list[Recommendation]]:
    chunks: dict[int, list[Recommendation]] = {n: [] for n in range(POOL_CHUNKS)}
    for rec in recs:
        chunks[chunk_of(rec.place_id)].append(rec)
    return chunks


Writer = Union[Transaction, WriteBatch]


@dataclass
class Pool:
    """A trip's places as read: the chunks read (all, or those some ids hash to), or for a trip still in the per-place
    layout, those places. Changes are written back with queue()."""

    trip_id: str
    chunks: Optional[dict[int, list[Recommendation]]]  # None: the per-place layout
    legacy: list[Recommendation] = field(default_factory=list)
    photos: dict[str, dict[str, Any]] = field(default_factory=dict)  # pool/photos as read (full reads only)

    @property
    def is_legacy(self) -> bool:
        return self.chunks is None

    def places(self, status: Optional[str] = None) -> list[Recommendation]:
        found = self.legacy if self.chunks is None else [r for chunk in self.chunks.values() for r in chunk]
        return sorted((r for r in found if status is None or r.status == status), key=lambda r: r.rank)

    def get(self, place_id: str) -> Optional[Recommendation]:
        return next((r for r in self.places() if r.place_id == place_id), None)

    def apply_photos(self, days: Iterable[Day]) -> None:
        """Lay the photos read with the pool over the plan's visits (its places already have them)."""
        for day in days:
            for activity in day.activities:
                if activity.place_id and activity.place_id in self.photos:
                    _apply_photo(activity, self.photos[activity.place_id])

    def queue(self, db: FirestoreClient, writer: Writer, recs: Sequence[Recommendation]) -> None:
        """Write `recs` (new versions of places in this pool) with the transaction or batch: the chunks they're in,
        rewritten with them, or one document each in the per-place layout. No reads, so it can follow writes."""
        if not recs:
            return
        if self.chunks is None:
            for rec in recs:
                writer.set(_trip(db, self.trip_id).collection(RECOMMENDATIONS).document(rec.place_id),
                           recommendation_to_doc(rec))
            return
        touched: set[int] = set()
        for rec in recs:
            n = chunk_of(rec.place_id)
            if n not in self.chunks:
                raise RuntimeError(f"chunk {n} of trip {self.trip_id}'s pool wasn't read before writing to it")
            self.chunks[n] = [rec if r.place_id == rec.place_id else r for r in self.chunks[n]]
            if not any(r.place_id == rec.place_id for r in self.chunks[n]):
                self.chunks[n].append(rec)
            touched.add(n)
        for n in sorted(touched):
            writer.set(_pool_ref(db, self.trip_id, n), _pack(self.chunks[n]))


# The pool each transaction read, so writes later in the same transaction (which can't read any more) can use it.
# Read again on every attempt of a retried transaction, so a stale copy is never written.
_read_in: "weakref.WeakKeyDictionary[Transaction, dict[str, Pool]]" = weakref.WeakKeyDictionary()
_migrations = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pool-migration")


def read_pool(db: FirestoreClient, trip_id: str, transaction: Optional[Transaction] = None,
              place_ids: Optional[Iterable[str]] = None) -> Pool:
    """The trip's places: every chunk and the photos found since the last generation (one query, at most 9
    documents), or only the chunks `place_ids` hash to (no photos: callers that write chunks back don't need them,
    and they're still laid over on the next full read). A trip still in the per-place layout is read from there
    (all its places, or those ids)."""
    trip = _trip(db, trip_id)
    if place_ids is None:
        snaps = list(trip.collection(POOL).stream(transaction=transaction))
        chunk_snaps = [snap for snap in snaps if snap.id.isdigit()]
        photos = next(((snap.to_dict() or {}).get("places") or {} for snap in snaps if snap.id == PHOTOS), {})
        pool: Pool
        if chunk_snaps:
            pool = Pool(trip_id, {n: [] for n in range(POOL_CHUNKS)})
            for snap in chunk_snaps:
                pool.chunks[int(snap.id)] = _unpack(snap.to_dict())  # type: ignore[index]
        else:
            legacy = [Recommendation.model_validate(d.to_dict())
                      for d in trip.collection(RECOMMENDATIONS).stream(transaction=transaction)]
            pool = Pool(trip_id, None, legacy)
            if legacy and transaction is None:
                _migrations.submit(_migrate, db, trip_id, legacy)
        pool.photos = photos
        for rec in pool.places():
            if rec.place_id in photos:
                _apply_photo(rec, photos[rec.place_id])
    else:
        ids = sorted(set(place_ids))
        wanted = sorted({chunk_of(pid) for pid in ids})
        snaps = list(db.get_all([_pool_ref(db, trip_id, n) for n in wanted], transaction=transaction)) if wanted else []
        if not wanted or any(s.exists for s in snaps):
            pool = Pool(trip_id, {int(s.reference.id): _unpack(s.to_dict() if s.exists else None) for s in snaps})
        else:
            refs = [trip.collection(RECOMMENDATIONS).document(pid) for pid in ids]
            pool = Pool(trip_id, None, [Recommendation.model_validate(s.to_dict())
                                        for s in db.get_all(refs, transaction=transaction) if s.exists])
    if transaction is not None:
        _read_in.setdefault(transaction, {})[trip_id] = pool
    return pool


def pool_read_in(transaction: Transaction, trip_id: str) -> Optional[Pool]:
    """The pool this transaction already read for the trip, if any."""
    return _read_in.get(transaction, {}).get(trip_id)


def _migrate(db: FirestoreClient, trip_id: str, recs: list[Recommendation]) -> None:
    """Copy a per-place trip into the pool, once: created only if the pool still doesn't exist (a generation or a
    second copy that got there first wins), all chunks together in one batch."""
    batch = db.batch()
    for n, chunk in _chunks(recs).items():
        batch.create(_pool_ref(db, trip_id, n), _pack(chunk))
    try:
        batch.commit()
        logger.info("Copied trip %s's %d places into the pool", trip_id, len(recs))
    except gcp_exceptions.AlreadyExists:
        pass
    except Exception as exc:  # the next full read tries again
        logger.warning("Copying trip %s's places into the pool failed: %r", trip_id, exc)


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
    """Replace the trip's places (the 8 pool chunks) and days. Written in parallel batches rather than atomically,
    so generation/latest is flipped to "writing" first and to "complete" last; readers only trust "complete"."""
    trip = _trip(db, trip_id)
    latest = _latest_ref(db, trip_id)
    day_col = trip.collection(DAYS)
    new_day_ids = {d.date.isoformat() for d in days}
    photos_ref = _photos_ref(db, trip_id)

    # The "writing" marker, listing the days there now and the photos found since the last generation are
    # independent round trips: done side by side.
    with ThreadPoolExecutor(max_workers=3) as pool:
        marked = pool.submit(latest.set, {"status": "writing", "updatedAt": generated_at}, merge=True)
        old_days = pool.submit(lambda: list(_deletes(day_col)))
        found = pool.submit(photos_ref.get)
        marked.result()
        stale = [op for op in old_days.result() if op[1].id not in new_day_ids]
        photos: dict[str, dict[str, Any]] = (found.result().to_dict() or {}).get("places") or {}
    # Folded into the new places and visits, so they're stored with them (and the overlay can be cleared).
    for rec in recommendations:
        if rec.place_id in photos:
            _apply_photo(rec, photos[rec.place_id])
    Pool(trip_id, None, photos=photos).apply_photos(days)
    with_photos(metadata.get("suggestedPlaces") or [], photos)  # and the suggested places' found since

    def ops() -> Iterable[tuple[str, DocumentReference, Optional[dict[str, Any]]]]:
        yield from stale
        # Every chunk, empty ones too: the pool is replaced whole, and a chunk that's missing reads as empty.
        for n, chunk in _chunks(recommendations).items():
            yield ("set", _pool_ref(db, trip_id, n), _pack(chunk))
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
    if photos:  # only what was read: a photo stored since is kept for the next read
        try:
            photos_ref.update({FieldPath("places", pid).to_api_repr(): firestore.DELETE_FIELD
                               for pid in photos})
        except Exception as exc:  # harmless: they're laid over again on each read until the next generation
            logger.warning("Clearing trip %s's folded photos failed: %r", trip_id, exc)


def load_latest(db: FirestoreClient, trip_id: str) -> Optional[dict[str, Any]]:
    snap = _latest_ref(db, trip_id).get()
    if not snap.exists:
        return None
    data = snap.to_dict() or {}
    return data if data.get("status") == "complete" else None


def load_recommendations(
    db: FirestoreClient, trip_id: str, status: Optional[str] = None, transaction: Optional[Transaction] = None
) -> list[Recommendation]:
    """The trip's scored places in rank order (the whole pool: at most 8 reads); with a status, only those. Given a
    transaction, the read is part of it."""
    return read_pool(db, trip_id, transaction).places(status)


def load_recommendations_by_id(
    db: FirestoreClient, trip_id: str, place_ids: Iterable[str], transaction: Optional[Transaction] = None
) -> list[Recommendation]:
    """The trip's places with these ids (only the chunks they're in are read)."""
    ids = set(place_ids)
    return [r for r in read_pool(db, trip_id, transaction, ids).places() if r.place_id in ids]


def load_recommendation(db: FirestoreClient, trip_id: str, place_id: str) -> Optional[Recommendation]:
    """One of the trip's scored places (one chunk read), or None."""
    return read_pool(db, trip_id, place_ids=[place_id]).get(place_id)


def queue_recommendations(
    db: FirestoreClient, transaction: Transaction, trip_id: str, recommendations: Sequence[Recommendation]
) -> None:
    """Queue new versions of the trip's places on a transaction that already read them (load_recommendations or
    load_recommendations_by_id with it)."""
    if not recommendations:
        return
    pool = pool_read_in(transaction, trip_id)
    if pool is None:
        raise RuntimeError("queue_recommendations needs the transaction to have read the places first")
    pool.queue(db, transaction, recommendations)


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
    pool = pool_read_in(transaction, trip_id) if recommendations else None
    if recommendations and pool is None:  # nothing written yet in this transaction, so it can still read
        pool = read_pool(db, trip_id, transaction, [r.place_id for r in recommendations])
    for day in days:
        transaction.set(trip.collection(DAYS).document(day.date.isoformat()), day.model_dump(by_alias=True, mode="json"))
    if pool is not None:
        pool.queue(db, transaction, recommendations)


def photo_fields(image_url: Optional[str], credit: Optional[str], credit_url: Optional[str]) -> dict[str, Any]:
    """What's stored for a place's found photo (or, with no url, that there is none: the card shows a map)."""
    return {"imageUrl": image_url, "imageCredit": credit, "imageCreditUrl": credit_url, "photoChecked": True}


def _update_places(db: FirestoreClient, trip_id: str, place_ids: Iterable[str],
                   change: Any) -> int:
    """In one transaction: read the places `place_ids` (their chunks) and every day; `change(current: dict, pid)`
    gives the camelCase fields to set on a place or a visit (or nothing); write what changed. Returns how many
    places and days changed. The days are rewritten whole, so an itinerary edit saved at the same moment is never
    overwritten, and so are the chunks."""
    ids = set(place_ids)
    trip = _trip(db, trip_id)

    @firestore.transactional
    def run(transaction: firestore.Transaction) -> int:
        pool = read_pool(db, trip_id, transaction, ids)
        day_snaps = list(trip.collection(DAYS).stream(transaction=transaction))
        # Places: only ones that exist (the plan may have been generated again since the page loaded).
        changed: list[Recommendation] = []
        for rec in pool.places():
            if rec.place_id not in ids:
                continue
            current = rec.model_dump(by_alias=True, mode="json")
            fields = change(current, rec.place_id)
            if fields:
                changed.append(Recommendation.model_validate({**current, **fields}))
        days: list[tuple[DocumentReference, dict[str, Any]]] = []
        for snap in day_snaps:
            day = snap.to_dict() or {}
            touched = False
            for activity in day.get("activities") or []:
                pid = activity.get("placeId") or ""
                fields = change(activity, pid) if pid in ids else None
                if fields:
                    activity.update(fields)
                    touched = True
            if touched:
                days.append((snap.reference, day))
        pool.queue(db, transaction, changed)
        for ref, day in days:
            transaction.set(ref, day)
        return len(changed) + len(days)

    return run(db.transaction())


def _photos_ref(db: FirestoreClient, trip_id: str) -> DocumentReference:
    return _pool_ref(db, trip_id, 0).parent.document(PHOTOS)


def _keeps_photo(current: Union[Recommendation, Activity], new: dict[str, Any]) -> bool:
    """Whether a place's (or visit's) photo stays over one found later: any it has, or that none was found, except an
    expired Mapillary link (they're signed and expire) when a fresh one came in."""
    if not (current.photo_checked or current.image_url):
        return False
    fresh = new.get("imageUrl")
    expired = "Mapillary" in str(current.image_credit or "") and bool(fresh) and fresh != current.image_url
    return not expired


def _apply_photo(target: Union[Recommendation, Activity], photo: dict[str, Any]) -> None:
    if _keeps_photo(target, photo):
        return
    target.image_url = photo.get("imageUrl")
    target.image_credit = photo.get("imageCredit")
    target.image_credit_url = photo.get("imageCreditUrl")
    target.photo_checked = True


PHOTO_KEYS = ("imageUrl", "imageCredit", "imageCreditUrl", "photoChecked")


def with_photos(places: list[dict[str, Any]], photos: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The suggested places to add (as stored with the plan: generation/latest's suggestedPlaces), each given the
    photo found for it (place id -> photo_fields) unless it has one, or was found to have none, already. In place;
    returns them."""
    for place in places:
        photo = photos.get(place.get("placeId") or "")
        if photo and not (place.get("imageUrl") or place.get("photoChecked")):
            place.update({k: photo.get(k) for k in PHOTO_KEYS})
    return places


def load_place_photos(db: FirestoreClient, trip_id: str) -> dict[str, dict[str, Any]]:
    """The photos found for the trip's places since its plan was saved (place id -> photo_fields): one read."""
    snap = _photos_ref(db, trip_id).get()
    return ((snap.to_dict() or {}).get("places") or {}) if snap.exists else {}


def save_place_photos(db: FirestoreClient, trip_id: str, photos: dict[str, dict[str, Any]]) -> int:
    """Store photos found for the trip's places (place id -> photo_fields), so the trip opens with them next time
    instead of looking them up again: one merge into pool/photos, no reads (see the module docstring). Each full
    read of the pool lays them over its places and, with apply_photos, the plan's visits; a place that already has
    its own image keeps it, unless that's an expired Mapillary link. Returns how many places were stored."""
    if not photos:
        return 0
    _photos_ref(db, trip_id).set({"places": photos}, merge=True)
    return len(photos)


DETAIL_FIELDS = ("about", "website", "wikipediaUrl", "summary")


def save_place_details(db: FirestoreClient, trip_id: str, found: dict[str, dict[str, Any]]) -> int:
    """Store what each place is (details.py's about/website/wikipediaUrl/summary, by place id) on the trip's places
    and the plan's visits, filling only what's still missing, so nothing the plan already shows changes. Returns how
    many places and days changed."""
    if not found:
        return 0

    def change(current: dict[str, Any], place_id: str) -> dict[str, Any]:
        values = found.get(place_id) or {}
        return {k: v for k, v in values.items() if k in DETAIL_FIELDS and v is not None and not current.get(k)}

    return _update_places(db, trip_id, found, change)


def _forecast_for_typical(current: Optional[dict[str, Any]], new: dict[str, Any]) -> bool:
    """Whether stored weather is a typical day (or a visit's typical hour) that a forecast now replaces."""
    return bool(current and current.get("isHistoricalAverage") and not new.get("isHistoricalAverage"))


def save_day_weather(db: FirestoreClient, trip_id: str, days: list[Day]) -> int:
    """Store weather a plan read filled in (Open-Meteo forecasts) on the trip's day documents, so the next read
    shows it without asking again. Only weather still missing is filled, or a typical day the forecast now reaches:
    a day's own and driving-day weather, and each visit's (matched by place, name and start time); nothing else on
    the day changes, and it's done in a transaction, so an itinerary edit saved at the same moment is never
    overwritten. Returns days changed."""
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
                                            and new.get("hourlyForecast"))
                            or _forecast_for_typical(current, new)):
                    stored[field] = new
                    touched = True
            weather_by_visit = {(a.place_id, a.name, a.start_time): dump(a.weather)
                                for a in filled.activities if a.weather is not None}
            for activity in stored.get("activities") or []:
                found = weather_by_visit.get((activity.get("placeId"), activity.get("name"), activity.get("startTime")))
                if found and (not activity.get("weather") or _forecast_for_typical(activity.get("weather"), found)):
                    activity["weather"] = found
                    touched = True
            if touched:
                changed.append((snap.reference, stored))
        for ref, day in changed:
            transaction.set(ref, day)
        return len(changed)

    return update_days(db.transaction())
