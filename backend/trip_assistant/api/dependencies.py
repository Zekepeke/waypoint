"""FastAPI dependencies for the assistant routes; tests override these with app.dependency_overrides."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from collections.abc import Sequence
from typing import Optional

from fastapi import Depends
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings
from app.dependencies import get_weather_service, get_wikipedia_service, require_profile, require_trip_role
from app.errors import AssistantUnavailable
from app.firebase import get_db
from app.schemas.events import EventsResponse
from app.schemas.places import PlaceSearchResult
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services.weather import WeatherService
from app.services.wikipedia import WikipediaService
from recommendation_system.api.dependencies import get_photo_finder, get_places_client
from recommendation_system.config import RecommenderConfig, get_recommender_config, get_recommender_settings
from recommendation_system.domain import LatLng
from recommendation_system.geo import haversine_km
from recommendation_system.places import PlacesClient
from recommendation_system.places.photos import PlacePhotoFinder
from recommendation_system.places.tomtom import TomTomHours
from trip_assistant.attachments.repository import AttachmentStore, FirestoreAttachmentStore
from trip_assistant.changes.models import PlaceRef, TripFieldChanges
from trip_assistant.changes.repository import ChangeStore, FirestoreChangeStore
from trip_assistant.changes.service import TripWriter
from trip_assistant.changes.writer import write_trip_changes
from trip_assistant.conversations.repository import ConversationStore, FirestoreConversationStore
from trip_assistant.llm.client import GroqJSONCompleter, GroqLLMClient, JSONCompleter, LLMClient
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.write import WRITE_TOOLS
from trip_assistant.tools.registry import (
    EventLookup,
    FlightLookup,
    FoundPlace,
    OffTripPlace,
    PlaceLoader,
    PlaceSearcher,
    StopFinder,
    ToolRegistry,
)


# The assistant reads the whole plan and keeps private conversations, so it is for members only (not public or
# shared-link visitors); changing the trip needs an editor. Roles are decided in app/services/access.py.
require_trip_member = require_trip_role("member")
require_trip_editor = require_trip_role("editor")

EDITOR_ROLES = ("owner", "editor")  # who may change a trip (app/services/access.py)


def can_edit(trip: TripOut, uid: str) -> bool:
    member = trip.trip_members.get(uid)
    return member is not None and member.role in EDITOR_ROLES


def get_change_store(db: FirestoreClient = Depends(get_db)) -> ChangeStore:
    return FirestoreChangeStore(db)


def get_conversation_store(db: FirestoreClient = Depends(get_db)) -> ConversationStore:
    return FirestoreConversationStore(db)


def get_attachment_store(db: FirestoreClient = Depends(get_db)) -> AttachmentStore:
    return FirestoreAttachmentStore(db)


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


_json_completer: Optional[GroqJSONCompleter] = None
_json_completer_key: Optional[str] = None


def get_json_completer(settings: Settings = Depends(get_settings)) -> JSONCompleter:
    """Reads shared files (trip_assistant/attachments): one client per process, like the chat's."""
    global _json_completer, _json_completer_key
    if not settings.groq_api_key:
        raise AssistantUnavailable("The trip assistant isn't set up on this server (GROQ_API_KEY is missing).")
    if _json_completer is None or _json_completer_key != settings.groq_api_key:
        _json_completer = GroqJSONCompleter(api_key=settings.groq_api_key)
        _json_completer_key = settings.groq_api_key
    return _json_completer


async def close_llm_client() -> None:
    global _llm_client, _llm_client_key, _json_completer, _json_completer_key
    if _llm_client is not None:
        await _llm_client.aclose()
    if _json_completer is not None:
        await _json_completer.aclose()
    _llm_client, _llm_client_key = None, None
    _json_completer, _json_completer_key = None, None


@lru_cache
def _registry(writable: bool) -> ToolRegistry:
    if writable:
        return ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)
    return ToolRegistry(READ_TOOLS)


def get_tool_registry(
    trip: TripOut = Depends(require_trip_member),
    caller: UserOut = Depends(require_profile),
) -> ToolRegistry:
    """The edit tools only for members who may change the trip; viewers get the read-only lookups."""
    return _registry(can_edit(trip, caller.uid))


def get_flight_lookup() -> tuple[Optional[FlightLookup], bool]:
    """The trip page's flight search (Duffel) and whether its key is a sandbox one (sample flights). None when no
    Duffel key is set, as the trip page then shows no flight either."""
    from app.services.duffel.client import get_duffel_client
    from app.services.duffel.flights import get_destination_flight_route

    client = get_duffel_client()
    if not client.is_configured:
        return None, False
    return get_destination_flight_route, client.is_test_mode


def get_event_lookup(
    trip: TripOut = Depends(require_trip_member),
    db: FirestoreClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EventLookup:
    """Story 10's events near the trip on a day (GET /trips/{id}/events, without its route): Ticketmaster, cached, or
    the development fixture."""
    from app.services.events.service import events_for_day
    from recommendation_system.places.http import shared_http

    async def lookup(when: date) -> EventsResponse:
        return await events_for_day(db, trip.id, when, settings=settings, http=shared_http())

    return lookup


def get_tomtom() -> TomTomHours:
    """Live hours for nearby places outside the plan. Uses TOMTOM_API_KEY whether or not planning does, and
    shares the planner's daily request cap."""
    settings = get_recommender_settings()
    return TomTomHours(settings.tomtom_api_key, requests_per_day=settings.tomtom_requests_per_day)


# Geoapify result types that can be a trip stop (a town or an area), as the trip form's location search offers.
_STOP_TYPES = frozenset({"city", "county", "state", "postcode", "suburb", "district", "locality"})


# Geocoding is biased toward the trip, never limited to an area around it: a new stop or destination can be far off.
_ANYWHERE_M = 25_000_000


def pick_stop(results: Sequence[PlaceSearchResult], near: Sequence[LatLng]) -> Optional[PlaceRef]:
    """Of the towns and cities the search found, the one nearest any of `near` (the trip's stops); the first one when
    the trip's stops aren't known. Many names are shared ("Florence" is ten towns, most in the US), and the search's
    own order doesn't know where the trip is."""
    towns = [r for r in results if r.id and set(r.types) & _STOP_TYPES]
    if near:
        located = [r for r in towns if r.latitude is not None and r.longitude is not None]
        if located:
            def distance(r: PlaceSearchResult) -> float:
                assert r.latitude is not None and r.longitude is not None
                return min(haversine_km(LatLng(r.latitude, r.longitude), p) for p in near)
            towns = sorted(located, key=distance)
    return PlaceRef(place_id=towns[0].id, name=towns[0].name) if towns else None


def get_stop_finder(settings: Settings = Depends(get_settings)) -> Optional[StopFinder]:
    """Finds a town or city by name for a proposed new stop: one geocoding call, as the trip form's search, biased
    toward the trip and picking the match nearest it. None when no Geoapify key is set."""
    from app.services.places import PlacesService

    if not settings.geoapify_api_key:
        return None
    places = PlacesService(geoapify_key=settings.geoapify_api_key, mapbox_token=settings.mapbox_api_key)

    async def find(name: str, near: Sequence[LatLng]) -> Optional[PlaceRef]:
        bias = (near[0].lat, near[0].lng) if near else None
        return pick_stop(await places.search_places(name, location=bias, radius_meters=_ANYWHERE_M), near)

    return find


def get_place_searcher(
    caller: UserOut = Depends(require_profile),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PlaceSearcher:
    """Any place by name on the trip: the trip page's must-visit search, called as the route function (Photon,
    free; the trip's area is cached after the first search)."""
    from recommendation_system.api.locations import search_must_visit
    from recommendation_system.schemas.must_visit import MustVisitSearchRequest
    from recommendation_system.schemas.request import StopInput

    async def search(trip: TripOut, query: str) -> tuple[list[FoundPlace], list[OffTripPlace]]:
        body = MustVisitSearchRequest(
            trip_type=trip.trip_type, stops=[StopInput(place_id=s.place_id, name=s.name) for s in trip.stops],
            round_trip=trip.is_round_trip, detour_km=trip.preferences.detour_km, q=query)
        found = await search_must_visit(body, caller, client, config)
        return ([FoundPlace(place_id=p.place_id, name=p.name, where=p.hint, address=p.address) for p in found.items],
                [OffTripPlace(name=p.name, reason=p.reason, address=p.address) for p in found.outside])

    return search


def get_place_loader(
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
) -> PlaceLoader:
    """A place search_places found, loaded by id as the planner loads a must-visit (one details call), made into a
    place the plan can hold for a booking (changes/booking.py). None for a town or region, or one that's gone."""
    from recommendation_system.search.must_visit import is_settlement
    from recommendation_system.schemas import Recommendation
    from trip_assistant.changes.booking import booked_recommendation

    async def load(place_id: str) -> Optional[Recommendation]:
        place = await client.place_details(place_id)
        if place is None or is_settlement(place, config):
            return None
        return booked_recommendation(place, config)

    return load


def get_trip_writer(
    caller: UserOut = Depends(require_profile),
    db: FirestoreClient = Depends(get_db),
    client: PlacesClient = Depends(get_places_client),
    config: RecommenderConfig = Depends(get_recommender_config),
    weather: WeatherService = Depends(get_weather_service),
    wikipedia: WikipediaService = Depends(get_wikipedia_service),
    photo_finder: PlacePhotoFinder = Depends(get_photo_finder),
) -> TripWriter:
    """Writes an applied settings change through the trip's own routes and plans the trip again."""
    async def write(trip_id: str, changes: TripFieldChanges) -> None:
        await write_trip_changes(trip_id, changes, caller=caller, db=db, client=client, config=config,
                                 weather=weather, wikipedia=wikipedia, photo_finder=photo_finder)

    return write
