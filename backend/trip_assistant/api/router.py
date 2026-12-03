"""Routes for a trip's assistant: conversations (private to the member who started them) and their messages.

  POST   /trips/{tripId}/assistant/conversations                       start one
  GET    /trips/{tripId}/assistant/conversations                       mine on this trip, newest first
  GET    /trips/{tripId}/assistant/conversations/{id}                  with its messages
  PATCH  /trips/{tripId}/assistant/conversations/{id}                  rename
  DELETE /trips/{tripId}/assistant/conversations/{id}
  POST   /trips/{tripId}/assistant/conversations/{id}/messages         ask; the answer streams back (agent/events.py)
  GET    /trips/{tripId}/assistant/places/{placeId}                    a place an answer links to, for its card

A question can carry files the asker shared (POST .../assistant/attachments, api/attachments.py) by id.

Trip members only. Anything that fails before the answer starts (auth, membership, validation, rate limit) is an
ordinary JSON error; once streaming, failures arrive as an `error` event. An answer that proposed a change to the
trip comes with a `change_set` event just before `done`; applying it is api/changes.py.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, Path, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from google.cloud.firestore import Client as FirestoreClient
from pydantic import StringConstraints

from app.config import Settings, get_settings
from app.dependencies import get_weather_service, require_profile
from app.errors import AttachmentNotFound, ConversationNotFound, ErrorResponse, PlaceNotFound
from app.firebase import get_db
from app.rate_limit import limit_chat_messages
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services.weather import WeatherService
from recommendation_system.places.tomtom import TomTomHours
from recommendation_system.schemas import Recommendation
from recommendation_system.schemas.common import PlaceId
from recommendation_system.storage import repository as plan_repo
from trip_assistant.agent.events import ASSISTANT_ERROR, TurnFailed, encode_event, encode_sse
from trip_assistant.agent.links import ids_in_links
from trip_assistant.agent.loop import (
    EDIT_TURN_DEADLINE_S,
    MAX_EDIT_TOOL_ROUNDS,
    MAX_TOOL_ROUNDS,
    TURN_DEADLINE_S,
    TurnCompleted,
    run_turn,
)
from trip_assistant.agent.summary import summarize
from trip_assistant.api.dependencies import (
    get_attachment_store,
    get_change_store,
    get_conversation_store,
    get_event_lookup,
    get_llm_client,
    get_flight_lookup,
    get_place_loader,
    get_place_searcher,
    get_stop_finder,
    get_tomtom,
    get_tool_registry,
    require_trip_member,
)
from trip_assistant.api.schemas import (
    ChangeSetOut,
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
from trip_assistant.attachments.models import Attachment
from app.services.trip_ended import refuse_ended_trip_edits
from trip_assistant.attachments.render import shared_file
from trip_assistant.attachments.repository import AttachmentStore
from trip_assistant.changes.repository import ChangeStore
from trip_assistant.changes.models import ChangeSet
from trip_assistant.changes.service import alternative_change_sets, new_change_set
from trip_assistant.changes.validate import ProposalCheck
from trip_assistant.conversations.models import Conversation, SharedFile
from trip_assistant.conversations.repository import ConversationStore
from trip_assistant.llm.client import LLMClient
from trip_assistant.prompts.builder import build_messages, format_local_time, history_window_start
from trip_assistant.context.live_places import load_live_place
from trip_assistant.context.snapshot import TripSnapshot, load_trip_snapshot
from trip_assistant.prompts.context_block import render_trip_section
from trip_assistant.prompts.system import rules_for
from trip_assistant.tools.registry import (
    EventLookup,
    FlightLookup,
    PlaceLoader,
    PlaceSearcher,
    StopFinder,
    ToolContext,
    ToolRegistry,
)

logger = logging.getLogger(__name__)

# Offered only in a conversation with a shared file in the replayed history or with the question.
FILE_TOOLS = frozenset({"read_shared_file"})

router = APIRouter(prefix="/trips", tags=["assistant"], dependencies=[Depends(refuse_ended_trip_edits)])  # an ended trip takes no edits

_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    503: {"model": ErrorResponse},
}


def _itinerary_ids(snapshot: TripSnapshot) -> set[str]:
    return {a.place_id for d in snapshot.days for a in d.activities if a.place_id}


def _itinerary_names(snapshot: TripSnapshot) -> dict[str, str]:
    return {a.name: a.place_id for d in snapshot.days for a in d.activities if a.place_id}


def _my_files(store: AttachmentStore, trip_id: str, ids: list[str], uid: str) -> list[Attachment]:
    """The files with these ids if the caller shared them all. Someone else's is reported missing, like a
    conversation."""
    found = [a for a in store.get_many(trip_id, ids) if a.owner_uid == uid]
    if len(found) != len(ids):
        raise AttachmentNotFound()
    return found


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
async def get_conversation(
    conversation_id: Annotated[ConversationId, Path()],
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
    store: ConversationStore = Depends(get_conversation_store),
    changes: ChangeStore = Depends(get_change_store),
) -> ConversationDetailOut:
    # The conversation, its messages and its proposed changes are read together; they go out only if the caller
    # owns it.
    conversation, messages, proposed = await asyncio.gather(
        run_in_threadpool(store.get, trip.id, conversation_id),
        run_in_threadpool(store.list_messages, trip.id, conversation_id),
        run_in_threadpool(changes.list_for_conversation, trip.id, conversation_id),
    )
    if conversation is None or conversation.owner_uid != caller.uid:
        raise ConversationNotFound()
    return ConversationDetailOut(conversation=ConversationOut.of(conversation),
                                 messages=visible_messages(messages, {c.id: c for c in proposed}))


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


# A place id a link may hold: the trip's own (PlaceId), or a TomTom one a nearby answer saved ("tomtom:<id>").
LinkedPlaceId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:-]{1,512}$")]


@router.get("/{trip_id}/assistant/places/{place_id}", response_model=Recommendation, responses=_ERRORS)
def get_linked_place(
    place_id: Annotated[LinkedPlaceId, Path()],
    trip: TripOut = Depends(require_trip_member),
    db: FirestoreClient = Depends(get_db),
) -> Recommendation:
    """The place a link in an answer points to, for its card when the trip page doesn't show it: one of the trip's
    scored places (a suggestion below Additional Activities' cut, say), else a nearby place an answer found that the
    trip doesn't have (context/live_places.py). One document read, two for the latter."""
    place = plan_repo.load_recommendation(db, trip.id, place_id) or load_live_place(db, trip.id, place_id)
    if place is None:
        raise PlaceNotFound()
    return place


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
    changes: ChangeStore = Depends(get_change_store),
    llm: LLMClient = Depends(get_llm_client),
    registry: ToolRegistry = Depends(get_tool_registry),
    settings: Settings = Depends(get_settings),
    db: FirestoreClient = Depends(get_db),
    weather: WeatherService = Depends(get_weather_service),
    tomtom: TomTomHours = Depends(get_tomtom),
    flight_lookup: tuple[Optional[FlightLookup], bool] = Depends(get_flight_lookup),
    find_stop: Optional[StopFinder] = Depends(get_stop_finder),
    search_places: PlaceSearcher = Depends(get_place_searcher),
    load_place: PlaceLoader = Depends(get_place_loader),
    attachments: AttachmentStore = Depends(get_attachment_store),
    find_events: EventLookup = Depends(get_event_lookup),
) -> StreamingResponse:
    # Independent reads, together: the conversation, the files shared with the question and the trip's plan.
    conversation, shared, snapshot = await asyncio.gather(
        run_in_threadpool(_owned, store, trip.id, conversation_id, caller.uid),
        run_in_threadpool(_my_files, attachments, trip.id, payload.attachment_ids, caller.uid),
        load_trip_snapshot(db, trip),
    )
    files = [shared_file(a, trip.start_date, trip.end_date) for a in shared]
    turn_starts = list(conversation.turn_starts)  # as it was when asked (saving the turn adds to the stored one)
    window_start = history_window_start(len(turn_starts))
    from_seq = turn_starts[window_start] if turn_starts else 0
    history = await run_in_threadpool(store.list_messages, trip.id, conversation_id, from_seq=from_seq)
    local_time = format_local_time(payload.client_now)
    today = payload.client_now.date() if payload.client_now else datetime.now(timezone.utc).date()
    loaded = {a.id: a for a in shared}

    async def load_attachment(attachment_id: str) -> Optional[Attachment]:
        if attachment_id not in loaded:
            found = await run_in_threadpool(attachments.get_many, trip.id, [attachment_id])
            if found and found[0].owner_uid == caller.uid:
                loaded[attachment_id] = found[0]
        return loaded.get(attachment_id)

    in_history: dict[str, SharedFile] = {f.id: f for m in history for f in m.attachments}
    ctx = ToolContext(trip_id=trip.id, trip=trip, user_id=caller.uid, db=db, snapshot=snapshot, today=today,
                      weather=weather, tomtom=tomtom, flights=flight_lookup[0], flights_test_mode=flight_lookup[1],
                      find_stop=find_stop, search_places=search_places, load_place=load_place,
                      shared_files={**in_history, **{f.id: f for f in files}}, load_attachment=load_attachment,
                      find_events=find_events, can_edit=registry.has_writes)
    known_ids = _itinerary_ids(snapshot) | ids_in_links(m.content or "" for m in history)

    async def fold_into_summary(summary: Optional[str], through: int, until: int, starts: list[int]) -> Optional[str]:
        """The summary with turns `through`..`until` (exclusive) folded in, saved; None if the call failed."""
        dropped = await run_in_threadpool(store.list_messages, trip.id, conversation_id, from_seq=starts[through])
        end_seq = starts[until] if until < len(starts) else None
        refreshed = await summarize(llm, summary, [m for m in dropped if end_seq is None or m.seq < end_seq],
                                    model=settings.groq_fallback_model)
        if refreshed is not None:
            await run_in_threadpool(store.update_summary, trip.id, conversation_id, refreshed, until)
        return refreshed

    async def events() -> AsyncIterator[bytes]:
        summary = conversation.summary
        summary_through = conversation.summary_through_turn
        if window_start > summary_through:
            # The window moved past turns the summary doesn't have yet (normally they're folded in after the turn
            # before, below, so this only runs when that failed): fold them in now.
            refreshed = await fold_into_summary(summary, summary_through, window_start, turn_starts)
            if refreshed is not None:
                summary, summary_through = refreshed, window_start
        prompt = build_messages(
            rules=rules_for(registry.has_writes),
            trip_section=render_trip_section(snapshot),
            summary=summary,
            history=history,
            question=payload.content,
            local_time=local_time,
            files=files,
        )
        async for event in run_turn(
            llm=llm,
            registry=registry,
            ctx=ctx,
            prompt=prompt,
            question=payload.content,
            conversation_id=conversation_id,
            local_time=local_time,
            files=files,
            known_place_ids=known_ids,
            known_place_names=_itinerary_names(snapshot),
            max_tool_rounds=MAX_EDIT_TOOL_ROUNDS if registry.has_writes else MAX_TOOL_ROUNDS,
            deadline_s=EDIT_TURN_DEADLINE_S if registry.has_writes else TURN_DEADLINE_S,
            hidden_tools=frozenset() if ctx.shared_files else FILE_TOOLS,
            # Story 12: every proposal is checked in code before it's saved or shown (changes/validate.py).
            proposal_check=ProposalCheck(registry, payload.content or "") if registry.has_writes else None,
        ):
            if not isinstance(event, TurnCompleted):
                yield encode_event(event)
                continue
            result = event.result
            change = None
            alternatives: list[ChangeSet] = []
            if not ctx.change_draft.is_empty:
                # Saved before the answer that refers to it, so a saved answer never points at a missing change.
                change = new_change_set(ctx.change_draft, snapshot, conversation_id, caller.uid)
                alternatives = alternative_change_sets(ctx.change_draft, change, snapshot)
                result.messages[-1].change_id = change.id
                try:
                    for proposed in [*alternatives, change]:
                        await run_in_threadpool(changes.create, proposed)
                except Exception:
                    logger.exception("Couldn't save proposed change (trip %s, conversation %s)", trip.id,
                                     conversation_id)
                    yield encode_event(TurnFailed(ASSISTANT_ERROR, "Couldn't save the proposed change. Please try again."))
                    return
            try:
                saved = await run_in_threadpool(
                    store.append_turn,
                    trip.id,
                    conversation_id,
                    result.messages,
                    title_if_empty=title_from_message(payload.content or files[0].filename),
                )
            except ConversationNotFound:
                yield encode_event(TurnFailed(ASSISTANT_ERROR, "This conversation was deleted.", retryable=False))
                return
            except Exception:
                logger.exception("Couldn't save assistant turn (trip %s, conversation %s)", trip.id, conversation_id)
                yield encode_event(TurnFailed(ASSISTANT_ERROR, "Couldn't save this answer. Please try again."))
                return
            if change is not None:
                yield encode_sse("change_set", {
                    "change": ChangeSetOut.of(change, alternatives).model_dump(by_alias=True, mode="json")})
            yield encode_sse(
                "done",
                {
                    "message": MessageOut.of(saved[-1], change, alternatives).model_dump(by_alias=True, mode="json"),
                    "usage": {
                        "promptTokens": result.usage.prompt_tokens,
                        "cachedTokens": result.usage.cached_tokens,
                        "completionTokens": result.usage.completion_tokens,
                        "model": result.model,
                        "latencyMs": result.total_ms,
                    },
                },
            )
            # The answer is out. If the next question's history window will move past some turns, fold them into
            # the summary now, so that question doesn't wait on it.
            starts = [*turn_starts, saved[0].seq]
            next_window = history_window_start(len(starts))
            if next_window > summary_through:
                try:
                    await fold_into_summary(summary, summary_through, next_window, starts)
                except Exception:  # the next question folds them in itself
                    logger.warning("Couldn't update the summary after a turn (trip %s, conversation %s)", trip.id,
                                   conversation_id, exc_info=True)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
