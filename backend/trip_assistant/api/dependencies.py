"""FastAPI dependencies for the assistant routes; tests override these with app.dependency_overrides."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Optional

from fastapi import Depends, Path
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings
from app.dependencies import require_profile
from app.errors import AssistantUnavailable, TripAccessDenied, TripNotFound
from app.firebase import get_db
from app.repositories import trips as trips_repo
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from recommendation_system.config import get_recommender_settings
from recommendation_system.places.tomtom import TomTomHours
from recommendation_system.schemas.common import TripId
from trip_assistant.conversations.repository import ConversationStore, FirestoreConversationStore
from trip_assistant.llm.client import GroqLLMClient, LLMClient
from trip_assistant.llm.usage import TokenBudget, token_budget
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import FlightLookup, ToolRegistry


def require_trip_member(
    trip_id: Annotated[TripId, Path()],
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
) -> TripOut:
    """The trip, if the caller is one of its members (any role). Public and shared-link visitors are not: the
    assistant reads the whole plan and keeps private conversations."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()
    if caller.uid not in trip.trip_members:
        raise TripAccessDenied()
    return trip


def get_conversation_store(db: FirestoreClient = Depends(get_db)) -> ConversationStore:
    return FirestoreConversationStore(db)


_llm_client: Optional[GroqLLMClient] = None
_llm_client_key: Optional[tuple[str, str, str, float]] = None


def get_llm_client(settings: Settings = Depends(get_settings)) -> LLMClient:
    """One Groq client per process (it keeps a connection pool), rebuilt only if its settings change."""
    global _llm_client, _llm_client_key
    if not settings.groq_api_key:
        raise AssistantUnavailable("The trip assistant isn't set up on this server (GROQ_API_KEY is missing).")
    key = (settings.groq_api_key, settings.groq_model, settings.groq_fallback_model, settings.groq_timeout_s)
    if _llm_client is None or _llm_client_key != key:
        _llm_client = GroqLLMClient(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            fallback_model=settings.groq_fallback_model,
            timeout_s=settings.groq_timeout_s,
        )
        _llm_client_key = key
    return _llm_client


async def close_llm_client() -> None:
    global _llm_client, _llm_client_key
    if _llm_client is not None:
        await _llm_client.aclose()
    _llm_client, _llm_client_key = None, None


@lru_cache
def get_tool_registry() -> ToolRegistry:
    return ToolRegistry(READ_TOOLS)


def get_token_budget() -> TokenBudget:
    return token_budget


def get_flight_lookup() -> tuple[Optional[FlightLookup], bool]:
    """The trip page's flight search (Duffel) and whether its key is a sandbox one (sample flights). None when no
    Duffel key is set, as the trip page then shows no flight either."""
    from app.services.duffel.client import get_duffel_client
    from app.services.duffel.flights import get_destination_flight_route

    client = get_duffel_client()
    if not client.is_configured:
        return None, False
    return get_destination_flight_route, client.is_test_mode


def get_tomtom() -> TomTomHours:
    """Live hours for nearby places outside the plan. Uses TOMTOM_API_KEY whether or not planning does, and
    shares the planner's daily request cap."""
    settings = get_recommender_settings()
    return TomTomHours(settings.tomtom_api_key, requests_per_day=settings.tomtom_requests_per_day)
