"""Copying a trip into the caller's own trips (POST /trips/{tripId}/copy): a premade or community trip, or any trip
they can see, as a new private trip they own and can change.

The copy keeps where the trip goes and how it was planned (its stops, must-visits, styles, pace, budget, photo and
description), on the dates the traveler picks, with flight and hotel suggestions on or off as they choose, and for a
destination trip the departure city they pick (or the original's). It's never shorter than the original (the plan's
days wouldn't fit). On a trip of the same length and departure its plan is copied as well, every date moved to the new
ones, so it opens with the same itinerary. A longer trip, or one leaving from somewhere else, gets a new plan made for
it (the page generates it): the original's search comes along either way (dates and departure aren't part of it, see
search/fingerprint.py), so that plan is made from the same places without searching again.

Left behind: the original's members, invites, votes, chat, personal plans and live state; its chosen flights and
hotels (for other dates); its listing in Browse Trips. The copy is private until its new owner shares it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import TripNotFound, TripTooShort
from app.repositories import trip_versions as versions
from app.repositories.member_records import MEMBERS
from app.repositories.trips import TRIPS
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import shared_view, trip_photos

# Subcollections of a trip that hold its plan, copied as they are (dates moved): the days (one per date, named by
# it), the search pool's chunks and photo overlay, and the latest generation and stored route.
_PLAN_COLLECTIONS = ("days", "pool", "generation")
_SEARCH_COLLECTIONS = ("pool", "generation")  # what a copy that's planned again still takes
# What the copy doesn't take from the original: who's on it, how it's shared, what was chosen for its dates, and
# its last edit (the copy's version history starts with the copy; the original's history isn't copied).
_LEFT_BEHIND = (
    "flightRoute", "hotelOptions", "stayHotels", "sideTripFlights", "shareLink", "detailsHidden", "lastEdit",
)
_BATCH = 400


def copy_name(name: str) -> str:
    return name if name.endswith("(copy)") else f"{name} (copy)"


def _owner(caller: UserOut, now: datetime) -> dict[str, Any]:
    return {
        "userId": caller.uid,
        "username": caller.username,
        "email": caller.email,
        "photoUrl": caller.photo_url,
        "role": "owner",
        "joinedAt": now,
        "sharingLocation": False,
        "lastLatitude": None,
        "lastLongitude": None,
    }


def _write(db: FirestoreClient, ops: list[tuple[Any, dict[str, Any]]]) -> None:
    for start in range(0, len(ops), _BATCH):
        batch = db.batch()
        for ref, data in ops[start:start + _BATCH]:
            batch.set(ref, data)
        batch.commit()


def copy_trip(
    db: FirestoreClient,
    caller: UserOut,
    source: TripOut,
    *,
    start_date: date,
    end_date: date,
    suggest_hotels: bool,
    suggest_transport: bool,
    starting_city: Optional[str] = None,
    starting_city_place_id: Optional[str] = None,
) -> tuple[TripOut, bool]:
    """The new trip, and whether its plan was copied (False: the page makes one for it). TripTooShort when the dates
    are fewer days than the original's. starting_city (with its place id): a destination trip's new departure city."""
    days = (end_date - start_date).days + 1
    source_days = (source.end_date - source.start_date).days + 1
    if days < source_days:
        raise TripTooShort(f"This trip needs at least {source_days} days, as many as the trip it copies.")

    # A new departure only for a destination trip (a road trip starts at its first stop), and only when it differs.
    new_departure = (source.trip_type == "destination" and starting_city_place_id is not None
                     and starting_city_place_id != source.starting_city_place_id)
    source_ref = db.collection(TRIPS).document(source.id)
    snap = source_ref.get()
    if not snap.exists:
        raise TripNotFound()
    original: dict[str, Any] = snap.to_dict() or {}
    now = datetime.now(timezone.utc)
    new_ref = db.collection(TRIPS).document()
    delta = source.start_date - start_date  # shift_dates moves back by delta: original date -> copy's date

    data = {k: v for k, v in original.items() if k not in _LEFT_BEHIND}
    preferences = dict(original.get("preferences") or {})
    preferences.update({"suggestHotels": suggest_hotels, "suggestTransport": suggest_transport})
    data.update({
        "id": new_ref.id,
        "name": copy_name(source.name),
        "startDate": start_date.isoformat(),
        "endDate": end_date.isoformat(),
        "visibility": "private",
        "isPublic": False,
        "isSharedOnHomepage": False,
        "sharedUserIds": [],
        "memberIds": [caller.uid],
        "tripMembers": {caller.uid: _owner(caller, now)},
        "preferences": preferences,
        # Must-visits are the new owner's now (who added each one is shown on the trip).
        "mustVisit": [{**m, "id": uuid.uuid4().hex, "addedBy": caller.uid, "addedByUsername": caller.username,
                       "addedAt": now} for m in original.get("mustVisit") or []],
        "copiedFrom": source.id,
        **({"startingCity": starting_city, "startingCityPlaceId": starting_city_place_id}
           if new_departure else {}),
        "createdAt": now,
        "updatedAt": now,
        "version": 0,
        "updatedBy": caller.uid,
    })

    ops: list[tuple[Any, dict[str, Any]]] = []
    cover = trip_photos.load_photo(db, source.id)
    if cover is not None:  # the original's own photo: the copy gets its own, so it stays if the original goes
        photo_doc = source_ref.collection(trip_photos.MEDIA).document(trip_photos.COVER).get().to_dict() or {}
        ops.append((new_ref.collection(trip_photos.MEDIA).document(trip_photos.COVER), {**photo_doc, "updatedAt": now}))
        if isinstance(data.get("imageUrl"), str):
            data["imageUrl"] = data["imageUrl"].replace(f"/trips/{source.id}/photo", f"/trips/{new_ref.id}/photo")

    planned = source_ref.collection("generation").document("latest").get().exists
    plan_copied = planned and days == source_days and not new_departure
    if planned:
        for name in _PLAN_COLLECTIONS if plan_copied else _SEARCH_COLLECTIONS:
            for doc in source_ref.collection(name).stream():
                moved = shared_view.shift_dates(doc.to_dict() or {}, delta)
                # A day is stored under its date: it moves with it.
                doc_id = shared_view.shift_dates(doc.id, delta) if name == "days" else doc.id
                ops.append((new_ref.collection(name).document(doc_id), moved))
    if not plan_copied:
        data.pop("derivedStyles", None)  # worked out again from the new plan

    # The trip first, then everything under it, then its owner and live state.
    _write(db, [(new_ref, data)])
    _write(db, ops)
    _write(db, [
        (new_ref.collection(MEMBERS).document(caller.uid), {k: v for k, v in _owner(caller, now).items()
                                                             if k not in ("email", "photoUrl")}),
        (versions.live_state_ref(new_ref), versions.live_state(0, now, caller.uid)),
    ])
    return TripOut.model_validate(data), plan_copied

