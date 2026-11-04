"""A destination trip with extra destinations: the main destination is the hub, each extra is a side trip from it.

stops[0] is the main destination and gets the most days. Every extra destination gets at least a day of activities, and
never more than two thirds of the hub's days (the same rule as a road trip's added stops). The trip goes

    hub -> extra 1 -> extra 2 -> ... -> extra n -> hub

so the hub has days at the start and a last day on the way home: one extra is a round trip from the hub, several are
chained, and the last always returns to the hub. How the legs are travelled (by air, or by road when no flight was found,
which can cost a travel day) is the pool's legs; here they only decide how many days are left to spend.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from app.errors import TripTooShort
from recommendation_system.domain import ResolvedStop, ScoredCandidate, SearchPool, driving_days
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.road_trip import _share_out
from recommendation_system.scheduling.stay import plan_stay
from recommendation_system.schemas import Day, LegOut

EXTRA_SHARE_OF_HUB = 2 / 3  # an extra destination gets at most this much of the hub's days
EXTRA_WEIGHT = 0.5  # next to the hub's 1.0, when sharing out the days left over
SAME_DAY_ROAD_MIN = 180  # a drive up to this long fits in the day it is made on


@dataclass
class Block:
    kind: str  # "stay" or "travel"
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
    """The trip as consecutive blocks: hub days, then each extra (with any travel days before it), then the hub again.
    Raises TripTooShort when the days can't give the hub two (arrival and the way home) and each extra one."""
    assert extras >= 1 and len(travel_days) == extras + 1
    minimum = 2 + extras + sum(travel_days)
    if total_days < minimum:
        raise TripTooShort()
    spare = total_days - minimum
    shares = _share_out(spare, [1.0] + [EXTRA_WEIGHT] * extras)
    hub = 2 + shares[0]
    extra_days = [1 + shares[1 + i] for i in range(extras)]
    # Over the cap: the day moves to the hub, which raises the cap.
    while max(extra_days) > max(1, int(EXTRA_SHARE_OF_HUB * hub + 1e-9)):
        extra_days[extra_days.index(max(extra_days))] -= 1
        hub += 1
    blocks = [Block("stay", 0, hub - 1)]
    for i in range(extras):
        if travel_days[i]:
            blocks.append(Block("travel", i + 1, travel_days[i], leg=i))
        blocks.append(Block("stay", i + 1, extra_days[i]))
    if travel_days[extras]:
        blocks.append(Block("travel", 0, travel_days[extras], leg=extras))
    blocks.append(Block("stay", 0, 1))
    return blocks


def plan_hub_trip(
    pool: SearchPool, dates: list[date], activities, meals, ctx: PlanContext, mode: str,
) -> tuple[list[Day], list[LegOut], dict[int, int]]:
    """(days, legs, days at each stop) for a destination trip with extras. `activities(name)` / `meals(name)` give a
    stop's eligible places, best first, as _Segments does."""
    extras = len(pool.stops) - 1
    legs = pool.legs
    travel = travel_days_for(legs, mode, ctx.max_drive_hours, ctx.config.road_trip.drive_overrun_min)
    blocks = hub_blocks(len(dates), extras, travel)

    days: list[Day] = []
    stop_days: dict[int, int] = {i: 0 for i in range(len(pool.stops))}
    cursor = 0
    for block in blocks:
        span = dates[cursor:cursor + block.days]
        cursor += block.days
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
        days += plan_stay(span, stop, [b for b in pool.bubbles if b.stop_index == block.stop], todo,
                          [m for m in meals(name) if m.status != "scheduled"], ctx, len(days))
        stop_days[block.stop] += block.days

    out: list[LegOut] = []
    loop = [*range(len(pool.stops)), 0]
    for i, (a, b) in enumerate(zip(loop, loop[1:])):
        out.append(LegOut(index=i, from_stop=a, to_stop=b, distance_km=legs[i].distance_km,
                          duration_min=legs[i].duration_min, transit_days=travel[i], mode=mode))
    return days, out, stop_days
