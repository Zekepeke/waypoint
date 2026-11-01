"""The one place that writes a trip's membership, so its copies can't drift apart.

A trip records its members in several places (see trip_membership.py):
  trips/{id}.tripMembers          map uid -> {role, joinedAt, ...}   (source of truth for roles)
  trips/{id}.memberIds            list of every member's uid, owner included (queries and security rules)
  trips/{id}/members/{uid}        one doc per member
  trips/{id}.sharedUserIds        legacy list, still written until the legacy reads are dropped
  trips/{id}.memberUids           legacy list, only on old trips

Every function takes a `writer`: a WriteBatch or a Transaction. Both queue update/set/delete the same way, so
callers choose atomicity and these functions only say what changes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Union

from google.cloud import firestore
from google.cloud.firestore_v1.field_path import FieldPath

MEMBERS = "members"

Writer = Union[firestore.WriteBatch, firestore.Transaction]


def _member_path(uid: str) -> str:
    return FieldPath("tripMembers", uid).to_api_repr()


def write_member_added(
    writer: Writer,
    trip_ref: firestore.DocumentReference,
    uid: str,
    member: dict[str, Any],
    now: datetime,
) -> None:
    """Add uid (or replace their record) in every copy. `member` is the full tripMembers entry."""
    writer.update(
        trip_ref,
        {
            _member_path(uid): member,
            "memberIds": firestore.ArrayUnion([uid]),
            "sharedUserIds": firestore.ArrayUnion([uid]),
            "updatedAt": now,
        },
    )
    writer.set(trip_ref.collection(MEMBERS).document(uid), member)


def write_member_removed(
    writer: Writer,
    trip_ref: firestore.DocumentReference,
    uid: str,
    now: datetime,
    *,
    legacy_member_uids: bool = False,
) -> None:
    """Remove uid from every copy. Pass legacy_member_uids for a trip that still has the memberUids list."""
    updates: dict[str, Any] = {
        _member_path(uid): firestore.DELETE_FIELD,
        "memberIds": firestore.ArrayRemove([uid]),
        "sharedUserIds": firestore.ArrayRemove([uid]),
        "updatedAt": now,
    }
    if legacy_member_uids:
        updates["memberUids"] = firestore.ArrayRemove([uid])
    writer.update(trip_ref, updates)
    writer.delete(trip_ref.collection(MEMBERS).document(uid))


def write_role_changed(
    writer: Writer,
    trip_ref: firestore.DocumentReference,
    uid: str,
    role: str,
    now: datetime,
) -> None:
    """Change an existing member's role in both records (membership lists don't change)."""
    path = FieldPath("tripMembers", uid, "role").to_api_repr()
    writer.update(trip_ref, {path: role, "updatedAt": now})
    writer.set(trip_ref.collection(MEMBERS).document(uid), {"role": role}, merge=True)
