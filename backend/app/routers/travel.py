"""Traveling mode (Sprint 3, Story 5): starting a trip and finishing its days. See services/travel.py."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import travel as service
from recommendation_system.api import service as recommender_service

router = APIRouter(prefix="/trips", tags=["travel"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member, or not an editor."},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}
DayNumber = Annotated[int, Path(ge=1, le=60, description="The trip day, 1 = its first.")]


@router.post("/{trip_id}/start", response_model=TripOut, responses=_ERRORS)
def start_trip(
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Start the trip (owners and editors): its status goes from planning to traveling and it opens on day 1. 409
    TRIP_ALREADY_STARTED if it's already traveling, trip_conflict if it's no longer at expectedVersion."""
    recommender_service.wait_for_pending_save_sync(trip.id)  # a generation still saving bumps the version first
    return service.start_trip(db, trip, caller, expected_version)


@router.post("/{trip_id}/travel/days/{day}/finish", response_model=TripOut, responses=_ERRORS)
def finish_day(
    day: DayNumber,
    trip: TripOut = Depends(require_trip_role("member")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """Finish the trip's current day (any member): it's locked and the trip moves to the next day, or is completed
    after its last. 409 DAY_NOT_CURRENT for any day but the current one, TRIP_NOT_TRAVELING before it's started."""
    return service.finish_day(db, trip, caller, day, expected_version)
