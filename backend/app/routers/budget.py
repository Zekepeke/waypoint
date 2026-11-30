"""The group budget (Sprint 3, Story 6): what the trip costs the group and each member, how they share rooms, the
expenses they split and paying each other back. Members only: someone viewing a public trip sees none of it.
See services/trip_costs.py (the estimate), services/rooms.py and services/group_budget.py."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.repositories import trip_versions
from app.schemas.budget import TripCostEstimate
from app.schemas.trips import RoomsUpdate, TripOut
from app.schemas.users import UserOut
from app.services import rooms as rooms_service
from app.services import trip_costs
from recommendation_system.api import service as recommender_service

router = APIRouter(prefix="/trips", tags=["budget"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member, or not allowed to change it."},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}


@router.get("/{trip_id}/cost-estimate", response_model=TripCostEstimate, responses=_ERRORS)
def get_cost_estimate(
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
) -> TripCostEstimate:
    """What the trip comes to for the group and for each member: the plan's estimate with the trip's flights and
    hotels, each room's price split among the people in it."""
    recommender_service.wait_for_pending_save_sync(trip.id)
    return trip_costs.estimate(trip, trip_costs.current_summary(db, trip))


@router.put("/{trip_id}/rooms", response_model=TripCostEstimate, responses=_ERRORS)
async def put_rooms(
    payload: RoomsUpdate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripCostEstimate:
    """Arrange who shares a room (owners and editors): every member in exactly one room (422 INVALID_ROOMS if not).
    409 trip_conflict if the trip changed since expectedVersion. Answers with the estimate as the rooms now split it."""
    rooms = rooms_service.check_rooms(payload.rooms, list(trip.trip_members))
    stored = [r.model_dump(by_alias=True, mode="json") for r in rooms]
    version = await asyncio.to_thread(trip_versions.mutate_trip, db, trip.id, expected_version, caller.uid,
                                      lambda transaction, trip_ref, data: {"rooms": stored}, label="Arranged the rooms")
    trip_costs.cost_changed(db, trip.id)
    arranged = trip.model_copy(update={"rooms": rooms})
    summary = await asyncio.to_thread(trip_costs.current_summary, db, arranged)
    return trip_costs.estimate(arranged, summary).model_copy(update={"trip_version": version})
