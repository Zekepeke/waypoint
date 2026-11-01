"""Who may do what on a trip: the one place that decides (Story 12).

Roles, weakest first:
  viewer  anyone who can see the trip: its members, everyone else when it is public or link-shared, and anyone in
          the legacy sharedUserIds list (trips shared with named people before Story 11; read-only)
  member  anyone on the trip
  editor  owners and editors: change the itinerary and plan
  owner   delete the trip, invite and remove people, change its visibility

Membership comes from tripMembers (the source of truth for roles). Routes get this through
dependencies.require_trip_role; services that already hold a caller and a trip id call load_trip_for_role.
"""

from __future__ import annotations

from typing import Literal

from google.cloud.firestore import Client as FirestoreClient

from app.errors import NotAMember, OwnerOnly, TripNotFound
from app.repositories import trips as trips_repo
from app.schemas.trips import TripOut
from app.schemas.users import UserOut

TripRole = Literal["viewer", "member", "editor", "owner"]

_EDITOR_ROLES = ("owner", "editor")


def check_trip_role(trip: TripOut, caller: UserOut, min_role: TripRole) -> None:
    """Raise NotAMember (403 not_a_member) or OwnerOnly (403 owner_only) unless the caller has at least min_role."""
    member = trip.trip_members.get(caller.uid)
    if member is None:
        if min_role == "viewer" and (trip.is_public or trip.visibility != "private" or caller.uid in trip.shared_user_ids):
            return
        raise NotAMember()
    if min_role == "owner" and member.role != "owner":
        raise OwnerOnly()
    if min_role == "editor" and member.role not in _EDITOR_ROLES:
        raise NotAMember()


def load_trip_for_role(db: FirestoreClient, caller: UserOut, trip_id: str, min_role: TripRole) -> TripOut:
    """The trip, if it exists (404) and the caller has min_role on it (403)."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()
    check_trip_role(trip, caller, min_role)
    return trip

