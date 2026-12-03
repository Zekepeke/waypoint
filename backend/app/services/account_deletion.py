from __future__ import annotations

import logging
import time
from typing import Callable, Optional, TypeVar

from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import AuthenticatedUser
from app.errors import RequiresRecentLogin
from app.firebase import auth, init_app
from app.repositories import game as game_repo, invites as invites_repo, personal_plans as personal_plans_repo, trip_membership, trips as trips_repo, users as users_repo
from app.repositories import travel as travel_repo

logger = logging.getLogger(__name__)

# How old the caller's last sign-in may be. The frontend re-authenticates right before calling.
RECENT_LOGIN_WINDOW_S = 5 * 60

T = TypeVar("T")


def _step(uid: str, name: str, fn: Callable[[], T]) -> T:
    """Run one deletion step, logging its outcome so a partial failure shows where it stopped."""
    try:
        result = fn()
    except Exception:
        logger.exception("account deletion uid=%s step=%s FAILED", uid, name)
        raise
    logger.info("account deletion uid=%s step=%s ok result=%r", uid, name, result)
    return result


def _delete_trips(db: FirestoreClient, uid: str) -> dict[str, int]:
    """Solo trips are deleted with everything under them. On shared trips the user is removed, and if
    they were the only owner the earliest-joined editor (else viewer) becomes owner. Returns counts."""
    counts: dict[str, int] = {}
    for trip_id in trip_membership.trip_ids_for_user(db, uid):
        # Before leaving: once they are off the trip a retry no longer finds it, and the plans would be left behind.
        personal_plans_repo.delete_for_user(db, trip_id, uid)
        travel_repo.delete_for_user(db, trip_id, uid)  # their own check-offs and their place reviews
        outcome, new_owner = trip_membership.leave_trip(db, trip_id, uid)
        if outcome == "sole_member":
            trips_repo.delete_trip(db, trip_id)
            outcome = "deleted"  # type: ignore[assignment]
        logger.info(
            "account deletion uid=%s trip=%s branch=%s%s",
            uid, trip_id, outcome, f" new_owner={new_owner}" if new_owner else "",
        )
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def delete_account(db: FirestoreClient, caller: AuthenticatedUser, now: Optional[float] = None) -> None:
    """Delete everything the caller owns, in an order that leaves a retryable account on failure:
    trips, invites, game rounds, user doc, username reservation, and the Firebase Auth user last.

    Every step treats "already gone" as success, so calling again after a failure finishes the job."""
    now = time.time() if now is None else now
    if now - caller.auth_time > RECENT_LOGIN_WINDOW_S:
        raise RequiresRecentLogin()

    uid = caller.uid
    logger.info("account deletion uid=%s started", uid)
    _step(uid, "trips", lambda: _delete_trips(db, uid))
    _step(uid, "invites", lambda: invites_repo.delete_invites_for_user(db, uid))
    _step(uid, "game", lambda: game_repo.delete_for_user(db, uid))
    _step(uid, "user_doc", lambda: users_repo.delete_user_doc(db, uid))
    _step(uid, "username", lambda: users_repo.delete_username_reservations(db, uid))
    _step(uid, "auth_user", lambda: _delete_auth_user(uid))
    logger.info("account deletion uid=%s complete", uid)


def _delete_auth_user(uid: str) -> bool:
    """True if the Auth user was deleted, False if it was already gone."""
    try:
        auth.delete_user(uid, app=init_app())
    except auth.UserNotFoundError:
        return False
    return True
