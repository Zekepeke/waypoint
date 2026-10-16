from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from google.api_core import exceptions as gcp_exceptions
from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter

from app.errors import ProfileNotFound, ServiceUnavailable, UserAlreadyExists, UsernameTaken
from app.schemas.users import UserOut, UserSearchResult

USERS = "users"
USERNAMES = "usernames"

# Racers for one username all contend on the same doc; the default of 5 attempts is too few.
_TRANSACTION_ATTEMPTS = 20


def _to_user_out(uid: str, data: dict[str, Any]) -> UserOut:
    return UserOut.model_validate({**data, "uid": uid})


def get_user(db: FirestoreClient, uid: str) -> Optional[UserOut]:
    snap = db.collection(USERS).document(uid).get()
    return _to_user_out(uid, snap.to_dict()) if snap.exists else None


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
    return _to_user_out(uid, stored), created


@firestore.transactional
def _update_in_transaction(
    transaction: firestore.Transaction,
    user_ref: firestore.DocumentReference,
    usernames_col: firestore.CollectionReference,
    *,
    new_username: Optional[str],
    preferences: Optional[dict[str, Any]],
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
) -> UserOut:
    try:
        updated = _update_in_transaction(
            db.transaction(max_attempts=_TRANSACTION_ATTEMPTS),
            db.collection(USERS).document(uid),
            db.collection(USERNAMES),
            new_username=username,
            preferences=preferences,
        )
    except ValueError as exc:
        if isinstance(exc.__cause__, gcp_exceptions.Aborted):
            raise ServiceUnavailable() from exc
        raise
    return _to_user_out(uid, updated)



def delete_user_doc(db: FirestoreClient, uid: str) -> None:
    """Delete users/{uid}. Deleting a missing doc is a no-op, so this is safe to retry."""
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


def get_user_by_username(db: FirestoreClient, username: str) -> Optional[UserOut]:
    snap = db.collection(USERNAMES).document(username.strip().lower()).get()
    if not snap.exists:
        return None
    uid = (snap.to_dict() or {}).get("uid")
    if not uid:
        return None
    return get_user(db, uid)


def get_user_by_email(db: FirestoreClient, email: str) -> Optional[UserOut]:
    target_email = email.strip().lower()
    try:
        query = db.collection(USERS).where(filter=FieldFilter("email", "==", target_email)).limit(1)
        for snap in query.stream():
            return _to_user_out(snap.id, snap.to_dict() or {})
    except Exception:
        pass

    try:
        for snap in db.collection(USERS).limit(100).stream():
            data = snap.to_dict() or {}
            if (data.get("email") or "").lower() == target_email:
                return _to_user_out(snap.id, data)
    except Exception:
        pass
    return None


def search_users(db: FirestoreClient, query: str, caller_uid: str, limit: int = 10) -> list[UserSearchResult]:
    q = query.strip().lower()
    if not q:
        return []

    results: list[UserSearchResult] = []
    seen_uids: set[str] = set()

    # 1. Check exact username match
    try:
        exact_user = get_user_by_username(db, q)
        if exact_user and exact_user.uid != caller_uid:
            results.append(
                UserSearchResult(
                    uid=exact_user.uid,
                    username=exact_user.username,
                    email=exact_user.email,
                    photo_url=exact_user.photo_url,
                )
            )
            seen_uids.add(exact_user.uid)
    except Exception:
        pass

    # 2. Search users collection (matches username or email substring)
    try:
        for snap in db.collection(USERS).limit(100).stream():
            if snap.id == caller_uid or snap.id in seen_uids:
                continue
            data = snap.to_dict() or {}
            uname = (data.get("username") or "").lower()
            uemail = (data.get("email") or "").lower()
            if q in uname or q in uemail:
                results.append(
                    UserSearchResult(
                        uid=snap.id,
                        username=data.get("username", ""),
                        email=data.get("email", ""),
                        photo_url=data.get("photoUrl"),
                    )
                )
                seen_uids.add(snap.id)
                if len(results) >= limit:
                    break
    except Exception:
        pass

    return results
