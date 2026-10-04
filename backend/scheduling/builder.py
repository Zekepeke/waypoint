"""Builder logic for constructing a Two-Tier Itinerary Plan from recommendation output.

Applies the promotion rules:
  1. Single location in city -> promote specific venue to main waypoint.
  2. Pass-through city (days == 0) -> promote pass-through activity to main waypoint.
  3. Overnight multi-activity city -> city center remains main routing target,
     local activities stay in Tier 2.
"""

from __future__ import annotations

from typing import Optional

from recommendation_system.schemas.responses import GenerateResponse
from scheduling.models import (
    MacroRouteWaypoint,
    MacroStop,
    MicroActivity,
    MicroDay,
    StopClassification,
    TieredPlanResponse,
    TieredSuggestion,
    WaypointRole,
)


def format_travel_time(detour_km: Optional[float]) -> Optional[str]:
    """Formats a numeric detour distance into a human-readable travel time string."""
    if detour_km is None:
        return None
    if detour_km <= 0.5:
        return "Right on route"
    mins = int(round((detour_km / 60.0) * 60.0))  # approx 60 km/h local detour speed
    return f"+{max(5, mins)}m detour" if mins < 60 else f"+{detour_km:.0f}km detour"


def category_label(category: str) -> str:
    """Converts internal category identifiers into display-friendly badges."""
    labels = {
        "landmark": "Landmark",
        "viewpoint": "Scenic View",
        "park": "State/Local Park",
        "nature": "Nature",
        "museum": "Museum",
        "art": "Arts & Culture",
        "beach": "Beach",
        "market": "Market",
        "restaurant": "Dining",
        "cafe": "Cafe",
    }
    return labels.get(category, category.replace("_", " ").title())


def build_two_tier_plan(response: GenerateResponse, trip_title: Optional[str] = None) -> TieredPlanResponse:
    """Transforms a GenerateResponse into a clean 2-tiered itinerary plan.

    Splits the response into:
      - Tier 1: Main highway overview stops & routing waypoints.
      - Tier 2: Micro activities within each city for drilldown.
    """
    days_by_stop: dict[int, list[MicroDay]] = {}
    transit_days: list[MicroDay] = []

    # 1. Index scheduled days and their activities
    for day in response.days:
        micro_activities: list[MicroActivity] = []
        for a_idx, act in enumerate(day.activities):
            lat = act.location.lat if act.location else None
            lng = act.location.lng if act.location else None
            is_pillar = bool(act.place_id and act.place_id == day.pillar_place_id)
            micro_activities.append(
                MicroActivity(
                    id=f"act-{day.day_index}-{a_idx}",
                    place_id=act.place_id,
                    name=act.name,
                    category=act.category,
                    start_time=act.start_time,
                    end_time=act.end_time,
                    is_meal=act.is_meal,
                    travel_minutes_from_previous=act.travel_minutes_from_previous,
                    score=act.score,
                    reasons=act.reasons,
                    location=act.location,
                    latitude=lat,
                    longitude=lng,
                    is_pillar=is_pillar,
                    is_main_routing_location=False,
                )
            )

        micro_day = MicroDay(
            date=day.date.isoformat(),
            day_index=day.day_index,
            kind=day.kind,
            stop_index=day.stop_index,
            stop_name=day.stop_name,
            drive_minutes=day.drive_minutes,
            pillar_name=day.pillar_name,
            pillar_place_id=day.pillar_place_id,
            activities=micro_activities,
        )

        if day.kind == "explore" and day.stop_index is not None:
            days_by_stop.setdefault(day.stop_index, []).append(micro_day)
        else:
            transit_days.append(micro_day)

    # 2. Process suggestions into TieredSuggestion
    suggestions_by_stop: dict[int, list[TieredSuggestion]] = {}
    unassigned_suggestions: list[TieredSuggestion] = []

    for s in response.suggestions:
        s_id = s.place_id or f"sug-{s.rank}"
        s_desc = s.summary or (s.reasons[0] if s.reasons else None)
        t_sug = TieredSuggestion(
            id=s_id,
            place_id=s.place_id,
            name=s.name,
            location=s.location,
            latitude=s.location.lat,
            longitude=s.location.lng,
            address=s.address,
            formatted_address=s.address,
            summary=s.summary,
            description=s_desc,
            category=s.category,
            rating=s.rating,
            user_rating_count=s.user_rating_count,
            user_ratings_total=s.user_rating_count,
            detour_km=s.detour_km,
            travel_time=format_travel_time(s.detour_km),
            match_label=category_label(s.category),
            reasons=s.reasons,
            stop_index=s.stop_index,
            segment=s.segment,
        )
        if s.stop_index is not None:
            suggestions_by_stop.setdefault(s.stop_index, []).append(t_sug)
        else:
            unassigned_suggestions.append(t_sug)

    # 3. Build Tier 1 Macro Stops
    macro_stops: list[MacroStop] = []
    total_stops = len(response.stops)

    for stop in response.stops:
        s_days = days_by_stop.get(stop.index, [])
        all_activities = [act for d in s_days for act in d.activities if act.location is not None]
        s_suggestions = suggestions_by_stop.get(stop.index, [])

        is_overnight = stop.days > 0
        has_single_activity = len(all_activities) == 1
        is_pass_through = (stop.days == 0)

        # Rule evaluation for Tier 1 main routing location:
        if has_single_activity:
            # Rule 1: Single location in city -> promote specific venue to main waypoint
            target_act = all_activities[0]
            target_act.is_main_routing_location = True
            routing_loc = target_act.location or stop.location
            routing_name = target_act.name
            routing_place_id = target_act.place_id
            stop_type: StopClassification = "single_location"
            is_promoted = True

        elif is_pass_through:
            # Rule 2: City not used for overnight stay (days == 0) -> promote pass-through activity
            pass_through_act: Optional[MicroActivity] = None
            for t_day in transit_days:
                for act in t_day.activities:
                    if act.location and (stop.name.lower() in act.name.lower() or (act.place_id and act.place_id == stop.place_id)):
                        pass_through_act = act
                        break
                if pass_through_act:
                    break

            if pass_through_act:
                pass_through_act.is_main_routing_location = True
                routing_loc = pass_through_act.location or stop.location
                routing_name = pass_through_act.name
                routing_place_id = pass_through_act.place_id
            elif all_activities:
                all_activities[0].is_main_routing_location = True
                routing_loc = all_activities[0].location or stop.location
                routing_name = all_activities[0].name
                routing_place_id = all_activities[0].place_id
            else:
                routing_loc = stop.location
                routing_name = stop.name
                routing_place_id = stop.place_id

            stop_type = "pass_through_stop"
            is_promoted = True

        else:
            # Rule 3: Multi-activity city with overnight stay -> city itself is the main routing location
            routing_loc = stop.location
            routing_name = stop.name
            routing_place_id = stop.place_id
            stop_type = "city_destination"
            is_promoted = False

        macro_stops.append(
            MacroStop(
                id=f"stop-{stop.index}",
                index=stop.index,
                name=stop.name,
                query=stop.query,
                place_id=stop.place_id,
                stop_type=stop_type,
                is_overnight=is_overnight,
                days=stop.days,
                location=routing_loc,
                latitude=routing_loc.lat,
                longitude=routing_loc.lng,
                routing_target_name=routing_name,
                routing_target_place_id=routing_place_id,
                is_promoted_from_activity=is_promoted,
                activities_count=len(all_activities),
                days_schedule=s_days,
                activities=all_activities,
                suggestions=s_suggestions,
            )
        )

    # 4. Identify separate highway detours scheduled on transit days
    detour_stops: list[MacroStop] = []
    detour_idx = 1000
    for t_day in transit_days:
        for act in t_day.activities:
            if not act.is_meal and act.location and not act.is_main_routing_location:
                # Highway roadside detour sight
                d_loc = act.location
                detour_stops.append(
                    MacroStop(
                        id=f"detour-{detour_idx}",
                        index=detour_idx,
                        name=act.name,
                        query=act.name,
                        place_id=act.place_id,
                        stop_type="highway_detour",
                        is_overnight=False,
                        days=0,
                        location=d_loc,
                        latitude=d_loc.lat,
                        longitude=d_loc.lng,
                        routing_target_name=act.name,
                        routing_target_place_id=act.place_id,
                        is_promoted_from_activity=True,
                        activities_count=1,
                        activities=[act],
                        suggestions=[],
                    )
                )
                detour_idx += 1

    # 5. Build ordered Tier 1 route waypoints
    route_waypoints: list[MacroRouteWaypoint] = []
    for idx, m_stop in enumerate(macro_stops):
        if idx == 0:
            role: WaypointRole = "origin"
        elif idx == total_stops - 1:
            role = "destination"
        elif m_stop.stop_type == "single_location":
            role = "single_location"
        elif m_stop.stop_type == "pass_through_stop":
            role = "pass_through"
        else:
            role = "overnight_city"

        route_waypoints.append(
            MacroRouteWaypoint(
                stop_id=m_stop.id,
                name=m_stop.routing_target_name,
                place_id=m_stop.routing_target_place_id,
                location=m_stop.location,
                latitude=m_stop.latitude,
                longitude=m_stop.longitude,
                waypoint_role=role,
            )
        )

    # Insert roadside detours into waypoints if any exist
    for d_stop in detour_stops:
        route_waypoints.insert(
            len(route_waypoints) - 1,
            MacroRouteWaypoint(
                stop_id=d_stop.id,
                name=d_stop.routing_target_name,
                place_id=d_stop.routing_target_place_id,
                location=d_stop.location,
                latitude=d_stop.latitude,
                longitude=d_stop.longitude,
                waypoint_role="highway_detour",
            ),
        )

    title = trip_title or (f"Trip: {response.stops[0].name} to {response.stops[-1].name}" if response.stops else "Trip Itinerary")

    return TieredPlanResponse(
        trip_id=response.trip_id,
        title=title,
        tier1_main_stops=macro_stops,
        tier1_route_waypoints=route_waypoints,
        tier1_legs=response.legs,
        unassigned_suggestions=unassigned_suggestions,
        counts=response.counts.model_dump(by_alias=True),
        warnings=response.warnings,
    )
