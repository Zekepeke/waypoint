from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from google.api_core import exceptions as gcp_exceptions
from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter

from app.errors import ProfileNotFound, ServiceUnavailable, UserAlreadyExists, UsernameTaken
from app.schemas.users import UserOut, UserSearchResult
from recommendation_system.places.cache import TTLCache

USERS = "users"
USERNAMES = "usernames"

# Racers for one username all contend on the same doc; the default of 5 attempts is too few.
_TRANSACTION_ATTEMPTS = 20


def _to_user_out(uid: str, data: dict[str, Any]) -> UserOut:
    return UserOut.model_validate({**data, "uid": uid})


# Every signed-in request reads the caller's profile (dependencies.require_profile); a page that polls, or makes a
# few calls at once, would read the same document each time. Kept briefly per process and dropped on every write
# below (this module is the only writer of users/*), so a change shows at once.
_PROFILE_TTL_S = 30.0
_profiles: TTLCache[UserOut] = TTLCache(_PROFILE_TTL_S, max_items=2000)


def forget_profile(uid: Optional[str] = None) -> None:
    """Drop a cached profile (all of them with no uid)."""
    if uid is None:
        _profiles.clear()
    else:
        _profiles.forget(uid)


def get_user(db: FirestoreClient, uid: str) -> Optional[UserOut]:
    cached = _profiles.get(uid)
    if cached is not None:
        return cached
    snap = db.collection(USERS).document(uid).get()
    if not snap.exists:
        return None
    profile = _to_user_out(uid, snap.to_dict())
    _profiles.put(uid, profile)
    return profile


def username_exists(db: FirestoreClient, username: str) -> bool:
    return db.collection(USERNAMES).document(username).get().exists


@firestore.transactional
def _create_in_transaction(
    transaction: firestore.Transaction,
    user_ref: firestore.DocumentReference,
    username_ref: firestore.DocumentReference,
    data: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    # Firestore requires every read before any write.
    user_snap = user_ref.get(transaction=transaction)
    username_snap = username_ref.get(transaction=transaction)

    if user_snap.exists:
        existing = user_snap.to_dict()
        if existing["username"] == data["username"]:
            return existing, False  # retry after a timeout: idempotent
        raise UserAlreadyExists()

    if username_snap.exists and username_snap.to_dict().get("uid") != user_ref.id:
        raise UsernameTaken()

    transaction.set(username_ref, {"uid": user_ref.id, "createdAt": data["createdAt"]})
    transaction.set(user_ref, data)
    return data, True


def create_user_with_username(
    db: FirestoreClient,
    *,
    uid: str,
    username: str,
    email: str,
    auth_provider: str,
    photo_url: Optional[str],
) -> tuple[UserOut, bool]:
    """Atomically create users/{uid} and reserve usernames/{username}.

    Returns (user, created). created is False when the caller already had this
    exact profile. Raises UsernameTaken or UserAlreadyExists otherwise.
    """
    data = {
        "username": username,
        "email": email,
        "authProvider": auth_provider,
        "photoUrl": photo_url,
        "createdAt": datetime.now(timezone.utc),
    }
    try:
        stored, created = _create_in_transaction(
            db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
            db.collection(USERS).document(uid),
            db.collection(USERNAMES).document(username),
            data,
        )
    except ValueError as exc:
        # The client wraps "retries exhausted" in a ValueError. That is contention, not a bad request.
        if isinstance(exc.__cause__, gcp_exceptions.Aborted):
            raise ServiceUnavailable() from exc
        raise
    forget_profile(uid)
    return _to_user_out(uid, stored), created


@firestore.transactional
def _update_in_transaction(
    transaction: firestore.Transaction,
    user_ref: firestore.DocumentReference,
    usernames_col: firestore.CollectionReference,
    *,
    new_username: Optional[str],
    preferences: Optional[dict[str, Any]],
    payment_handles: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    user_snap = user_ref.get(transaction=transaction)
    if not user_snap.exists:
        raise ProfileNotFound()

    current_data = user_snap.to_dict() or {}
    old_username = current_data.get("username")

    new_username_ref = None
    if new_username and new_username != old_username:
        new_username_ref = usernames_col.document(new_username)
        new_username_snap = new_username_ref.get(transaction=transaction)
        if new_username_snap.exists and new_username_snap.to_dict().get("uid") != user_ref.id:
            raise UsernameTaken()

    updates: dict[str, Any] = {}
    if new_username and new_username != old_username:
        if old_username:
            old_username_ref = usernames_col.document(old_username)
            transaction.delete(old_username_ref)
        if new_username_ref is not None:
            transaction.set(
                new_username_ref,
                {"uid": user_ref.id, "createdAt": datetime.now(timezone.utc)},
            )
        updates["username"] = new_username

    if preferences is not None:
        updates["preferences"] = preferences
    if payment_handles is not None:
        updates["paymentHandles"] = payment_handles

    if updates:
        transaction.update(user_ref, updates)
        current_data.update(updates)

    return current_data


def update_user(
    db: FirestoreClient,
    *,
    uid: str,
    username: Optional[str] = None,
    preferences: Optional[dict[str, Any]] = None,
    payment_handles: Optional[dict[str, Any]] = None,
) -> UserOut:
    try:
        updated = _update_in_transaction(
            db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
            db.collection(USERS).document(uid),
            db.collection(USERNAMES),
            new_username=username,
            preferences=preferences,
            payment_handles=payment_handles,
        )
    except ValueError as exc:
        if isinstance(exc.__cause__, gcp_exceptions.Aborted):
            raise ServiceUnavailable() from exc
        raise
    finally:
        forget_profile(uid)
    return _to_user_out(uid, updated)



def delete_user_doc(db: FirestoreClient, uid: str) -> None:
    """Delete users/{uid}. Deleting a missing doc is a no-op, so this is safe to retry."""
    forget_profile(uid)
    db.collection(USERS).document(uid).delete()


def delete_username_reservations(db: FirestoreClient, uid: str) -> list[str]:
    """Delete every usernames/* doc held by this uid and return the names released.

    Found by querying on uid, not through users/{uid}, so a retry still finds the reservation
    after the user doc is already gone."""
    query = db.collection(USERNAMES).where(filter=FieldFilter("uid", "==", uid))
    released: list[str] = []
    for snap in query.stream():
        snap.reference.delete()
        released.append(snap.id)
    return released


def search_usernames(db: FirestoreClient, prefix: str, limit: int) -> list[UserSearchResult]:
    """Users whose username starts with prefix (already lowercased, as usernames are stored), in username order.
    A range query on one field: Firestore's automatic single-field index serves it."""
    query = (
        db.collection(USERS)
        .where(filter=FieldFilter("username", ">=", prefix))
        .where(filter=FieldFilter("username", "<", prefix + "\uf8ff"))
        .limit(limit)
    )
    return [UserSearchResult(uid=s.id, username=(s.to_dict() or {}).get("username", "")) for s in query.stream()]


def get_usernames(db: FirestoreClient, uids: list[str]) -> dict[str, str]:
    """uid -> current username for the profiles that exist (one batched read)."""
    unique = list(dict.fromkeys(uids))
    if not unique:
        return {}
    refs = [db.collection(USERS).document(uid) for uid in unique]
    return {s.id: (s.to_dict() or {}).get("username", "") for s in db.get_all(refs) if s.exists}
