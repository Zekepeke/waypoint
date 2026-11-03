"""The "Trip" section of the prompt: the trip's overview and one line per day with its visits and their times, so
what's planned when (the most common question) is answered without a lookup. Details (travel, weather, hours, costs)
come from tools. Rendered once per plan version, so it's byte-identical (and
cacheable) for as long as the trip and its schedule don't change."""

from __future__ import annotations

from recommendation_system.places.cache import TTLCache
from trip_assistant.context.hotel import hotel_line
from trip_assistant.context.snapshot import TripSnapshot
from trip_assistant.context.views import overview

_rendered: TTLCache[str] = TTLCache(ttl_s=6 * 3600, max_items=500)


def _join(values: object) -> str:
    return ", ".join(str(v) for v in values) if isinstance(values, list) else str(values)


def render_trip_section(snapshot: TripSnapshot) -> str:
    key = (snapshot.trip_id, snapshot.plan_version)
    if (hit := _rendered.get(key)) is not None:
        return hit
    facts = overview(snapshot)
    days_count = (snapshot.trip.end_date - snapshot.trip.start_date).days + 1
    lines = [
        f"Name: {facts['name']}",
        f"Type: {facts['type']}; stops: {_join(facts['stops'])}",
        f"Dates: {facts['dates']} ({days_count} days)",
        f"Pace: {facts['pace']}" + (f"; styles: {_join(facts['styles'])}" if "styles" in facts else ""),
    ]
    if "budget_usd_per_traveler" in facts:
        lines.append(f"Budget: ${float(str(facts['budget_usd_per_traveler'])):,.0f} per traveler")
    if "must_visit" in facts:
        lines.append(f"Must-visit: {_join(facts['must_visit'])}")
    if "excluded_places" in facts:
        lines.append(f"Not to suggest: {_join(facts['excluded_places'])}")
    lines.append(f"Hotel: {hotel_line(snapshot.trip) or 'none saved'}")
    lines.append(f"Plan: {facts['plan']}")
    days = facts.get("days")
    if isinstance(days, list):
        lines.append("Days:")
        lines.extend(f"- {line}" for line in days)
    text = "\n".join(lines)
    _rendered.put(key, text)
    return text


def clear_rendered() -> None:
    _rendered.clear()
