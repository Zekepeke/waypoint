"""The trip's group packing list (Sprint 3, Story 4): suggested from the trip, then the members' own.

Suggestions come from app/services/packing_rules.py (rules over the plan's weather, places, length and travel, no
LLM). Members add their own items, remove any, say who brings what ("everyone", one member, or nobody yet) and
check items off. Generating again after the itinerary changed merges the new suggestions in (`merge_suggestions`):
it adds what's new and refreshes or drops suggestions nobody has touched, and never changes anything a member added,
edited, assigned or checked off, or brings back a suggestion someone removed.

Storage is repositories/packing.py (one doc under live/, which members' browsers listen to). Assignees and check-offs
of people no longer on the trip are ignored here, on the way out, so leaving needs no cleanup.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import InvalidAssignee, NoItinerary, PackingItemNotFound, PackingListFull
from app.repositories import packing as repo
from app.repositories.packing import PackingDoc, PackingItem, TripState
from app.schemas.packing import (
    EVERYONE,
    MAX_ITEMS,
    PackedUpdate,
    PackingGeneration,
    PackingItemCreate,
    PackingItemOut,
    PackingItemUpdate,
    PackingListOut,
)
from app.schemas.trips import TripOut
from app.services.packing_rules import CATEGORIES, RULES, Suggestion, build_context, suggest
from app.services.weather import WeatherService
from recommendation_system.api.service import WEATHER_BUDGET_S, wait_for_pending_save
from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import LegOut, StopOut, TripPlanResponse
from recommendation_system.storage import repository as plan_repo

logger = logging.getLogger(__name__)

RULE_ORDER = {rule.key: i for i, rule in enumerate(RULES)}
CUSTOM_SORT = len(RULES)  # members' own items come after the suggestions in their category
_CATEGORY_ORDER: dict[str, int] = {category: i for i, category in enumerate(CATEGORIES)}


# ---- reading out -------------------------------------------------------------------------------------------------


def _item_out(item: PackingItem, member_ids: set[str]) -> PackingItemOut:
    assignee = item.assignee if item.assignee == EVERYONE or item.assignee in member_ids else None
    return PackingItemOut(
        id=item.id,
        name=item.name,
        category=item.category if item.category in _CATEGORY_ORDER else "Misc",  # type: ignore[arg-type]
        quantity=item.quantity,
        source=item.source,
        rule_key=item.rule_key,
        reason=item.reason,
        assignee=assignee,
        packed_by={uid: at for uid, at in item.packed_by.items() if uid in member_ids},
        created_by=item.created_by,
        updated_at=item.updated_at,
    )


def _sort_key(item: PackingItem) -> tuple[int, int, datetime, str]:
    return (_CATEGORY_ORDER.get(item.category, len(CATEGORIES)), item.sort, item.created_at, item.id)


def list_out(
    doc: PackingDoc, member_ids: Iterable[str], trip_version: int, generation: Optional[PackingGeneration] = None,
) -> PackingListOut:
    members = set(member_ids)
    return PackingListOut(
        items=[_item_out(item, members) for item in sorted(doc.items.values(), key=_sort_key)],
        generated_at=doc.generated_at,
        generated_for_version=doc.generated_for_version,
        trip_version=trip_version,
        updated_at=doc.updated_at,
        stale=doc.generated_for_version is not None and trip_version > doc.generated_for_version,
        generation=generation,
    )


def get_list(db: FirestoreClient, trip: TripOut) -> PackingListOut:
    return list_out(repo.read(db, trip.id), trip.trip_members.keys(), trip.version)


# ---- generating --------------------------------------------------------------------------------------------------


def merge_suggestions(
    doc: PackingDoc, suggestions: Iterable[Suggestion], *, now: datetime, version: int, uid: str,
) -> PackingGeneration:
    """Merge a fresh run of the rules into the list, in place. Adds suggestions the list lacks (unless a member
    removed them); refreshes the quantity and reason of suggestions no member has touched, and drops those whose
    rule no longer applies. Members' own items and anything a member edited, assigned or checked off stay as they are."""
    fresh = {s.rule_key: s for s in suggestions}
    summary = PackingGeneration()

    for item in list(doc.items.values()):
        if item.source != "suggested" or item.touched or item.rule_key is None:
            continue
        new = fresh.get(item.rule_key)
        if new is None:
            del doc.items[item.id]
            summary.removed += 1
        elif (item.name, item.category, item.quantity, item.reason) != (new.name, new.category, new.quantity, new.reason):
            item.name, item.category, item.quantity, item.reason = new.name, new.category, new.quantity, new.reason
            item.updated_at = now
            summary.updated += 1

    present = {item.rule_key for item in doc.items.values() if item.rule_key}
    for s in fresh.values():
        if s.rule_key in present or s.rule_key in doc.dismissed:
            continue
        item_id = f"s_{s.rule_key}"
        doc.items[item_id] = PackingItem(
            id=item_id, name=s.name, category=s.category, quantity=s.quantity, source="suggested",
            created_at=now, updated_at=now, rule_key=s.rule_key, reason=s.reason,
            sort=RULE_ORDER.get(s.rule_key, CUSTOM_SORT), assignee=s.default_assignee, created_by=uid,
        )
        summary.added += 1

    doc.generated_at = now
    doc.generated_for_version = version
    return summary


async def load_plan(db: FirestoreClient, trip_id: str, weather_service: Optional[WeatherService]) -> TripPlanResponse:
    """The parts of the trip's plan the rules read: its days (with weather), stops and legs. Lighter than
    GET /plan (no photos, place details or suggestions). Days still missing a forecast get one, within the same time
    budget GET /plan gives it; without it the weather rules just have less to go on."""
    await wait_for_pending_save(trip_id)
    latest, days = await asyncio.gather(
        asyncio.to_thread(plan_repo.load_latest, db, trip_id),
        asyncio.to_thread(plan_repo.load_days, db, trip_id),
    )
    latest = latest or {}
    stops = [StopOut.model_validate(s) for s in latest.get("stops", [])]
    legs = [LegOut.model_validate(leg) for leg in latest.get("legs", [])]
    today = datetime.now(timezone.utc).date()
    if days and weather_service is not None and weather_service.is_configured() and any(
        d.weather is None and d.date >= today for d in days
    ):
        try:
            await asyncio.wait_for(weather_service.enrich_days(
                days=days, stops=stops, is_road_trip=latest.get("request", {}).get("tripType") == "road_trip",
                today=today,
            ), WEATHER_BUDGET_S)
        except Exception as exc:  # the list is still useful without the forecast
            logger.warning("Weather for trip %s's packing list failed or ran long: %r", trip_id, exc)
    return TripPlanResponse(trip_id=trip_id, status="complete" if days else "not_generated", days=days, legs=legs,
                            stops=stops)


async def generate(
    db: FirestoreClient, trip: TripOut, uid: str, weather_service: Optional[WeatherService], config: RecommenderConfig,
) -> PackingListOut:
    """Suggest items from the trip's itinerary and merge them into its list (the first time, that fills it)."""
    plan = await load_plan(db, trip.id, weather_service)
    if not plan.days:
        raise NoItinerary()
    suggestions = suggest(build_context(trip, plan, config.categories.keys()))

    def change(doc: PackingDoc, state: TripState, now: datetime) -> PackingGeneration:
        return merge_suggestions(doc, suggestions, now=now, version=state.version, uid=uid)

    doc, state, summary = await asyncio.to_thread(repo.mutate, db, trip.id, uid, change)
    return list_out(doc, state.member_ids, state.version, summary)


# ---- members' changes --------------------------------------------------------------------------------------------


def _check_assignee(assignee: Optional[str], state: TripState) -> Optional[str]:
    if assignee is None or assignee == EVERYONE or assignee in state.member_ids:
        return assignee
    raise InvalidAssignee()


def _item(doc: PackingDoc, item_id: str) -> PackingItem:
    item = doc.items.get(item_id)
    if item is None:
        raise PackingItemNotFound()
    return item


def _mutate_and_list(db: FirestoreClient, trip_id: str, uid: str, change: repo.Change) -> PackingListOut:
    doc, state, _ = repo.mutate(db, trip_id, uid, change)
    return list_out(doc, state.member_ids, state.version)


def add_item(db: FirestoreClient, trip_id: str, uid: str, payload: PackingItemCreate) -> PackingListOut:
    def change(doc: PackingDoc, state: TripState, now: datetime) -> None:
        if len(doc.items) >= MAX_ITEMS:
            raise PackingListFull()
        item_id = f"c_{uuid.uuid4().hex[:12]}"
        doc.items[item_id] = PackingItem(
            id=item_id, name=payload.name, category=payload.category, quantity=payload.quantity, source="custom",
            created_at=now, updated_at=now, sort=CUSTOM_SORT, assignee=_check_assignee(payload.assignee, state),
            touched=True, created_by=uid,
        )

    return _mutate_and_list(db, trip_id, uid, change)


def _reassign(item: PackingItem, assignee: Optional[str]) -> None:
    """A check-off means something else on an "everyone" item (my own copy is packed) than on any other (the item is
    packed), so moving an item to or from "everyone" starts its check-offs over."""
    if assignee == item.assignee:
        return
    if EVERYONE in (assignee, item.assignee):
        item.packed_by = {}
    item.assignee = assignee


def update_item(
    db: FirestoreClient, trip_id: str, uid: str, item_id: str, payload: PackingItemUpdate,
) -> PackingListOut:
    sent = payload.model_fields_set

    def change(doc: PackingDoc, state: TripState, now: datetime) -> None:
        item = _item(doc, item_id)
        if payload.name is not None:
            item.name = payload.name
        if payload.category is not None:
            item.category = payload.category
        if payload.quantity is not None:
            item.quantity = payload.quantity
        if "assignee" in sent:
            _reassign(item, _check_assignee(payload.assignee, state))
        item.touched = True
        item.updated_at = now

    return _mutate_and_list(db, trip_id, uid, change)


def remove_item(db: FirestoreClient, trip_id: str, uid: str, item_id: str) -> PackingListOut:
    def change(doc: PackingDoc, state: TripState, now: datetime) -> None:
        item = _item(doc, item_id)
        if item.source == "suggested" and item.rule_key:
            doc.dismissed.add(item.rule_key)  # so generating again doesn't bring it back
        del doc.items[item_id]

    return _mutate_and_list(db, trip_id, uid, change)


def set_packed(db: FirestoreClient, trip_id: str, uid: str, item_id: str, payload: PackedUpdate) -> PackingListOut:
    """Check an item off, or back on. On an "everyone" item it's the caller's own copy; on any other item it's the
    item (unchecking clears it for everyone)."""

    def change(doc: PackingDoc, state: TripState, now: datetime) -> None:
        item = _item(doc, item_id)
        if payload.packed:
            item.packed_by.setdefault(uid, now)
        elif item.assignee == EVERYONE:
            item.packed_by.pop(uid, None)
        else:
            item.packed_by = {}
        item.touched = True
        item.updated_at = now

    return _mutate_and_list(db, trip_id, uid, change)
