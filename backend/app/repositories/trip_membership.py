"""Trip membership changes: removing one user from the trips they belong to (account deletion), and
members' live location sharing.

A trip records its members in five places that must stay in step (member_records.py writes them together):
  trips/{id}.tripMembers          map uid -> {role, joinedAt, ...}   (the source of truth for roles)
  trips/{id}.memberIds            list of every member's uid, owner included
  trips/{id}/members/{uid}        one doc per member
  trips/{id}.sharedUserIds        legacy list of uids, still written
  trips/{id}.memberUids           legacy list, only on old trips
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.field_path import FieldPath
from google.cloud.firestore_v1.base_query import FieldFilter

from app.repositories import trip_versions as versions
from app.repositories.member_records import MEMBERS, write_member_added, write_member_removed, write_role_changed
from app.repositories.trips import TRIPS
from app.services import must_visit_rules

Outcome = Literal["not_a_member", "sole_member", "member_removed", "ownership_transferred"]

# When True, account deletion transfers trip ownership to the earliest-joined
# collaborator if other people were invited; if False, trips are deleted outright.
ENABLE_OWNERSHIP_TRANSFER: bool = True

_TRANSACTION_ATTEMPTS = 20
_LATEST = datetime.max.replace(tzinfo=timezone.utc)


def trip_ids_for_user(db: FirestoreClient, uid: str) -> list[str]:
    """Ids of every trip the user belongs to, by any of the ways a trip can record membership.
    Errors propagate: a skipped query would silently leave the user's data behind."""
    queries = (
        db.collection(TRIPS).where(filter=FieldFilter("memberIds", "array_contains", uid)),
        db.collection(TRIPS).where(filter=FieldFilter(FieldPath("tripMembers", uid, "role").to_api_repr(), ">=", "")),
        db.collection(TRIPS).where(filter=FieldFilter("sharedUserIds", "array_contains", uid)),
        db.collection(TRIPS).where(filter=FieldFilter("memberUids", "array_contains", uid)),
    )
    ids: dict[str, None] = {}  # ordered set
    for query in queries:
        for snap in query.stream():
            ids[snap.id] = None
    return list(ids)


def _members_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    members = data.get("tripMembers") or {}
    if isinstance(members, list):  # old trips stored a list of {userId, ...}
        return {m.get("userId") or m.get("uid"): dict(m) for m in members if isinstance(m, dict)}
    return {k: dict(v) for k, v in members.items()}


def _joined_at(member: Optional[dict[str, Any]]) -> datetime:
    value = (member or {}).get("joinedAt")
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            value = None
    if not isinstance(value, datetime):
        return _LATEST  # unknown join time sorts last
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _pick_new_owner(members: dict[str, dict[str, Any]], extras: list[str]) -> str:
    """Earliest-joined editor, else earliest-joined other member, else a uid known only from the
    sharedUserIds/memberUids lists. Ties break on uid so the choice is repeatable."""
    editors = sorted((u for u, m in members.items() if m.get("role") == "editor"), key=lambda u: (_joined_at(members[u]), u))
    if editors:
        return editors[0]
    rest = sorted(members, key=lambda u: (_joined_at(members[u]), u))
    return rest[0] if rest else sorted(extras)[0]


@firestore.transactional
def _leave_in_transaction(
    transaction: firestore.Transaction, trip_ref: firestore.DocumentReference, uid: str
) -> tuple[Outcome, Optional[str]]:
    snap = trip_ref.get(transaction=transaction)
    if not snap.exists:
        return "not_a_member", None  # already deleted by an earlier attempt
    data = snap.to_dict() or {}

    members = _members_map(data)
    shared = list(data.get("sharedUserIds") or [])
    legacy = list(data.get("memberUids") or [])
    if uid not in members and uid not in shared and uid not in legacy:
        return "not_a_member", None

    others = {u: m for u, m in members.items() if u != uid}
    extras = [u for u in dict.fromkeys(shared + legacy) if u != uid and u not in members]
    if not others and not extras:
        return "sole_member", None  # the caller deletes the whole trip

    # A trip with no tripMembers at all is an old single-owner trip (see list_user_trips).
    role = members[uid].get("role") if uid in members else ("viewer" if members else "owner")
    other_owner = any(m.get("role") == "owner" for m in others.values())

    if role == "owner" and not other_owner and not ENABLE_OWNERSHIP_TRANSFER:
        return "sole_member", None  # Temporary stop: delete trip outright instead of transferring ownership

    now = datetime.now(timezone.utc)
    if isinstance(data.get("tripMembers"), list):  # old list form: store it as the map before editing one entry
        transaction.update(trip_ref, {"tripMembers": members})

    new_owner: Optional[str] = None
    if role == "owner" and not other_owner:
        new_owner = _pick_new_owner(others, extras)
        if new_owner in members:
            write_role_changed(transaction, trip_ref, new_owner, "owner", now)
        else:  # known only from a legacy list: give them a record
            write_member_added(
                transaction,
                trip_ref,
                new_owner,
                {
                    "userId": new_owner,
                    "username": new_owner,
                    "role": "owner",
                    "joinedAt": now,
                    "sharingLocation": False,
                    "lastLatitude": None,
                    "lastLongitude": None,
                },
                now,
            )

    write_member_removed(transaction, trip_ref, uid, now, legacy_member_uids="memberUids" in data)
    # Their must-visit places go with them (judged on the members as they were: an old entry is the owner's).
    kept = must_visit_rules.without_member(list(data.get("mustVisit") or []), members, uid)
    versions.queue_bump(  # the members left see it, with no conflict check
        transaction, trip_ref, data, uid, None if kept is None else {"mustVisit": kept})
    return ("ownership_transferred" if new_owner else "member_removed"), new_owner


def leave_trip(db: FirestoreClient, trip_id: str, uid: str) -> tuple[Outcome, Optional[str]]:
    """Remove uid from the trip in one transaction, handing ownership on if they were the only owner.

    Returns (outcome, new_owner). "sole_member" means nothing was changed and the trip should be
    deleted outright. "not_a_member" covers a trip that is gone or that the user already left, so a
    retry is a no-op. Needs at most 4 writes, far under the 500-per-batch limit."""
    return _leave_in_transaction(
        db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
        db.collection(TRIPS).document(trip_id),
        uid,
    )


# Live location sharing (story 38). The on/off flag is kept on both member records, so the member list
# can show who is sharing; the coordinates go on the members/{uid} doc only, since tripMembers is part of
# the trip that GET /trips/{id} returns to anyone who can view it (public trips included).
LocationOutcome = Literal["saved", "trip_not_found", "not_a_member"]

_LOCATION_CLEARED: dict[str, Any] = {
    "lastLatitude": None,
    "lastLongitude": None,
    "locationAccuracy": None,
    "locationUpdatedAt": None,
}


@firestore.transactional
def _set_location_in_transaction(
    transaction: firestore.Transaction,
    trip_ref: firestore.DocumentReference,
    uid: str,
    location: Optional[dict[str, Any]],
) -> LocationOutcome:
    snap = trip_ref.get(transaction=transaction)
    if not snap.exists:
        return "trip_not_found"
    members = (snap.to_dict() or {}).get("tripMembers")
    # Checked in the transaction: writing after the member was removed would bring back a partial
    # tripMembers entry (no role or joinedAt) that breaks the whole trip.
    if not isinstance(members, dict) or uid not in members:
        return "not_a_member"

    sharing = location is not None
    if bool(members[uid].get("sharingLocation")) != sharing:  # the trip doc only changes on a toggle
        transaction.update(trip_ref, {FieldPath("tripMembers", uid, "sharingLocation").to_api_repr(): sharing})
        # How many share, for the open planners (live/state); not a version bump: sharing isn't an edit.
        after = {**members, uid: {**members[uid], "sharingLocation": sharing}}
        transaction.set(versions.live_state_ref(trip_ref), {"sharing": versions.sharing_count({"tripMembers": after})},
                        merge=True)
    transaction.set(
        trip_ref.collection(MEMBERS).document(uid),
        {"userId": uid, "sharingLocation": sharing, **(location or _LOCATION_CLEARED)},
        merge=True,
    )
    return "saved"


def set_member_location(
    db: FirestoreClient,
    trip_id: str,
    uid: str,
    *,
    latitude: float,
    longitude: float,
    accuracy: Optional[float],
    updated_at: datetime,
) -> LocationOutcome:
    """Turn sharing on for uid in this trip (if it wasn't) and store their latest position."""
    return _set_location_in_transaction(
        db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
        db.collection(TRIPS).document(trip_id),
        uid,
        {
            "lastLatitude": latitude,
            "lastLongitude": longitude,
            "locationAccuracy": accuracy,
            "locationUpdatedAt": updated_at,
        },
    )


def clear_member_location(db: FirestoreClient, trip_id: str, uid: str) -> LocationOutcome:
    """Turn sharing off for uid in this trip and forget their last position."""
    return _set_location_in_transaction(
        db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
        db.collection(TRIPS).document(trip_id),
        uid,
        None,
    )


def shared_locations(db: FirestoreClient, trip_id: str) -> list[dict[str, Any]]:
    """The members/{uid} docs of everyone sharing their location in this trip who has sent a position yet,
    however long ago: members see the last position and when it was sent."""
    query = (
        db.collection(TRIPS)
        .document(trip_id)
        .collection(MEMBERS)
        .where(filter=FieldFilter("sharingLocation", "==", True))
    )
    docs = [{**(snap.to_dict() or {}), "userId": snap.id} for snap in query.stream()]
    return [d for d in docs if d.get("lastLatitude") is not None and d.get("lastLongitude") is not None]
