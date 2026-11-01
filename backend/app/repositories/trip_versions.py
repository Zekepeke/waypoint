"""Optimistic concurrency for a trip (Story 12).

The trip doc carries version (an int, 0 for a trip that never had one), updatedAt and updatedBy. Every edit to the
trip or its plan goes through mutate_trip: in one Firestore transaction it reads the trip, refuses the edit if the
trip is no longer at the version the editor saw (TripConflict, 409), applies the edit, and bumps the version on the
trip and on trips/{id}/live/state. Clients may read live/state (see firestore.rules) to learn that the trip changed
without being able to read the trip doc itself.

What does NOT bump: location sharing, and the background fills of weather, photos and place details. They don't
change what an editor decided, so they must not cause conflicts.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import TripConflict, TripNotFound

TRIPS = "trips"
LIVE = "live"
STATE = "state"

# apply(transaction, trip_ref, trip_data) -> fields to set on the trip doc. It may read more documents through the
# transaction first, and queue more writes on it. A contended transaction is retried, so it must be repeatable.
Apply = Callable[[firestore.Transaction, firestore.DocumentReference, dict[str, Any]], dict[str, Any]]

_ATTEMPTS = 5


def stored_version(data: dict[str, Any]) -> int:
    return int(data.get("version") or 0)


def live_state_ref(trip_ref: firestore.DocumentReference) -> firestore.DocumentReference:
    return trip_ref.collection(LIVE).document(STATE)


def live_state(version: int, now: datetime, updated_by: Optional[str]) -> dict[str, Any]:
    return {"version": version, "updatedAt": now, "updatedBy": updated_by}


def check_version(current: int, expected: Optional[int]) -> None:
    """Raise TripConflict unless the trip is at the version the editor saw (None skips the check)."""
    if expected is not None and current != expected:
        raise TripConflict(current)


def queue_bump(
    transaction: firestore.Transaction,
    trip_ref: firestore.DocumentReference,
    data: dict[str, Any],
    updated_by: Optional[str],
    fields: Optional[dict[str, Any]] = None,
) -> int:
    """Queue, on a transaction that has already read the trip (`data`), the version bump on the trip and its
    live/state, along with any other `fields` for the trip doc. For transactions that do their own reads, like
    accepting an invite or leaving a trip; mutate_trip is this plus the version check. Returns the new version."""
    now = datetime.now(timezone.utc)
    version = stored_version(data) + 1
    transaction.update(trip_ref, {**(fields or {}), "version": version, "updatedAt": now, "updatedBy": updated_by})
    transaction.set(live_state_ref(trip_ref), live_state(version, now, updated_by))
    return version


@firestore.transactional
def _mutate(
    transaction: firestore.Transaction,
    trip_ref: firestore.DocumentReference,
    expected_version: Optional[int],
    updated_by: Optional[str],
    apply: Apply,
) -> int:
    snap = trip_ref.get(transaction=transaction)
    if not snap.exists:
        raise TripNotFound()
    data = snap.to_dict() or {}
    current = stored_version(data)
    check_version(current, expected_version)

    fields = apply(transaction, trip_ref, data)

    return queue_bump(transaction, trip_ref, data, updated_by, fields)


def mutate_trip(
    db: FirestoreClient,
    trip_id: str,
    expected_version: Optional[int],
    updated_by: Optional[str],
    apply: Apply,
) -> int:
    """Apply an edit to the trip if it is still at expected_version, and return the new version. Raises
    TripNotFound, or TripConflict carrying the version the trip is at now. expected_version None skips the
    comparison but still bumps (for changes that must always go through, like removing a member)."""
    return _mutate(
        db.transaction(max_attempts=_ATTEMPTS), db.collection(TRIPS).document(trip_id),
        expected_version, updated_by, apply,
    )


def bump_version(db: FirestoreClient, trip_id: str, updated_by: Optional[str]) -> int:
    """Bump the version without changing anything else: for a plan that was just generated and saved."""
    return mutate_trip(db, trip_id, None, updated_by, lambda transaction, trip_ref, data: {})
