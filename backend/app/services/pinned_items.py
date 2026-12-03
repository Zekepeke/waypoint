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
from typing import Any, Iterable, Literal, Optional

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
from app.schemas.flights import FlightRouteResponse
from app.schemas.pinned_items import (
    DisplacedStop,
    MadeWay,
    PinnedItem,
    PinnedItemAdded,
    PinnedItemCreate,
    PinnedItemRemoved,
    PinnedKind,
    RestoredStop,
)
from app.services import booked_flights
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
    with_travel,
)
from recommendation_system.schemas import Activity, Day
from recommendation_system.storage import repository as plan_repo

_CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def block_of(item: PinnedItem, first: Optional[date] = None, last: Optional[date] = None) -> FixedBlock:
    """The item as the planner sees it. With the trip's dates, a booked flight on its first or last day clears the
    day before or after it (flight_clears)."""
    return FixedBlock(
        pinned_id=item.id, title=item.title, day=item.date, start=minutes(item.start_time),
        end=minutes(item.end_time), location=LatLng(item.venue.lat, item.venue.lng), venue_name=item.venue.name,
        venue_place_id=item.venue.place_id, url=item.source_ref.url if item.source_ref else None,
        address=item.booking.address if item.booking else None,
        clears=flight_clears(item, first, last) if first is not None and last is not None else None,
        meal=item.booking is not None and item.booking.type == "restaurant")


def flight_clears(item: PinnedItem, first: date, last: date) -> Optional[Literal["before", "after"]]:
    """What a booked flight clears of its day: before it on the trip's first day (the traveler arrives with it),
    after it on the last (they leave). A flight on any other day, or anything else, clears nothing."""
    if item.booking is None or item.booking.type != "flight":
        return None
    if item.date == first:
        return "before"
    return "after" if item.date == last else None


def placeable(items: Iterable[PinnedItem], first: Optional[date] = None,
              last: Optional[date] = None) -> list[FixedBlock]:
    """The items a plan has a stop for: those inside the trip's dates (`first` to `last`, for its booked flights)."""
    return [block_of(i, first, last) for i in items if not i.flagged]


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


def same_source(a: PinnedItem, b: PinnedItem) -> bool:
    """Both come from the same provider's same item (one Ticketmaster event, whatever its times)."""
    return (a.source_ref is not None and b.source_ref is not None
            and (a.source_ref.provider, a.source_ref.id) == (b.source_ref.provider, b.source_ref.id))


def overlap_problem(item: PinnedItem, items: Iterable[PinnedItem], first: date, last: date) -> Optional[str]:
    """Why `item` can't be pinned beside `items` (pinned items never overlap one another, nor the time a booked
    flight clears), or None. Also used for the pins the assistant proposes (Story 12)."""
    start, end = minutes(item.start_time), minutes(item.end_time)
    block = block_of(item, first, last)
    for other in items:
        if other.date != item.date:
            continue
        if overlaps(minutes(other.start_time), minutes(other.end_time), start, end):
            return f"This overlaps {other.title} ({other.start_time}-{other.end_time}). Remove it first."
        if overlaps(minutes(other.start_time), minutes(other.end_time), block.busy_start, block.busy_end):
            when = "before it lands" if block.clears == "before" else "after it leaves"
            return f"{other.title} ({other.start_time}-{other.end_time}) is {when}. Remove it first."
        other_block = block_of(other, first, last)  # an arriving flight saved already: nothing before it
        if overlaps(other_block.busy_start, other_block.busy_end, start, end):
            when = (f"lands at {other.end_time}: nothing can go before it" if other_block.clears == "before"
                    else f"leaves at {other.start_time}: nothing can go after it")
            return f"{other.title} {when} that day."
    return None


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


def without_venue(days: list[Day], block: FixedBlock) -> tuple[list[Day], list[tuple[Day, Displaced]]]:
    """The other days that have the item's venue as a stop, without it (back to the suggestions), and those stops
    with the day they were on. The pinned stop is the visit; a must-visit there is the traveler's own choice and
    stays."""
    changed: list[Day] = []
    gone: list[tuple[Day, Displaced]] = []
    for day in days:
        drop = [a for a in day.activities if is_same_venue(a, block) and not a.must_visit]
        if drop:
            changed.append(day.model_copy(update={"activities": [a for a in day.activities if a not in drop]}))
            gone += [(day, Displaced(a, "suggested")) for a in drop]
    return changed, gone


def _made_way(day: Day, gone: Displaced) -> MadeWay:
    a = gone.activity
    return MadeWay(date=day.date, activity=a, reason=gone.reason,
                   moved_start=gone.moved_to[0] if gone.moved_to else None,
                   moved_end=gone.moved_to[1] if gone.moved_to else None,
                   was_pillar=bool(a.place_id) and a.place_id == day.pillar_place_id)


def restore_made_way(
    item: PinnedItem, days: dict[date, Day], statuses: dict[str, str], config: RecommenderConfig,
) -> tuple[list[Day], list[RestoredStop], dict[str, date]]:
    """What a removed booking made way for, put back where it was, for each that still fits: the plan's days as
    they are now (the booking's own stop already out), and each place's status in the pool now. A moved meal goes
    back to its time; a stop or dropped meal goes back in at its time, unless that time is taken now, the place is
    in the plan again (the traveler added it since) or it's no longer one to offer (excluded since). Moved meals
    go first, so a stop can have back the slot its meal had made room in. The days changed, each stop with whether
    it went back (and why not), and the places scheduled again with their day."""
    activities = {d: list(day.activities) for d, day in days.items()}
    planned = {a.place_id for acts in activities.values() for a in acts if a.place_id}
    changed: set[date] = set()
    pillars: dict[date, Activity] = {}
    scheduled: dict[str, date] = {}
    out: list[RestoredStop] = []

    def free(d: date, start: str, end: str, skip: Optional[Activity] = None) -> bool:
        return not any(a is not skip and overlaps(minutes(a.start_time), minutes(a.end_time), minutes(start),
                                                  minutes(end)) for a in activities[d])

    for entry in sorted(item.made_way, key=lambda e: e.reason != "meal_moved"):
        a, d = entry.activity, entry.date
        why_not: Optional[str] = None
        if d not in activities:
            why_not = "That day isn't in the plan anymore."
        elif entry.reason == "meal_moved":
            current = next((x for x in activities[d] if x.is_meal and x.place_id == a.place_id and x.name == a.name
                            and x.start_time == entry.moved_start), None)
            if current is None:
                why_not = "It was changed since."
            elif not free(d, a.start_time, a.end_time, skip=current):
                why_not = f"Its time ({a.start_time}) is taken now."
            else:
                activities[d][activities[d].index(current)] = current.model_copy(update={
                    "start_time": a.start_time, "end_time": a.end_time, "weather": a.weather})
        elif a.place_id and a.place_id in planned:
            why_not = "It's already in the plan."
        elif a.place_id and statuses.get(a.place_id, "suggested") != "suggested":
            why_not = "It isn't offered anymore."
        elif not free(d, a.start_time, a.end_time):
            why_not = f"Its time ({a.start_time}) is taken now."
        else:
            activities[d].append(a)
            if a.place_id:
                planned.add(a.place_id)
                scheduled[a.place_id] = d
            if entry.was_pillar:
                pillars[d] = a
        if why_not is None:
            changed.add(d)
        out.append(RestoredStop(place_id=a.place_id, name=a.name, date=d, start_time=a.start_time,
                                end_time=a.end_time, restored=why_not is None, why_not=why_not))

    updated: list[Day] = []
    for d in sorted(changed):
        update: dict[str, Any] = {"activities": with_travel(activities[d], config)}
        if d in pillars and days[d].pillar_place_id is None:
            update.update(pillar_place_id=pillars[d].place_id, pillar_name=pillars[d].name)
        updated.append(days[d].model_copy(update=update))
    return updated, out, scheduled


def add_pinned_item(
    db: FirestoreClient, trip_id: str, body: PinnedItemCreate, *, caller_uid: str, expected_version: int,
    config: RecommenderConfig, now: Optional[datetime] = None, flight_route: Optional[FlightRouteResponse] = None,
) -> PinnedItemAdded:
    """Pin the item at its time on its day. `flight_route`: a flight booking as the trip's flight, which it becomes
    when it lands on the trip's first day (services/booked_flights.py)."""
    start, end = _check_times(body)
    item = PinnedItem(
        id=uuid.uuid4().hex, title=body.title, date=body.date, start_time=start, end_time=end, timezone=body.timezone,
        venue=body.venue, kind=body.kind, source_ref=body.source_ref, booking=body.booking, added_by=caller_uid,
        added_at=now or datetime.now(timezone.utc))
    out: dict[str, Any] = {}

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        nonlocal saved
        out.clear()  # a contended transaction runs again
        saved = item
        first, last = _trip_dates(data)
        if not first <= item.date <= last:
            raise PinnedOutsideTripDates(f"{item.date.isoformat()} isn't one of this trip's days "
                                         f"({first.isoformat()} to {last.isoformat()}).")
        items = stored_items(data)
        block = block_of(item, first, last)
        if item.source_ref and any(same_source(other, item) for other in items):
            raise AlreadyPinned()  # the same event twice, not an overlap with a different one
        clash = overlap_problem(item, items, first, last)
        if clash:
            raise PinnedOverlap(clash)
        # Every read before any write: the day, the trip's other days, then the places that make way for the item.
        snap = _day_ref(db, trip_id, item.date).get(transaction=transaction)
        if snap.exists:
            others = _other_days(db, trip_id, transaction, first, last, item.date)
            day, away = Day.model_validate(snap.to_dict()), None
            if day.kind != "explore":  # a travel day: the venue has to be near where the drive is at that time
                around = [_day_ref(db, trip_id, item.date + timedelta(days=n)).get(transaction=transaction)
                          for n in (-1, 1)]
                before, after = (Day.model_validate(s.to_dict()) if s.exists else None for s in around)
                away = km_from_plan(day, block, before, after)
                if away is not None and away > REACH_KM:
                    raise VenueUnreachable(f"You'll be about {round(away)} km away from {item.venue.name} that day.")
            # A must-visit in the time a booked flight clears makes way (with a warning): the flight was booked.
            placement = place_pinned(day, block, config, away_km=away,
                                     must_visit="make_way" if block.clears else "refuse")  # MustVisitOverlap
            venue_days, venue_stops = without_venue(others, block)
            if item.kind == "booking":  # kept so removing it can put them back (restore_made_way)
                saved = saved.model_copy(update={
                    "made_way": [_made_way(day, d) for d in placement.displaced]
                                + [_made_way(other, d) for other, d in venue_stops],
                    "plan_generated_at": plan_repo.generated_at(db, trip_id, transaction)})
            placement = Placement(placement.day, placement.displaced + [d for _, d in venue_stops],
                                  placement.warnings)
            ids = {d.activity.place_id for d in placement.displaced
                   if d.activity.place_id and d.reason != "meal_moved"}
            recs = []
            if ids:
                pool = plan_repo.read_pool(db, trip_id, transaction, ids)
                recs = [r.model_copy(update={"status": "suggested", "scheduled_date": None})
                        for r in pool.places() if r.place_id in ids and r.status == "scheduled"]
            plan_repo.queue_plan_edits(db, transaction, trip_id, [placement.day, *venue_days], recs)
            out.update(day=placement.day, displaced=_displaced_out(placement), warnings=placement.warnings)
        trip_updates, saved = booked_flights.on_add(data, saved, flight_route, first)
        out["replaced_flight"] = saved.replaces_flight
        return {"pinnedItems": _dump([*items, saved]), **trip_updates}

    saved = item
    version = versions.mutate_trip(db, trip_id, expected_version, caller_uid, apply)
    return PinnedItemAdded(item=saved, version=version, **out)


NEW_PLAN = "The plan was made again since this booking was added, so nothing was put back."


def remove_pinned_item(
    db: FirestoreClient, trip_id: str, item_id: str, *, caller_uid: str, expected_version: int,
    kind: Optional[PinnedKind] = None, config: Optional[RecommenderConfig] = None,
) -> PinnedItemRemoved:
    """Take the item and its stop out. An event leaves the rest of the plan exactly as it is (what made way for it
    stays in the suggestions). A booking also puts back what it made way for where that still fits
    (restore_made_way, with `config` for the travel between stops), listed in `restored`, as long as the plan is
    still the one it was added to. With `kind`, only an item of that kind is taken out (another is
    pinned_item_not_found)."""
    out: dict[str, Any] = {}

    def apply(transaction, trip_ref, data):  # type: ignore[no-untyped-def]
        out.clear()
        items = stored_items(data)
        item = next((i for i in items if i.id == item_id and (kind is None or i.kind == kind)), None)
        if item is None:
            raise PinnedItemNotFound()
        restoring = bool(item.made_way) and config is not None
        # Every read before any write: the item's day (every day, and the plan's run and places, to restore).
        snap = _day_ref(db, trip_id, item.date).get(transaction=transaction)
        days: dict[date, Day] = {}
        pool = None
        same_plan = False
        if restoring and snap.exists:
            first, last = _trip_dates(data)
            days = {d.date: d for d in _other_days(db, trip_id, transaction, first, last, item.date)}
            same_plan = plan_repo.generated_at(db, trip_id, transaction) == item.plan_generated_at
            ids = {e.activity.place_id for e in item.made_way if e.activity.place_id}
            if same_plan and ids:
                pool = plan_repo.read_pool(db, trip_id, transaction, ids)
        if snap.exists:
            day = Day.model_validate(snap.to_dict())
            kept = [a for a in day.activities if a.pinned_id != item_id]
            stop_removed = len(kept) != len(day.activities)
            if stop_removed:
                day = day.model_copy(update={"activities": kept})
            edited = [day] if stop_removed else []
            recs = []
            if restoring and same_plan:
                assert config is not None
                days[day.date] = day
                statuses = {r.place_id: r.status for r in pool.places()} if pool is not None else {}
                put_back, out["restored"], scheduled = restore_made_way(item, days, statuses, config)
                edited = [d for d in edited if d.date not in {p.date for p in put_back}] + put_back
                day = next((d for d in put_back if d.date == day.date), day)
                if pool is not None:
                    recs = [r.model_copy(update={"status": "scheduled", "scheduled_date": scheduled[r.place_id]})
                            for r in pool.places() if r.place_id in scheduled]
            elif restoring:
                out["restored"] = [RestoredStop(place_id=e.activity.place_id, name=e.activity.name, date=e.date,
                                                start_time=e.activity.start_time, end_time=e.activity.end_time,
                                                restored=False, why_not=NEW_PLAN) for e in item.made_way]
            if edited or recs:
                plan_repo.queue_plan_edits(db, transaction, trip_id, edited, recs)
            out["day"] = day
        trip_updates = booked_flights.on_remove(data, item)
        out["flight_restored"] = "flightRoute" in trip_updates
        return {"pinnedItems": _dump(i for i in items if i.id != item_id), **trip_updates}

    version = versions.mutate_trip(db, trip_id, expected_version, caller_uid, apply)
    return PinnedItemRemoved(version=version, **out)
