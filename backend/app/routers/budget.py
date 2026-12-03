"""The group budget (Sprint 3, Story 6): what the trip costs the group and each member, how they share rooms, the
expenses they split and paying each other back. Members only: someone viewing a public trip sees none of it.
See services/trip_costs.py (the estimate), services/rooms.py and services/group_budget.py."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import UploadFile
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings
from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import AttachmentTooLarge, ErrorResponse
from app.rate_limit import limit_chat_uploads
from app.firebase import get_db
from app.repositories import trip_versions
from app.schemas.budget import TripCostEstimate
from app.schemas.expenses import ExpenseIn, ExpenseOut, GroupBudgetOut, ReceiptRead, SettlementIn, SettlementOut
from app.schemas.trips import RoomsUpdate, TripOut
from app.schemas.users import UserOut
from app.services import group_budget, receipt_scan
from app.services import rooms as rooms_service
from app.services import trip_costs
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.api import service as recommender_service
from trip_assistant.api.attachments import _declared_too_large
from trip_assistant.api.dependencies import get_json_completer
from trip_assistant.attachments.sniff import MAX_BYTES
from trip_assistant.llm.client import JSONCompleter

router = APIRouter(prefix="/trips", tags=["budget"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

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


DocId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


@router.get("/{trip_id}/budget", response_model=GroupBudgetOut, responses=_ERRORS)
def get_budget(
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> GroupBudgetOut:
    """The Budget page: the group's estimated total and each member's share (hotels split by room), the expenses,
    each person's balance and the fewest payments that settle everyone up, with Venmo/PayPal links."""
    recommender_service.wait_for_pending_save_sync(trip.id)
    return group_budget.group_budget(db, trip, caller)


@router.post("/{trip_id}/expenses", response_model=ExpenseOut, status_code=201, responses=_ERRORS)
def add_expense(
    payload: ExpenseIn,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> ExpenseOut:
    """Add an expense (any member), split equally among the people picked, by amounts or percentages (which must
    add up: 422 SPLIT_MISMATCH), or by receipt items with tax and tip shared in proportion."""
    return group_budget.add_expense(db, trip, caller, payload)


@router.put("/{trip_id}/expenses/{expense_id}", response_model=ExpenseOut, responses=_ERRORS)
def update_expense(
    payload: ExpenseIn,
    expense_id: DocId,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> ExpenseOut:
    """Change an expense: whoever added or paid for it, or the trip's owner (403 NOT_EXPENSE_OWNER otherwise)."""
    return group_budget.update_expense(db, trip, caller, expense_id, payload)


@router.delete("/{trip_id}/expenses/{expense_id}", status_code=204, responses=_ERRORS)
def delete_expense(
    expense_id: DocId,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    group_budget.delete_expense(db, trip, caller, expense_id)
    return Response(status_code=204)


@router.post("/{trip_id}/settlements", response_model=SettlementOut, status_code=201, responses=_ERRORS)
def add_settlement(
    payload: SettlementIn,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> SettlementOut:
    """Mark a payment back as made ("Mark as paid"), clearing that much of the balance: either person in it, or
    the trip's owner."""
    return group_budget.add_settlement(db, trip, caller, payload)


@router.delete("/{trip_id}/settlements/{settlement_id}", status_code=204, responses=_ERRORS)
def delete_settlement(
    settlement_id: DocId,
    trip: TripOut = Depends(require_trip_role("member")),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> Response:
    """Undo a payment marked by mistake."""
    group_budget.delete_settlement(db, trip, caller, settlement_id)
    return Response(status_code=204)


@router.post(
    "/{trip_id}/receipts/read",
    response_model=ReceiptRead,
    responses={**_ERRORS, 413: {"model": ErrorResponse}, 415: {"model": ErrorResponse}, 429: {"model": ErrorResponse},
               503: {"model": ErrorResponse, "description": "The model reading it is busy: try again in a minute."}},
    openapi_extra={"requestBody": {"content": {"multipart/form-data": {"schema": {
        "type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}}}}},
)
async def read_receipt(
    request: Request,
    trip: TripOut = Depends(require_trip_role("member")),
    _: UserOut = Depends(limit_chat_uploads),
    completer: JSONCompleter = Depends(get_json_completer),
    settings: Settings = Depends(get_settings),
) -> ReceiptRead:
    """A receipt photo or PDF read into its items, tax, tip and total, with what doesn't add up flagged, for the
    member to check, assign to people and save as an expense split by items. Nothing is saved (not the photo
    either)."""
    if _declared_too_large(request):
        raise AttachmentTooLarge()
    upload = (await request.form()).get("file")
    if not isinstance(upload, UploadFile):
        raise RequestValidationError([{"type": "value_error", "loc": ("body", "file"),
                                       "msg": "Send the receipt as `file`.", "input": None}])
    data = await upload.read(MAX_BYTES + 1)  # one byte past the cap is enough to know it's over
    return await receipt_scan.read_receipt(data, trip, completer, settings.groq_extract_model)
