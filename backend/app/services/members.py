"""Who is on a trip and who has been invited: user search, invites, and the member list (Story 11).

Roles come from the trip's tripMembers map; every membership write goes through repositories/member_records.py."""

from __future__ import annotations

import logging
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import (
    AlreadyAMember,
    CannotInviteSelf,
    InviteNotFound,
    InviteNotPending,
    InviteNotYours,
    QueryTooShort,
    TripNotFound,
    UserNotFound,
)
from app.premade.constants import SYSTEM_UIDS
from app.repositories import invites as invites_repo, users as users_repo
from app.services import access
from app.schemas.members import InviteOut, MemberOut, PendingInviteOut, TripMembersOut
from app.schemas.trips import TripOut
from app.schemas.users import UserOut, UserSearchResult

logger = logging.getLogger(__name__)

MIN_QUERY_LENGTH = 2
MAX_SEARCH_RESULTS = 10


def search_users(db: FirestoreClient, caller: UserOut, q: str, trip_id: Optional[str]) -> list[UserSearchResult]:
    """Usernames starting with q (case-insensitive). Leaves out the caller and, given a trip, its members; people
    with a pending invite to that trip stay in, marked invited. Members only, since the marks reveal who is invited."""
    prefix = q.strip().lower()
    if len(prefix) < MIN_QUERY_LENGTH:
        raise QueryTooShort()

    excluded = {caller.uid, *SYSTEM_UIDS}  # the system account isn't a person to find or invite
    invited: set[str] = set()
    if trip_id:
        trip = access.load_trip_for_role(db, caller, trip_id, "member")
        excluded |= set(trip.trip_members)
        invited = {i.to_uid for i in invites_repo.pending_for_trip(db, trip_id)}

    # Ask for enough extra rows that leaving out the excluded users can't cut the answer below the limit.
    found = users_repo.search_usernames(db, prefix, MAX_SEARCH_RESULTS + len(excluded))
    visible = [r for r in found if r.uid not in excluded][:MAX_SEARCH_RESULTS]
    return [UserSearchResult(uid=r.uid, username=r.username, invited=r.uid in invited) for r in visible]


def invite_user(db: FirestoreClient, caller: UserOut, trip: TripOut, to_uid: str) -> InviteOut:
    """Invite a user to join as an editor. `trip` is the trip as read by the route, which has checked the caller is
    its owner. Inviting again replaces the earlier invite."""
    trip_id = trip.id
    if to_uid == caller.uid:
        raise CannotInviteSelf()
    if to_uid in trip.trip_members:
        raise AlreadyAMember()
    target = users_repo.get_user(db, to_uid) if to_uid not in SYSTEM_UIDS else None
    if target is None:
        raise UserNotFound()

    invite = invites_repo.send_invite(
        db,
        trip_id=trip_id,
        trip_name=trip.name,
        from_uid=caller.uid,
        from_username=caller.username,
        to_uid=target.uid,
        to_username=target.username,
    )
    logger.info("invite sent trip=%s from=%s to=%s", trip_id, caller.uid, target.uid)
    return invite


def invite_many(db: FirestoreClient, caller: UserOut, trip_id: str, trip_name: str, to_uids: list[str]) -> None:
    """Invite each uid to a trip the caller just created (the owner, so no access checks). A uid that can't be
    invited is logged and skipped: the trip already exists and the rest should still go out."""
    for to_uid in dict.fromkeys(to_uids):
        if to_uid == caller.uid:
            continue
        try:
            target = users_repo.get_user(db, to_uid) if to_uid not in SYSTEM_UIDS else None
            if target is None:
                logger.warning("invite skipped trip=%s to=%s: no such user", trip_id, to_uid)
                continue
            invites_repo.send_invite(
                db,
                trip_id=trip_id,
                trip_name=trip_name,
                from_uid=caller.uid,
                from_username=caller.username,
                to_uid=target.uid,
                to_username=target.username,
            )
            logger.info("invite sent trip=%s from=%s to=%s (at creation)", trip_id, caller.uid, target.uid)
        except Exception as exc:
            logger.warning("invite failed trip=%s to=%s: %r", trip_id, to_uid, exc)


def list_my_invites(db: FirestoreClient, caller: UserOut) -> list[InviteOut]:
    return invites_repo.pending_for_user(db, caller.uid)


def accept_invite(db: FirestoreClient, caller: UserOut, invite_id: str) -> InviteOut:
    """Join the trip as an editor. Only the invitee. Accepting twice is fine. If the trip is gone the invite is
    marked stale and this is a 404."""
    outcome = invites_repo.accept_invite(db, invite_id, caller.uid)
    logger.info("invite accept invite=%s by=%s outcome=%s", invite_id, caller.uid, outcome)
    if outcome == "not_found":
        raise InviteNotFound()
    if outcome == "not_yours":
        raise InviteNotYours()
    if outcome == "not_pending":
        raise InviteNotPending()
    if outcome == "trip_gone":
        raise TripNotFound("This trip no longer exists, so the invite can't be accepted.")
    if outcome == "trip_ended":
        from app.errors import TripEnded

        raise TripEnded("This trip has ended, so the invite can't be accepted.")
    invite = invites_repo.get_invite(db, invite_id)
    if invite is None:  # removed from the trip between the transaction and this read
        raise InviteNotFound()
    from app.services import suggestions

    suggestions.mark_stale(db, [caller.uid])  # a trip they're on now counts toward their suggestions
    return invite


def decline_invite(db: FirestoreClient, caller: UserOut, invite_id: str) -> InviteOut:
    """Turn the invite down. Only the invitee. Membership is untouched."""
    outcome = invites_repo.decline_invite(db, invite_id, caller.uid)
    logger.info("invite decline invite=%s by=%s outcome=%s", invite_id, caller.uid, outcome)
    if outcome == "not_found":
        raise InviteNotFound()
    if outcome == "not_yours":
        raise InviteNotYours()
    if outcome == "not_pending":
        raise InviteNotPending()
    invite = invites_repo.get_invite(db, invite_id)
    if invite is None:
        raise InviteNotFound()
    return invite


def list_members(db: FirestoreClient, trip: TripOut) -> TripMembersOut:
    """The trip's members and its pending invites, for the Members panel. `trip` is the trip as read by the route,
    which has checked the caller is a member. Usernames are read from the profiles, not from the copies stored on
    the trip and the invite."""
    pending = invites_repo.pending_for_trip(db, trip.id)
    usernames = users_repo.get_usernames(db, [*trip.trip_members, *(i.to_uid for i in pending)])

    ordered = sorted(trip.trip_members.items(), key=lambda kv: (kv[1].role != "owner", kv[1].joined_at, kv[0]))
    return TripMembersOut(
        members=[
            MemberOut(uid=uid, username=usernames.get(uid), role=m.role, joined_at=m.joined_at)
            for uid, m in ordered
        ],
        pending_invites=[PendingInviteOut(uid=i.to_uid, username=usernames.get(i.to_uid)) for i in pending],
    )
