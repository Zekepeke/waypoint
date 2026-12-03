"""Trip invites: invites/{tripId}_{toUid}, one doc per (trip, invitee), so there are never duplicates and inviting
again overwrites the old doc.

Fields: tripId, tripName (copied so the invitee can see it without access to the trip), fromUid, fromUsername,
toUid, toUsername, status ("pending" | "accepted" | "declined" | "stale"), createdAt, respondedAt.
"stale" means the trip was deleted before the invite was answered."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from google.api_core import exceptions as gcp_exceptions
from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter

from app.errors import ServiceUnavailable
from app.repositories import trip_versions as versions
from app.repositories.member_records import write_member_added
from app.repositories.trips import TRIPS
from app.repositories.users import USERS
from app.schemas.members import InviteOut

INVITES = "invites"

_TRANSACTION_ATTEMPTS = 20

AcceptOutcome = Literal["not_found", "not_yours", "not_pending", "trip_gone", "trip_ended", "already_member", "joined",
                        "already_accepted"]


def invite_id(trip_id: str, to_uid: str) -> str:
    return f"{trip_id}_{to_uid}"


def _to_out(snap_id: str, data: dict[str, Any]) -> InviteOut:
    return InviteOut.model_validate({**data, "id": snap_id})


def get_invite(db: FirestoreClient, invite_id_: str) -> Optional[InviteOut]:
    snap = db.collection(INVITES).document(invite_id_).get()
    return _to_out(snap.id, snap.to_dict() or {}) if snap.exists else None


def send_invite(
    db: FirestoreClient,
    *,
    trip_id: str,
    trip_name: str,
    from_uid: str,
    from_username: str,
    to_uid: str,
    to_username: str,
) -> InviteOut:
    """Write a pending invite, replacing any earlier one for this trip and user (declined, accepted or pending)."""
    data = {
        "tripId": trip_id,
        "tripName": trip_name,
        "fromUid": from_uid,
        "fromUsername": from_username,
        "toUid": to_uid,
        "toUsername": to_username,
        "status": "pending",
        "createdAt": datetime.now(timezone.utc),
        "respondedAt": None,
    }
    ref = db.collection(INVITES).document(invite_id(trip_id, to_uid))
    ref.set(data)
    return _to_out(ref.id, data)


def pending_for_user(db: FirestoreClient, uid: str) -> list[InviteOut]:
    """The user's pending invites, newest first. Only pending ones are read (answered invites stay as history and
    would otherwise be read on every page load, for the nav's badge); two equality filters need no composite index.
    Sorted here so none is needed for the order either. The status check stays as a guard."""
    query = (
        db.collection(INVITES)
        .where(filter=FieldFilter("toUid", "==", uid))
        .where(filter=FieldFilter("status", "==", "pending"))
    )
    invites = [_to_out(s.id, s.to_dict() or {}) for s in query.stream()]
    return sorted((i for i in invites if i.status == "pending"), key=lambda i: i.created_at, reverse=True)


def pending_for_trip(db: FirestoreClient, trip_id: str) -> list[InviteOut]:
    query = db.collection(INVITES).where(filter=FieldFilter("tripId", "==", trip_id))
    invites = [_to_out(s.id, s.to_dict() or {}) for s in query.stream()]
    return sorted((i for i in invites if i.status == "pending"), key=lambda i: i.created_at)


def delete_invite(db: FirestoreClient, trip_id: str, to_uid: str) -> None:
    """Delete the invite for this user and trip. Deleting a missing doc is a no-op."""
    db.collection(INVITES).document(invite_id(trip_id, to_uid)).delete()


def delete_invites_for_user(db: FirestoreClient, uid: str) -> int:
    """Delete every invite the user sent or received (account deletion). Returns how many docs were deleted.
    Safe to retry: a second run finds nothing."""
    found: dict[str, firestore.DocumentReference] = {}
    for field in ("fromUid", "toUid"):
        for snap in db.collection(INVITES).where(filter=FieldFilter(field, "==", uid)).stream():
            found[snap.id] = snap.reference
    for ref in found.values():
        ref.delete()
    return len(found)


def delete_invites_for_trip(db: FirestoreClient, trip_id: str) -> int:
    found = list(db.collection(INVITES).where(filter=FieldFilter("tripId", "==", trip_id)).stream())
    for snap in found:
        snap.reference.delete()
    return len(found)


@firestore.transactional
def _accept_in_transaction(
    transaction: firestore.Transaction,
    invite_ref: firestore.DocumentReference,
    trips_col: firestore.CollectionReference,
    users_col: firestore.CollectionReference,
    uid: str,
) -> AcceptOutcome:
    # Firestore requires every read before any write.
    invite_snap = invite_ref.get(transaction=transaction)
    if not invite_snap.exists:
        return "not_found"
    invite = invite_snap.to_dict() or {}
    if invite.get("toUid") != uid:
        return "not_yours"
    status = invite.get("status")
    if status == "accepted":
        return "already_accepted"
    if status == "stale":
        return "trip_gone"  # the trip was already found missing by an earlier attempt
    if status != "pending":
        return "not_pending"

    now = datetime.now(timezone.utc)
    trip_ref = trips_col.document(invite["tripId"])
    trip_snap = trip_ref.get(transaction=transaction)
    if not trip_snap.exists:
        transaction.update(invite_ref, {"status": "stale", "respondedAt": now})
        return "trip_gone"

    trip = trip_snap.to_dict() or {}
    if trip.get("endedAt"):  # an ended trip's people are final: the invite can't be taken up any more
        transaction.update(invite_ref, {"status": "stale", "respondedAt": now})
        return "trip_ended"
    if uid in (trip.get("tripMembers") or {}) or uid in (trip.get("memberIds") or []):
        transaction.update(invite_ref, {"status": "accepted", "respondedAt": now})
        return "already_member"

    # The username comes from the profile, not the invite doc: the invitee may have renamed since.
    user_snap = users_col.document(uid).get(transaction=transaction)
    profile = user_snap.to_dict() or {}
    write_member_added(
        transaction,
        trip_ref,
        uid,
        {
            "userId": uid,
            "username": profile.get("username") or invite.get("toUsername"),
            "photoUrl": profile.get("photoUrl"),  # no email: tripMembers is readable by anyone who can view the trip
            "role": "editor",
            "joinedAt": now,
            "sharingLocation": False,
            "lastLatitude": None,
            "lastLongitude": None,
        },
        now,
    )
    versions.queue_bump(transaction, trip_ref, trip, uid)  # the other members' Members panels refresh
    transaction.update(invite_ref, {"status": "accepted", "respondedAt": now})
    return "joined"


def accept_invite(db: FirestoreClient, invite_id_: str, uid: str) -> AcceptOutcome:
    """Add uid to the trip as an editor and mark the invite accepted, in one transaction."""
    try:
        return _accept_in_transaction(
            db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
            db.collection(INVITES).document(invite_id_),
            db.collection(TRIPS),
            db.collection(USERS),
            uid,
        )
    except ValueError as exc:
        if isinstance(exc.__cause__, gcp_exceptions.Aborted):
            raise ServiceUnavailable() from exc
        raise


@firestore.transactional
def _decline_in_transaction(
    transaction: firestore.Transaction, invite_ref: firestore.DocumentReference, uid: str
) -> Literal["not_found", "not_yours", "declined", "already_declined", "not_pending"]:
    snap = invite_ref.get(transaction=transaction)
    if not snap.exists:
        return "not_found"
    invite = snap.to_dict() or {}
    if invite.get("toUid") != uid:
        return "not_yours"
    status = invite.get("status")
    if status == "declined":
        return "already_declined"
    if status != "pending":
        return "not_pending"
    transaction.update(invite_ref, {"status": "declined", "respondedAt": datetime.now(timezone.utc)})
    return "declined"


def decline_invite(db: FirestoreClient, invite_id_: str, uid: str) -> str:
    try:
        return _decline_in_transaction(
            db.transaction(max_attempts=_TRANSACTION_ATTEMPTS), db.collection(INVITES).document(invite_id_), uid
        )
    except ValueError as exc:
        if isinstance(exc.__cause__, gcp_exceptions.Aborted):
            raise ServiceUnavailable() from exc
        raise
