"""A trip's shared journal, alongside its photo album, for the people on it: short entries about the trip, each
tagged with the day it's about and, if they like, the place.

  trips/{tripId}/journal/{entryId}    text, day, location {name, placeId, lat, lng}, createdBy, createdByUsername,
                                      createdAt

Written once the trip's planning is finished (it's for the trip itself, and after it), like the album's photos. Only
the trip's members see or write entries; whoever wrote one, or the trip's owner, can remove it. Deleted with the trip
(recursive_delete).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import JournalEntryNotFound, JournalEntryNotYours, TripNotFinished
from app.repositories.trips import TRIPS
from app.schemas.trips import AlbumLocation, JournalEntryOut, TripOut
from app.schemas.users import UserOut
from app.services.trip_album import check_member

JOURNAL = "journal"
MAX_TEXT = 2000


def _journal(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id).collection(JOURNAL)


def list_entries(db: FirestoreClient, trip_id: str, caller_uid: Optional[str] = None) -> list[JournalEntryOut]:
    """Every shared entry and the caller's own personal entries, by day (undated last), then oldest first."""
    raw_entries = [JournalEntryOut.model_validate({**(s.to_dict() or {}), "id": s.id}) for s in _journal(db, trip_id).stream()]
    if caller_uid is not None:
        entries = [e for e in raw_entries if e.is_shared or e.created_by == caller_uid]
    else:
        entries = [e for e in raw_entries if e.is_shared]
    return sorted(entries, key=lambda e: (e.day or 10_000, e.created_at))


def add_entry(db: FirestoreClient, trip: TripOut, caller: UserOut, text: str, day: Optional[int],
              location: Optional[AlbumLocation], is_shared: bool = True) -> JournalEntryOut:
    check_member(trip, caller)
    if trip.finished_at is None:
        raise TripNotFinished("The journal opens once the trip's plan is finished.")
    days = (trip.end_date - trip.start_date).days + 1
    entry_id = uuid.uuid4().hex
    doc = {
        "text": text.strip()[:MAX_TEXT],
        "day": day if day is not None and 1 <= day <= days else None,
        "location": location.model_dump(by_alias=True) if location else None,
        "isShared": bool(is_shared),
        "createdBy": caller.uid,
        "createdByUsername": caller.username,
        "createdAt": datetime.now(timezone.utc),
    }
    _journal(db, trip.id).document(entry_id).set(doc)
    return JournalEntryOut.model_validate({**doc, "id": entry_id})


def remove_entry(db: FirestoreClient, trip: TripOut, caller: UserOut, entry_id: str) -> None:
    """Take an entry out: whoever wrote it, or the trip's owner (for shared entries)."""
    check_member(trip, caller)
    ref = _journal(db, trip.id).document(entry_id)
    snap = ref.get()
    if not snap.exists:
        raise JournalEntryNotFound()
    data = snap.to_dict() or {}
    is_shared = data.get("isShared", True)
    created_by = data.get("createdBy")
    if not is_shared and created_by != caller.uid:
        raise JournalEntryNotFound()
    if created_by != caller.uid and trip.trip_members[caller.uid].role != "owner":
        raise JournalEntryNotYours()
    ref.delete()
