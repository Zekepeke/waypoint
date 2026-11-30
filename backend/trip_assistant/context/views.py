"""The trip's data as compact, JSON-ready facts: what the read-only tools return and the prompt's trip section
reads. Field names are plain words the model reads directly; empty fields are left out to save tokens.

Day numbers are the planner page's: Day N is dayIndex N-1. Times are the plan's local "HH:MM".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Optional, Union

from recommendation_system.budget.pricing import meal_kind_at
from recommendation_system.schemas import Activity, Day, Recommendation
from recommendation_system.schemas.itinerary import ActivityWeather, DayWeather
from trip_assistant.context.hours import hours_on, periods_for
from trip_assistant.context.snapshot import TripSnapshot

Facts = dict[str, object]


def compact(facts: Mapping[str, object]) -> Facts:
    """Drop None, empty strings and empty lists (False and 0 are kept: they're answers)."""
    return {k: v for k, v in facts.items() if v is not None and v != "" and v != []}


def day_number(day: Day) -> int:
    return day.day_index + 1


def item_view(activity: Activity) -> Facts:
    return compact({
        "place_id": activity.place_id,
        "name": activity.name,
        "category": activity.category,
        "start": activity.start_time,
        "end": activity.end_time,
        "meal": True if activity.is_meal else None,
        "must_visit": True if activity.must_visit else None,
        "travel_min_before": activity.travel_minutes_from_previous or None,
        "cost_estimate_usd": activity.estimated_cost_usd,
    })


def _degrees(value: Optional[float]) -> Optional[int]:
    return round(value) if value is not None else None


def day_weather_view(weather: Optional[DayWeather]) -> Optional[Facts]:
    if weather is None:
        return None
    return compact({
        "condition": weather.condition,
        "high_f": _degrees(weather.max_temperature),
        "low_f": _degrees(weather.min_temperature),
        "rain_chance_pct": _degrees(weather.precipitation_likelihood),
        "sunrise": weather.sunrise[-5:] if weather.sunrise else None,
        "sunset": weather.sunset[-5:] if weather.sunset else None,
        # Past the forecast range the planner shows the month's averages instead of a forecast.
        "monthly_average_not_forecast": True if weather.is_historical_average else None,
    })


def activity_weather_view(name: str, start: str, weather: Optional[ActivityWeather]) -> Optional[Facts]:
    if weather is None:
        return None
    return compact({
        "name": name,
        "start": start,
        "condition": weather.condition,
        "temp_f": _degrees(weather.temperature),
        "rain_chance_pct": _degrees(weather.precipitation_likelihood),
    })


def day_view(snapshot: TripSnapshot, number: int) -> Optional[Facts]:
    day = snapshot.day(number)
    if day is None:
        return None
    driving = day.kind == "transit"
    kind = {"transit": "driving day", "departure": "travel home day (only the flights home)"}.get(day.kind,
                                                                                               "sightseeing day")
    return compact({
        "day": number,
        "date": day.date.isoformat(),
        "weekday": day.date.strftime("%A"),
        "kind": kind,
        "stop": day.stop_name,
        "drive_minutes": day.drive_minutes if driving and day.drive_minutes else None,
        "overnight": day.overnight,
        "items": [item_view(a) for a in day.activities],
        "weather": day_weather_view(day.weather),
    })


SCHEDULE_MAX_CHARS = 3000  # the days' schedules in the trip section (~750 tokens); later days get the short line


def _visit(activity: Activity) -> str:
    tags = [meal_kind_at(activity.start_time)] if activity.is_meal else []
    if activity.must_visit:
        tags.append("must-visit")
    return f"{activity.start_time}-{activity.end_time} {activity.name}" + (f" ({', '.join(tags)})" if tags else "")


def day_line(day: Day, detailed: bool = True) -> str:
    """One line per day for the prompt's trip section: where the day is and, `detailed`, every visit with its times
    (meals marked breakfast, lunch or dinner), so what's planned when is answered without a lookup. Not detailed:
    the stops by name (no times), how many meals, and when the day starts and ends: whether a stop is on the trip, and
    on which day, never needs a lookup (a long trip's model, shown only counts, said a planned stop wasn't there,
    2026-11-06)."""
    head = f"Day {day_number(day)} ({day.date.strftime('%a')} {day.date.isoformat()}, {day.stop_name}"
    if day.kind == "transit":
        head += f", driving{f' {day.drive_minutes} min' if day.drive_minutes else ''}"
    if day.kind == "departure":
        head += ", travel home: the flights home, nothing else planned"
    if day.overnight:
        head += f", overnight in {day.overnight}"
    head += ")"
    if not day.activities:
        return f"{head}: nothing planned"
    if detailed:
        return f"{head}: " + "; ".join(_visit(a) for a in day.activities)
    stops = [a for a in day.activities if not a.is_meal]
    first = day.activities[0]
    last = day.activities[-1]
    return (f"{head}: stops {', '.join(a.name for a in stops) or 'none'}; {len(day.activities) - len(stops)} meals; "
            f"{first.start_time}-{last.end_time} (get_day for its schedule)")


def day_lines(days: Sequence[Day]) -> list[str]:
    """Every day's schedule while they fit in SCHEDULE_MAX_CHARS, then the short line for the rest."""
    lines: list[str] = []
    used = 0
    for day in days:
        line = day_line(day)
        if used + len(line) > SCHEDULE_MAX_CHARS:
            line = day_line(day, detailed=False)
        used += len(line)
        lines.append(line)
    return lines


def scheduled_at(snapshot: TripSnapshot, place_id: str) -> list[Facts]:
    """When the plan visits this place (empty if it isn't on the itinerary)."""
    return [
        {"day": day_number(day), "start": a.start_time, "end": a.end_time}
        for day in snapshot.days
        for a in day.activities
        if a.place_id == place_id
    ]


Place = Union[Activity, Recommendation]


def place_details_view(snapshot: TripSnapshot, place: Place) -> Facts:
    periods = periods_for(place.opening_hours, getattr(place, "opening_periods", None))
    visits = scheduled_at(snapshot, place.place_id) if place.place_id else []
    hours_that_day: Optional[list[str]] = None
    if visits:
        day = snapshot.day(int(str(visits[0]["day"])))
        if day is not None:
            hours_that_day = hours_on(periods, day.date)
    return compact({
        "place_id": place.place_id,
        "name": place.name,
        "category": place.category,
        "summary": place.summary,
        "address": place.address,
        "phone": place.phone,
        "website": place.website,
        # OSM's tag as written, e.g. "Mo-Fr 09:00-18:00; Sa 10:00-14:00" (an ordinary week).
        "opening_hours": place.opening_hours or ("not listed" if periods is None else None),
        "hours_on_visit_day": hours_that_day if hours_that_day is not None else None,
        "hours_source": ("TomTom (typical week)" if place.hours_source == "tomtom" else "OpenStreetMap")
        if periods is not None else None,
        "cost_estimate_usd": place.estimated_cost_usd,
        "cost_note": place.cost_note,
        "must_visit": True if place.must_visit else None,
        "on_itinerary": visits or None,
    })


def budget_view(snapshot: TripSnapshot) -> Facts:
    budget = snapshot.budget
    preferences_budget = snapshot.trip.preferences.budget
    if budget is None:
        return compact({
            "budget_usd_per_traveler": preferences_budget,
            "plan_costs": "not estimated for this plan",
        })
    return compact({
        "budget_usd_per_traveler": budget.budget_usd,
        "status": {"within": "within budget", "over": "over budget", "no_budget": "no budget set"}[budget.status],
        "estimated_total_usd": round(budget.total_usd),
        "remaining_usd": round(budget.remaining_usd) if budget.remaining_usd is not None else None,
        "getting_there_usd": round(budget.transport.usd),
        "getting_there": budget.transport.note or budget.transport.kind,
        "activities_usd": round(budget.activities_usd),
        "meals_usd": round(budget.meals_usd),
        "local_transit_usd": round(budget.local_transit_usd),
        "per_day": [
            {"day": i + 1, "date": d.date.isoformat(), "total_usd": round(d.total_usd)} for i, d in enumerate(budget.days)
        ],
        "cheapest_possible_plan_usd": round(budget.cheapest_plan_usd) if budget.cheapest_plan_usd else None,
        "lodging_usd_per_traveler": round(budget.lodging_usd) if budget.lodging_usd is not None else None,
        "lodging_is_hotel_price": budget.lodging_included or None,
        "hotels_included": budget.lodging_usd is not None,
        "travelers": budget.travelers,
        "rooms": budget.rooms,
        "group_total_usd": round(budget.total_usd * budget.travelers) if budget.travelers > 1 else None,
        "note": ("All figures are per traveler: fares, food and tickets, and their share of a room (a room's price "
                 "split among the people in it). "
                 + ("The lodging is the trip's hotel prices." if budget.lodging_included else
                    "The lodging is an estimate for a mid-range room until a hotel is priced.")
                 if budget.lodging_usd is not None else
                 "All figures are estimates per traveler; places to stay aren't counted."),
    })


def overview(snapshot: TripSnapshot) -> Facts:
    trip = snapshot.trip
    preferences = trip.preferences
    return compact({
        "name": trip.name,
        "type": "road trip" if trip.trip_type == "road_trip" else "destination trip",
        "dates": f"{trip.start_date.isoformat()} to {trip.end_date.isoformat()}",
        "stops": [s.name for s in snapshot.stops] or [trip.destination_summary],
        "pace": preferences.pace,
        "styles": preferences.styles or preferences.trip_styles or None,
        "budget_usd_per_traveler": preferences.budget,
        "must_visit": [m.name for m in trip.must_visit],
        "excluded_places": [p.name for p in trip.excluded_locations if p.name],
        "plan": {
            "ready": "itinerary ready",
            "not_generated": "no itinerary generated yet",
            "placeholder": "the itinerary couldn't be built from real places (placeholder plan); regenerate it",
        }[snapshot.plan_state],
        "days": day_lines(snapshot.days) if snapshot.plan_state == "ready" else None,
    })
