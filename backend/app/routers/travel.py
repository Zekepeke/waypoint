"""Traveling mode (Sprint 3, Story 5): starting a trip, checking off and finishing its days, and reviewing the places
visited. Members only (someone viewing a public trip doesn't see any of it); starting it takes an owner or editor.
See services/travel.py."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.travel import CheckoffScope, PlaceReviewIn, PlaceReviewsOut, TravelStateOut, TripReviewIn, TripReviewsOut
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import travel as service
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.api import service as recommender_service

router = APIRouter(prefix="/trips", tags=["travel"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member, or not an editor."},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
}
DayNumber = Annotated[int, Path(ge=1, le=60, description="The trip day, 1 = its first.")]
ActivityKey = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,512}$",
                                  description='The activity: its place id, "pin-{pinnedId}", or "act-{day}-{n}".')]
Scope = Annotated[CheckoffScope, Query(description='"group" for the trip\'s shared plan, "mine" for your own plan of the day.')]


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


@router.get("/{trip_id}/travel", response_model=TravelStateOut, responses=_ERRORS)
def get_travel_state(
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TravelStateOut:
    """Where the trip is (status, current day, the days finished) and what's checked off: the group's plan, and
    the caller's own plans."""
    return service.get_state(db, trip, caller.uid)


@router.put("/{trip_id}/travel/checkoffs/{day}/{activity_key}", response_model=TravelStateOut, responses=_ERRORS)
def check_off_activity(
    day: DayNumber,
    activity_key: ActivityKey,
    scope: Scope = "group",
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TravelStateOut:
    """Check off an activity of the current day, with the time (any member). 409 DAY_LOCKED on a finished or later
    day, 404 ACTIVITY_NOT_FOUND if it isn't on that day's plan."""
    return service.check_off(db, trip, caller, day, activity_key, scope)


@router.delete("/{trip_id}/travel/checkoffs/{day}/{activity_key}", response_model=TravelStateOut, responses=_ERRORS)
def uncheck_activity(
    day: DayNumber,
    activity_key: ActivityKey,
    scope: Scope = "group",
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TravelStateOut:
    """Undo a check-off on the current day. 409 DAY_LOCKED on a finished or later day."""
    return service.uncheck(db, trip, caller, day, activity_key, scope)


@router.get("/{trip_id}/reviews", response_model=PlaceReviewsOut, responses=_ERRORS)
def list_place_reviews(
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
) -> PlaceReviewsOut:
    """Every review of the trip's places, newest first, with each place's average stars."""
    return service.list_reviews(db, trip)


@router.put("/{trip_id}/reviews/{activity_key}", response_model=PlaceReviewsOut,
            responses={**_ERRORS, 422: {"model": ErrorResponse}})
def save_place_review(
    payload: PlaceReviewIn,
    activity_key: ActivityKey,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PlaceReviewsOut:
    """Write or edit your rating of a place (1-5 whole stars, and text if you like): one you've checked off, or any
    place on the group's plan (409 NOT_CHECKED_OFF otherwise). Still open once the trip is completed."""
    return service.save_review(db, trip, caller, activity_key, payload)


@router.delete("/{trip_id}/reviews/{activity_key}", response_model=PlaceReviewsOut, responses=_ERRORS)
def delete_place_review(
    activity_key: ActivityKey,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PlaceReviewsOut:
    """Delete your own review of a place. 404 PLACE_REVIEW_NOT_FOUND if you haven't reviewed it."""
    return service.delete_review(db, trip, caller, activity_key)


@router.get("/{trip_id}/trip-review", response_model=TripReviewsOut, responses=_ERRORS)
def list_trip_reviews(
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripReviewsOut:
    """Every member's rating of the whole trip, the group's average, and your own (null until you've rated it)."""
    return service.list_trip_reviews(db, trip, caller.uid)


@router.put("/{trip_id}/trip-review", response_model=TripReviewsOut,
            responses={**_ERRORS, 422: {"model": ErrorResponse}})
def save_trip_review(
    payload: TripReviewIn,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripReviewsOut:
    """Rate the whole trip (1-5 whole stars, and closing thoughts if you like). Needed before you end it; still open
    once it has ended. 409 TRIP_NOT_TRAVELING while it's still being planned."""
    return service.save_trip_review(db, trip, caller, payload)
