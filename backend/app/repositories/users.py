from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from google.api_core import exceptions as gcp_exceptions
from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import ServiceUnavailable, UserAlreadyExists, UsernameTaken
from app.schemas.users import UserOut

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
