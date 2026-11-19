"""Pinned items (Story 10): adding and removing them, each in one transaction with the trip's version check and bump,
so other members' pages pick the change up (live/state, useLiveTrip).

Adding one saves it on trip.pinnedItems and puts its stop in that day's plan at its time (scheduling/pinned.py); the
places it made way for go back to the suggestions, and so does its venue wherever else the trip has it as a stop. Nothing is searched or planned again. Removing one takes out the
item and its stop and changes nothing else. Neither is saved when the item can't be added as asked (a 422 that says
why: outside_trip_dates, invalid_time, pinned_overlap, must_visit_overlap; a 400 already_pinned for an event
that's already pinned)."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.errors import (
    AlreadyPinned,
    PinnedInvalidTime,
    PinnedItemNotFound,
    PinnedOutsideTripDates,
    PinnedOverlap,
    VenueUnreachable,
)
from app.repositories import trip_versions as versions
from app.schemas.pinned_items import (
    DisplacedStop,
    PinnedItem,
    PinnedItemAdded,
    PinnedItemCreate,
    PinnedItemRemoved,
    PinnedKind,
)
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.pinned import (
    REACH_KM,
    Displaced,
    FixedBlock,
    Placement,
    is_same_venue,
    km_from_plan,
    minutes,
    overlaps,
    place_pinned,
)
from recommendation_system.schemas import Day
from recommendation_system.storage import repository as plan_repo

_CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def block_of(item: PinnedItem) -> FixedBlock:
    return FixedBlock(
        pinned_id=item.id, title=item.title, day=item.date, start=minutes(item.start_time),
        end=minutes(item.end_time), location=LatLng(item.venue.lat, item.venue.lng), venue_name=item.venue.name,
        venue_place_id=item.venue.place_id, url=item.source_ref.url if item.source_ref else None,
        address=item.booking.address if item.booking else None)


def placeable(items: Iterable[PinnedItem]) -> list[FixedBlock]:
    """The items a plan has a stop for: those inside the trip's dates."""
    return [block_of(i) for i in items if not i.flagged]


def stored_items(data: dict[str, Any]) -> list[PinnedItem]:
    return [PinnedItem.model_validate(i) for i in data.get("pinnedItems") or []]


def _dump(items: Iterable[PinnedItem]) -> list[dict[str, Any]]:
    return [i.model_dump(by_alias=True, mode="json") for i in items]


def flagged_for_dates(data: dict[str, Any], start: date, end: date) -> Optional[list[dict[str, Any]]]:
    """The trip's pinned items with `flagged` set for new dates (outside them: flagged; inside: not), or None when
    none changes. Items are never dropped here: the traveler decides what to do with one outside the trip."""
    items = stored_items(data)
    updated = [i.model_copy(update={"flagged": not start <= i.date <= end}) for i in items]
    if all(a.flagged == b.flagged for a, b in zip(items, updated)):
        return None
    return _dump(updated)


def _check_times(body: PinnedItemCreate) -> tuple[str, str]:
    start, end = body.start_time, body.end_time
    if not start or not end or not _CLOCK.match(start) or not _CLOCK.match(end):
        raise PinnedInvalidTime("Give a start and an end time (HH:MM).")
    if end <= start:
        raise PinnedInvalidTime(f"{body.title} ends at {end}, before it starts at {start}.")
    return start, end


def _same_source(a: PinnedItem, b: PinnedItem) -> bool:
    """Both come from the same provider's same item (one Ticketmaster event, whatever its times)."""
    return (a.source_ref is not None and b.source_ref is not None
            and (a.source_ref.provider, a.source_ref.id) == (b.source_ref.provider, b.source_ref.id))


def _trip_dates(data: dict[str, Any]) -> tuple[date, date]:
    return date.fromisoformat(str(data["startDate"])[:10]), date.fromisoformat(str(data["endDate"])[:10])


def _displaced_out(placement: Placement) -> list[DisplacedStop]:
    return [DisplacedStop(place_id=d.activity.place_id, name=d.activity.name, start_time=d.activity.start_time,
                          end_time=d.activity.end_time, reason=d.reason,
                          new_start_time=d.moved_to[0] if d.moved_to else None,
                          new_end_time=d.moved_to[1] if d.moved_to else None)
            for d in placement.displaced]


def _day_ref(db: FirestoreClient, trip_id: str, day: date) -> Any:
    return db.collection(plan_repo.TRIPS).document(trip_id).collection(plan_repo.DAYS).document(day.isoformat())


def _other_days(db: FirestoreClient, trip_id: str, transaction: Any, first: date, last: date,
                skip: date) -> list[Day]:
    """The plan's days other than `skip`, read in the transaction."""
    refs = [_day_ref(db, trip_id, first + timedelta(days=n)) for n in range((last - first).days + 1)
            if first + timedelta(days=n) != skip]
    return [Day.model_validate(s.to_dict()) for s in db.get_all(refs, transaction=transaction) if s.exists]


def _without_venue(days: list[Day], block: FixedBlock) -> tuple[list[Day], list[Displaced]]:
    """The other days that have the item's venue as a stop, without it (back to the suggestions), and those stops.
    The pinned stop is the visit; a must-visit there is the traveler's own choice and stays."""
    changed: list[Day] = []
    gone: list[Displaced] = []
    for day in days:
        drop = [a for a in day.activities if is_same_venue(a, block) and not a.must_visit]
        if drop:
            changed.append(day.model_copy(update={"activities": [a for a in day.activities if a not in drop]}))
            gone += [Displaced(a, "suggested") for a in drop]
    return changed, gone


def add_pinned_item(
    db: FirestoreClient, trip_id: str, body: PinnedItemCreate, *, caller_uid: str, expected_version: int,
    config: RecommenderConfig, now: Optional[datetime] = None,
) -> PinnedItemAdded:
    start, end = _check_times(body)
    item = PinnedItem(
        id=uuid.uuid4().hex, title=body.title, date=body.date, start_time=start, end_time=end, timezone=body.timezone,
        venue=body.venue, kind=body.kind, source_ref=body.source_ref, booking=body.booking, added_by=caller_uid,
        added_at=now or datetime.now(timezone.utc))
    out: dict[str, Any] = {}

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        out.clear()  # a contended transaction runs again
        first, last = _trip_dates(data)
        if not first <= item.date <= last:
            raise PinnedOutsideTripDates(f"{item.date.isoformat()} isn't one of this trip's days "
                                         f"({first.isoformat()} to {last.isoformat()}).")
        items = stored_items(data)
        if item.source_ref and any(_same_source(other, item) for other in items):
            raise AlreadyPinned()  # the same event twice, not an overlap with a different one
        for other in items:
            if other.date == item.date and overlaps(minutes(other.start_time), minutes(other.end_time),
                                                    minutes(start), minutes(end)):
                raise PinnedOverlap(f"This overlaps {other.title} ({other.start_time}-{other.end_time}). "
                                    "Remove it first.")
        # Every read before any write: the day, the trip's other days, then the places that make way for the item.
        snap = _day_ref(db, trip_id, item.date).get(transaction=transaction)
        if snap.exists:
            others = _other_days(db, trip_id, transaction, first, last, item.date)
            day, block, away = Day.model_validate(snap.to_dict()), block_of(item), None
            if day.kind != "explore":  # a travel day: the venue has to be near where the drive is at that time
                around = [_day_ref(db, trip_id, item.date + timedelta(days=n)).get(transaction=transaction)
                          for n in (-1, 1)]
                before, after = (Day.model_validate(s.to_dict()) if s.exists else None for s in around)
                away = km_from_plan(day, block, before, after)
                if away is not None and away > REACH_KM:
                    raise VenueUnreachable(f"You'll be about {round(away)} km away from {item.venue.name} that day.")
            placement = place_pinned(day, block, config, away_km=away)  # MustVisitOverlap
            venue_days, venue_stops = _without_venue(others, block)
            placement = Placement(placement.day, placement.displaced + venue_stops, placement.warnings)
            ids = {d.activity.place_id for d in placement.displaced
                   if d.activity.place_id and d.reason != "meal_moved"}
            recs = []
            if ids:
                pool = plan_repo.read_pool(db, trip_id, transaction, ids)
                recs = [r.model_copy(update={"status": "suggested", "scheduled_date": None})
                        for r in pool.places() if r.place_id in ids and r.status == "scheduled"]
            plan_repo.queue_plan_edits(db, transaction, trip_id, [placement.day, *venue_days], recs)
            out.update(day=placement.day, displaced=_displaced_out(placement), warnings=placement.warnings)
        return {"pinnedItems": _dump([*items, item])}

    version = versions.mutate_trip(db, trip_id, expected_version, caller_uid, apply)
    return PinnedItemAdded(item=item, version=version, **out)


def remove_pinned_item(
    db: FirestoreClient, trip_id: str, item_id: str, *, caller_uid: str, expected_version: int,
    kind: Optional[PinnedKind] = None,
) -> PinnedItemRemoved:
    """Take the item and its stop out. The rest of the plan stays exactly as it is (what made way for the item stays
    in the suggestions). With `kind`, only an item of that kind is taken out (another is pinned_item_not_found)."""
    out: dict[str, Any] = {}

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        out.clear()
        items = stored_items(data)
        item = next((i for i in items if i.id == item_id and (kind is None or i.kind == kind)), None)
        if item is None:
            raise PinnedItemNotFound()
        snap = _day_ref(db, trip_id, item.date).get(transaction=transaction)
        if snap.exists:
            day = Day.model_validate(snap.to_dict())
            kept = [a for a in day.activities if a.pinned_id != item_id]
            if len(kept) != len(day.activities):
                day = day.model_copy(update={"activities": kept})
                plan_repo.queue_plan_edits(db, transaction, trip_id, [day], [])
            out["day"] = day
        return {"pinnedItems": _dump(i for i in items if i.id != item_id)}

    version = versions.mutate_trip(db, trip_id, expected_version, caller_uid, apply)
    return PinnedItemRemoved(version=version, **out)
