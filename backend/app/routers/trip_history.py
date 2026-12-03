"""A trip's version history: owners and editors list its versions, preview one, and restore it."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.trip_history import TripVersionPreviewOut, TripVersionRestoreOut, TripVersionsOut
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import trip_history as history_service
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.api import service as recommender_service

router = APIRouter(prefix="/trips", tags=["trip history"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member: only the trip's owner and editors see its history."},
    404: {"model": ErrorResponse, "description": "TRIP_NOT_FOUND or version_not_found."},
    503: {"model": ErrorResponse},
}

VersionNumber = Annotated[int, Path(ge=0)]


@router.get("/{trip_id}/versions", response_model=TripVersionsOut, responses=_ERRORS)
def list_trip_versions(
    trip: TripOut = Depends(require_trip_role("editor")),
    db: FirestoreClient = Depends(get_db),
) -> TripVersionsOut:
    """Every version of the trip, newest first (the first is the trip as it is now), each with who made it, when,
    and what it changed. Owners and editors only."""
    recommender_service.wait_for_pending_save_sync(trip.id)  # a plan still saving is the newest version
    return history_service.list_versions(db, trip.id)


@router.get(
    "/{trip_id}/versions/{version}",
    response_model=TripVersionPreviewOut,
    responses={**_ERRORS, 400: {"model": ErrorResponse, "description": "version_is_current"}},
)
def preview_trip_version(
    version: VersionNumber,
    trip: TripOut = Depends(require_trip_role("editor")),
    db: FirestoreClient = Depends(get_db),
) -> TripVersionPreviewOut:
    """An earlier version and how it differs from the trip now, for the planner's preview. Changes nothing."""
    return history_service.preview_version(db, trip.id, version)


@router.post(
    "/{trip_id}/versions/{version}/restore",
    response_model=TripVersionRestoreOut,
    responses={
        **_ERRORS,
        400: {"model": ErrorResponse, "description": "version_is_current, or expected_version_required."},
        409: {"model": ErrorResponse, "description": "trip_conflict: the trip changed since expectedVersion."},
    },
)
def restore_trip_version(
    version: VersionNumber,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripVersionRestoreOut:
    """Restore an earlier version: the trip changes to it as a new version, so the versions it replaced stay listed
    and the restore can be undone by restoring the one before it. Owners and editors only; 409 trip_conflict if the
    trip is no longer at expectedVersion. Other members' open planners pick it up through live/state."""
    recommender_service.wait_for_pending_save_sync(trip.id)  # a generation still saving bumps the version first
    new_version = history_service.restore_version(db, trip.id, version, expected_version, caller.uid)
    return TripVersionRestoreOut(version=new_version)
