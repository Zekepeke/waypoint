from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_profile
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.members import InviteOut
from app.schemas.users import UserOut
from app.services import members as members_service

router = APIRouter(prefix="/invites", tags=["invites"])

_ANSWER_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "invite_not_yours: the invite was sent to someone else."},
    404: {"model": ErrorResponse, "description": "invite_not_found, or the trip was deleted (the invite goes stale)."},
    409: {"model": ErrorResponse, "description": "invite_not_pending: it was already answered the other way."},
    503: {"model": ErrorResponse},
}


@router.get("/me", response_model=list[InviteOut], responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def my_invites(
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> list[InviteOut]:
    """The caller's pending invites, newest first."""
    return members_service.list_my_invites(db, caller)


@router.post("/{invite_id}/accept", response_model=InviteOut, responses=_ANSWER_ERRORS)
def accept_invite(
    invite_id: Annotated[str, Path()],
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> InviteOut:
    """Join the trip as an editor. Only the invitee. Accepting an already accepted invite is not an error."""
    return members_service.accept_invite(db, caller, invite_id)


@router.post("/{invite_id}/decline", response_model=InviteOut, responses=_ANSWER_ERRORS)
def decline_invite(
    invite_id: Annotated[str, Path()],
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> InviteOut:
    """Turn the invite down. Only the invitee. Membership is unchanged."""
    return members_service.decline_invite(db, caller, invite_id)
