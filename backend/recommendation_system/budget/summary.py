"""Prices every visit in a plan and adds the trip up, per traveler, against their budget."""

from __future__ import annotations

from typing import Optional

from recommendation_system.budget.lodging import Lodging, clamp_rooms
from recommendation_system.budget.pricing import meal_cost, meal_kind_at, place_cost
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Place
from recommendation_system.schemas import Activity, BudgetSummary, Day, DayCost, TransportCost


def price_activity(activity: Activity, place: Optional[Place], country_code: Optional[str],
                   config: RecommenderConfig) -> None:
    """Set the visit's estimated cost: a meal at the meal its start time falls in, else the place's entry.
    A placeholder meal ("Lunch on the road") costs a typical meal there."""
    if activity.is_meal:
        cost = meal_cost(place, meal_kind_at(activity.start_time), country_code, config)
    elif place is not None:
        cost = place_cost(place, activity.category, config)
    else:
        return
    activity.estimated_cost_usd = cost.usd
    activity.cost_note = cost.note


def with_estimates(
    summary: Optional[BudgetSummary], transport_estimate: Optional[TransportCost], lodging_per_night: Optional[float],
    days: list[Day],
) -> Optional[BudgetSummary]:
    """The summary with what the trip leaves out estimated: getting there (when it suggests no travel), and a room's
    night there with each traveler's share of it over the plan's nights (every day but the last)."""
    if summary is None:
        return None
    nights = max(0, len(days) - 1)
    rooms, travelers = max(1, summary.rooms), max(1, summary.travelers)
    share = (round(lodging_per_night * nights * rooms / travelers, 2) if lodging_per_night is not None else None)
    return summary.model_copy(update={
        "transport_estimate": transport_estimate,
        "lodging_per_night_usd": lodging_per_night,
        "lodging_estimate_usd": share,
    })


def summarize(
    days: list[Day],
    transport: TransportCost,
    budget_usd: Optional[float],
    transit_per_day: float,
    *,
    cheapest_plan_usd: Optional[float] = None,
    fitted: bool = False,
    lodging: Optional[Lodging] = None,
    travelers: int = 1,
    rooms: int = 1,
) -> BudgetSummary:
    """Each traveler's cost of the trip from the visits as they stand (so the traveler's own edits count), plus
    getting there and their share of a room (`lodging`; None leaves places to stay out, as plans priced before
    lodging was counted)."""
    per_day: list[DayCost] = []
    for day in days:
        acts = sum(a.estimated_cost_usd or 0 for a in day.activities if not a.is_meal)
        meals = sum(a.estimated_cost_usd or 0 for a in day.activities if a.is_meal)
        per_day.append(DayCost(date=day.date, activities_usd=acts, meals_usd=meals, local_transit_usd=transit_per_day,
                               total_usd=acts + meals + transit_per_day))
    activities = sum(d.activities_usd for d in per_day)
    meals = sum(d.meals_usd for d in per_day)
    transit = sum(d.local_transit_usd for d in per_day)
    travelers, rooms = clamp_rooms(travelers, rooms)
    lodging_usd = lodging.per_traveler_usd if lodging is not None else None
    total = transport.usd + activities + meals + transit + (lodging_usd or 0.0)
    summary = BudgetSummary(budget_usd=budget_usd, total_usd=total, transport=transport, activities_usd=activities,
                            meals_usd=meals, local_transit_usd=transit, days=per_day, fitted=fitted,
                            lodging_usd=lodging_usd,
                            lodging_group_usd=lodging.group_usd if lodging is not None else None,
                            lodging_room_usd=lodging.room_stay_usd if lodging is not None else None,
                            lodging_included=bool(lodging and lodging.included),
                            travelers=travelers, rooms=rooms)
    who = "per traveler" if summary.travelers > 1 else "for you"
    stay = ", their share of a room included" if summary.travelers > 1 else ", a place to stay included"
    if budget_usd is None:
        summary.status = "no_budget"
        summary.message = (f"This plan comes to about ${total:,.0f} {who}"
                           + (f"{stay}." if lodging_usd else ", not counting places to stay."))
        return summary
    summary.remaining_usd = budget_usd - total
    if total <= budget_usd:
        summary.status = "within"
        summary.message = (f"About ${total:,.0f} of your ${budget_usd:,.0f} budget {who}, "
                           f"${budget_usd - total:,.0f} to spare.")
        if not lodging_usd:
            summary.message += " Places to stay aren't in this estimate."
        if fitted:
            summary.message += " Cheaper places were picked to keep the trip within it."
        return summary
    summary.status = "over"
    summary.cheapest_plan_usd = cheapest_plan_usd
    message = (f"This plan comes to about ${total:,.0f} {who}, ${total - budget_usd:,.0f} over your "
               f"${budget_usd:,.0f} budget")
    if transport.usd >= budget_usd:
        message += f" (getting there alone is about ${transport.usd:,.0f})"
    elif lodging_usd and transport.usd + lodging_usd + transit >= budget_usd * 0.9:
        committed = transport.usd + lodging_usd + transit
        message += (f" (getting there, a place to stay and getting around come to about ${committed:,.0f} "
                    "before food or anything else)")
    message += "."
    has_must_visits = any(a.must_visit for d in days for a in d.activities)
    if cheapest_plan_usd is not None and cheapest_plan_usd > budget_usd:
        if abs(cheapest_plan_usd - total) < 1:
            message += " There aren't cheaper places to swap in that would change that."
        else:
            message += f" Even the cheapest version we could plan, with cheaper places swapped in, costs about ${cheapest_plan_usd:,.0f}."
        options = [f"raise your budget to at least ${cheapest_plan_usd:,.0f}"]
        if activities > 0:
            options.append("pick a more relaxed pace for fewer paid stops")
        if has_must_visits:
            options.append("drop a paid must-visit")
        message += " To fit, " + (", or ".join(options) if len(options) < 3 else
                                  f"{options[0]}, {options[1]}, or {options[2]}") + "."
    elif cheapest_plan_usd is not None and cheapest_plan_usd <= budget_usd:
        message += " Planning the trip again with cheaper places would fit it."
    elif fitted:
        # Cheaper places are picked already: what's left to change is getting there and where they sleep.
        message += (" The plan already leans on cheaper places; sharing rooms or a cheaper hotel would bring it down."
                    if lodging_usd and travelers > 1 else
                    " The plan already leans on cheaper places; a cheaper hotel or flight would bring it down.")
    elif activities > 0:
        message += " Swap a few paid stops for free ones to bring it back down."
    else:
        message += " Picking cheaper places to eat would bring it back down."
    summary.message = message
    return summary


def plan_is_priced(days: list[Day]) -> bool:
    """Every visit and meal in the plan has its estimated cost (plans made before costs were estimated don't)."""
    return bool(days) and all(a.estimated_cost_usd is not None for d in days for a in d.activities
                              if a.place_id or a.is_meal)


def daily_cost_usd(days: list[Day], transit_per_day: float) -> Optional[float]:
    """What the plan spends a day on the ground for one traveler: its visits, meals and getting around, over the
    days it has things planned (not a destination trip's last day, only the way home). Leaves out getting there
    (that's where the traveler lives, not the trip) and lodging (not planned), so trips of any length, from anywhere,
    compare. None for a plan without costs. Stored on the trip (dailyCostUsd) for recommending trips that cost about
    what a traveler's own do (app/services/browse.py)."""
    if not plan_is_priced(days):
        return None
    planned = [d for d in days if d.kind != "departure"] or days
    spent = sum(a.estimated_cost_usd or 0.0 for d in planned for a in d.activities)
    return round(spent / len(planned) + transit_per_day, 2)


def total_cost_usd(summary: Optional[BudgetSummary]) -> Optional[float]:
    """What the trip comes to per traveler: its visits, meals and getting around, plus getting there and back (the
    flight's price, or its estimate when travel isn't suggested) and their share of a room (the trip's hotel prices,
    else the estimate). The total a trip's card and preview show; stored on the trip (costUsd) for matching trips by
    cost."""
    if summary is None:
        return None
    travel = summary.transport.usd if summary.transport.kind != "none" else (
        summary.transport_estimate.usd if summary.transport_estimate else 0.0)
    lodging = summary.lodging_usd if summary.lodging_usd is not None else (summary.lodging_estimate_usd or 0.0)
    total = summary.activities_usd + summary.meals_usd + summary.local_transit_usd + lodging + travel
    return float(round(total)) if total > 0 else None
