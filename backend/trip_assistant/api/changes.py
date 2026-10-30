"""Routes for the trip assistant's proposed changes (change sets), which the traveler previews in the chat:

  POST /trips/{tripId}/assistant/changes/{id}/apply     write it to the trip (owners and editors)
  POST /trips/{tripId}/assistant/changes/{id}/discard   drop it; the trip is untouched
  POST /trips/{tripId}/assistant/changes/{id}/undo      put back what applying it replaced (owners and editors)

A change is private to the member it was proposed to, like its conversation: anyone else is told it doesn't exist.
Applying refuses (409) when the trip changed after the proposal, undoing when it changed after the change was
applied, and both when the change isn't in the state they need. None of these call the model.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from fastapi.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.dependencies import require_profile
from app.errors import ChangeNotFound
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from recommendation_system.api import service as plan_service
from recommendation_system.config import RecommenderConfig, get_recommender_config
from app.rate_limit import limit_generation
from trip_assistant.api.dependencies import get_change_store, get_trip_writer, require_trip_editor, require_trip_member
from trip_assistant.api.router import _ERRORS
from trip_assistant.api.schemas import ChangeId, ChangeSetOut
from trip_assistant.changes.models import ChangeSet
from trip_assistant.changes.repository import ChangeStore
from trip_assistant.changes.service import (
    TripWriter,
    apply_decision,
    apply_trip_change,
    discard_decision,
    touched_places,
    undo_decision,
)

router = APIRouter(prefix="/trips", tags=["assistant"])

_DECISION_ERRORS = {**_ERRORS, 409: _ERRORS[404]}


def _mine(store: ChangeStore, trip_id: str, change_id: str, uid: str) -> ChangeSet:
    change = store.get(trip_id, change_id)
    if change is None or change.created_by != uid:
        raise ChangeNotFound()
    return change


@router.post("/{trip_id}/assistant/changes/{change_id}/apply", response_model=ChangeSetOut,
             responses=_DECISION_ERRORS)
async def apply_change(
    change_id: Annotated[ChangeId, Path()],
    trip: TripOut = Depends(require_trip_editor),
    caller: UserOut = Depends(require_profile),
    store: ChangeStore = Depends(get_change_store),
    config: RecommenderConfig = Depends(get_recommender_config),
    write: TripWriter = Depends(get_trip_writer),
    settings: Settings = Depends(get_settings),
) -> ChangeSetOut:
    """Apply the change as proposed, after checking the trip hasn't changed since. An itinerary edit is one
    transaction; a settings change is written through the trip's own routes and the trip planned again (counted as
    a generation), put back if that fails. What it replaces is kept for Undo. The trip page then reloads."""
    proposed = await run_in_threadpool(_mine, store, trip.id, change_id, caller.uid)
    await plan_service.wait_for_pending_save(trip.id)  # a plan still being saved isn't the one it was made against
    if proposed.replans:
        limit_generation(caller, settings)
        return ChangeSetOut.of(await apply_trip_change(store, trip.id, change_id, caller.uid, write))
    change = await run_in_threadpool(
        store.transact, trip.id, change_id, apply_decision(caller.uid, config), rec_ids=touched_places)
    return ChangeSetOut.of(change)


@router.post("/{trip_id}/assistant/changes/{change_id}/discard", response_model=ChangeSetOut,
             responses=_DECISION_ERRORS)
async def discard_change(
    change_id: Annotated[ChangeId, Path()],
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ChangeStore = Depends(get_change_store),
) -> ChangeSetOut:
    """Drop a proposed change. Nothing about the trip changes."""
    await run_in_threadpool(_mine, store, trip.id, change_id, caller.uid)
    change = await run_in_threadpool(store.transact, trip.id, change_id, discard_decision())
    return ChangeSetOut.of(change)


@router.post("/{trip_id}/assistant/changes/{change_id}/undo", response_model=ChangeSetOut,
             responses=_DECISION_ERRORS)
async def undo_change(
    change_id: Annotated[ChangeId, Path()],
    trip: TripOut = Depends(require_trip_editor),
    caller: UserOut = Depends(require_profile),
    store: ChangeStore = Depends(get_change_store),
) -> ChangeSetOut:
    """Put the trip back exactly as it was before the change was applied: the days it replaced and the places'
    statuses. Refused if anything changed since, so a newer edit is never thrown away. The trip page then reloads."""
    await run_in_threadpool(_mine, store, trip.id, change_id, caller.uid)
    await plan_service.wait_for_pending_save(trip.id)
    change = await run_in_threadpool(store.transact, trip.id, change_id, undo_decision(caller.uid),
                                     rec_ids=touched_places)
    return ChangeSetOut.of(change)
