"""Pinned items on a trip (Story 10): events at a fixed time, each a stop in its day. Owners and editors only; every
route takes expectedVersion (409 trip_conflict when stale). See services/pinned_items.py."""

from __future__ import annotations

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.pinned_items import PinnedItemAdded, PinnedItemCreate, PinnedItemRemoved
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import pinned_items as service
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.api import service as plan_service
from recommendation_system.config import RecommenderConfig, get_recommender_config

router = APIRouter(prefix="/trips", tags=["pinned-items"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse, "description": "trip_conflict: the trip changed since expectedVersion."},
    503: {"model": ErrorResponse},
}


@router.post(
    "/{trip_id}/pinned-items",
    response_model=PinnedItemAdded,
    status_code=201,
    responses={**_ERRORS, 422: {"model": ErrorResponse, "description": (
        "outside_trip_dates, invalid_time, pinned_overlap or must_visit_overlap. Nothing is saved.")}},
)
async def add_pinned_item(
    body: PinnedItemCreate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PinnedItemAdded:
    """Pin an item (an event) to a day of the trip at its time. Its stop goes into that day's plan; the stops it
    overlaps go back to the suggestions (listed in `displaced`), and an overlapped meal moves within its window or is
    dropped. Nothing is searched or planned again."""
    await plan_service.wait_for_pending_save(trip.id)  # a generation still saving: its days come first
    return await run_in_threadpool(partial(
        service.add_pinned_item, db, trip.id, body, caller_uid=caller.uid, expected_version=expected_version,
        config=config))


@router.delete(
    "/{trip_id}/pinned-items/{item_id}",
    response_model=PinnedItemRemoved,
    responses=_ERRORS,
)
async def remove_pinned_item(
    item_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,128}$")],
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PinnedItemRemoved:
    """Remove a pinned item and its stop. Nothing else in the plan changes."""
    await plan_service.wait_for_pending_save(trip.id)
    return await run_in_threadpool(partial(
        service.remove_pinned_item, db, trip.id, item_id, caller_uid=caller.uid, expected_version=expected_version))
