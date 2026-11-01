from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query, Response
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import AuthenticatedUser, require_profile, verify_token, verify_token_checked
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.users import UserCreate, UserOut, UserSearchResult, UserUpdate
from app.services import account_deletion
from app.services import members as members_service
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
    caller: AuthenticatedUser = Depends(verify_token_checked),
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


@router.delete(
    "/user/me",
    status_code=204,
    response_class=Response,
    responses={
        401: {"model": ErrorResponse, "description": "Bad token, or sign-in too old (REQUIRES_RECENT_LOGIN)."},
        503: {"model": ErrorResponse},
    },
)
def delete_me(
    caller: AuthenticatedUser = Depends(verify_token),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Permanently delete the caller's account. Uses verify_token, not require_profile, so a retry
    after a partial failure (profile already gone) still completes."""
    account_deletion.delete_account(db, caller)
    return Response(status_code=204)


@router.get(
    "/users/search",
    response_model=list[UserSearchResult],
    responses={
        400: {"model": ErrorResponse, "description": "query_too_short: fewer than 2 characters."},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse, "description": "not_a_member: tripId names a trip the caller isn't on."},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def search_users(
    q: Annotated[str, Query(max_length=100)],
    trip_id: Annotated[Optional[str], Query(alias="tripId")] = None,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> list[UserSearchResult]:
    """Usernames starting with q, at most 10, as uid and username only. With tripId, leaves out the trip's members
    and marks people who already have a pending invite."""
    return members_service.search_users(db, caller, q, trip_id)
