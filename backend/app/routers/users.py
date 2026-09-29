from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import AuthenticatedUser, verify_token
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.users import UserCreate, UserOut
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
