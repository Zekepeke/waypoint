from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from app.schemas.users import _CamelModel

InviteStatus = Literal["pending", "accepted", "declined", "stale"]


class InviteCreate(_CamelModel):
    uid: str


class InviteOut(_CamelModel):
    id: str
    trip_id: str
    trip_name: str
    from_uid: str
    from_username: str
    to_uid: str
    to_username: str
    status: InviteStatus
    created_at: datetime
    responded_at: Optional[datetime] = None


class MemberOut(_CamelModel):
    uid: str
    username: Optional[str] = None  # None when the member's profile no longer exists
    role: str
    joined_at: datetime


class PendingInviteOut(_CamelModel):
    uid: str
    username: Optional[str] = None


class TripMembersOut(_CamelModel):
    members: list[MemberOut]
    pending_invites: list[PendingInviteOut]
