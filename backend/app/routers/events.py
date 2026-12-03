"""Events near a trip day (Story 10). Any member of the trip; see services/events/service.py."""

from __future__ import annotations

from datetime import date as Date
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings
from app.dependencies import require_trip_role
from app.errors import ErrorResponse, PinnedOutsideTripDates
from app.firebase import get_db
from app.schemas.events import EventsResponse
from app.schemas.trips import TripOut
from app.services.events import service
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.places.http import shared_http

router = APIRouter(prefix="/trips", tags=["events"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits


def get_events_http() -> httpx.AsyncClient:
    """The HTTP client for Ticketmaster (tests swap in a mock transport)."""
    return shared_http()


@router.get(
    "/{trip_id}/events",
    response_model=EventsResponse,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
               422: {"model": ErrorResponse, "description": "outside_trip_dates"}},
)
async def list_day_events(
    day: Annotated[Date, Query(alias="date", description="A day of the trip, YYYY-MM-DD.")],
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
    http: httpx.AsyncClient = Depends(get_events_http),
) -> EventsResponse:
    """Events within 25 miles of where the trip is that day, starting that day (local time), from Ticketmaster.
    When events can't be had (no key, the provider failed), the list is empty with `available` false and a reason."""
    if not trip.start_date <= day <= trip.end_date:
        raise PinnedOutsideTripDates(f"{day.isoformat()} isn't one of this trip's days "
                                     f"({trip.start_date.isoformat()} to {trip.end_date.isoformat()}).")
    return await service.events_for_day(db, trip.id, day, settings=settings, http=http)
