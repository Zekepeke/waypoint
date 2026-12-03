"""Adapter between Trip Creation JSON and the Recommendation System.

Translates trip creation JSON models and storage documents (which may have
individual fields like primaryDestination, startingCity, endingCity, or
legacy units like miles) into the exact array-based StopInput format,
lowercase style tokens, and detourKm required by GenerateRequest.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Union

from recommendation_system.config import get_recommender_config
from recommendation_system.schemas import GenerateRequest, MustVisitInput, StopInput, TripPreferences, TripType
from recommendation_system.schemas.request import FlightTimes, LegFlightTime

# UI trip styles mapped to the recommendation engine's lowercase style tokens in defaults.yaml.
STYLE_UI_TO_ENGINE: dict[str, str] = {
    # UI Dropdown styles
    "sightseeing": "sightseeing",
    "culture & museums": "museums",
    "museums": "museums",
    "food & dining": "food",
    "food": "food",
    "nature & outdoors": "nature",
    "nature": "nature",
    "beaches & coast": "beaches",
    "beaches": "beaches",
    "relaxation & wellness": "relaxation",
    "relaxation": "relaxation",
    "nightlife & social": "nightlife",
    "nightlife": "nightlife",
    "adventure & sports": "adventure",
    "adventure": "adventure",
    "shopping & markets": "shopping",
    "shopping": "shopping",
    "roadside attractions": "roadside",
    "roadside stops": "roadside",
    "roadside": "roadside",
    # Additional engine styles
    "landmarks": "landmarks",
    "art": "art",
    "history": "history",
    "parks": "parks",
    "entertainment": "entertainment",
    "cities": "cities",
    "family": "family",
}


def map_style_to_engine(style: str) -> Optional[str]:
    """Maps a user-facing style string to the engine's canonical lowercase key."""
    if not style:
        return None
    normalized = style.strip().lower()
    return STYLE_UI_TO_ENGINE.get(normalized, normalized)


def map_styles_list(styles: list[str]) -> list[str]:
    """Maps a list of styles to known engine styles, deduplicating order."""
    mapped: list[str] = []
    for s in styles:
        m = map_style_to_engine(s)
        if m and m in STYLE_UI_TO_ENGINE.values() and m not in mapped:
            mapped.append(m)
    return mapped


def convert_detour_to_km(
    detour_km: Optional[float] = None,
    max_off_path_miles: Optional[float] = None,
    trip_type: TripType = "road_trip",
) -> Optional[float]:
    """Normalizes the off-path distance to kilometers, kept within the engine's bounds for the trip type
    (off_path in the recommender config: 1 - 50 km off a road trip's route, 0 - 30 km around a destination)."""
    if detour_km is not None and detour_km >= 0:
        km = float(detour_km)
    elif max_off_path_miles is not None and max_off_path_miles >= 0:
        km = float(max_off_path_miles) * 1.60934
    else:
        return None
    allowed = get_recommender_config().off_path.of(trip_type)
    return round(min(allowed.max_km, max(allowed.min_km, km)), 1)


def _first_set(*values: Any) -> Optional[float]:
    """The first value that was given (0 counts: a destination trip can ask for nothing past its bounds)."""
    return next((float(v) for v in values if v is not None), None)


def _load_dict(source: Union[dict[str, Any], str, Path]) -> dict[str, Any]:
    """Loads a JSON object from a dictionary, JSON string, or file path."""
    if isinstance(source, dict):
        return source
    if isinstance(source, Path) or (isinstance(source, str) and (source.endswith(".json") or Path(source).exists())):
        p = Path(source)
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    if isinstance(source, str):
        return json.loads(source)
    raise TypeError(f"Unsupported source type: {type(source)}")


def _extra_destinations(data: dict[str, Any], main: StopInput) -> list[StopInput]:
    """A destination trip's additional destinations (names and place IDs), in the order given, without the main
    destination if it was listed again."""
    names = data.get("additionalStops") or data.get("additional_stops") or []
    ids = data.get("additionalStopPlaceIds") or data.get("additional_stop_place_ids") or []
    extras: list[StopInput] = []
    seen = {main.place_id}
    for idx, name in enumerate(names if isinstance(names, list) else []):
        pid = str(ids[idx]) if idx < len(ids) and ids[idx] else f"additional_{idx + 1}"
        if pid in seen:
            continue
        seen.add(pid)
        extras.append(StopInput(place_id=pid, name=str(name).split(",")[0].strip()))
    return extras


def extract_stops_from_trip_json(trip_data: Union[dict[str, Any], str, Path]) -> list[StopInput]:
    """Extracts and formats places from trip creation JSON into the StopInput array format.

    Handles:
    1. Explicit 'stops' array of objects: [{'placeId': '...', 'name': '...'}]
    2. 'verifiedStops' array from Firestore
    3. Separate JSON fields:
       - Destination: primaryDestination (+ primaryDestinationPlaceId)
       - Road trip: startingCity, stopsAlongWay, endingCity (with corresponding place IDs)
    """
    data = _load_dict(trip_data)
    trip_type = data.get("tripType") or data.get("trip_type") or "destination"
    is_round_trip = bool(
        data.get("roundTrip")
        if data.get("roundTrip") is not None
        else data.get("isRoundTrip", data.get("is_round_trip", False))
    )

    # 1. If explicit 'stops' array is provided and well-formed
    raw_stops = data.get("stops")
    if isinstance(raw_stops, list) and len(raw_stops) > 0:
        parsed_stops: list[StopInput] = []
        for item in raw_stops:
            if isinstance(item, dict):
                pid = item.get("placeId") or item.get("place_id") or item.get("id")
                name = item.get("name") or item.get("description") or "Stop"
                if pid:
                    parsed_stops.append(StopInput(place_id=str(pid), name=str(name).split(",")[0].strip()))
        if parsed_stops:
            if trip_type == "destination" and len(parsed_stops) == 1:
                parsed_stops += _extra_destinations(data, parsed_stops[0])
            return parsed_stops

    # 2. Destination trip: primary destination and any additional stops
    if trip_type == "destination":
        dest_pid = (
            data.get("primaryDestinationPlaceId")
            or data.get("primary_destination_place_id")
            or "dest_place_id"
        )
        dest_name = (
            data.get("primaryDestination")
            or data.get("primary_destination")
            or data.get("destinationSummary")
            or "Destination"
        )
        clean_name = str(dest_name).split(",")[0].strip()

        main = StopInput(place_id=str(dest_pid), name=clean_name)
        extras = _extra_destinations(data, main)
        if extras:
            return [main, *extras]

        return [StopInput(place_id=str(dest_pid), name=clean_name)]

    # 3. Road trip: starting city -> waypoints -> ending city
    stops: list[StopInput] = []

    # Starting city
    start_pid = (
        data.get("startingCityPlaceId")
        or data.get("starting_city_place_id")
        or "start_city_id"
    )
    start_name = (
        data.get("startingCity")
        or data.get("starting_city")
        or "Starting City"
    )
    stops.append(StopInput(place_id=str(start_pid), name=str(start_name).split(",")[0].strip()))

    # Stops along the way
    waypoint_names = data.get("stopsAlongWay") or data.get("stops_along_way") or []
    waypoint_pids = data.get("stopsAlongWayPlaceIds") or data.get("stops_along_way_place_ids") or []

    for idx, w_name in enumerate(waypoint_names):
        w_pid = waypoint_pids[idx] if idx < len(waypoint_pids) else f"waypoint_{idx + 1}"
        stops.append(StopInput(place_id=str(w_pid), name=str(w_name).split(",")[0].strip()))

    # Ending city
    end_pid = (
        data.get("endingCityPlaceId")
        or data.get("ending_city_place_id")
        or (start_pid if is_round_trip else "end_city_id")
    )
    end_name = (
        data.get("endingCity")
        or data.get("ending_city")
        or (start_name if is_round_trip else "Ending City")
    )
    stops.append(StopInput(place_id=str(end_pid), name=str(end_name).split(",")[0].strip()))

    return stops


def extract_must_visit(data: dict[str, Any]) -> list[MustVisitInput]:
    """The trip's must-visit places ({'placeId', 'name', ...}) as engine inputs; malformed entries are skipped."""
    raw = data.get("mustVisit") or data.get("must_visit") or []
    places: list[MustVisitInput] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        pid = item.get("placeId") or item.get("place_id")
        name = item.get("name")
        if pid and name:
            places.append(MustVisitInput(place_id=str(pid), name=str(name)))
    return places


def extract_excluded_places(data: dict[str, Any]) -> list[StopInput]:
    """The trip's excluded places ({'placeId', 'name', ...}) as engine inputs; malformed entries are skipped."""
    prefs = data.get("preferences") or {}
    return _place_inputs(
        data.get("excludedPlaces")
        or data.get("excluded_places")
        or data.get("excludedLocations")
        or data.get("excluded_locations")
        or prefs.get("excludedLocations")
        or prefs.get("excluded_locations")
        or prefs.get("excludedPlaces")
        or prefs.get("excluded_places")
        or []
    )


def extract_excluded_activities(data: dict[str, Any]) -> list[StopInput]:
    """The single places the traveler took out of the trip (preferences.excludedActivities) as engine inputs."""
    prefs = data.get("preferences") or {}
    return _place_inputs(prefs.get("excludedActivities") or prefs.get("excluded_activities") or [])


def _place_inputs(raw: Any) -> list[StopInput]:
    places: list[StopInput] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        pid = item.get("placeId") or item.get("place_id")
        name = item.get("name") or "Excluded place"
        if pid and str(pid) not in seen:
            seen.add(str(pid))
            try:
                places.append(StopInput(place_id=str(pid), name=str(name)))
            except ValueError:  # an id the planner can't take is skipped, not the whole trip
                continue
    return places


def extract_excluded_styles(data: dict[str, Any]) -> list[str]:
    """The trip's excluded styles as lowercase engine style strings; unmapped or invalid styles are skipped."""
    prefs = data.get("preferences") or {}
    raw = (
        data.get("excludedStyles")
        or data.get("excluded_styles")
        or prefs.get("excludedStyles")
        or prefs.get("excluded_styles")
        or []
    )
    if isinstance(raw, str):
        raw = [raw]
    return map_styles_list(raw or [])


def extract_departure(data: dict[str, Any]) -> Optional[StopInput]:
    """A destination trip's departure city (startingCity + its place ID), which prices the flight; None when it
    wasn't picked from the location search (a typed name can't be located reliably)."""
    if (data.get("tripType") or data.get("trip_type")) != "destination":
        return None
    pid = data.get("startingCityPlaceId") or data.get("starting_city_place_id")
    name = data.get("startingCity") or data.get("starting_city")
    if not pid or not name:
        return None
    return StopInput(place_id=str(pid), name=str(name).split(",")[0].strip())


def _budget_usd(prefs: dict[str, Any], data: dict[str, Any]) -> Optional[float]:
    """The trip's budget as a positive number of dollars, or None ("$4,500" from older drafts included)."""
    raw = prefs.get("budgetUsd", prefs.get("budget", data.get("budget")))
    if isinstance(raw, str):
        raw = raw.replace("$", "").replace(",", "").strip() or None
    try:
        value = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    return value if value is not None and 0 < value <= 1_000_000 else None


def extract_stops_as_dict_array(trip_data: Union[dict[str, Any], str, Path]) -> list[dict[str, str]]:
    """Returns the stops in the canonical [{'placeId': '...', 'name': '...'}] array format."""
    stop_inputs = extract_stops_from_trip_json(trip_data)
    return [{"placeId": s.place_id, "name": s.name} for s in stop_inputs]


def _landing(flight: Any) -> Optional[datetime]:
    """When a flight (a stored FlightRouteResult, as a dict) lands at its destination, in local time there: its last
    segment's arrival, as the airline gives it (any offset dropped, the clock time kept). None without times."""
    if not isinstance(flight, dict):
        return None
    segments = flight.get("segments") or []
    last = segments[-1] if segments and isinstance(segments[-1], dict) else None
    raw = (last or {}).get("arrivingAt") or (last or {}).get("arriving_at")
    if not raw or not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _as_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def flight_times_from(
    flight_route: Any, side_trip_flights: Any, start: Any, end: Any,
) -> Optional[FlightTimes]:
    """When the trip's flights land, for the plan to start after them (scheduling/flights.py): the flight the trip
    shows to the main destination, and each side trip's flight. Only landings within the trip's dates count. None
    when there are no times at all (no flight found, or one stored without them)."""
    first, last = _as_date(start), _as_date(end)
    if first is None or last is None:
        return None

    def within(when: Optional[datetime]) -> Optional[datetime]:
        return when if when is not None and first <= when.date() <= last else None

    arrive_at = None
    if isinstance(flight_route, dict) and (flight_route.get("hasFlight") or flight_route.get("has_flight")):
        arrive_at = within(_landing(flight_route.get("flight")))
    legs: list[LegFlightTime] = []
    if isinstance(side_trip_flights, dict) and (side_trip_flights.get("mode") or "flight") == "flight":
        for leg in side_trip_flights.get("legs") or []:
            if not isinstance(leg, dict):
                continue
            landed = within(_landing(leg.get("flight")))
            if landed is not None:
                legs.append(LegFlightTime(index=int(leg.get("index") or 0), arrive_at=landed))
    if arrive_at is None and not legs:
        return None
    return FlightTimes(arrive_at=arrive_at, legs=legs)


def trip_json_to_generate_request(trip_data: Union[dict[str, Any], str, Path]) -> GenerateRequest:
    """Converts a trip creation JSON payload or storage document into a validated GenerateRequest.

    Normalizes:
    - Stops into StopInput array
    - Round trip boolean (roundTrip / isRoundTrip)
    - Dates (startDate, endDate)
    - Styles (mapped to lowercase engine styles)
    - Detour (converted from miles to km if needed, or using detourKm directly)
    - Pace, routeStyle, maxDriveHoursPerDay, stopFrequency
    """
    data = _load_dict(trip_data)
    trip_type = data.get("tripType") or data.get("trip_type") or "destination"
    start_date = data.get("startDate") or data.get("start_date")
    end_date = data.get("endDate") or data.get("end_date")

    is_round_trip = bool(
        data.get("roundTrip")
        if data.get("roundTrip") is not None
        else data.get("isRoundTrip", data.get("is_round_trip", False))
    )

    stops = extract_stops_from_trip_json(data)

    # Preferences normalization
    prefs = data.get("preferences") or {}
    raw_styles = (
        prefs.get("styles")
        or prefs.get("tripStyles")
        or prefs.get("trip_styles")
        or data.get("styles")
        or (([data.get("style")] if data.get("style") else []))
    )
    if isinstance(raw_styles, str):
        raw_styles = [raw_styles]
    mapped_styles = map_styles_list(raw_styles or [])
    if not mapped_styles:
        mapped_styles = ["sightseeing", "museums"]

    detour_km = convert_detour_to_km(
        detour_km=_first_set(prefs.get("detourKm"), prefs.get("detour_km")),
        max_off_path_miles=_first_set(
            prefs.get("maxOffPathMiles"), prefs.get("max_off_path_miles"), data.get("maxOffPathMiles")
        ),
        trip_type="road_trip" if trip_type == "road_trip" else "destination",
    )

    must_visit_detour_km = convert_detour_to_km(
        detour_km=_first_set(prefs.get("mustVisitDetourKm"), prefs.get("must_visit_detour_km")),
        trip_type="road_trip" if trip_type == "road_trip" else "destination",
    )

    pace = prefs.get("pace") or data.get("pacing") or "moderate"
    if pace not in ("relaxed", "moderate", "packed"):
        pace = "moderate"

    excluded_places = extract_excluded_places(data)
    excluded_styles = extract_excluded_styles(data)
    excluded_activities = extract_excluded_activities(data)
    suggest_hotels = (
        prefs.get("suggestHotels")
        if prefs.get("suggestHotels") is not None
        else (prefs.get("suggest_hotels") if prefs.get("suggest_hotels") is not None else True)
    )
    suggest_transport = (
        prefs.get("suggestTransport")
        if prefs.get("suggestTransport") is not None
        else (prefs.get("suggest_transport") if prefs.get("suggest_transport") is not None else True)
    )

    trip_preferences = TripPreferences(
        styles=mapped_styles,
        pace=pace,
        detour_km=detour_km,
        must_visit_detour_km=must_visit_detour_km,
        max_drive_hours_per_day=prefs.get("maxDriveHoursPerDay") or prefs.get("max_drive_hours_per_day"),
        stop_frequency=prefs.get("stopFrequency") or prefs.get("stop_frequency") or "some",
        route_style=prefs.get("routeStyle") or prefs.get("route_style") or "fastest",
        budget_usd=_budget_usd(prefs, data),
        excluded_places=excluded_places,
        excluded_styles=excluded_styles,
        excluded_activities=excluded_activities,
        suggest_hotels=suggest_hotels,
        suggest_transport=suggest_transport,
    )

    flight_route = data.get("flightRoute") or data.get("flight_route")
    real_flight_cost_usd = None
    if isinstance(flight_route, dict):
        flight_obj = flight_route.get("flight")
        if isinstance(flight_obj, dict) and flight_obj.get("isLive") and flight_obj.get("priceUsd"):
            try:
                real_flight_cost_usd = float(flight_obj["priceUsd"])
            except (ValueError, TypeError):
                real_flight_cost_usd = None

    return GenerateRequest(
        trip_type=trip_type,
        start_date=start_date,
        end_date=end_date,
        round_trip=is_round_trip,
        stops=stops,
        preferences=trip_preferences,
        must_visit=extract_must_visit(data),
        excluded_places=excluded_places,
        excluded_styles=excluded_styles,
        suggest_hotels=suggest_hotels,
        suggest_transport=suggest_transport,
        departure=extract_departure({**data, "tripType": trip_type}),
        real_flight_cost_usd=real_flight_cost_usd,
        flight_times=(flight_times_from(flight_route, data.get("sideTripFlights") or data.get("side_trip_flights"),
                                        start_date, end_date)
                      if trip_type == "destination" and suggest_transport else None),
    )


def export_trip_to_recommender_json(
    trip_data: Union[dict[str, Any], str, Path],
    output_path: Optional[Union[str, Path]] = None,
) -> dict[str, Any]:
    """Generates the recommendation engine request JSON from a trip creation JSON,

    and optionally writes it to a file.
    """
    req = trip_json_to_generate_request(trip_data)
    req_dict = req.model_dump(by_alias=True, mode="json")

    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(req_dict, f, indent=2)

    return req_dict
