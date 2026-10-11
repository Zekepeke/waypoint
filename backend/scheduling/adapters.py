"""Frontend adapter functions for the Two-Tier Itinerary System.

Transforms TieredPlanResponse and MacroStop into the exact TripLocation[]
and SwapSuggestion[] shapes consumed by Next.js and TripMap.
"""

from __future__ import annotations

from typing import Any

from scheduling.builder import category_label
from scheduling.models import MacroStop, TieredPlanResponse


def to_frontend_macro_trip_locations(tiered_plan: TieredPlanResponse) -> list[dict[str, Any]]:
    """Converts Tier 1 main stops into TripLocation[] format for the frontend overview page.

    Provides both flat (latitude/longitude) and nested geometry.location objects
    to ensure full compatibility with the frontend map (Mapbox GL JS) and mapCache.ts.
    Includes dayNumber, dayTitle, and timeWindow metadata.
    """
    locations: list[dict[str, Any]] = []
    current_day = 1
    for stop in tiered_plan.tier1_main_stops:
        stay_nights = stop.days if stop.is_overnight else 0
        time_window = (
            f"{stay_nights} {'night' if stay_nights == 1 else 'nights'} stay"
            if stay_nights > 0
            else "Day stop / Highway detour"
        )
        locations.append({
            "id": stop.id,
            "placeId": stop.routing_target_place_id or stop.place_id,
            "place_id": stop.routing_target_place_id or stop.place_id,
            "name": stop.routing_target_name,
            "formattedAddress": f"{stop.name}, USA",
            "formatted_address": f"{stop.name}, USA",
            "latitude": stop.latitude,
            "longitude": stop.longitude,
            "geometry": {
                "location": {
                    "lat": stop.latitude,
                    "lng": stop.longitude,
                }
            },
            "nights": stay_nights,
            "type": (
                "City exploration"
                if stop.stop_type == "city_destination"
                else stop.stop_type.replace("_", " ").title()
            ),
            "status": "Confirmed",
            "dayNumber": current_day,
            "dayTitle": f"Day {current_day} · {stop.name}",
            "timeWindow": time_window,
            "suggestions": [s.model_dump(by_alias=True) for s in stop.suggestions],
        })
        current_day += max(1, stay_nights)
    return locations


def to_frontend_micro_trip_locations(macro_stop: MacroStop) -> list[dict[str, Any]]:
    """Converts a specific city's Tier 2 activities into TripLocation[] format for city drilldown.

    Allows the frontend to switch the map and sidebar into the city's local schedule
    with exact coordinates, visit categories, day numbers, and time windows.
    """
    locations: list[dict[str, Any]] = []
    
    # Map activity id to day metadata if days_schedule is populated
    act_day_meta: dict[str, dict[str, Any]] = {}
    for day in macro_stop.days_schedule:
        for act in day.activities:
            act_day_meta[act.id] = {
                "dayNumber": day.day_index + 1,
                "dayTitle": f"Day {day.day_index + 1} · {day.stop_name}",
                "dayDate": day.date,
            }

    for act in macro_stop.activities:
        if act.latitude is None or act.longitude is None:
            continue
        day_meta = act_day_meta.get(act.id, {
            "dayNumber": 1,
            "dayTitle": f"Day 1 · {macro_stop.name}",
            "dayDate": None,
        })
        time_window = f"{act.start_time} - {act.end_time}"
        locations.append({
            "id": act.id,
            "placeId": act.place_id,
            "place_id": act.place_id,
            "name": act.name,
            "formattedAddress": f"{act.name}, {macro_stop.name}",
            "formatted_address": f"{act.name}, {macro_stop.name}",
            "latitude": act.latitude,
            "longitude": act.longitude,
            "geometry": {
                "location": {
                    "lat": act.latitude,
                    "lng": act.longitude,
                }
            },
            "nights": None,
            "type": category_label(act.category),
            "status": time_window,
            "dayNumber": day_meta["dayNumber"],
            "dayTitle": day_meta["dayTitle"],
            "dayDate": day_meta.get("dayDate"),
            "startTime": act.start_time,
            "endTime": act.end_time,
            "timeWindow": time_window,
            "suggestions": [],
        })
    return locations
