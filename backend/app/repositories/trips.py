from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.schemas.trips import MustVisitPlace, PlaceItem, TripCreate, TripOut
from app.schemas.users import UserOut

TRIPS = "trips"
MEMBERS = "members"


def _build_destination_summary(payload: TripCreate) -> str:
    if payload.trip_type == "destination":
        return payload.primary_destination or "Destination Trip"
    return f"{payload.starting_city} → {payload.ending_city}"


def _must_visit_doc(place: MustVisitPlace, default_added_by: str) -> dict[str, Any]:
    doc = place.model_dump(by_alias=True, exclude_none=True)
    doc.setdefault("addedBy", default_added_by)
    return doc


def create_trip(
    db: FirestoreClient,
    *,
    caller: UserOut,
    payload: TripCreate,
) -> TripOut:
    now = datetime.now(timezone.utc)
    trip_ref = db.collection(TRIPS).document()
    trip_id = trip_ref.id

    destination_summary = _build_destination_summary(payload)

    trip_data: dict[str, Any] = {
        "id": trip_id,
        "name": payload.name,
        "tripType": payload.trip_type,
        "startDate": payload.start_date.isoformat(),
        "endDate": payload.end_date.isoformat(),
        "isRoundTrip": payload.is_round_trip,
        "roundTrip": payload.round_trip if payload.round_trip is not None else payload.is_round_trip,
        "visibility": payload.visibility,
        "isPublic": payload.is_public,
        "sharedUserIds": payload.shared_user_ids,
        "isSharedOnHomepage": payload.is_shared_on_homepage,
        "tripMembers": {
            caller.uid: {
                "userId": caller.uid,
                "username": caller.username,
                "email": caller.email,
                "photoUrl": caller.photo_url,
                "role": "owner",
                "joinedAt": now,
                "sharingLocation": False,
                "lastLatitude": None,
                "lastLongitude": None,
            },
            **{
                uid: {
                    "role": "viewer",
                    "joinedAt": now,
                    "sharingLocation": False,
                    "lastLatitude": None,
                    "lastLongitude": None,
                }
                for uid in payload.shared_user_ids
                if uid != caller.uid
            },
        },
        "destinationSummary": destination_summary,
        "stops": [s.model_dump(by_alias=True) for s in payload.stops],
        "primaryDestination": payload.primary_destination,
        "primaryDestinationPlaceId": payload.primary_destination_place_id,
        "additionalStops": payload.additional_stops,
        "additionalStopPlaceIds": payload.additional_stop_place_ids,
        "startingCity": payload.starting_city,
        "startingCityPlaceId": payload.starting_city_place_id,
        "endingCity": payload.ending_city,
        "endingCityPlaceId": payload.ending_city_place_id,
        "stopsAlongWay": payload.stops_along_way,
        "stopsAlongWayPlaceIds": payload.stops_along_way_place_ids,
        "verifiedStops": [s.model_dump(by_alias=True) for s in payload.verified_stops],
        "mustVisit": [_must_visit_doc(m, caller.uid) for m in payload.must_visit],
        "excludedLocations": [s.model_dump(by_alias=True) for s in (payload.excluded_locations or payload.preferences.excluded_locations)],
        "excludedStyles": payload.excluded_styles or payload.preferences.excluded_styles,
        "excludedAccommodations": payload.excluded_accommodations or payload.preferences.excluded_accommodations,
        "preferences": payload.preferences.model_dump(by_alias=True, exclude_none=True),
        "imageUrl": payload.image_url,
        "imageCredit": payload.image_credit,
        "imageCreditUrl": payload.image_credit_url,
        "createdAt": now,
        "updatedAt": now,
        "shareLink": None,
        "packingList": [],
    }

    if payload.flight_route:
        trip_data["flightRoute"] = payload.flight_route.model_dump(by_alias=True, mode="json")
    if payload.hotel_options:
        trip_data["hotelOptions"] = payload.hotel_options.model_dump(by_alias=True, mode="json")

    member_data: dict[str, Any] = {
        "userId": caller.uid,
        "username": caller.username,
        "role": "owner",
        "joinedAt": now,
        "sharingLocation": False,
        "lastLatitude": None,
        "lastLongitude": None,
    }

    # Batch write trip and initial owner membership
    batch = db.batch()
    batch.set(trip_ref, trip_data)
    batch.set(trip_ref.collection(MEMBERS).document(caller.uid), member_data)
    for uid in payload.shared_user_ids:
        if uid != caller.uid:
            batch.set(
                trip_ref.collection(MEMBERS).document(uid),
                {
                    "userId": uid,
                    "username": uid,
                    "role": "viewer",
                    "joinedAt": now,
                    "sharingLocation": False,
                    "lastLatitude": None,
                    "lastLongitude": None,
                },
            )
    batch.commit()

    return TripOut.model_validate(trip_data)


def get_trip(db: FirestoreClient, trip_id: str) -> Optional[TripOut]:
    snap = db.collection(TRIPS).document(trip_id).get()
    if not snap.exists:
        return None
    data = snap.to_dict() or {}
    return TripOut.model_validate({**data, "id": trip_id})


def list_user_trips(db: FirestoreClient, user_uid: str) -> list[TripOut]:
    trips: list[TripOut] = []
    seen_ids: set[str] = set()

    try:
        query_shared = db.collection(TRIPS).where("sharedUserIds", "array_contains", user_uid)
        for snap in query_shared.stream():
            if snap.id not in seen_ids:
                data = snap.to_dict() or {}
                seen_ids.add(snap.id)
                trips.append(TripOut.model_validate({**data, "id": snap.id}))
    except Exception:
        pass

    # Only fall back to legacy queries if no trips were found with sharedUserIds
    if not trips:
        try:
            query = db.collection(TRIPS).where(f"tripMembers.{user_uid}.role", ">=", "")
            for snap in query.stream():
                if snap.id not in seen_ids:
                    data = snap.to_dict() or {}
                    seen_ids.add(snap.id)
                    trips.append(TripOut.model_validate({**data, "id": snap.id}))
        except Exception:
            pass

        try:
            query_legacy = db.collection(TRIPS).where("memberUids", "array_contains", user_uid)
            for snap in query_legacy.stream():
                if snap.id not in seen_ids:
                    data = snap.to_dict() or {}
                    if "tripMembers" not in data:
                        data["tripMembers"] = {
                            user_uid: {
                                "role": "owner",
                                "joinedAt": data.get("createdAt", datetime.now(timezone.utc)),
                                "sharingLocation": False,
                                "lastLatitude": None,
                                "lastLongitude": None,
                            }
                        }
                    trips.append(TripOut.model_validate({**data, "id": snap.id}))
        except Exception:
            pass

    return trips


def set_must_visit(
    db: FirestoreClient, trip_id: str, places: list[MustVisitPlace], caller_uid: str, trip: Optional[TripOut] = None
) -> Optional[TripOut]:
    """Replace the trip's must-visit list. None if the trip doesn't exist."""
    now = datetime.now(timezone.utc)
    trip_ref = db.collection(TRIPS).document(trip_id)
    doc_places = [_must_visit_doc(m, caller_uid) for m in places]
    try:
        trip_ref.update({
            "mustVisit": doc_places,
            "updatedAt": now,
        })
    except Exception:
        return None
    if trip is not None and trip.id == trip_id:
        return trip.model_copy(update={"must_visit": places, "updated_at": now})
    return get_trip(db, trip_id)


def set_name(db: FirestoreClient, trip_id: str, name: str, trip: Optional[TripOut] = None) -> Optional[TripOut]:
    """Rename the trip. None if the trip doesn't exist."""
    now = datetime.now(timezone.utc)
    try:
        db.collection(TRIPS).document(trip_id).update({
            "name": name,
            "updatedAt": now,
        })
    except Exception:
        return None
    if trip is not None and trip.id == trip_id:
        return trip.model_copy(update={"name": name, "updated_at": now})
    return get_trip(db, trip_id)


def set_budget(db: FirestoreClient, trip_id: str, budget: float, trip: Optional[TripOut] = None) -> Optional[TripOut]:
    """Change the trip's budget (preferences.budget). None if the trip doesn't exist."""
    now = datetime.now(timezone.utc)
    try:
        db.collection(TRIPS).document(trip_id).update({
            "preferences.budget": budget,
            "updatedAt": now,
        })
    except Exception:
        return None
    if trip is not None and trip.id == trip_id:
        new_prefs = trip.preferences.model_copy(update={"budget": budget})
        return trip.model_copy(update={"preferences": new_prefs, "updated_at": now})
    return get_trip(db, trip_id)


def set_preferences(
    db: FirestoreClient, trip_id: str, changes: dict[str, Any], trip: Optional[TripOut] = None
) -> Optional[TripOut]:
    """Change some of the trip's preferences, keyed by their stored names ("pace", "detourKm"...). None if the
    trip doesn't exist."""
    now = datetime.now(timezone.utc)
    update_data: dict[str, Any] = {
        **{f"preferences.{key}": value for key, value in changes.items()},
        "updatedAt": now,
    }
    if "excludedLocations" in changes:
        update_data["excludedLocations"] = changes["excludedLocations"]
    if "excludedStyles" in changes:
        update_data["excludedStyles"] = changes["excludedStyles"]
    try:
        db.collection(TRIPS).document(trip_id).update(update_data)
    except Exception:
        return None
    if trip is not None and trip.id == trip_id:
        prefs_data = trip.preferences.model_dump(by_alias=True)
        prefs_data.update(changes)
        new_prefs = TripPreferencesOut.model_validate(prefs_data)
        trip_updates: dict[str, Any] = {"preferences": new_prefs, "updated_at": now}
        if "excludedLocations" in changes:
            trip_updates["excluded_locations"] = [PlaceItem.model_validate(p) for p in changes["excludedLocations"]]
        if "excludedStyles" in changes:
            trip_updates["excluded_styles"] = changes["excludedStyles"]
        return trip.model_copy(update=trip_updates)
    return get_trip(db, trip_id)


def set_excluded_locations(
    db: FirestoreClient, trip_id: str, places: list[PlaceItem], trip: Optional[TripOut] = None
) -> Optional[TripOut]:
    """Replace the trip's excluded locations list. None if the trip doesn't exist."""
    now = datetime.now(timezone.utc)
    docs = [p.model_dump(by_alias=True) for p in places]
    try:
        db.collection(TRIPS).document(trip_id).update({
            "excludedLocations": docs,
            "preferences.excludedLocations": docs,
            "updatedAt": now,
        })
    except Exception:
        return None
    if trip is not None and trip.id == trip_id:
        new_prefs = trip.preferences.model_copy(update={"excluded_locations": places})
        return trip.model_copy(update={"excluded_locations": places, "preferences": new_prefs, "updated_at": now})
    return get_trip(db, trip_id)


def set_dates(
    db: FirestoreClient, trip_id: str, start_date: Any, end_date: Any, trip: Optional[TripOut] = None
) -> Optional[TripOut]:
    """Change the trip's start and end dates (startDate, endDate). None if the trip doesn't exist."""
    now = datetime.now(timezone.utc)
    start_iso = start_date.isoformat() if hasattr(start_date, "isoformat") else str(start_date)
    end_iso = end_date.isoformat() if hasattr(end_date, "isoformat") else str(end_date)
    try:
        db.collection(TRIPS).document(trip_id).update({
            "startDate": start_iso,
            "endDate": end_iso,
            "updatedAt": now,
        })
    except Exception:
        return None
    if trip is not None and trip.id == trip_id:
        parsed_start = date.fromisoformat(start_iso) if isinstance(start_date, str) else start_date
        parsed_end = date.fromisoformat(end_iso) if isinstance(end_date, str) else end_date
        return trip.model_copy(update={"start_date": parsed_start, "end_date": parsed_end, "updated_at": now})
    return get_trip(db, trip_id)


def delete_trip(db: FirestoreClient, trip_id: str) -> None:
    """Delete the trip and every subcollection under it (members, recommendations, days, generation).

    Firestore does not cascade, and recursive_delete batches the writes itself. Deleting a missing
    trip is a no-op, so this is safe to retry."""
    db.recursive_delete(db.collection(TRIPS).document(trip_id))


def add_trip_member(
    db: FirestoreClient,
    trip_id: str,
    user: UserOut,
    role: str = "editor",
) -> Optional[TripOut]:
    now = datetime.now(timezone.utc)
    trip_ref = db.collection(TRIPS).document(trip_id)
    member_data = {
        "userId": user.uid,
        "username": user.username,
        "email": user.email,
        "photoUrl": user.photo_url,
        "role": role,
        "joinedAt": now,
        "sharingLocation": False,
        "lastLatitude": None,
        "lastLongitude": None,
    }
    batch = db.batch()
    batch.update(
        trip_ref,
        {
            f"tripMembers.{user.uid}": member_data,
            "sharedUserIds": firestore.ArrayUnion([user.uid]),
            "updatedAt": now,
        },
    )
    batch.set(trip_ref.collection(MEMBERS).document(user.uid), member_data)
    batch.commit()
    return get_trip(db, trip_id)


def remove_trip_member(
    db: FirestoreClient,
    trip_id: str,
    user_uid: str,
) -> Optional[TripOut]:
    now = datetime.now(timezone.utc)
    trip_ref = db.collection(TRIPS).document(trip_id)
    batch = db.batch()
    batch.update(
        trip_ref,
        {
            f"tripMembers.{user_uid}": firestore.DELETE_FIELD,
            "sharedUserIds": firestore.ArrayRemove([user_uid]),
            "updatedAt": now,
        },
    )
    batch.delete(trip_ref.collection(MEMBERS).document(user_uid))
    batch.commit()
    return get_trip(db, trip_id)


# The trip's driving route as last drawn, so opening the trip again doesn't route it again. Stored with the plan's
# generation data (deleted with the trip) under the stops it was routed through.
GENERATION = "generation"
ROUTE = "route"
MAX_STORED_ROUTE_BYTES = 900_000  # Firestore caps a document at 1 MiB


def load_saved_route(db: FirestoreClient, trip_id: str) -> Optional[dict[str, Any]]:
    """{"stopsKey": ..., "route": {...}} or None."""
    snap = db.collection(TRIPS).document(trip_id).collection(GENERATION).document(ROUTE).get()
    data = snap.to_dict() if snap.exists else None
    return data if isinstance(data, dict) else None


def save_route(db: FirestoreClient, trip_id: str, stops_key: str, route: dict[str, Any], size_bytes: int) -> None:
    """Keep the route for next time (skipped for one too big for a document)."""
    if size_bytes > MAX_STORED_ROUTE_BYTES:
        return
    db.collection(TRIPS).document(trip_id).collection(GENERATION).document(ROUTE).set(
        {"stopsKey": stops_key, "route": route, "savedAt": datetime.now(timezone.utc)})
