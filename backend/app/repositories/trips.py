from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Any, Callable, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter
from google.cloud.firestore_v1.field_path import FieldPath

from app.repositories import suggestion_votes as votes_repo
from app.repositories import trip_versions as versions
from app.repositories.member_records import MEMBERS, write_member_removed
from app.schemas.trips import MustVisitPlace, PlaceItem, TripCreate, TripOut
from app.schemas.users import UserOut
from app.services import must_visit_rules as rules

logger = logging.getLogger(__name__)

TRIPS = "trips"


def _build_destination_summary(payload: TripCreate) -> str:
    if payload.trip_type == "destination":
        return payload.primary_destination or "Destination Trip"
    return f"{payload.starting_city} → {payload.ending_city}"


def must_visit_doc(place: MustVisitPlace, caller: UserOut, now: datetime) -> dict[str, Any]:
    """A must-visit place as stored: who added it is always the caller, whatever the request said."""
    doc = place.model_dump(by_alias=True, exclude_none=True)
    doc.update({"id": uuid.uuid4().hex, "addedBy": caller.uid, "addedByUsername": caller.username, "addedAt": now})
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
        # Only the creator is a member; payload.shared_user_ids become invites (services/trips.py create_trip).
        "sharedUserIds": [],
        "memberIds": [caller.uid],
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
        "mustVisit": [must_visit_doc(m, caller, now) for m in payload.must_visit],
        "excludedLocations": [s.model_dump(by_alias=True) for s in (payload.excluded_locations or payload.preferences.excluded_locations)],
        "excludedStyles": payload.excluded_styles or payload.preferences.excluded_styles,
        "excludedAccommodations": payload.excluded_accommodations or payload.preferences.excluded_accommodations,
        "preferences": payload.preferences.model_dump(by_alias=True, exclude_none=True),
        "imageUrl": payload.image_url,
        "imageCredit": payload.image_credit,
        "imageCreditUrl": payload.image_credit_url,
        "createdAt": now,
        "updatedAt": now,
        "version": 0,
        "updatedBy": caller.uid,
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
    batch.set(versions.live_state_ref(trip_ref), versions.live_state(0, now, caller.uid))
    batch.commit()

    return TripOut.model_validate(trip_data)


def get_trip(db: FirestoreClient, trip_id: str) -> Optional[TripOut]:
    snap = db.collection(TRIPS).document(trip_id).get()
    if not snap.exists:
        return None
    data = snap.to_dict() or {}
    return TripOut.model_validate({**data, "id": trip_id})


# What a list of trips needs from each (a card on Browse Trips, the homepage or My Trips, and what suggestions rank by):
# a trip document also holds its stored flight and hotel options, often hundreds of KB, which a list never shows.
# Lists read only these fields (Firestore's select); opening a trip reads it whole.
LIST_FIELDS = (
    "name", "tripType", "startDate", "endDate", "isRoundTrip", "roundTrip", "visibility", "isPublic", "sharedUserIds",
    "isSharedOnHomepage", "destinationSummary", "description", "primaryDestination", "primaryDestinationPlaceId",
    "additionalStops", "startingCity", "startingCityPlaceId", "endingCity", "stops", "preferences", "tripMembers",
    "memberIds", "memberUids", "createdAt", "updatedAt", "version", "updatedBy", "imageUrl", "imageCredit",
    "imageCreditUrl", "derivedStyles", "mapPoints", "ratingSum", "ratingCount", "dailyCostUsd", "costUsd",
    "finishedAt", "endedAt", "publishedAs",
)


# My Trips' four queries are independent network round trips to Firestore; run side by side they take as long as the
# slowest one instead of all four added up. Shared by every request (the client is thread-safe).
_MY_TRIPS_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="my-trips")


def _run_query(build_query: Callable[[], Any]) -> list[Any] | Exception:
    """The query's documents, or the exception that stopped it (building it can raise too), for the caller to log."""
    try:
        return list(build_query().stream())
    except Exception as exc:  # reported by list_user_trips, which skips that source
        return exc


def list_user_trips(db: FirestoreClient, user_uid: str) -> list[TripOut]:
    """Every trip the user belongs to: the memberIds query, then the legacy ways a trip recorded its members, for
    trips the backfill hasn't reached. A failing query is logged and skipped, so one broken source doesn't hide the
    trips the others found. Drop the legacy queries once every trip has memberIds.

    The queries run concurrently; their results are merged in the order listed, so a trip found by several keeps the
    first query's reading, as when they ran one after another."""
    trips: list[TripOut] = []
    seen_ids: set[str] = set()

    def collect(label: str, result: list[Any] | Exception, legacy_owner: bool = False) -> None:
        if isinstance(result, Exception):
            logger.warning("My Trips: the %s query failed for uid=%s: %r", label, user_uid, result)
            return
        for snap in result:
            if snap.id in seen_ids:
                continue
            try:
                data = snap.to_dict() or {}
                if legacy_owner and "tripMembers" not in data:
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
                seen_ids.add(snap.id)
            except Exception as exc:  # one malformed trip must not hide the rest
                logger.warning("My Trips: skipped trip %s (%s query, uid=%s): %r", snap.id, label, user_uid, exc)

    trips_col = db.collection(TRIPS)
    sources: list[tuple[str, Callable[[], Any], bool]] = [
        ("memberIds", lambda: trips_col.where(
            filter=FieldFilter("memberIds", "array_contains", user_uid)).select(LIST_FIELDS), False),
        ("tripMembers", lambda: trips_col.where(
            filter=FieldFilter(FieldPath("tripMembers", user_uid, "role").to_api_repr(), ">=", "")).select(LIST_FIELDS),
         False),
        ("sharedUserIds", lambda: trips_col.where(
            filter=FieldFilter("sharedUserIds", "array_contains", user_uid)).select(LIST_FIELDS), False),
        ("memberUids", lambda: trips_col.where(
            filter=FieldFilter("memberUids", "array_contains", user_uid)).select(LIST_FIELDS), True),
    ]
    futures = [_MY_TRIPS_POOL.submit(_run_query, build) for _, build, _ in sources]
    for (label, _, legacy_owner), future in zip(sources, futures):
        collect(label, future.result(), legacy_owner)
    return trips


def _edit(
    db: FirestoreClient, trip_id: str, expected_version: Optional[int], updated_by: str, fields: dict[str, Any]
) -> Optional[TripOut]:
    """Set `fields` on the trip if it is still at expected_version (TripConflict if not), bump its version, and
    return the trip as it is now."""
    versions.mutate_trip(db, trip_id, expected_version, updated_by, lambda transaction, trip_ref, data: fields)
    return get_trip(db, trip_id)


def set_must_visit(
    db: FirestoreClient, trip_id: str, wanted_place_ids: list[str], new_docs: dict[str, dict[str, Any]],
    caller_uid: str, expected_version: Optional[int], max_places: int,
) -> Optional[TripOut]:
    """Replace the trip's must-visit list with these places, in this order, under the ownership rules
    (must_visit_rules.replace_list): the list is read and written in one transaction. Group picks it drops are vetoed
    (only the owner can drop them), and places it adds by hand lose any veto."""

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        before = list(data.get("mustVisit") or [])
        votes = votes_repo.read_in(transaction, trip_ref)
        stored = rules.replace_list(before, wanted_place_ids, new_docs, rules.members_map(data), caller_uid, max_places)
        wanted = set(wanted_place_ids)
        dropped = {rules.entry_place_id(e) for e in before if rules.is_group_pick(e) and rules.entry_place_id(e) not in wanted}
        votes_repo.queue_veto_changes(transaction, trip_ref, votes, veto=dropped, lift=set(new_docs))
        return {"mustVisit": stored}

    versions.mutate_trip(db, trip_id, expected_version, caller_uid, apply)
    return get_trip(db, trip_id)


def add_must_visit(
    db: FirestoreClient, trip_id: str, doc: dict[str, Any], caller_uid: str, max_places: int
) -> Optional[TripOut]:
    """Append one must-visit place (MustVisitExists / MustVisitTooMany from the list as it is now). Adding is
    independent of the rest of the trip, so it takes no expectedVersion, but it still bumps the version. A place
    added by hand loses any veto on it."""

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        votes = votes_repo.read_in(transaction, trip_ref)
        entries = rules.add_entry(list(data.get("mustVisit") or []), doc, rules.members_map(data), max_places)
        if not rules.is_group_pick(doc):
            votes_repo.queue_veto_changes(transaction, trip_ref, votes, veto=set(), lift={rules.entry_place_id(doc)})
        return {"mustVisit": entries}

    versions.mutate_trip(db, trip_id, None, caller_uid, apply)
    return get_trip(db, trip_id)


def remove_must_visit(db: FirestoreClient, trip_id: str, ref: str, caller_uid: str) -> Optional[TripOut]:
    """Remove must-visit place `ref`, if the caller may (must_visit_rules.can_remove; NotYourMustVisit otherwise). A
    group pick (only the owner can) is vetoed: votes don't add it again. Like adding, it takes no expectedVersion and
    bumps the version."""

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        before = list(data.get("mustVisit") or [])
        votes = votes_repo.read_in(transaction, trip_ref)
        entries = rules.remove_entry(before, ref, rules.members_map(data), caller_uid)
        found = rules.find_entry(before, ref)
        if found is not None and rules.is_group_pick(found) and len(entries) < len(before):
            votes_repo.queue_veto_changes(transaction, trip_ref, votes, veto={rules.entry_place_id(found)}, lift=set())
        return {"mustVisit": entries}

    versions.mutate_trip(db, trip_id, None, caller_uid, apply)
    return get_trip(db, trip_id)


def remove_group_pick(db: FirestoreClient, trip_id: str, place_id: str, updated_by: str) -> Optional[TripOut]:
    """Take a place the group voted on off the list because its votes dropped below a majority (Story 41). Not a
    veto: a majority can vote it back. Only an entry the group voted on goes (the same place added by hand stays)."""

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        before = list(data.get("mustVisit") or [])
        kept = [e for e in before if not (rules.is_group_pick(e) and rules.entry_place_id(e) == place_id)]
        return {"mustVisit": kept} if len(kept) < len(before) else {}

    versions.mutate_trip(db, trip_id, None, updated_by, apply)
    return get_trip(db, trip_id)


def set_name(db: FirestoreClient, trip_id: str, name: str, expected_version: Optional[int], updated_by: str) -> Optional[TripOut]:
    """Rename the trip."""
    return _edit(db, trip_id, expected_version, updated_by, {"name": name})


def _index_changed(db: FirestoreClient, trip_id: str) -> None:
    from app.services import browse_index

    browse_index.trip_changed(db, trip_id)


def set_public(
    db: FirestoreClient, trip_id: str, is_public: bool, is_listed: Optional[bool] = None,
) -> Optional[TripOut]:
    """Make the trip viewable by anyone with its link, or private again (which also unlists it), and list or unlist
    it in Browse Trips when `is_listed` is given. None if the trip doesn't exist."""
    update_data: dict[str, Any] = {
        "isPublic": is_public,
        "visibility": "public" if is_public else "private",
        "updatedAt": datetime.now(timezone.utc),
    }
    if not is_public:
        update_data["isSharedOnHomepage"] = False
    elif is_listed is not None:
        update_data["isSharedOnHomepage"] = is_listed
    db.collection(TRIPS).document(trip_id).update(update_data)
    _index_changed(db, trip_id)  # its Browse Trips card and preview, in the background
    return get_trip(db, trip_id)


def set_image(db: FirestoreClient, trip_id: str, image_url: str) -> Optional[TripOut]:
    """Point the trip at a photo of its own (one the traveler chose: no credit line). None if the trip doesn't exist."""
    db.collection(TRIPS).document(trip_id).update({
        "imageUrl": image_url,
        "imageCredit": None,
        "imageCreditUrl": None,
        "updatedAt": datetime.now(timezone.utc),
    })
    _index_changed(db, trip_id)  # its Browse Trips card and preview, in the background
    return get_trip(db, trip_id)


def set_description(db: FirestoreClient, trip_id: str, description: Optional[str]) -> Optional[TripOut]:
    """Set (or, with None, clear) the trip's description. None if the trip doesn't exist."""
    db.collection(TRIPS).document(trip_id).update({
        "description": description,
        "updatedAt": datetime.now(timezone.utc),
    })
    _index_changed(db, trip_id)  # its Browse Trips card and preview, in the background
    return get_trip(db, trip_id)


def list_browse_trips(db: FirestoreClient, limit: int) -> list[TripOut]:
    """Public trips their owners listed in Browse Trips, most recently updated first. The newest `limit` are read, so
    the cost is `limit` documents however many trips are listed. Needs the composite index in
    firestore.indexes.json (isPublic, isSharedOnHomepage, updatedAt)."""
    query = (
        db.collection(TRIPS)
        .where(filter=FieldFilter("isPublic", "==", True))
        .where(filter=FieldFilter("isSharedOnHomepage", "==", True))
        .order_by("updatedAt", direction=firestore.Query.DESCENDING)
        .limit(limit)
        .select(LIST_FIELDS)
    )
    trips = [TripOut.model_validate({**(snap.to_dict() or {}), "id": snap.id}) for snap in query.stream()]
    return [t for t in trips if not t.published_as]  # published as a copy: the copy is listed in its place


def list_browse_trips_after(db: FirestoreClient, after: Optional[datetime], limit: int) -> list[TripOut]:
    """The next `limit` listed trips, newest first, updated before `after` (None: from the newest). Browse Trips reads
    them a batch at a time as the traveler pages through (services/browse.py). Same index as list_browse_trips."""
    query = (
        db.collection(TRIPS)
        .where(filter=FieldFilter("isPublic", "==", True))
        .where(filter=FieldFilter("isSharedOnHomepage", "==", True))
        .order_by("updatedAt", direction=firestore.Query.DESCENDING)
    )
    if after is not None:
        query = query.start_after({"updatedAt": after})
    query = query.limit(limit).select(LIST_FIELDS)
    return [TripOut.model_validate({**(snap.to_dict() or {}), "id": snap.id}) for snap in query.stream()]


def set_budget(
    db: FirestoreClient, trip_id: str, budget: float, expected_version: Optional[int], updated_by: str
) -> Optional[TripOut]:
    """Change the trip's budget (preferences.budget)."""
    return _edit(db, trip_id, expected_version, updated_by, {"preferences.budget": budget})


def set_preferences(
    db: FirestoreClient, trip_id: str, changes: dict[str, Any], expected_version: Optional[int], updated_by: str
) -> Optional[TripOut]:
    """Change some of the trip's preferences, keyed by their stored names ("pace", "detourKm"...)."""
    fields: dict[str, Any] = {f"preferences.{key}": value for key, value in changes.items()}
    if "excludedLocations" in changes:
        fields["excludedLocations"] = changes["excludedLocations"]
    if "excludedStyles" in changes:
        fields["excludedStyles"] = changes["excludedStyles"]
    return _edit(db, trip_id, expected_version, updated_by, fields)


def set_excluded_locations(
    db: FirestoreClient, trip_id: str, places: list[PlaceItem], expected_version: Optional[int], updated_by: str
) -> Optional[TripOut]:
    """Replace the trip's excluded locations list."""
    docs = [p.model_dump(by_alias=True) for p in places]
    return _edit(db, trip_id, expected_version, updated_by,
                 {"excludedLocations": docs, "preferences.excludedLocations": docs})


def set_stops(
    db: FirestoreClient, trip_id: str, stops: list[PlaceItem], expected_version: Optional[int], updated_by: str
) -> Optional[TripOut]:
    """Replace a road trip's stops (start to end), keeping the along-the-way fields the trip form reads in step."""
    middle = stops[1:-1]
    return _edit(db, trip_id, expected_version, updated_by, {
        "stops": [s.model_dump(by_alias=True) for s in stops],
        "stopsAlongWay": [s.name for s in middle],
        "stopsAlongWayPlaceIds": [s.place_id for s in middle],
    })


def set_fields(
    db: FirestoreClient, trip_id: str, fields: dict[str, Any], expected_version: Optional[int], updated_by: str
) -> Optional[TripOut]:
    """Set these trip fields together (as one edit, with the version check), e.g. a stop added with the form's
    fields that list it."""
    return _edit(db, trip_id, expected_version, updated_by, fields)


def set_dates(
    db: FirestoreClient, trip_id: str, start_date: Any, end_date: Any, expected_version: Optional[int], updated_by: str
) -> Optional[TripOut]:
    """Change the trip's start and end dates (startDate, endDate). Pinned items now outside them are flagged, and
    those back inside unflagged, in the same write; none is ever removed (the traveler decides)."""
    from app.services.pinned_items import flagged_for_dates

    start_iso = start_date.isoformat() if hasattr(start_date, "isoformat") else str(start_date)
    end_iso = end_date.isoformat() if hasattr(end_date, "isoformat") else str(end_date)

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        flagged = flagged_for_dates(data, date.fromisoformat(start_iso[:10]), date.fromisoformat(end_iso[:10]))
        return {"startDate": start_iso, "endDate": end_iso, **({"pinnedItems": flagged} if flagged is not None else {})}

    versions.mutate_trip(db, trip_id, expected_version, updated_by, apply)
    return get_trip(db, trip_id)


def delete_trip(db: FirestoreClient, trip_id: str) -> None:
    """Delete the trip and every subcollection under it (members, recommendations, days, generation).

    Firestore does not cascade, and recursive_delete batches the writes itself. Deleting a missing
    trip is a no-op, so this is safe to retry."""
    db.recursive_delete(db.collection(TRIPS).document(trip_id))
    _index_changed(db, trip_id)  # out of Browse Trips, and its preview gone


def remove_trip_member(
    db: FirestoreClient,
    trip_id: str,
    user_uid: str,
    updated_by: str,
) -> Optional[TripOut]:
    """Remove a member from every copy of the membership. Bumps the trip's version (no conflict check: removing
    someone must go through whatever else was edited), so the removed user's live listener fires."""

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        write_member_removed(transaction, trip_ref, user_uid, datetime.now(timezone.utc))
        # Their must-visit places go with them, in the same write.
        kept = rules.without_member(list(data.get("mustVisit") or []), rules.members_map(data), user_uid)
        return {} if kept is None else {"mustVisit": kept}

    versions.mutate_trip(db, trip_id, None, updated_by, apply)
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
