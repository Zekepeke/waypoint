"""A destination trip with extra destinations: the main destination is the hub, each extra is a side trip from it.

stops[0] is the main destination and gets the most days. Every extra destination gets at least a day of activities, and
never more than two thirds of the hub's days (the same rule as a road trip's added stops). The trip goes

    hub -> extra 1 -> extra 2 -> ... -> extra n -> hub

so the hub has days at the start, one extra is a round trip from the hub, several are chained, and the last always
returns to the hub. The trip's last day is the way home and nothing else (`departure_day`): the flight home, and when
the way back from the last extra takes no day of its own (a flight, or a short drive), that too, the same day. How the
legs are travelled (by air, or by road when no flight was found, which can cost a travel day) is the pool's legs; here
they only decide how many days are left to spend.

A destination trip with no extras ends the same way (engine.py): its days at the destination, then the day home.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from app.errors import TripTooShort
from recommendation_system.domain import ResolvedStop, ScoredCandidate, SearchPool, driving_days
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.flights import transit_title
from recommendation_system.scheduling.road_trip import _share_out
from recommendation_system.scheduling.stay import plan_stay
from recommendation_system.schemas import Day, LegOut

EXTRA_SHARE_OF_HUB = 2 / 3  # an extra destination gets at most this much of the hub's days
EXTRA_WEIGHT = 0.5  # next to the hub's 1.0, when sharing out the days left over
SAME_DAY_ROAD_MIN = 180  # a drive up to this long fits in the day it is made on


@dataclass
class Block:
    kind: str  # "stay", "travel" or "depart" (the last day: the way home only)
    stop: int  # the stop the days are spent at; for travel, the stop it ends at
    days: int
    leg: Optional[int] = None  # travel: which leg of hub -> extras -> hub


def travel_days_for(legs: list, mode: str, max_drive_hours: float, overrun_min: float = 0.0) -> list[int]:
    """Whole days each leg takes out of the trip: none by air, and by road none up to SAME_DAY_ROAD_MIN of driving
    (a drive a little over the daily maximum, by up to `overrun_min`, is one long day: domain.driving_days)."""
    if mode != "road":
        return [0] * len(legs)
    cap = max(max_drive_hours * 60, 60)
    return [0 if leg.duration_min <= SAME_DAY_ROAD_MIN else driving_days(leg.duration_min, cap, overrun_min)
            for leg in legs]


def hub_blocks(total_days: int, extras: int, travel_days: list[int]) -> list[Block]:
    """The trip as consecutive blocks: hub days, then each extra (with any travel days before it), then any travel days
    back to the hub, then the day home. Raises TripTooShort when the days can't give the hub one, each extra one and
    the way home one."""
    assert extras >= 1 and len(travel_days) == extras + 1
    minimum = 2 + extras + sum(travel_days)
    if total_days < minimum:
        raise TripTooShort(
            f"This trip needs at least {minimum} days: one or more in each destination, any days of driving between "
            "them, and the last day for the way home. Add days or remove a destination.")
    spare = total_days - minimum
    shares = _share_out(spare, [1.0] + [EXTRA_WEIGHT] * extras)
    hub = 2 + shares[0]  # the hub's days, and the day home
    extra_days = [1 + shares[1 + i] for i in range(extras)]
    # Over the cap (of the hub's own days, not the day home): the day moves to the hub, which raises the cap.
    while max(extra_days) > max(1, int(EXTRA_SHARE_OF_HUB * (hub - 1) + 1e-9)):
        extra_days[extra_days.index(max(extra_days))] -= 1
        hub += 1
    blocks = [Block("stay", 0, hub - 1)]
    for i in range(extras):
        if travel_days[i]:
            blocks.append(Block("travel", i + 1, travel_days[i], leg=i))
        blocks.append(Block("stay", i + 1, extra_days[i]))
    if travel_days[extras]:
        blocks.append(Block("travel", 0, travel_days[extras], leg=extras))
    # The way back from the last extra is that same last day when it takes no day of its own.
    blocks.append(Block("depart", 0, 1, leg=None if travel_days[extras] else extras))
    return blocks


def transit_days(dates: list[date], ctx: PlanContext, day_index_start: int, stop_index: int, title: str) -> list[Day]:
    """The days among `dates` spent getting there (ctx.in_transit: still in the air, or landing too late), in order:
    no activities, and no drive (the flight is the trip's, shown with its times)."""
    return [Day(date=d, day_index=day_index_start + i, kind="transit", stop_index=stop_index, stop_name=title)
            for i, d in enumerate(d for d in dates if d in ctx.in_transit)]


def departure_day(when: date, day_index: int, hub: str, home: Optional[str], coming_from: Optional[str] = None) -> Day:
    """A destination trip's last day: the way home and nothing else, named by it ("Paris → Barcelona → Chicago":
    back from the last extra destination to the hub, then home). The flights themselves are the trip's (the planning
    page and calendar show the ones picked)."""
    places = [p for p in (coming_from, hub, home or "home") if p]
    return Day(date=when, day_index=day_index, kind="departure", stop_index=0, stop_name=" → ".join(places))


def plan_hub_trip(
    pool: SearchPool, dates: list[date], activities, meals, ctx: PlanContext, mode: str, home: Optional[str] = None,
) -> tuple[list[Day], list[LegOut], dict[int, int]]:
    """(days, legs, days at each stop) for a destination trip with extras. `activities(name)` / `meals(name)` give a
    stop's eligible places, best first, as _Segments does; `home`, where the traveler flies home to."""
    extras = len(pool.stops) - 1
    legs = pool.legs
    travel = travel_days_for(legs, mode, ctx.max_drive_hours, ctx.config.road_trip.drive_overrun_min)
    blocks = hub_blocks(len(dates), extras, travel)

    days: list[Day] = []
    stop_days: dict[int, int] = {i: 0 for i in range(len(pool.stops))}
    cursor = 0
    came_from: Optional[str] = home  # where the traveler was before the stay being planned
    for block in blocks:
        span = dates[cursor:cursor + block.days]
        cursor += block.days
        if block.kind == "depart":
            coming_from = pool.stops[extras].name if block.leg is not None else None
            days.append(departure_day(span[0], len(days), pool.stops[0].name, home, coming_from))
            continue
        if block.kind == "travel":
            leg = legs[block.leg]
            origin = pool.stops[0 if block.leg == 0 else block.leg].name
            for d in span:
                days.append(Day(date=d, day_index=len(days), kind="transit", stop_index=block.stop,
                                stop_name=f"{origin} → {pool.stops[block.stop].name}",
                                drive_minutes=int(round(leg.duration_min / block.days))))
            continue
        stop = pool.stops[block.stop]
        name = f"stop:{block.stop}"
        todo = [sc for sc in activities(name) if sc.status != "scheduled"]  # the hub's second visit gets what's left
        # A stay's first days can be spent getting there (scheduling/flights.py: still in the air from home, or a
        # side trip's flight landing too late): those go first, with no plans.
        days += transit_days(span, ctx, len(days), block.stop,
                             transit_title(home if not days else came_from, stop.name))
        came_from = stop.name
        span = [d for d in span if d not in ctx.in_transit]
        days += plan_stay(span, stop, [b for b in pool.bubbles if b.stop_index == block.stop], todo,
                          [m for m in meals(name) if m.status != "scheduled"], ctx, len(days))
        stop_days[block.stop] += block.days

    out: list[LegOut] = []
    loop = [*range(len(pool.stops)), 0]
    for i, (a, b) in enumerate(zip(loop, loop[1:])):
        out.append(LegOut(index=i, from_stop=a, to_stop=b, distance_km=legs[i].distance_km,
                          duration_min=legs[i].duration_min, transit_days=travel[i], mode=mode))
    return days, out, stop_days
