"""Putting a pinned item (an event at a fixed time, app/schemas/pinned_items.py) into a planned day, without planning
the day again: the item's stop goes in at its time and only what it collides with moves.

- A stop at the same venue (same place id, or the same name within SAME_VENUE_KM) leaves the day: the traveler is
  there for the event already.
- A stop the item overlaps goes back to the suggestions. A must-visit isn't moved: adding the item is refused
  (MustVisitOverlap), or, when the plan is being made again with the item already on the trip, it makes way with a
  warning (the item was there first).
- A meal the item overlaps moves to a free slot in its meal window, else it's dropped.
- On a travel day (driving, transit or the way home) the stop goes in all the same, with a warning: the drive is
  the traveler's to fit around it.
- A flight the traveler booked that lands on the trip's first day clears the day up to AFTER_LANDING_MIN past its
  landing, and one that leaves on the last day clears it from BEFORE_TAKEOFF_MIN ahead of its takeoff
  (FixedBlock.clears): the traveler isn't there, or is at the airport. What's in that time makes way as if the
  flight overlapped it.

Nothing else in the day moves; travel times are worked out again for the new order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Literal, Optional

from app.errors import MustVisitOverlap
from recommendation_system import geo
from recommendation_system.config import MealWindow, RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.timing import clock, travel_minutes
from recommendation_system.schemas import Activity, Day, LatLngOut

SAME_VENUE_KM = 0.15
# On a travel day, a venue farther than this from where the traveler is around the item's time can't be fitted.
REACH_KM = 50.0
END_OF_DAY = 24 * 60 - 1  # a stop can't run past midnight (the next day is its own plan)
# Time at the airport around a booked flight, on top of getting there: off the plane and out with the bags after
# landing, and checked in and through security before takeoff (the usual advice for a domestic flight).
AFTER_LANDING_MIN = 45
BEFORE_TAKEOFF_MIN = 90


@dataclass(frozen=True)
class FixedBlock:
    """A pinned item as the planner sees it: when it is and where."""

    pinned_id: str
    title: str
    day: date
    start: int  # minutes after midnight
    end: int
    location: LatLng
    venue_name: str
    venue_place_id: Optional[str] = None
    url: Optional[str] = None
    address: Optional[str] = None  # a booking's street address (an event's venue name stands in for one)
    # "before": nothing else that day before it ends (a flight arriving on the trip's first day); "after": nothing
    # from when it starts (one leaving on the last day). Its stop keeps its own times either way.
    clears: Optional[Literal["before", "after"]] = None
    # A stop already in the plan kept where it is when one day is planned again (scheduling/one_day.py): a traveler's
    # own stop is planned around like a pinned item, and put back exactly as it was.
    activity: Optional[Activity] = field(default=None, compare=False)
    # A meal in itself (a restaurant booking, a kept restaurant stop): it is the meal whose window it starts in.
    meal: bool = False

    def is_meal_in(self, window: MealWindow) -> bool:
        return self.meal and window.earliest <= self.start <= window.latest

    @property
    def busy_start(self) -> int:
        """When the day is taken from, for planning around it (getting to the venue comes on top)."""
        if self.clears == "before":
            return 0
        return max(0, self.start - BEFORE_TAKEOFF_MIN) if self.clears == "after" else self.start

    @property
    def busy_end(self) -> int:
        """When the day is free again, for planning around it (getting from the venue comes on top)."""
        if self.clears == "after":
            return END_OF_DAY
        return min(END_OF_DAY, self.end + AFTER_LANDING_MIN) if self.clears == "before" else self.end


DisplacedReason = Literal["suggested", "meal_moved", "meal_dropped"]


@dataclass(frozen=True)
class Displaced:
    activity: Activity
    reason: DisplacedReason
    moved_to: Optional[tuple[str, str]] = None  # a moved meal's new start and end


@dataclass
class Placement:
    day: Day
    displaced: list[Displaced] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def minutes(hhmm: str) -> int:
    hours, mins = hhmm.split(":")
    return int(hours) * 60 + int(mins)


def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def pinned_activity(block: FixedBlock) -> Activity:
    if block.activity is not None:
        return block.activity.model_copy()
    return Activity(
        source="pinned",
        pinned_id=block.pinned_id,
        place_id=None,
        name=block.title,
        category="event",
        start_time=clock(block.start),
        end_time=clock(min(block.end, END_OF_DAY)),
        location=LatLngOut(lat=block.location.lat, lng=block.location.lng),
        address=block.address or block.venue_name,
        website=block.url,
        reasons=[f"At {block.venue_name}"],
        photo_checked=True,  # an event's title isn't a place to look a photo up for
    )


def _normalized(name: str) -> str:
    return " ".join(name.lower().split())


def is_venue(place_id: Optional[str], name: str, location: Optional[LatLng], block: FixedBlock) -> bool:
    """Whether a place is the block's venue: the same place id, or the same name within SAME_VENUE_KM."""
    if block.venue_place_id and place_id == block.venue_place_id:
        return True
    return (location is not None and _normalized(name) == _normalized(block.venue_name)
            and geo.haversine_km(location, block.location) <= SAME_VENUE_KM)


def is_same_venue(activity: Activity, block: FixedBlock) -> bool:
    if activity.source == "pinned":
        return False
    where = LatLng(activity.location.lat, activity.location.lng) if activity.location is not None else None
    return is_venue(activity.place_id, activity.name, where, block)


def blocks_by_day(blocks: Iterable[FixedBlock]) -> dict[date, list[FixedBlock]]:
    """PlanContext.fixed_blocks: each day's blocks in time order."""
    by_day: dict[date, list[FixedBlock]] = {}
    for block in sorted(blocks, key=lambda b: (b.day, b.start)):
        by_day.setdefault(block.day, []).append(block)
    return by_day


def _meal_window(meal: Activity, config: RecommenderConfig) -> MealWindow:
    """The meal's window: the one its start falls in, else the nearest."""
    start = minutes(meal.start_time)
    windows = [w for _, w in config.meals.windows()]
    inside = [w for w in windows if w.earliest <= start <= w.latest]
    return inside[0] if inside else min(windows, key=lambda w: min(abs(start - w.earliest), abs(start - w.latest)))


def _free_meal_slot(meal: Activity, busy: list[tuple[int, int]], config: RecommenderConfig) -> Optional[tuple[int, int]]:
    """A start within the meal's window, as close to its old one as possible, that overlaps nothing else."""
    window = _meal_window(meal, config)
    old = minutes(meal.start_time)
    length = minutes(meal.end_time) - old
    step = max(1, config.travel.round_to_min)
    starts = sorted(range(window.earliest, window.latest + 1, step), key=lambda t: abs(t - old))
    for t in starts:
        if t + length <= END_OF_DAY and not any(overlaps(t, t + length, b0, b1) for b0, b1 in busy):
            return t, t + length
    return None


def with_travel(activities: list[Activity], config: RecommenderConfig) -> list[Activity]:
    """The visits in time order, each with the travel time from the one before it."""
    ordered = sorted(activities, key=lambda a: minutes(a.start_time))
    out: list[Activity] = []
    for a in ordered:
        prev = out[-1] if out else None
        travel = 0
        if prev is not None and prev.location is not None and a.location is not None:
            travel = travel_minutes(LatLng(prev.location.lat, prev.location.lng),
                                    LatLng(a.location.lat, a.location.lng), config)
        out.append(a if a.travel_minutes_from_previous == travel else a.model_copy(update={
            "travel_minutes_from_previous": travel}))
    return out


def _point(a: Activity) -> Optional[LatLng]:
    return LatLng(a.location.lat, a.location.lng) if a.location is not None else None


def _last_point(day: Optional[Day]) -> Optional[LatLng]:
    if day is None:
        return None
    if day.overnight_location is not None:
        return LatLng(day.overnight_location.lat, day.overnight_location.lng)
    located = [p for p in (_point(a) for a in day.activities) if p is not None]
    return located[-1] if located else None


def _first_point(day: Optional[Day]) -> Optional[LatLng]:
    located = [p for p in (_point(a) for a in day.activities) if p is not None] if day is not None else []
    return located[0] if located else None


def km_from_plan(day: Day, block: FixedBlock, before: Optional[Day] = None,
                 after: Optional[Day] = None) -> Optional[float]:
    """How far (straight line) the block's venue is from where the traveler is around its time: the stop just
    before it (else where the day starts: the night before), or the stop just after it (else where the day ends:
    its overnight, else the next day's first stop), whichever is nearer. None when the plan says nowhere."""
    others = [a for a in day.activities if a.source != "pinned" and _point(a) is not None]
    earlier = [a for a in others if minutes(a.end_time) <= block.start]
    later = [a for a in others if minutes(a.start_time) >= block.end]
    here = _point(earlier[-1]) if earlier else _last_point(before)
    if later:
        there = _point(later[0])
    elif day.overnight_location is not None:
        there = LatLng(day.overnight_location.lat, day.overnight_location.lng)
    else:
        there = _first_point(after)
    distances = [geo.haversine_km(p, block.location) for p in (here, there) if p is not None]
    return min(distances) if distances else None


def unreachable_text(block: FixedBlock, km: float) -> str:
    return f"{block.venue_name} is about {round(km)} km from where you'll be that day."


def place_pinned(day: Day, block: FixedBlock, config: RecommenderConfig, *,
                 must_visit: Literal["refuse", "make_way"] = "refuse", away_km: Optional[float] = None) -> Placement:
    """`day` with the block's stop in it, and what made way for it (see the module docstring). Other pinned stops in
    the day are left as they are: pinned items never overlap one another (checked when they're added). `away_km`: on
    a travel day, how far the venue is from where the traveler will be (km_from_plan), for its warning."""
    busy_start, end = block.busy_start, min(block.busy_end, END_OF_DAY)
    kept: list[Activity] = []
    displaced: list[Displaced] = []
    warnings: list[str] = []
    meals: list[Activity] = []
    for a in day.activities:
        if a.source == "pinned":
            kept.append(a)
            continue
        if is_same_venue(a, block):
            displaced.append(Displaced(a, "suggested"))
            continue
        if not overlaps(minutes(a.start_time), minutes(a.end_time), busy_start, end):
            kept.append(a)
            continue
        if a.must_visit:
            if must_visit == "refuse":
                raise MustVisitOverlap(f"This overlaps your must-visit {a.name}. Move or remove it first.")
            warnings.append(f"{a.name}, one of your must-visits, made way for {block.title} on "
                            f"{day.date.strftime('%b')} {day.date.day}. Add it back on another day.")
        if a.is_meal:
            meals.append(a)
        else:
            displaced.append(Displaced(a, "suggested"))

    busy = [(minutes(a.start_time), minutes(a.end_time)) for a in kept] + [(busy_start, end)]
    for meal in meals:
        slot = _free_meal_slot(meal, busy, config)
        if slot is None:
            displaced.append(Displaced(meal, "meal_dropped"))
            continue
        moved = meal.model_copy(update={"start_time": clock(slot[0]), "end_time": clock(slot[1]), "weather": None})
        kept.append(moved)
        busy.append(slot)
        displaced.append(Displaced(meal, "meal_moved", (moved.start_time, moved.end_time)))

    if away_km is not None and away_km > REACH_KM:
        warnings.append(unreachable_text(block, away_km))
    elif day.kind == "departure":
        warnings.append(f"{block.title} at {clock(block.start)} is on the day you leave: leave after it.")
    elif day.kind != "explore":
        warnings.append(f"{block.title} at {clock(block.start)} is on a travel day: leave time for the drive around it.")

    activities = with_travel([*kept, pinned_activity(block)], config)
    kept_pillar = any(a.place_id == day.pillar_place_id for a in activities if a.place_id)
    return Placement(
        day=day.model_copy(update={
            "activities": activities,
            "pillar_place_id": day.pillar_place_id if kept_pillar else None,
            "pillar_name": day.pillar_name if kept_pillar else None,
        }),
        displaced=displaced,
        warnings=warnings,
    )


# A meal may start this much before its window when a pinned item takes the window (day_clock.EARLY_MEAL_MIN).
EARLY_MEAL_MIN = 90
# A meal had early before a pinned item ends this long before the traveler has to leave for it, so they're at the
# venue ahead of the start (doors, security, finding seats), not at curtain. Kept when the meal can fit with it; the
# meal isn't skipped for it.
PRE_EVENT_ARRIVAL_MIN = 20


def _skipped_meal(label: str, block: FixedBlock) -> str:
    return f"No time for {label.lower()} before {block.title} ({clock(block.start)})."


def _in_cleared_time(earliest: int, latest: int, block: FixedBlock) -> bool:
    """Whether a meal window is all in the time a booked flight clears (before it lands, after it leaves)."""
    if block.clears == "before":
        return latest <= block.busy_end
    if block.clears == "after":
        return earliest >= block.busy_start
    return False


def skipped_meal_warnings(day: Day, blocks: list[FixedBlock], config: RecommenderConfig) -> list[str]:
    """For a day the planner walked around pinned items: each meal it has none of where a pinned item takes the time
    the meal could have had (its window, or up to EARLY_MEAL_MIN before it)."""
    warnings = []
    for label, window in config.meals.windows():
        lo, hi = window.earliest - EARLY_MEAL_MIN, window.latest + window.duration_min
        if any(a.is_meal and lo <= minutes(a.start_time) <= window.latest for a in day.activities):
            continue
        if any(_in_cleared_time(window.earliest, window.latest, b) or b.is_meal_in(window) for b in blocks):
            continue  # not there yet, or gone, or the item is that meal: not a meal the day skipped
        block = next((b for b in blocks if overlaps(b.start, b.end, lo, hi)), None)
        if block is not None:
            warnings.append(_skipped_meal(label, block))
    return warnings


def dropped_meal_warnings(placement: Placement, block: FixedBlock, config: RecommenderConfig) -> list[str]:
    """The meals place_pinned dropped for the block (no free slot in their window), as warnings."""
    labels = {id(w): label for label, w in config.meals.windows()}
    return [_skipped_meal(labels.get(id(_meal_window(d.activity, config)), "a meal"), block)
            for d in placement.displaced if d.reason == "meal_dropped"]
