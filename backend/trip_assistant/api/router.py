"""Routes for a trip's assistant: conversations (private to the member who started them) and their messages.

  POST   /trips/{tripId}/assistant/conversations                       start one
  GET    /trips/{tripId}/assistant/conversations                       mine on this trip, newest first
  GET    /trips/{tripId}/assistant/conversations/{id}                  with its messages
  PATCH  /trips/{tripId}/assistant/conversations/{id}                  rename
  DELETE /trips/{tripId}/assistant/conversations/{id}
  POST   /trips/{tripId}/assistant/conversations/{id}/messages         ask; the answer streams back (agent/events.py)

Trip members only. Anything that fails before the answer starts (auth, membership, validation, rate limit) is an
ordinary JSON error; once streaming, failures arrive as an `error` event.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings
from app.dependencies import require_profile
from app.errors import ConversationNotFound, ErrorResponse
from app.firebase import get_db
from app.rate_limit import limit_chat_messages
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from trip_assistant.agent.events import ASSISTANT_ERROR, TurnFailed, encode_event, encode_sse
from trip_assistant.agent.loop import TurnCompleted, run_turn
from trip_assistant.api.dependencies import (
    get_conversation_store,
    get_llm_client,
    get_token_budget,
    get_tool_registry,
    require_trip_member,
)
from trip_assistant.api.schemas import (
    ConversationDetailOut,
    ConversationId,
    ConversationOut,
    CreateConversationIn,
    MessageOut,
    RenameConversationIn,
    SendMessageIn,
    title_from_message,
    visible_messages,
)
from trip_assistant.conversations.models import Conversation
from trip_assistant.conversations.repository import ConversationStore
from trip_assistant.llm.client import LLMClient
from trip_assistant.llm.usage import TokenBudget
from trip_assistant.prompts.builder import build_messages, format_local_time, history_window_start
from trip_assistant.prompts.context_block import render_trip_basics
from trip_assistant.prompts.system import SYSTEM_RULES
from trip_assistant.tools.registry import ToolContext, ToolRegistry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/trips", tags=["assistant"])

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


def _owned(store: ConversationStore, trip_id: str, conversation_id: str, uid: str) -> Conversation:
    """The conversation if the caller started it. Someone else's is reported missing: conversations are private."""
    conversation = store.get(trip_id, conversation_id)
    if conversation is None or conversation.owner_uid != uid:
        raise ConversationNotFound()
    return conversation


@router.post(
    "/{trip_id}/assistant/conversations",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
)
def create_conversation(
    payload: CreateConversationIn,
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ConversationStore = Depends(get_conversation_store),
) -> ConversationOut:
    return ConversationOut.of(store.create(trip.id, caller.uid, payload.title))


@router.get("/{trip_id}/assistant/conversations", response_model=list[ConversationOut], responses=_ERRORS)
def list_conversations(
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ConversationStore = Depends(get_conversation_store),
) -> list[ConversationOut]:
    return [ConversationOut.of(conversation) for conversation in store.list_for_owner(trip.id, caller.uid)]


@router.get(
    "/{trip_id}/assistant/conversations/{conversation_id}",
    response_model=ConversationDetailOut,
    responses=_ERRORS,
)
def get_conversation(
    conversation_id: Annotated[ConversationId, Path()],
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ConversationStore = Depends(get_conversation_store),
) -> ConversationDetailOut:
    conversation = _owned(store, trip.id, conversation_id, caller.uid)
    messages = store.list_messages(trip.id, conversation_id)
    return ConversationDetailOut(conversation=ConversationOut.of(conversation), messages=visible_messages(messages))


@router.patch(
    "/{trip_id}/assistant/conversations/{conversation_id}",
    response_model=ConversationOut,
    responses=_ERRORS,
)
def rename_conversation(
    conversation_id: Annotated[ConversationId, Path()],
    payload: RenameConversationIn,
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ConversationStore = Depends(get_conversation_store),
) -> ConversationOut:
    _owned(store, trip.id, conversation_id, caller.uid)
    return ConversationOut.of(store.rename(trip.id, conversation_id, payload.title))


@router.delete(
    "/{trip_id}/assistant/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
)
def delete_conversation(
    conversation_id: Annotated[ConversationId, Path()],
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ConversationStore = Depends(get_conversation_store),
) -> Response:
    _owned(store, trip.id, conversation_id, caller.uid)
    store.delete(trip.id, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{trip_id}/assistant/conversations/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={**_ERRORS, 200: {"content": {"text/event-stream": {}}}, 422: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)
async def send_message(
    conversation_id: Annotated[ConversationId, Path()],
    payload: SendMessageIn,
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(limit_chat_messages),
    store: ConversationStore = Depends(get_conversation_store),
    llm: LLMClient = Depends(get_llm_client),
    registry: ToolRegistry = Depends(get_tool_registry),
    budget: TokenBudget = Depends(get_token_budget),
    settings: Settings = Depends(get_settings),
    db: FirestoreClient = Depends(get_db),
) -> StreamingResponse:
    conversation = await run_in_threadpool(_owned, store, trip.id, conversation_id, caller.uid)
    turn_starts = conversation.turn_starts
    from_seq = turn_starts[history_window_start(len(turn_starts))] if turn_starts else 0
    history = await run_in_threadpool(store.list_messages, trip.id, conversation_id, from_seq=from_seq)
    local_time = format_local_time(payload.client_now)
    prompt = build_messages(
        rules=SYSTEM_RULES,
        trip_section=render_trip_basics(trip),
        summary=conversation.summary,
        history=history,
        question=payload.content,
        local_time=local_time,
    )
    ctx = ToolContext(trip_id=trip.id, trip=trip, user_id=caller.uid, db=db)

    async def events() -> AsyncIterator[bytes]:
        async for event in run_turn(
            llm=llm,
            registry=registry,
            ctx=ctx,
            prompt=prompt,
            question=payload.content,
            conversation_id=conversation_id,
            budget=budget,
            tokens_per_minute=settings.assistant_tokens_per_minute,
            local_time=local_time,
        ):
            if not isinstance(event, TurnCompleted):
                yield encode_event(event)
                continue
            result = event.result
            try:
                saved = await run_in_threadpool(
                    store.append_turn,
                    trip.id,
                    conversation_id,
                    result.messages,
                    title_if_empty=title_from_message(payload.content),
                )
            except ConversationNotFound:
                yield encode_event(TurnFailed(ASSISTANT_ERROR, "This conversation was deleted.", retryable=False))
                return
            except Exception:
                logger.exception("Couldn't save assistant turn (trip %s, conversation %s)", trip.id, conversation_id)
                yield encode_event(TurnFailed(ASSISTANT_ERROR, "Couldn't save this answer. Please try again."))
                return
            yield encode_sse(
                "done",
                {
                    "message": MessageOut.of(saved[-1]).model_dump(by_alias=True, mode="json"),
                    "usage": {
                        "promptTokens": result.usage.prompt_tokens,
                        "cachedTokens": result.usage.cached_tokens,
                        "completionTokens": result.usage.completion_tokens,
                        "model": result.model,
                        "latencyMs": result.total_ms,
                    },
                },
            )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
