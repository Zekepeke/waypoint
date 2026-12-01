"""A traveler's Trip Wrapped, generated once and kept: the first time they open it, the page saves what it was made
from (the trip, its plan, photos, check-offs, reviews, journal and benchmark as they stood), and every later open
shows that same Wrapped instead of making it again.

  trips/{tripId}/wrapped/{uid}    snapshot (JSON text), generatedAt

Each member has their own (a Wrapped is told from where they stand: their reviews, "You" on the boards). The snapshot
is kept as JSON text, not as Firestore maps: it's only ever read back whole by the page, and Firestore can't hold
arrays inside arrays. Saved only once the trip has ended; a second save keeps the first. Deleted with the trip
(recursive_delete).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import TripNotFinished, WrappedSnapshotTooLarge
from app.repositories.trips import TRIPS
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services.trip_album import check_member

WRAPPED = "wrapped"
# Firestore's limit is 1 MiB a document; the rest is headroom.
MAX_SNAPSHOT_BYTES = 900_000


def _doc(db: FirestoreClient, trip_id: str, uid: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id).collection(WRAPPED).document(uid)


def _out(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    try:
        snapshot = json.loads(data.get("snapshot") or "")
    except (TypeError, ValueError):
        return None  # unreadable: treated as none, and made again
    if not isinstance(snapshot, dict):
        return None
    generated = data.get("generatedAt")
    return {
        "snapshot": snapshot,
        "generatedAt": generated.isoformat() if isinstance(generated, datetime) else str(generated or ""),
    }


def get_wrapped(db: FirestoreClient, trip: TripOut, caller: UserOut) -> Optional[dict[str, Any]]:
    """The caller's saved Wrapped for the trip, or None if it hasn't been made yet."""
    check_member(trip, caller)
    snap = _doc(db, trip.id, caller.uid).get()
    return _out(snap.to_dict() or {}) if snap.exists else None


def save_wrapped(db: FirestoreClient, trip: TripOut, caller: UserOut, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Keep the caller's Wrapped the first time it's made; if one is already kept, that one stays and is returned."""
    check_member(trip, caller)
    if trip.ended_at is None:
        raise TripNotFinished("Trip Wrapped is made once the trip has ended.")
    ref = _doc(db, trip.id, caller.uid)
    existing = ref.get()
    if existing.exists:
        kept = _out(existing.to_dict() or {})
        if kept is not None:
            return kept
    text = json.dumps(snapshot, separators=(",", ":"))
    if len(text.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise WrappedSnapshotTooLarge("This trip's Wrapped is too large to keep.")
    now = datetime.now(timezone.utc)
    ref.set({"snapshot": text, "generatedAt": now})
    return {"snapshot": snapshot, "generatedAt": now.isoformat()}
