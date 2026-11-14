"""Route for sharing a file with the trip's assistant:

  POST /trips/{tripId}/assistant/attachments     multipart `file`; read now, referenced by id when asking

Trip members only. The file's kind is decided from its content (an image, a PDF or a .ics calendar file) and it may
be up to 10 MB; anything else is a clear error before anything is read. What's read from it is kept, private to
whoever shared it (trip_assistant/attachments); the file itself isn't.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.errors import AttachmentTooLarge, ErrorResponse
from app.rate_limit import limit_chat_uploads
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from trip_assistant.api.dependencies import get_attachment_store, get_json_completer, require_trip_member
from trip_assistant.api.router import _ERRORS
from trip_assistant.api.schemas import AttachmentOut
from trip_assistant.attachments.repository import AttachmentStore
from trip_assistant.attachments.service import read_attachment
from trip_assistant.attachments.sniff import MAX_BYTES
from trip_assistant.llm.client import JSONCompleter
from app.services.trip_ended import refuse_ended_trip_edits

router = APIRouter(prefix="/trips", tags=["assistant"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_MULTIPART_OVERHEAD = 64 * 1024  # the form's boundaries and headers around the file


def _declared_too_large(request: Request) -> bool:
    length: Optional[str] = request.headers.get("content-length")
    return length is not None and length.isdigit() and int(length) > MAX_BYTES + _MULTIPART_OVERHEAD


@router.post(
    "/{trip_id}/assistant/attachments",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
    responses={**_ERRORS, 413: {"model": ErrorResponse}, 415: {"model": ErrorResponse},
               422: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)
async def share_file(
    request: Request,
    file: UploadFile = File(...),
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(limit_chat_uploads),
    store: AttachmentStore = Depends(get_attachment_store),
    completer: JSONCompleter = Depends(get_json_completer),
    settings: Settings = Depends(get_settings),
) -> AttachmentOut:
    if _declared_too_large(request):
        raise AttachmentTooLarge()
    data = await file.read(MAX_BYTES + 1)  # one byte past the cap is enough to know it's over
    attachment = await read_attachment(data, file.filename, trip, caller.uid, completer, settings.groq_extract_model)
    await run_in_threadpool(store.create, attachment)
    return AttachmentOut.of(attachment)
