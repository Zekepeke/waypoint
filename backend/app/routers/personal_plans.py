"""Members' private plans for a trip day (Story 14). Every route is for the caller's own plans: the uid comes from
the auth token and no path or body can name someone else's. None of them changes the group itinerary or the trip's
version (see services/personal_plans.py)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.personal_plans import PersonalPlanOut, PersonalPlansOut, PersonalPlanUpdate
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import personal_plans as service
from recommendation_system.config import RecommenderConfig, get_recommender_config
from app.services.trip_ended import refuse_ended_trip_edits

router = APIRouter(prefix="/trips", tags=["personal-plans"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member."},
    404: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}
DayId = Annotated[date, Path(description="The plan day's date, YYYY-MM-DD.")]


@router.get("/{trip_id}/personal-plans", response_model=PersonalPlansOut, responses=_ERRORS)
def get_my_plans(
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PersonalPlansOut:
    """The caller's own personal plans on this trip, for days the trip still has. Members only."""
    return service.list_my_plans(db, trip.id, caller.uid)


@router.post(
    "/{trip_id}/personal-plans/{day_id}", response_model=PersonalPlanOut, status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
)
def create_my_plan(
    day_id: DayId,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PersonalPlanOut:
    """Start the caller's plan for a day as a copy of the group's. If they already have one it is returned as it is."""
    return service.create_my_plan(db, trip.id, caller.uid, day_id)


@router.put("/{trip_id}/personal-plans/{day_id}", response_model=PersonalPlanOut, responses={**_ERRORS, 422: {"model": ErrorResponse}})
def update_my_plan(
    day_id: DayId,
    payload: PersonalPlanUpdate,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PersonalPlanOut:
    """Replace the visits of the caller's plan for a day (add, remove or retime). Places come from the plan or the
    trip's scored places only."""
    return service.update_my_plan(db, trip.id, caller.uid, day_id, payload, config)


@router.delete("/{trip_id}/personal-plans/{day_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response,
               responses=_ERRORS)
def delete_my_plan(
    day_id: DayId,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Delete the caller's plan for a day: they see the group plan again. Deleting one that isn't there is fine."""
    service.delete_my_plan(db, trip.id, caller.uid, day_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
