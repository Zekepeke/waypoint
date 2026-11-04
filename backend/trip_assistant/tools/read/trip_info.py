"""The rest of what a trip holds: its settings and people, the road between its stops, how far apart two places are,
whether the schedule holds together, and the flight the trip page shows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Optional

from pydantic import BaseModel, Field

from recommendation_system.config import get_recommender_config
from recommendation_system.domain.place import LatLng
from recommendation_system.geo.distance import haversine_km
from recommendation_system.places.cache import TTLCache
from recommendation_system.scheduling.timing import travel_minutes
from recommendation_system.schemas.itinerary import LegOut
from trip_assistant.context.hours import hours_on, is_open_at, minutes, periods_for
from trip_assistant.context.views import compact, day_number, scheduled_at
from trip_assistant.tools.read.itinerary import _snapshot, find_place, no_plan
from trip_assistant.tools.registry import Tool, ToolContext

# Categories that are mostly outdoors: a rainy forecast is worth mentioning for these.
OUTDOOR = frozenset({"park", "nature", "beach", "viewpoint", "plaza", "adventure"})
RAIN_LIKELY_PCT = 60
# A connection is tight when the planned travel takes longer than the gap before the next stop by more than this.
TIGHT_SLACK_MIN = 5
MAX_WARNINGS = 6


class NoArgs(BaseModel):
    pass


def _duration(total_minutes: float) -> str:
    hours, mins = divmod(int(round(total_minutes)), 60)
    return f"{hours} h {mins} min" if hours else f"{mins} min"


class GetTripDetails(Tool[NoArgs]):
    name = "get_trip_details"
    description = ("The trip's settings and people: preferences, whether each must-visit made it into the plan, "
                   "places to avoid, planner notes, members and roles, sharing, packing list.")
    args_model = NoArgs

    def label(self, args: NoArgs) -> str:
        return "Checking your trip's details"

    async def run(self, args: NoArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        trip, prefs = snapshot.trip, snapshot.trip.preferences
        road = trip.trip_type == "road_trip"
        warnings = [str(w) for w in (snapshot.latest or {}).get("warnings") or []]
        must_visit = []
        for place in trip.must_visit:
            visits = scheduled_at(snapshot, place.place_id)
            note = next((w for w in warnings if place.name.lower() in w.lower()), None)
            must_visit.append(compact({
                "name": place.name,
                "on_itinerary": visits or None,
                "status": None if visits else "not in the plan",
                "planner_note": note if not visits else None,
            }))
        preferences = compact({
            "pace": prefs.pace,
            "styles": prefs.styles or prefs.trip_styles,
            "budget_usd_per_traveler": prefs.budget,
            "activity_requests": prefs.activity_requests,
            "activities": prefs.activities,
            "accommodation_types": prefs.accommodations,
            "accommodation_requests": prefs.accommodation_requests,
            "preferred_hotel": prefs.preferred_hotel,
            "preferred_airline": prefs.preferred_airline,
            "suggest_hotels": prefs.suggest_hotels,
            "suggest_transport": prefs.suggest_transport,
            "max_off_path_miles": prefs.max_off_path_miles,
            **({
                "round_trip": trip.round_trip or trip.is_round_trip,
                "max_drive_hours_per_day": prefs.max_drive_hours_per_day,
                "daily_driving_distance": prefs.daily_driving_distance,
                "stop_frequency": prefs.stop_frequency,
                "route_style": prefs.route_style,
                "detour_km": prefs.detour_km,
            } if road else {}),
        })
        members = [
            compact({"name": m.username or "a member", "role": m.role,
                     "sharing_location": True if m.sharing_location else None})
            for m in sorted(trip.trip_members.values(), key=lambda m: (m.role != "owner", m.joined_at))
        ]
        if road:
            stops = [s for s in [trip.starting_city, *trip.stops_along_way, trip.ending_city] if s]
        else:
            stops = [s for s in [trip.primary_destination, *trip.additional_stops] if s]
        return compact({
            "name": trip.name,
            "type": "road trip" if road else "destination trip",
            "stops": stops or [trip.destination_summary],
            "dates": f"{trip.start_date.isoformat()} to {trip.end_date.isoformat()}",
            "preferences": preferences,
            "must_visit": must_visit,
            "places_to_avoid": [p.name for p in [*trip.excluded_locations, *trip.preferences.excluded_activities]
                                if p.name],
            "airlines_to_avoid": trip.preferences.excluded_airlines,
            "hotel_types_to_avoid": trip.preferences.excluded_accommodations,
            "styles_to_avoid": trip.excluded_styles,
            "planner_notes": warnings[:MAX_WARNINGS],
            "plan_generated_at": snapshot.generated_at,
            "members": members,
            "sharing": {"private": "private to members", "link": "anyone with the link can view",
                        "public": "public"}.get(trip.visibility, trip.visibility),
            "packing_list": trip.packing_list,
        })


class GetRoute(Tool[NoArgs]):
    name = "get_route"
    description = "Stops in order, drives between them, driving days and overnight towns."
    args_model = NoArgs

    def label(self, args: NoArgs) -> str:
        return "Checking your route"

    async def run(self, args: NoArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        names = {s.index: s.name for s in snapshot.stops}
        legs = []
        for raw in (snapshot.latest or {}).get("legs") or []:
            leg = LegOut.model_validate(raw)
            legs.append({
                "from": names.get(leg.from_stop, f"stop {leg.from_stop + 1}"),
                "to": names.get(leg.to_stop, f"stop {leg.to_stop + 1}"),
                "distance_km": round(leg.distance_km),
                "driving_time": _duration(leg.duration_min),
                "driving_days": leg.transit_days,
            })
        driving_days = [
            compact({"day": day_number(d), "date": d.date.isoformat(), "stretch": d.stop_name,
                     "driving_time": _duration(d.drive_minutes) if d.drive_minutes else None,
                     "overnight": d.overnight})
            for d in snapshot.days if d.kind == "transit"
        ]
        result = compact({
            "stops": [{"name": s.name, "days": s.days} for s in snapshot.stops],
            "legs": legs,
            "driving_days": driving_days,
            "overnight_towns": [{"day": day_number(d), "town": d.overnight} for d in snapshot.days if d.overnight],
        })
        if not legs:
            result["note"] = "This trip stays in one place: there's no drive between stops."
        return result


class TravelArgs(BaseModel):
    from_place: str = Field(min_length=2, max_length=120, description="A place_id or a place's name.")
    to_place: str = Field(min_length=2, max_length=120, description="A place_id or a place's name.")


class GetTravelTime(Tool[TravelArgs]):
    name = "get_travel_time"
    description = ("Distance and estimated travel time (walk or drive) between two of the trip's places.")
    args_model = TravelArgs

    def label(self, args: TravelArgs) -> str:
        return f"Checking the way from {args.from_place} to {args.to_place}"

    async def run(self, args: TravelArgs, ctx: ToolContext) -> Mapping[str, object]:
        ends = []
        for ref in (args.from_place, args.to_place):
            found = await find_place(ctx, ref, None)  # a place_id, else a name
            if isinstance(found, dict) and "matches" not in found:
                found = await find_place(ctx, None, ref)
            if isinstance(found, dict):
                return found
            if found.location is None:
                return {"found": False, "note": f"{found.name} has no location in the trip's data."}
            ends.append(found)
        a, b = ends
        start = LatLng(a.location.lat, a.location.lng)  # type: ignore[union-attr]
        end = LatLng(b.location.lat, b.location.lng)  # type: ignore[union-attr]
        config = get_recommender_config()
        km = haversine_km(start, end)
        mode = "walk" if km * config.travel.detour_factor <= config.travel.walk_max_km else "drive"
        return {
            "found": True,
            "from": a.name,
            "to": b.name,
            "straight_line_km": round(km, 2),
            "estimated_minutes": travel_minutes(start, end, config),
            "mode": mode,
            "note": "Estimated from distance (the way the planner times the itinerary), not live directions.",
        }


class ScheduleArgs(BaseModel):
    day: Optional[int] = Field(default=None, ge=1, description="Only this day; otherwise the whole trip.")


class CheckSchedule(Tool[ScheduleArgs]):
    name = "check_schedule"
    description = ("Finds itinerary problems: stops planned while closed, connections shorter than their travel, "
                   "outdoor stops with rain likely.")
    args_model = ScheduleArgs

    def label(self, args: ScheduleArgs) -> str:
        return f"Checking day {args.day}'s schedule" if args.day else "Checking your schedule"

    async def run(self, args: ScheduleArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        days = snapshot.days
        if args.day is not None:
            chosen = snapshot.day(args.day)
            if chosen is None:
                return {"found": False, "note": f"This trip has no day {args.day}; it has days {snapshot.day_numbers}."}
            days = (chosen,)
        issues: list[dict[str, object]] = []
        unknown: list[str] = []
        for day in days:
            number = day_number(day)
            previous = None
            for activity in day.activities:
                where = {"day": number, "start": activity.start_time, "place_id": activity.place_id,
                         "name": activity.name}
                if activity.place_id:
                    periods = periods_for(activity.opening_hours)
                    state = is_open_at(periods, day.date, activity.start_time, activity.end_time)
                    if state is False:
                        spans = hours_on(periods, day.date)
                        issues.append({**where, "issue": "closed then",
                                       "hours_that_day": spans or ["closed all day"]})
                    elif state is None and not activity.is_meal:
                        unknown.append(f"{activity.name} (day {number})")
                if previous is not None and activity.travel_minutes_from_previous:
                    gap = minutes(activity.start_time) - minutes(previous.end_time)
                    if activity.travel_minutes_from_previous > gap + TIGHT_SLACK_MIN:
                        issues.append({**where, "issue": "tight connection",
                                       "detail": f"{activity.travel_minutes_from_previous} min of travel from "
                                                 f"{previous.name}, but {max(gap, 0)} min between them"})
                rain = (activity.weather.precipitation_likelihood if activity.weather else None) or (
                    day.weather.precipitation_likelihood if day.weather else None)
                if activity.category in OUTDOOR and rain is not None and rain >= RAIN_LIKELY_PCT:
                    issues.append({**where, "issue": "outdoors with rain likely", "rain_chance_pct": round(rain)})
                previous = activity
        return compact({
            "checked": f"day {args.day}" if args.day else f"all {len(days)} days",
            "all_clear": not issues,
            "issues": issues,
            "hours_not_listed": unknown[:8],
            "how_to_fix": "Offer to draft a fix (propose_plan_change), or on the trip page: drag a stop to another "
                          "time or day, or use Swap/Remove on its card."
            if issues else None,
        })


_flights: TTLCache[dict[str, object]] = TTLCache(ttl_s=30 * 60, max_items=200)


class GetFlight(Tool[NoArgs]):
    name = "get_flight"
    description = "The flight the trip page shows: airline, number, times, duration, stops, price."
    args_model = NoArgs

    def label(self, args: NoArgs) -> str:
        return "Checking your flight"

    async def run(self, args: NoArgs, ctx: ToolContext) -> Mapping[str, object]:
        trip = _snapshot(ctx).trip
        if trip.trip_type != "destination":
            return {"found": False, "note": "This is a road trip: no flight is planned."}
        departure = trip.starting_city
        destination = trip.ending_city or (trip.stops[0].name if trip.stops else None)
        if not departure or not destination:
            return {"found": False, "note": "The trip has no departure city set, so no flight is shown."}
        if ctx.flights is None:
            return {"found": False, "note": "Flight search isn't set up on this server."}
        key = (trip.id, departure, destination, trip.start_date, trip.end_date, trip.preferences.preferred_airline)
        if (hit := _flights.get(key)) is not None:
            return hit
        flight = await ctx.flights(departure_city=departure, destination_city=destination,
                                   departure_date=trip.start_date, return_date=trip.end_date,
                                   preferred_airline=trip.preferences.preferred_airline)
        if flight is None:
            result: dict[str, object] = {"found": False, "note": f"No flights from {departure} to {destination} "
                                                                 "were found for these dates."}
        else:
            result = compact({
                "found": True,
                "from": f"{flight.origin_airport.name} ({flight.origin_airport.iata})",
                "to": f"{flight.destination_airport.name} ({flight.destination_airport.iata})",
                "airline": flight.airline,
                "flight_number": flight.flight_number,
                "duration": flight.duration_text,
                "stops": flight.stops,
                "price": flight.price_formatted,
                "segments": [{"from": s.origin.name, "to": s.destination.name, "flight": s.flight_number,
                              "departs": s.departing_at, "arrives": s.arriving_at} for s in flight.segments[:4]],
                "source": "Duffel test mode: sample flights, not real or bookable" if ctx.flights_test_mode
                else "Duffel flight search (a current offer, not a booking)",
            })
        _flights.put(key, result)
        return result


def clear_flight_cache() -> None:
    _flights.clear()
