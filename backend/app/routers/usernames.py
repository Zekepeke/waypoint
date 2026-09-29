from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from google.cloud.firestore import Client as FirestoreClient

from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.users import Username, UsernameAvailability
from app.services import users as users_service

router = APIRouter(tags=["usernames"])


@router.get(
    "/usernames/{username}/available",
    response_model=UsernameAvailability,
    responses={422: {"model": ErrorResponse}},
)
def username_available(
    username: Annotated[Username, Path()],
    db: FirestoreClient = Depends(get_db),
) -> UsernameAvailability:
    """Advisory only: the transaction in POST /user is the source of truth."""
    return UsernameAvailability(
        username=username, available=users_service.is_username_available(db, username)
    )
