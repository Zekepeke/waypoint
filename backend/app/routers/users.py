from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import AuthenticatedUser, verify_token
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.users import UserCreate, UserOut, UserUpdate
from app.services import users as users_service

router = APIRouter(tags=["user"])


@router.post(
    "/user",
    response_model=UserOut,
    status_code=201,
    responses={
        200: {"model": UserOut, "description": "Profile already existed with this username (retry)."},
        401: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def create_user(
    payload: UserCreate,
    response: Response,
    caller: AuthenticatedUser = Depends(verify_token),
    db: FirestoreClient = Depends(get_db),
) -> UserOut:
    user, created = users_service.register_user(db, caller, payload)
    if not created:
        response.status_code = 200
    return user


@router.get(
    "/user/me",
    response_model=UserOut,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse, "description": "Signed in, but no profile yet (PROFILE_INCOMPLETE)."},
        503: {"model": ErrorResponse},
    },
)
def get_me(
    caller: AuthenticatedUser = Depends(verify_token),
    db: FirestoreClient = Depends(get_db),
) -> UserOut:
    """The caller's own profile. Uses verify_token, not require_profile, so a missing profile is a 404."""
    return users_service.get_profile(db, caller)


@router.patch(
    "/user/me",
    response_model=UserOut,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse, "description": "Profile not found (PROFILE_NOT_FOUND)."},
        409: {"model": ErrorResponse, "description": "Username already taken (USERNAME_TAKEN)."},
        422: {"model": ErrorResponse, "description": "Invalid username format (INVALID_USERNAME)."},
        503: {"model": ErrorResponse},
    },
)
def update_me(
    payload: UserUpdate,
    caller: AuthenticatedUser = Depends(verify_token),
    db: FirestoreClient = Depends(get_db),
) -> UserOut:
    """Update caller's username and/or preferences."""
    return users_service.update_profile(db, caller, payload)

