"""Tools the model can call, and the one place their calls are validated and run.

A tool declares its arguments as a pydantic model (that becomes the JSON Schema the model sees), a short label the
chat shows while it runs, and whether it only reads. Every call goes through ToolRegistry.dispatch: unknown tools,
arguments that don't validate and tools that fail come back to the model as an error result instead of breaking
the turn, and results are capped so one tool can't flood the prompt.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Generic, Optional, TypeVar

from google.cloud.firestore import Client as FirestoreClient
from pydantic import BaseModel, ValidationError

from app.schemas.events import EventOut, EventsResponse
from app.schemas.flights import FlightRouteResult
from app.schemas.trips import TripOut
from app.services.weather import WeatherService
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.places.tomtom import TomTomHours
from recommendation_system.schemas import DayWeather, Recommendation
from trip_assistant.attachments.models import Attachment
from trip_assistant.changes.draft import ChangeDraft
from trip_assistant.changes.models import PlaceRef
from trip_assistant.context.snapshot import TripSnapshot, load_stored_places, usable_places
from trip_assistant.context.weather import forecasts_for
from trip_assistant.conversations.models import SharedFile
from trip_assistant.llm.types import ToolCall, ToolSpec

logger = logging.getLogger(__name__)

# ~600 tokens: enough for a day's schedule or a list of nearby places, small enough to keep turns cheap.
MAX_RESULT_CHARS = 2400

ArgsT = TypeVar("ArgsT", bound=BaseModel)

# The trip page's flight lookup (app/services/duffel/flights.get_destination_flight_route).
FlightLookup = Callable[..., Awaitable[Optional[FlightRouteResult]]]
# A town or city by name, as a trip stop (the place search the trip form uses; one geocoding call): of the towns with
# that name, the one nearest the given points (the trip's stops), so "Florence" on a trip to Rome is Florence, Italy.
StopFinder = Callable[[str, Sequence[LatLng]], Awaitable[Optional[PlaceRef]]]


@dataclass(frozen=True)
class FoundPlace:
    """A place the trip page's must-visit search found on this trip (`where`: "In Paris", "Along the route...")."""

    place_id: str
    name: str
    where: str
    address: Optional[str] = None


@dataclass(frozen=True)
class OffTripPlace:
    """A place the search found that isn't on this trip, and why ("Too far from the route")."""

    name: str
    reason: str
    address: Optional[str] = None


# Any place by name in the trip's area: the trip page's must-visit search (POST /locations/must-visit/search).
PlaceSearcher = Callable[[TripOut, str], Awaitable[tuple[list[FoundPlace], list[OffTripPlace]]]]
# A place search_places found, by place_id, as a scored place the plan can hold (for a booking at a fixed time).
PlaceLoader = Callable[[str], Awaitable[Optional[Recommendation]]]
# A file this traveler shared in the conversation, by id, with everything read from it.
AttachmentLoader = Callable[[str], Awaitable[Optional[Attachment]]]
# Events near the trip on a day (Story 10's GET /trips/{id}/events: Ticketmaster, or its development fixture).
EventLookup = Callable[[date], Awaitable[EventsResponse]]


@dataclass
class ToolContext:
    """What a tool may look at during one turn: the trip as loaded for it, and the read-only services behind the
    lookups. `places` are the trip's scored places, read on first use (most questions don't need them). Edit tools
    add to `change_draft`, the turn's proposed change set; nothing a tool does writes to the trip."""

    trip_id: str
    trip: TripOut
    user_id: str
    db: Optional[FirestoreClient] = None
    snapshot: Optional[TripSnapshot] = None
    today: Optional[date] = None  # the traveler's date (their browser's), for "how far off is the forecast"
    weather: Optional[WeatherService] = None
    tomtom: Optional[TomTomHours] = None
    flights: Optional[FlightLookup] = None
    flights_test_mode: bool = False  # Duffel sandbox key: its flights are samples, not real ones
    preloaded_places: Optional[Sequence[Recommendation]] = None  # tests and evals: no Firestore
    config: Optional[RecommenderConfig] = None  # the planner's rules (pace, durations); defaults.yaml when unset
    change_draft: ChangeDraft = field(default_factory=ChangeDraft)
    find_stop: Optional[StopFinder] = None
    search_places: Optional[PlaceSearcher] = None
    # Places search_places found on the trip this turn, so an edit tool can propose one as a must-visit.
    searched: dict[str, PlaceRef] = field(default_factory=dict)
    load_place: Optional[PlaceLoader] = None
    # Files shared in the conversation's replayed history and with this question, by id; read_shared_file loads one.
    shared_files: dict[str, SharedFile] = field(default_factory=dict)
    load_attachment: Optional[AttachmentLoader] = None
    find_events: Optional[EventLookup] = None
    # Events find_events returned this turn, by id: propose_event only pins one of these (Story 12).
    events_seen: dict[str, EventOut] = field(default_factory=dict)
    sample_events: set[str] = field(default_factory=set)  # those from the development fixture, not real listings
    # Whether this member may change the trip (owners and editors): find_events adds an event only for them.
    can_edit: bool = False
    _forecasts: Optional[dict[date, DayWeather]] = field(default=None, repr=False)
    _places: Optional[tuple[Recommendation, ...]] = field(default=None, repr=False)
    _stored: Optional[tuple[Recommendation, ...]] = field(default=None, repr=False)

    async def stored_places(self) -> tuple[Recommendation, ...]:
        """Every scored place the plan stored, excluded and closed ones too (only edits the traveler asks for use
        those); `places` is what's suggested and looked up."""
        if self._stored is None:
            if self.preloaded_places is not None:
                self._stored = tuple(self.preloaded_places) if self.snapshot else ()
            elif self.snapshot is not None and self.db is not None:
                self._stored = await load_stored_places(self.db, self.snapshot)
            else:
                self._stored = ()
        return self._stored

    async def places(self) -> tuple[Recommendation, ...]:
        if self._places is None:
            stored = await self.stored_places()
            self._places = usable_places(self.snapshot, stored) if self.snapshot else ()
        return self._places

    async def forecasts(self) -> dict[date, DayWeather]:
        """Forecasts for the trip's days without weather stored (one lookup a turn), for checking a change against
        the weather."""
        if self._forecasts is None:
            self._forecasts = {}
            if self.snapshot is not None and self.today is not None:
                try:
                    self._forecasts = await forecasts_for(self.snapshot, self.weather, self.today)
                except Exception:  # weather is a nice-to-have for a warning; never a reason to fail the edit
                    logger.warning("Couldn't get forecasts for checking a change (trip %s)", self.trip_id,
                                   exc_info=True)
        return self._forecasts

    def recommender_config(self) -> RecommenderConfig:
        return self.config or get_recommender_config()


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    name: str
    content: str  # compact JSON handed back to the model
    ok: bool


class Tool(ABC, Generic[ArgsT]):
    name: str
    description: str
    args_model: type[ArgsT]
    read_only: bool = True

    def label(self, args: ArgsT) -> str:
        """What the chat shows while this runs, e.g. "Checking day 2"."""
        return "Looking that up"

    def label_in(self, args: ArgsT, ctx: "ToolContext") -> str:
        """The label with the turn's context to word it from (the trip's dates: "Replanning Saturday"). Story 12's
        tools override it; the others use label()."""
        return self.label(args)

    @abstractmethod
    async def run(self, args: ArgsT, ctx: ToolContext) -> Mapping[str, object]:
        """Return JSON-serialisable facts. Raise nothing on missing data: return it as a fact ("found": false)."""

    def spec(self) -> ToolSpec:
        return ToolSpec(name=self.name, description=self.description, parameters=_compact_schema(self.args_model))


# A registry holds tools with different argument models.
AnyTool = Tool[Any]


# Validation keywords left out of what the model sees. Groq enforces the schema itself and rejects the whole turn
# when a call breaks it (an empty query, "6pm" for a time); without them the call reaches ToolRegistry.dispatch,
# which validates against the full pydantic model and tells the model what to fix.
_MODEL_FACING_DROPS = frozenset({
    "title", "minLength", "maxLength", "pattern", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minItems", "maxItems", "additionalProperties",
})


def _model_facing(node: object, in_properties: bool = False) -> object:
    if isinstance(node, dict):
        return {
            key: _model_facing(value, in_properties=key == "properties" and not in_properties)
            for key, value in node.items()
            if in_properties or key not in _MODEL_FACING_DROPS  # property names are kept, whatever they're called
        }
    if isinstance(node, list):
        return [_model_facing(item) for item in node]
    return node


def _nullable(node: object) -> object:
    """`Optional[X] = None` the short way: pydantic writes {"anyOf":[{"type":X},{"type":"null"}],"default":null};
    {"type":[X,"null"]} says the same in half the characters, on every optional field of every tool in every call."""
    if isinstance(node, list):
        return [_nullable(item) for item in node]
    if not isinstance(node, dict):
        return node
    node = {key: _nullable(value) for key, value in node.items()}
    options = node.get("anyOf")
    if isinstance(options, list) and len(options) == 2 and {"type": "null"} in options:
        other = next(o for o in options if o != {"type": "null"})
        if isinstance(other, dict) and isinstance(other.get("type"), str) and "anyOf" not in other:
            node = {**{k: v for k, v in node.items() if k != "anyOf"}, **other, "type": [other["type"], "null"]}
            if isinstance(node.get("enum"), list):
                node["enum"] = [*node["enum"], None]
    if "default" in node and node["default"] is None:
        del node["default"]  # leaving a field out means the same
    return node


def _compact_schema(model: type[BaseModel]) -> dict[str, object]:
    """The JSON Schema the model sees: types, enums, defaults and descriptions, without pydantic's titles (they
    repeat the field names) or the validation keywords above, and optional fields written the short way. Nested objects (an edit's list of operations) don't
    mark fields required either: Groq rejected whole turns over one missing field (2026-10-30), where dispatch would
    have told the model which field to add."""
    schema = _nullable(_model_facing(model.model_json_schema()))
    assert isinstance(schema, dict)
    for nested in (schema.get("$defs") or {}).values():
        if isinstance(nested, dict):
            nested.pop("required", None)
    return schema


def encode_result(payload: Mapping[str, object]) -> str:
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        return text[:MAX_RESULT_CHARS] + "...[truncated]"
    return text


class ToolRegistry:
    def __init__(self, tools: Sequence[AnyTool] = (), *, allow_writes: bool = False) -> None:
        self._tools: dict[str, AnyTool] = {}
        for tool in tools:
            if not tool.read_only and not allow_writes:
                raise ValueError(f"{tool.name} changes the trip; this registry only allows read-only tools")
            if tool.name in self._tools:
                raise ValueError(f"Two tools are named {tool.name}")
            self._tools[tool.name] = tool

    def __len__(self) -> int:
        return len(self._tools)

    @property
    def has_writes(self) -> bool:
        return any(not tool.read_only for tool in self._tools.values())

    def read_only_names(self) -> set[str]:
        return {name for name, tool in self._tools.items() if tool.read_only}

    def specs(self) -> list[ToolSpec]:
        """Stable order (registration order), so the prompt prefix stays identical turn to turn."""
        return [tool.spec() for tool in self._tools.values()]

    def _parse(self, call: ToolCall) -> tuple[Optional[AnyTool], Optional[BaseModel], Optional[str]]:
        tool = self._tools.get(call.name)
        if tool is None:
            return None, None, f"There is no tool named {call.name}."
        try:
            raw = json.loads(call.arguments or "{}")
            return tool, tool.args_model.model_validate(raw), None
        except (json.JSONDecodeError, ValidationError) as exc:
            return tool, None, f"Invalid arguments: {_short_error(exc)}"

    def label(self, call: ToolCall, ctx: Optional[ToolContext] = None) -> str:
        tool, args, _ = self._parse(call)
        if tool is None or args is None:
            return "Looking that up"
        return tool.label_in(args, ctx) if ctx is not None else tool.label(args)

    async def dispatch(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        tool, args, error = self._parse(call)
        if tool is None or args is None:
            return ToolResult(call.id, call.name, encode_result({"error": error}), ok=False)
        try:
            if tool.read_only:
                payload = await tool.run(args, ctx)
            else:  # edit tools build on the turn's draft one at a time (changes/draft.py)
                draft = ctx.change_draft
                async with draft.lock:
                    before = draft.current_days(ctx.snapshot.days if ctx.snapshot else ())
                    lines_before = len(draft.summary)
                    payload = await tool.run(args, ctx)
                    if payload.get("ok") is True:  # what it added, so the validator can leave it out again
                        draft.record_step(call.name, call.arguments or "{}", before, lines_before)
        except Exception:
            logger.exception("Assistant tool %s failed (trip %s)", call.name, ctx.trip_id)
            return ToolResult(call.id, call.name, encode_result({"error": "This lookup failed. Don't guess the answer."}), ok=False)
        return ToolResult(call.id, call.name, encode_result(payload), ok=True)


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in err['loc']) or 'arguments'}: {err['msg']}" for err in exc.errors()[:3])
    return "arguments must be a JSON object"
