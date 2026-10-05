from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import optional_profile, require_profile
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.trips import TripCreate, TripOut
from app.schemas.users import UserOut
from app.services import trips as trips_service

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post(
    "",
    response_model=TripOut,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def create_trip(
    payload: TripCreate,
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Create a new trip owned by the authenticated user."""
    return trips_service.create_trip(db, caller, payload)


@router.get(
    "",
    response_model=list[TripOut],
    responses={
        503: {"model": ErrorResponse},
    },
)
def list_trips(
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> list[TripOut]:
    """List all trips that the caller owns or belongs to."""
    return trips_service.list_user_trips(db, caller)


@router.get(
    "/{trip_id}",
    response_model=TripOut,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_trip(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Fetch details of a specific trip."""
    return trips_service.get_trip(db, caller, trip_id)


@router.delete(
    "/{trip_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def delete_trip(
    trip_id: Annotated[str, Path()],
    caller: UserOut = Depends(optional_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Delete a trip by ID."""
    trips_service.delete_trip(db, caller, trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


