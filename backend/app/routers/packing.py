"""The trip's group packing list (Sprint 3, Story 4). Members only, on every route: someone viewing a public trip
doesn't see or change its packing. Every change answers with the whole list as it now stands; members' open pages
also see it through Firestore (trips/{id}/live/packing). See services/packing.py."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, status
from google.cloud.firestore import Client as FirestoreClient

from app.dependencies import get_weather_service, require_profile, require_trip_role
from app.errors import ErrorResponse
from app.firebase import get_db
from app.schemas.packing import (
    PackedUpdate,
    PackingItemCreate,
    PackingItemsRemove,
    PackingItemUpdate,
    PackingListOut,
    PackingSectionCreate,
)
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import packing as service
from app.services.weather import WeatherService
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.config import RecommenderConfig, get_recommender_config

router = APIRouter(prefix="/trips", tags=["packing"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse, "description": "not_a_member."},
    404: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}
_ITEM_ERRORS: dict[int | str, dict[str, Any]] = {**_ERRORS, 422: {"model": ErrorResponse}}
SectionKey = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$",
                                 description='"everyone", "unassigned", or the id of one of the members\' sections.')]
ItemId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$", description="The item's id.")]


@router.get("/{trip_id}/packing", response_model=PackingListOut, responses=_ERRORS)
def get_packing_list(
    trip: TripOut = Depends(require_trip_role("member")),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """The trip's packing list: empty until a member generates suggestions or adds an item."""
    return service.get_list(db, trip)


@router.post("/{trip_id}/packing/generate", response_model=PackingListOut,
             responses={**_ERRORS, 409: {"model": ErrorResponse, "description": "NO_ITINERARY."}})
async def generate_packing_list(
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    weather_service: WeatherService = Depends(get_weather_service),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PackingListOut:
    """Suggest items from the trip's itinerary, weather, length and travel. Run again after the itinerary changes:
    new suggestions are added, and what members added, edited, assigned or checked off is kept."""
    return await service.generate(db, trip, caller.uid, weather_service, config)


@router.post("/{trip_id}/packing/items", response_model=PackingListOut, status_code=status.HTTP_201_CREATED,
             responses=_ITEM_ERRORS)
def add_packing_item(
    payload: PackingItemCreate,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Add the caller's own item, with a category, a quantity and (optionally) who brings it."""
    return service.add_item(db, trip.id, caller.uid, payload)


@router.patch("/{trip_id}/packing/items/{item_id}", response_model=PackingListOut, responses=_ITEM_ERRORS)
def update_packing_item(
    item_id: ItemId,
    payload: PackingItemUpdate,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Rename an item, change its category or quantity, or say who brings it ("everyone", a member's uid, or null)."""
    return service.update_item(db, trip.id, caller.uid, item_id, payload)


@router.delete("/{trip_id}/packing/items/{item_id}", response_model=PackingListOut, responses=_ERRORS)
def remove_packing_item(
    item_id: ItemId,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Take an item off the list. A removed suggestion isn't suggested again."""
    return service.remove_item(db, trip.id, caller.uid, item_id)


@router.put("/{trip_id}/packing/items/{item_id}/packed", response_model=PackingListOut, responses=_ERRORS)
def set_item_packed(
    item_id: ItemId,
    payload: PackedUpdate,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Check an item off or back on. On an item for everyone, it's the caller's own copy."""
    return service.set_packed(db, trip.id, caller.uid, item_id, payload)


@router.post("/{trip_id}/packing/sections", response_model=PackingListOut, status_code=status.HTTP_201_CREATED,
             responses={**_ITEM_ERRORS, 409: {"model": ErrorResponse, "description": "PACKING_SECTION_EXISTS."}})
def add_packing_section(
    payload: PackingSectionCreate,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Make a section of the group's own ("Camera gear"), next to Everyone, each member and Not assigned."""
    return service.add_section(db, trip.id, caller.uid, payload)


@router.delete("/{trip_id}/packing/sections/{section_key}", response_model=PackingListOut, responses=_ERRORS)
def remove_packing_section(
    section_key: SectionKey,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Delete a section and everything in it: "everyone", "unassigned", or one of the members' own sections."""
    return service.remove_section(db, trip.id, caller.uid, section_key)


# POST, not DELETE: it carries a body (the ids), which DELETE requests often lose on the way.
@router.post("/{trip_id}/packing/items/remove", response_model=PackingListOut, responses=_ITEM_ERRORS)
def remove_packing_items(
    payload: PackingItemsRemove,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> PackingListOut:
    """Take several items off the list at once (a whole category of a section). Ids already gone are skipped."""
    return service.remove_items(db, trip.id, caller.uid, payload)
