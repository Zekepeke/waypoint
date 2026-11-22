"""Importing bookings from a confirmation (Sprint 3 Story 8):

  POST   /trips/{tripId}/bookings/read        multipart `file` (a PDF or screenshot), or JSON {"text"} (a pasted
                                              email): the bookings in it, for the traveler to check and correct
  POST   /trips/{tripId}/bookings             save a checked booking: pinned at its time, the day made room for it
  DELETE /trips/{tripId}/bookings/{itemId}    remove one, and its stop

Owners and editors only; saving and removing take expectedVersion (409 trip_conflict when stale). Reading saves
nothing (app/services/booking_import.py); saving and removing are pinned items of kind "booking"
(app/services/bookings.py).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.exceptions import RequestValidationError
from google.cloud.firestore import Client as FirestoreClient
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile  # what request.form() gives (FastAPI's is a subclass)

from app.config import Settings, get_settings
from app.dependencies import require_expected_version, require_profile, require_trip_role
from app.errors import AttachmentTooLarge, ErrorResponse
from app.firebase import get_db
from app.rate_limit import limit_chat_uploads
from app.schemas.bookings import BookingCreate, BookingsRead, BookingText
from app.schemas.pinned_items import PinnedItemAdded, PinnedItemRemoved
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import booking_import as service
from app.services import bookings as saving
from app.services.trip_ended import refuse_ended_trip_edits
from recommendation_system.api import service as plan_service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.places import PlacesClient
from recommendation_system.schemas.must_visit import MustVisitOption
from trip_assistant.api.attachments import _declared_too_large
from trip_assistant.api.dependencies import get_json_completer
from trip_assistant.attachments.sniff import MAX_BYTES
from trip_assistant.llm.client import JSONCompleter

router = APIRouter(prefix="/trips", tags=["bookings"], dependencies=[Depends(refuse_ended_trip_edits)])

TripPlaceSearch = Callable[[TripOut, str], Awaitable[Sequence[MustVisitOption]]]


def get_trip_place_search(
    caller: UserOut = Depends(require_profile),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> TripPlaceSearch:
    """Places matching a name on the trip: the trip page's must-visit search, called as the route function (Photon,
    free; the trip's area is cached after the first search)."""
    from recommendation_system.api.locations import search_must_visit
    from recommendation_system.schemas.must_visit import MustVisitSearchRequest
    from recommendation_system.schemas.request import StopInput

    async def search(trip: TripOut, query: str) -> Sequence[MustVisitOption]:
        body = MustVisitSearchRequest(
            trip_type=trip.trip_type, stops=[StopInput(place_id=s.place_id, name=s.name) for s in trip.stops],
            round_trip=trip.is_round_trip, detour_km=trip.preferences.detour_km, q=query[:100])
        return (await search_must_visit(body, caller, client, config)).items

    return search


def _invalid(message: str) -> RequestValidationError:
    return RequestValidationError([{"type": "value_error", "loc": ("body",), "msg": message, "input": None}])


@router.post(
    "/{trip_id}/bookings/read",
    response_model=BookingsRead,
    responses={
        401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse},
        413: {"model": ErrorResponse}, 415: {"model": ErrorResponse}, 429: {"model": ErrorResponse},
        422: {"model": ErrorResponse, "description": "The file couldn't be read, or no file or text was sent."},
        503: {"model": ErrorResponse, "description": "The model reading it is busy: try again in a minute."},
    },
    openapi_extra={"requestBody": {"content": {
        "multipart/form-data": {"schema": {"type": "object", "properties": {"file": {"type": "string",
                                                                                  "format": "binary"}}}},
        "application/json": {"schema": {"type": "object", "required": ["text"],
                                         "properties": {"text": {"type": "string", "maxLength": 20000}}}},
    }}},
)
async def read_booking(
    request: Request,
    trip: TripOut = Depends(require_trip_role("editor")),
    _: UserOut = Depends(limit_chat_uploads),
    completer: JSONCompleter = Depends(get_json_completer),
    search: TripPlaceSearch = Depends(get_trip_place_search),
    settings: Settings = Depends(get_settings),
) -> BookingsRead:
    """The bookings in a confirmation: each one's type, title, date, start and end, confirmation number and place
    (matched to a real place when it can be). Empty `bookings` when it has none. Nothing is saved."""
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        if _declared_too_large(request):
            raise AttachmentTooLarge()
        upload = (await request.form()).get("file")
        if not isinstance(upload, UploadFile):
            raise _invalid("Send the confirmation as `file`.")
        data = await upload.read(MAX_BYTES + 1)  # one byte past the cap is enough to know it's over
        found = await service.read_booking_file(data, trip, completer, settings.groq_extract_model,
                                                settings.groq_fallback_model)
    else:
        try:
            body = BookingText.model_validate(await request.json())
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        except ValueError as exc:  # not JSON at all
            raise _invalid("Send a file, or the confirmation's text as {\"text\": ...}.") from exc
        found = await service.read_booking_text(body.text, trip, completer, settings.groq_extract_model,
                                                settings.groq_fallback_model)
    found.bookings = await service.locate(found.bookings, partial(search, trip))
    return found


_EDIT_ERRORS = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse, "description": "trip_conflict: the trip changed since expectedVersion."},
    503: {"model": ErrorResponse},
}


@router.post(
    "/{trip_id}/bookings",
    response_model=PinnedItemAdded,
    status_code=201,
    responses={**_EDIT_ERRORS,
               400: {"model": ErrorResponse, "description": "already_pinned: this booking was saved before."},
               422: {"model": ErrorResponse, "description": (
                   "outside_trip_dates, invalid_time, pinned_overlap, must_visit_overlap or venue_unreachable. "
                   "Nothing is saved.")}},
)
async def save_booking(
    body: BookingCreate,
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PinnedItemAdded:
    """Save a booking the traveler checked: pinned on its day at its time (a hotel at check-in; an overnight flight
    from departure to the end of its day), the stops it overlaps back in the suggestions (listed in `displaced`) and
    an overlapped meal moved or dropped. Nothing is searched or planned again. A flight landing on the trip's first
    day becomes the trip's flight in place of the one suggested (`replacedFlight`)."""
    await plan_service.wait_for_pending_save(trip.id)  # a generation still saving: its days come first
    return await run_in_threadpool(partial(
        saving.save_booking, db, trip.id, body, caller_uid=caller.uid, expected_version=expected_version,
        config=config))


@router.delete(
    "/{trip_id}/bookings/{item_id}",
    response_model=PinnedItemRemoved,
    responses=_EDIT_ERRORS,
)
async def remove_booking(
    item_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,128}$")],
    trip: TripOut = Depends(require_trip_role("editor")),
    expected_version: int = Depends(require_expected_version),
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PinnedItemRemoved:
    """Remove an imported booking and its stop, and put back the stops and meals it made way for where they still
    fit, at their times (`restored`, each with `whyNot` when it couldn't go back: its time is taken now, the
    traveler added it elsewhere since, or the plan was made again since). 404 pinned_item_not_found for anything
    that isn't a booking. A booked flight that was the trip's flight gives way to the one suggested again
    (`flightRestored`)."""
    await plan_service.wait_for_pending_save(trip.id)
    return await run_in_threadpool(partial(
        saving.remove_booking, db, trip.id, item_id, caller_uid=caller.uid, expected_version=expected_version,
        config=config))
