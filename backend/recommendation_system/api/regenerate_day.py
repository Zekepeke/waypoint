"""Regenerating one day of a trip's plan (Story 11): preview it, then apply it (and undo it, through the change-set
undo route). The planning is scheduling/one_day.py; this reads what it needs and writes what it decides.

- Preview reads the plan and its stored places (the search is reused as it is: no fingerprint check, no place
  lookups), plans the day and returns it with a hash and the before/after diff the trip page previews. It writes
  nothing.
- Apply plans the day again from the same inputs (the day's stored weather, not a fresh forecast) and refuses with 409
  when the hash differs from the preview's, or the trip moved past expectedVersion. It's written as a change set
  that's applied as it's made (kind "regenerate_day", replace_days), in one transaction that checks the version,
  writes the day and the places' statuses, keeps the day it replaces, and bumps the version (so the trip's history
  has it). Undo is the change set's own (POST /trips/{id}/assistant/changes/{id}/undo).
- Not yet: road trips, travel days and the way home, a placeholder plan, and a trip whose settings changed since its
  plan was made (400 with a code for each; the last asks for a full regeneration). Places taken out of the trip
  since then are simply left out of the day.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable, Optional, Sequence

from google.cloud.firestore import Client as FirestoreClient
from pydantic import ConfigDict, Field, ValidationError

from app.errors import (
    ChangeAlreadyDecided,
    DayConstraintsInvalid,
    PlanDayNotFound,
    RecommendationsNotGenerated,
    RegenerateNotStayDay,
    RegeneratePlaceholderPlan,
    RegeneratePreviewChanged,
    RegenerateRoadTrip,
    RegenerateSettingsChanged,
    RegenerateTooFewPlaces,
    TripConflict,
)
from app.schemas.pinned_items import PinnedItem
from app.schemas.trips import TripOut
from app.services import pinned_items as pinned_service
from recommendation_system.api.service import stored_bubbles, stored_stops
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, ResolvedStop
from recommendation_system.scheduling.one_day import (
    DayConstraints,
    constraint_problem,
    day_hash,
    has_activities,
    regenerate_stay_day,
)
from recommendation_system.scheduling.pinned import FixedBlock
from recommendation_system.schemas import Day, GenerateRequest, Recommendation, StopOut
from recommendation_system.schemas.common import CamelModel, PlaceId
from recommendation_system.storage import repository as repo
from scheduling.trip_input_adapter import trip_json_to_generate_request
from trip_assistant.changes.draft import build_preview
from trip_assistant.changes.models import ChangePreview, ChangeSet, RecStatus
from trip_assistant.changes.repository import ChangeStore, Outcome, PlanState
from trip_assistant.changes.service import discard_decision, plan_version
from trip_assistant.context.snapshot import _is_placeholder

MAX_EXCLUDED = 200


class RegenerateDayIn(CamelModel):
    """The body of both routes. excludeIds: places earlier previews offered, so "try again" gives another day."""

    model_config = ConfigDict(alias_generator=CamelModel.model_config["alias_generator"], populate_by_name=True,
                              extra="forbid")

    constraints: DayConstraints = Field(default_factory=DayConstraints)
    exclude_ids: list[PlaceId] = Field(default_factory=list, max_length=MAX_EXCLUDED)


class RegenerateApplyIn(RegenerateDayIn):
    hash: str = Field(min_length=1, max_length=64)


class RegeneratedDayOut(CamelModel):
    day: Day
    hash: str
    preview: ChangePreview  # the day before and after, as the trip page previews a change


class RegenerateAppliedOut(CamelModel):
    change_id: str  # for Undo (POST /trips/{tripId}/assistant/changes/{changeId}/undo)
    day: Day
    version: int


def parse_body(raw: Any, model: type[RegenerateDayIn]) -> RegenerateDayIn:
    """The body, or 400 day_constraints_invalid naming what's wrong (an unknown pace, a field it doesn't take)."""
    try:
        return model.model_validate(raw if raw is not None else {})
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise DayConstraintsInvalid(f"{where}: {first.get('msg')}" if where else str(first.get("msg"))) from exc


def _settings(request: GenerateRequest) -> tuple[Any, ...]:
    """What a day is planned from that the traveler can change on the trip: if any of it changed since the plan was
    made, one day can't be planned on its own (the rest of the plan no longer matches the trip). Single places taken
    out of the trip (excluded activities) aren't among them: that's everyday editing, and the day leaves them out."""
    prefs = request.preferences

    def places(*lists: Sequence[Any]) -> list[str]:
        return sorted({p.place_id or p.name.strip().lower() for group in lists for p in group})

    return (
        request.trip_type, request.start_date, request.end_date, [s.place_id for s in request.stops],
        sorted(prefs.styles), sorted(set(request.excluded_styles) | set(prefs.excluded_styles)),
        places(request.excluded_places, prefs.excluded_places),
        sorted(m.place_id for m in request.must_visit), prefs.pace,
    )


@dataclass
class DayInputs:
    """Everything one day is planned from, as read."""

    trip: TripOut
    day: Day
    other_days: list[Day]
    places: list[Recommendation]
    bubbles: list[Bubble]
    stop: ResolvedStop
    request: GenerateRequest
    pinned: list[FixedBlock]
    left_out: set[str]  # places taken out of the trip since its plan was made: never on the day


def load_inputs(db: FirestoreClient, trip: TripOut, when: date) -> DayInputs:
    latest = repo.load_latest(db, trip.id)
    return inputs_from(trip, latest, lambda: repo.load_days(db, trip.id), lambda: repo.read_pool(db, trip.id).places(),
                       when)


def inputs_from(trip: TripOut, latest: Optional[dict[str, Any]], days: Callable[[], Sequence[Day]],
                places: Callable[[], Sequence[Recommendation]], when: date,
                extra_pins: Sequence[PinnedItem] = ()) -> DayInputs:
    """The inputs from what's already been read: the assistant's replan_day passes the plan as its turn's draft would
    leave it (so a day replanned after other edits doesn't take places they put elsewhere) and the pins it proposed
    (`extra_pins`, kept on the day like the trip's own). `days` and `places` are read only once the settings check
    passes."""
    if latest is None:
        raise RecommendationsNotGenerated()
    raw_request = latest.get("request") or {}
    if raw_request.get("tripType") == "road_trip":  # before reading the rest: a road trip's request is its own shape
        raise RegenerateRoadTrip()
    try:
        stored = GenerateRequest.model_validate(raw_request)
    except ValidationError as exc:  # made by an older planner: plan the whole trip again first
        raise RegenerateSettingsChanged() from exc
    if _is_placeholder([StopOut.model_validate(s) for s in latest.get("stops", [])]):
        raise RegeneratePlaceholderPlan()
    try:
        current = trip_json_to_generate_request(trip.model_dump(by_alias=True))
    except (ValidationError, ValueError) as exc:  # the trip can't be planned at all as it is now
        raise RegenerateSettingsChanged() from exc
    if _settings(current) != _settings(stored):
        raise RegenerateSettingsChanged()
    all_days = list(days())
    day = next((d for d in all_days if d.date == when), None)
    if day is None:
        raise PlanDayNotFound()
    stop = next((s for s in stored_stops(latest) if s.index == day.stop_index), None)
    if day.kind != "explore" or stop is None:
        raise RegenerateNotStayDay()
    pool = list(places())
    taken_out = current.preferences.excluded_activities
    ids = {p.place_id for p in taken_out if p.place_id}
    names = {p.name.strip().lower() for p in taken_out if p.name}
    left_out = {r.place_id for r in pool
                if r.place_id in ids or (r.wikidata or "") in ids or r.name.strip().lower() in names}
    pins = [*trip.pinned_items, *extra_pins]
    return DayInputs(
        trip=trip, day=day, other_days=[d for d in all_days if d.date != when], places=pool,
        bubbles=stored_bubbles(latest), stop=stop, request=stored,
        pinned=[b for b in pinned_service.placeable(pins, trip.start_date, trip.end_date) if b.day == when],
        left_out=left_out)


def plan_day(inputs: DayInputs, body: RegenerateDayIn, config: RecommenderConfig, *,
             fixed_must_visits: bool = False) -> Day:
    problem = constraint_problem(body.constraints, inputs.places, config)
    if problem:
        raise DayConstraintsInvalid(problem)
    day = regenerate_stay_day(inputs.day, inputs.other_days, inputs.places, inputs.bubbles, inputs.stop,
                              inputs.request, inputs.pinned, inputs.day.weather, body.constraints,
                              [*body.exclude_ids, *sorted(inputs.left_out)], config,
                              fixed_must_visits=fixed_must_visits)
    if not has_activities(day):  # only meals left: refused rather than offered as a day
        raise RegenerateTooFewPlaces()
    return day


def preview_day(db: FirestoreClient, trip: TripOut, when: date, body: RegenerateDayIn,
                config: RecommenderConfig) -> RegeneratedDayOut:
    inputs = load_inputs(db, trip, when)
    day = plan_day(inputs, body, config)
    return RegeneratedDayOut(day=day, hash=day_hash(day), preview=build_preview([inputs.day], [day]))


def _statuses(day_before: Day, day_after: Day, other_days: Sequence[Day], recs: Sequence[Recommendation]
              ) -> list[Recommendation]:
    """The places whose status the new day changes: newly planned ones are scheduled on it; the ones it dropped that no
    other day has go back to the suggestions."""
    after = {a.place_id for a in day_after.activities if a.place_id}
    elsewhere = {a.place_id: d.date for d in other_days for a in d.activities if a.place_id}
    moved: list[Recommendation] = []
    for rec in recs:
        if rec.place_id in after:
            if rec.status != "scheduled" or rec.scheduled_date != day_after.date:
                moved.append(rec.model_copy(update={"status": "scheduled", "scheduled_date": day_after.date}))
        elif rec.place_id not in elsewhere and rec.status == "scheduled" and rec.scheduled_date == day_before.date:
            moved.append(rec.model_copy(update={"status": "suggested", "scheduled_date": None}))
    return moved


def _apply_decision(new_day: Day, expected_version: int, caller_uid: str):  # type: ignore[no-untyped-def]
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        if change.status != "pending":
            raise ChangeAlreadyDecided()
        assert state is not None
        if state.trip.version != expected_version:
            raise TripConflict(state.trip.version)
        old = next(d for d in state.days if d.date == new_day.date)
        others = [d for d in state.days if d.date != new_day.date]
        moved = _statuses(old, new_day, others, state.recs)
        before = {r.place_id: r for r in state.recs}
        after_days = [new_day if d.date == new_day.date else d for d in state.days]
        return Outcome(
            change=change.model_copy(update={
                "status": "applied", "applied_at": datetime.now(timezone.utc), "applied_by": caller_uid,
                "after_version": plan_version(state, after_days, after_bump=True),
                "before_recs": [RecStatus(place_id=r.place_id, status=before[r.place_id].status,
                                          scheduled_date=before[r.place_id].scheduled_date) for r in moved],
            }),
            write_days=[new_day], write_recs=moved, save_before=[old])

    return decide


def _touched(change: ChangeSet, days: list[Day], before: list[Day]) -> set[str]:
    """The places whose status a regenerated day (or undoing it) can move: the day as it is, before, and after."""
    ids = {a.place_id for group in (days, before, change.replace_days or []) for d in group for a in d.activities
           if a.place_id}
    return {i for i in ids if i}


def apply_day(db: FirestoreClient, store: ChangeStore, trip: TripOut, when: date, body: RegenerateApplyIn,
              expected_version: int, caller_uid: str, config: RecommenderConfig) -> RegenerateAppliedOut:
    if trip.version != expected_version:
        raise TripConflict(trip.version)
    inputs = load_inputs(db, trip, when)
    day = plan_day(inputs, body, config)
    if day_hash(day) != body.hash:
        raise RegeneratePreviewChanged()
    change = ChangeSet(
        id=uuid.uuid4().hex, trip_id=trip.id, conversation_id="", created_by=caller_uid,
        created_at=datetime.now(timezone.utc), base_version=str(expected_version), kind="regenerate_day",
        summary=[f"Rebuilt day {inputs.day.day_index + 1}"], replace_days=[day],
        preview=build_preview([inputs.day], [day]))
    store.create(change)
    try:
        applied = store.transact(trip.id, change.id, _apply_decision(day, expected_version, caller_uid),
                                 rec_ids=_touched)
    except Exception:
        try:  # nothing was written but the proposal: mark it so it's never offered
            store.transact(trip.id, change.id, discard_decision())
        except Exception:
            pass
        raise
    return RegenerateAppliedOut(change_id=applied.id, day=day, version=expected_version + 1)
