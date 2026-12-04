from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Optional

from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.errors import (
    OwnerOnly,
    RouteNotComputable,
    RouteNotDrivable,
    TripAccessDenied,
    TripNotFound,
)
from app.repositories import invites as invites_repo, personal_plans as personal_plans_repo, trip_membership as membership_repo, trips as trips_repo, users as users_repo
from app.repositories import travel as travel_repo
from app.repositories import suggestion_votes as votes_repo
from app.schemas.places import TripRouteResult, TripRouteStop
from app.schemas.trips import (
    BrowseTripOut,
    BudgetBand,
    LocationUpdate,
    MemberLocation,
    PlaceItem,
    RoadTripRouteValidationRequest,
    RoadTripRouteValidationResponse,
    SuggestionVoteIn,
    SuggestionVotesOut,
    TripCreate,
    TripOut,
)
from app.schemas.users import UserOut
from app.services import access, members as members_service, shared_view
from recommendation_system.api import group_picks, service
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.places import PlacesClient

if TYPE_CHECKING:
    from app.services.places import PlacesService

logger = logging.getLogger(__name__)



_PLACEHOLDER_STOP_IDS = {"start_city_id", "end_city_id", "dest_place_id"}

_KNOWN_PLACE_COORDS: dict[str, tuple[float, float]] = {
    "osm_R71525": (48.8566, 2.3522),      # Paris, France
    "osm_R347950": (41.3874, 2.1686),     # Barcelona, Spain
    "osm_R5750005": (-33.8688, 151.2093), # Sydney, Australia
    "osm_R1543125": (35.6762, 139.6503),  # Tokyo, Japan
    "osm_R175905": (40.7128, -74.0060),   # New York, NY, USA
    "osm_R122604": (41.8781, -87.6298),   # Chicago, IL, USA
    "osm_R197472": (36.1627, -86.7816),   # Nashville, TN, USA
    "osm_R131885": (29.9511, -90.0715),   # New Orleans, LA, USA
    "osm_R6571629": (32.7767, -96.7970),  # Dallas, TX, USA
    "osm_R127730": (40.4259, -86.9081),   # West Lafayette, IN, USA
    "osm_R207359": (34.0522, -118.2437),  # Los Angeles, CA, USA
    "osm_R111968": (37.7749, -122.4194),  # San Francisco, CA, USA
    "osm_R237385": (47.6062, -122.3321),  # Seattle, WA, USA
    "osm_R1216769": (25.7617, -80.1918),  # Miami, FL, USA
    "osm_R175342": (51.5072, -0.1276),    # London, UK
    "osm_R41485": (41.9028, 12.4964),     # Rome, Italy
}

_KNOWN_CITY_COORDS: dict[str, tuple[float, float]] = {
    "paris": (48.8566, 2.3522),
    "barcelona": (41.3874, 2.1686),
    "girona": (41.9794, 2.8214),
    "montserrat": (41.5933, 1.8377),
    "sydney": (-33.8688, 151.2093),
    "sydney, australia": (-33.8688, 151.2093),
    "tokyo": (35.6762, 139.6503),
    "washington": (38.9072, -77.0369),
    "washington, dc": (38.9072, -77.0369),
    "philadelphia": (39.9526, -75.1652),
    "philadelphia, pa": (39.9526, -75.1652),
    "memphis": (35.1495, -90.0490),
    "jackson": (32.2988, -90.1848),
    "new york": (40.7128, -74.0060),
    "chicago": (41.8781, -87.6298),
    "nashville": (36.1627, -86.7816),
    "new orleans": (29.9511, -90.0715),
    "dallas": (32.7767, -96.7970),
    "west lafayette": (40.4259, -86.9081),
    "los angeles": (34.0522, -118.2437),
    "san francisco": (37.7749, -122.4194),
    "seattle": (47.6062, -122.3321),
    "miami": (25.7617, -80.1918),
    "london": (51.5072, -0.1276),
    "rome": (41.9028, 12.4964),
}


def _lookup_known_city_coords(text: Optional[str]) -> Optional[tuple[float, float]]:
    if not text:
        return None
    lower = text.strip().lower()
    for city, coords in _KNOWN_CITY_COORDS.items():
        if lower == city or lower.startswith(f"{city},") or f" {city}" in lower or f"{city} " in lower:
            return coords
    return None


def _is_placeholder_stop_id(place_id: Optional[str]) -> bool:
    if not place_id:
        return True
    return place_id in _PLACEHOLDER_STOP_IDS or place_id.startswith("waypoint_")


def _check_coordinates_drivable(stop_coords: list[tuple[float, float]]) -> None:
    """Raise RouteNotDrivable if consecutive stops cross oceans or isolated island regions."""
    for i in range(len(stop_coords) - 1):
        lat1, lng1 = stop_coords[i]
        lat2, lng2 = stop_coords[i + 1]
        # Americas vs Europe/Africa/Asia/Oceania
        if (lng1 < -30 and lng2 > -25) or (lng2 < -30 and lng1 > -25):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")
        # Mainland Americas vs Hawaii / central Pacific islands
        if (lng1 <= -150 and -135 <= lng2 < -30) or (lng2 <= -150 and -135 <= lng1 < -30):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")
        # Australia / New Zealand vs outside
        in_aus_1 = lat1 < -10 and lng1 > 110
        in_aus_2 = lat2 < -10 and lng2 > 110
        if in_aus_1 != in_aus_2:
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")
        # Japan archipelago vs outside
        in_jp_1 = 24 <= lat1 <= 46 and 123 <= lng1 <= 146
        in_jp_2 = 24 <= lat2 <= 46 and 123 <= lng2 <= 146
        if in_jp_1 != in_jp_2:
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")


_US_STATE_CODES = (
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga",
    "id", "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma",
    "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm",
    "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd",
    "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc",
)

_US_STATE_NAMES = (
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "idaho", "illinois",
    "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
    "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
    "missouri", "montana", "nebraska", "nevada", "new hampshire",
    "new jersey", "new mexico", "new york", "north carolina", "north dakota",
    "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
    "south carolina", "south dakota", "tennessee", "texas", "utah",
    "vermont", "virginia", "washington", "west virginia", "wisconsin",
    "wyoming", "district of columbia",
)

_NORTH_AMERICA_CITIES = (
    "washington", "philadelphia", "new york", "chicago", "los angeles",
    "san francisco", "san diego", "san jose", "seattle", "boston", "miami",
    "austin", "dallas", "houston", "nashville", "new orleans", "denver",
    "las vegas", "atlanta", "portland", "detroit", "phoenix", "baltimore",
    "pittsburgh", "toronto", "vancouver", "montreal", "ottawa", "calgary",
    "mexico city", "guadalajara", "monterrey", "cancun", "west lafayette",
    "indianapolis",
)


_HAWAII = ("honolulu", "hawaii", "maui", "kauai", "oahu")
_JAPAN = ("japan", "tokyo", "kyoto", "osaka", "hokkaido", "hiroshima", "fukuoka", "sapporo")
_OCEANIA = (
    "australia", "sydney", "melbourne", "brisbane", "perth", "adelaide", "new zealand", "auckland", "wellington",
    "christchurch", "canberra", "gold coast", "hobart", "tasmania",
)
_EURASIA_COUNTRIES = (
    "uk", "united kingdom", "great britain", "england", "scotland", "wales", "spain", "france", "germany", "italy",
    "portugal", "netherlands", "switzerland", "austria", "greece", "china", "india", "thailand", "korea",
)
_EURASIA_CITIES = ("paris", "london", "barcelona", "rome", "berlin", "madrid", "amsterdam")


def _names_any(lower: str, names: tuple[str, ...]) -> bool:
    """Whether the text names one of these as whole words: "wales" in "Cardiff, Wales", not "sc" in "Scotland"."""
    return any(re.search(rf"\b{re.escape(name)}\b", lower) for name in names)


def _region_bucket(text: str) -> Optional[str]:
    """The land mass a place name puts a stop on, when it says (a guess before the stops have coordinates, so only
    clear mentions count). A country named in the text wins over a city or US state that shares a name with one
    elsewhere ("Washington, Tyne and Wear, United Kingdom")."""
    lower = text.lower().strip()
    # The parts after the first ("Austin, TX" -> "tx"): a two-letter state code only counts as a part on its own.
    parts = [part.strip() for part in lower.split(",")][1:]
    if _names_any(lower, _HAWAII) or "hi" in parts:
        return "hawaii"
    if _names_any(lower, ("puerto rico",)) or "pr" in parts:
        return "puerto_rico"
    if _names_any(lower, _JAPAN):
        return "japan"
    if _names_any(lower, _OCEANIA):
        return "oceania"
    if _names_any(lower, ("iceland", "reykjavik")):
        return "iceland"
    if _names_any(lower, _EURASIA_COUNTRIES):
        return "eurasia"
    if _names_any(lower, ("usa", "united states", "canada", "mexico")):
        return "north_america"
    if any(part in _US_STATE_CODES for part in parts):
        return "north_america"
    if _names_any(lower, _US_STATE_NAMES) or _names_any(lower, _NORTH_AMERICA_CITIES):
        return "north_america"
    if _names_any(lower, _EURASIA_CITIES):
        return "eurasia"
    return None


def _check_names_drivable(names: list[str]) -> None:
    buckets = [_region_bucket(n) for n in names if n]
    known = [b for b in buckets if b is not None]
    if len(known) >= 2 and len(set(known)) > 1:
        raise RouteNotDrivable("This trip has no available routes between the selected destinations.")


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    from recommendation_system.domain import LatLng
    from recommendation_system.geo.distance import haversine_km

    return haversine_km(LatLng(*a), LatLng(*b))


async def _resolve_trip_stops(
    stops: list,
    places_service: Optional[PlacesService],
) -> tuple[list[tuple[float, float]], list[TripRouteStop]]:
    has_injected_client = places_service is not None and getattr(places_service, "_client", None) is not None

    async def locate(s) -> tuple[Optional[tuple[float, float]], list[tuple[float, float]]]:
        """The stop's point when its id (or a known city) gives it, else ([], the places its name matches)."""
        lat: Optional[float] = None
        lng: Optional[float] = None
        if s.place_id and not _is_placeholder_stop_id(s.place_id):
            if not has_injected_client and s.place_id in _KNOWN_PLACE_COORDS:
                lat, lng = _KNOWN_PLACE_COORDS[s.place_id]
            elif places_service is not None and places_service.is_configured():
                coord = await places_service.get_place_location(s.place_id)
                if coord:
                    lat, lng = coord
            if lat is None and s.place_id in _KNOWN_PLACE_COORDS:
                lat, lng = _KNOWN_PLACE_COORDS[s.place_id]
        if lat is None and not has_injected_client:
            known_coord = _lookup_known_city_coords(getattr(s, "description", None) or s.name)
            if known_coord:
                lat, lng = known_coord
        if lat is not None and lng is not None:
            return (lat, lng), []
        if s.name and places_service is not None and places_service.is_configured():
            found = await places_service.search_places(getattr(s, "description", None) or s.name)
            return None, [(f.latitude, f.longitude) for f in found if f.latitude is not None and f.longitude is not None]
        return None, []

    # Each stop is looked up on its own, so all at once.
    located = await asyncio.gather(*(locate(s) for s in stops))
    # A stop found only by its name takes the match nearest the trip's other stops, not the first one: "Glasgow"
    # first matches Glasgow, Kentucky, which would put a Glasgow-to-London trip across the Atlantic. (Its id lookup
    # fails when Geoapify is briefly unavailable, e.g. rate-limited while a new trip's other lookups run.)
    anchors = [coord for coord, _ in located if coord is not None]
    chosen: list[Optional[tuple[float, float]]] = []
    for coord, matches in located:
        if coord is None and matches:
            near = anchors or [c for c in chosen if c is not None]
            coord = min(matches, key=lambda m: min((_km(m, a) for a in near), default=0.0))
        chosen.append(coord)
    stop_coords: list[tuple[float, float]] = []
    stop_items: list[TripRouteStop] = []
    for s, coord in zip(stops, chosen):
        if coord is not None:
            stop_coords.append(coord)
            stop_items.append(
                TripRouteStop(
                    name=s.name,
                    place_id=s.place_id,
                    latitude=coord[0],
                    longitude=coord[1],
                )
            )
    return stop_coords, stop_items


async def verify_destination_trip(
    payload: TripCreate,
    places_service: Optional[PlacesService] = None,
) -> None:
    """Verify that the destination trip has valid, resolvable locations before creating it."""
    if payload.trip_type != "destination":
        return

    if not payload.primary_destination or not payload.primary_destination.strip():
        raise RouteNotComputable("Please select a valid primary destination for your trip.")

    if (
        payload.starting_city
        and payload.primary_destination
        and payload.starting_city.strip().lower() == payload.primary_destination.strip().lower()
    ):
        raise RouteNotComputable("Destination cannot be the same as the starting city.")

    if (
        payload.starting_city_place_id
        and payload.primary_destination_place_id
        and not _is_placeholder_stop_id(payload.starting_city_place_id)
        and payload.starting_city_place_id == payload.primary_destination_place_id
    ):
        raise RouteNotComputable("Destination cannot be the same as the starting city.")

    candidate_place_ids = [
        payload.primary_destination_place_id,
        payload.starting_city_place_id,
        *payload.additional_stop_place_ids,
        *(s.place_id for s in payload.stops),
    ]
    if any(pid and pid.startswith(("custom_", "invalid_")) for pid in candidate_place_ids):
        raise RouteNotComputable(
            "The selected destination is invalid or cannot be reached. Please choose a valid destination."
        )

    has_real_place_ids = any(not _is_placeholder_stop_id(s.place_id) for s in payload.stops) or (
        payload.starting_city_place_id is not None and not _is_placeholder_stop_id(payload.starting_city_place_id)
    )
    has_injected_client = places_service is not None and getattr(places_service, "_client", None) is not None

    if not has_real_place_ids and not has_injected_client:
        return

    stop_coords, _ = await _resolve_trip_stops(payload.stops, places_service)
    if len(stop_coords) == 0 or len(stop_coords) < len(payload.stops):
        raise RouteNotComputable(
            "The selected destination is invalid or cannot be reached. Please choose a valid destination."
        )

    if payload.starting_city or (
        payload.starting_city_place_id and not _is_placeholder_stop_id(payload.starting_city_place_id)
    ):
        from app.schemas.trips import PlaceItem

        start_item = PlaceItem(
            place_id=payload.starting_city_place_id or "start_city_id",
            name=payload.starting_city or "",
            description=payload.starting_city,
        )
        start_coords, _ = await _resolve_trip_stops([start_item], places_service)
        if not start_coords:
            raise RouteNotComputable(
                "The selected starting city is invalid or cannot be reached. Please choose a valid starting city."
            )


async def validate_road_trip_route(
    payload: RoadTripRouteValidationRequest,
    places_service: Optional[PlacesService] = None,
) -> RoadTripRouteValidationResponse:
    """Validate that a road trip's destinations and stops have a drivable route between them.

    If the start and destination is available, additional stops only need to be checked against
    one of either start or end destination.
    """
    if payload.trip_type != "road_trip":
        return RoadTripRouteValidationResponse(valid=True)

    city_texts = [
        payload.starting_city or "",
        *payload.stops_along_way,
        payload.ending_city or "",
        *(s.description or s.name for s in payload.stops),
    ]
    _check_names_drivable(city_texts)

    start_item: Optional[PlaceItem] = None
    if payload.starting_city:
        start_item = PlaceItem(
            name=payload.starting_city.split(",")[0].strip(),
            place_id=payload.starting_city_place_id or "start_city_id",
            description=payload.starting_city,
        )
    elif payload.stops:
        start_item = payload.stops[0]

    end_item: Optional[PlaceItem] = None
    # A round trip's ending city is the destination it turns around at; with none, the trip only comes back.
    if payload.is_round_trip and not payload.ending_city:
        end_city, end_pid = payload.starting_city, payload.starting_city_place_id
    else:
        end_city, end_pid = payload.ending_city, payload.ending_city_place_id
    if end_city:
        end_item = PlaceItem(
            name=end_city.split(",")[0].strip(),
            place_id=end_pid or "end_city_id",
            description=end_city,
        )
    elif len(payload.stops) >= 2:
        end_item = payload.stops[-1]

    waypoint_items: list[PlaceItem] = []
    if payload.stops_along_way:
        for idx, name in enumerate(payload.stops_along_way):
            pid = (
                payload.stops_along_way_place_ids[idx]
                if idx < len(payload.stops_along_way_place_ids)
                else f"waypoint_{idx + 1}"
            )
            waypoint_items.append(
                PlaceItem(
                    name=name.split(",")[0].strip(),
                    place_id=pid,
                    description=name,
                )
            )
    elif len(payload.stops) > 2:
        waypoint_items = list(payload.stops[1:-1])

    total_locations = (1 if start_item else 0) + (1 if end_item else 0) + len(waypoint_items)
    if total_locations < 2:
        return RoadTripRouteValidationResponse(valid=True)

    async def _is_drivable_pair(coord_a: tuple[float, float], coord_b: tuple[float, float]) -> bool:
        try:
            _check_coordinates_drivable([coord_a, coord_b])
        except RouteNotDrivable:
            return False
        if places_service is not None and places_service.is_configured():
            try:
                await places_service.calculate_multi_stop_route([coord_a, coord_b], raise_on_unroutable=True)
            except RouteNotDrivable:
                return False
        return True

    async def resolve(items: list[PlaceItem]) -> list[tuple[float, float]]:
        return (await _resolve_trip_stops(items, places_service))[0] if items else []

    start_coords, end_coords, waypoint_coords = await asyncio.gather(
        resolve([start_item] if start_item else []),
        resolve([end_item] if end_item else []),
        resolve(waypoint_items),
    )

    has_injected_client = places_service is not None and getattr(places_service, "_client", None) is not None
    if has_injected_client:
        if start_item and not start_coords:
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")
        if end_item and not end_coords:
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")
        if len(waypoint_coords) < len(waypoint_items):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")

    start_c = start_coords[0] if start_coords else None
    end_c = end_coords[0] if end_coords else None

    async def all_drivable(pairs: list[tuple[tuple[float, float], tuple[float, float]]]) -> bool:
        # The pairs are independent route checks: asked side by side.
        return all(await asyncio.gather(*(_is_drivable_pair(a, b) for a, b in pairs)))

    # Case A: Both start and destination are available
    if start_c and end_c:
        # If start and destination is available, additional stops only need to be checked against
        # one of either start or end destination
        checks = await asyncio.gather(_is_drivable_pair(start_c, end_c),
                                      *(_is_drivable_pair(start_c, wp_c) for wp_c in waypoint_coords))
        if not checks[0]:
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")
        not_to_start = [wp_c for wp_c, ok in zip(waypoint_coords, checks[1:]) if not ok]
        if not await all_drivable([(wp_c, end_c) for wp_c in not_to_start]):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")

    # Case B: Only start is available
    elif start_c and waypoint_coords:
        if not await all_drivable([(start_c, wp_c) for wp_c in waypoint_coords]):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")

    # Case C: Only end destination is available
    elif end_c and waypoint_coords:
        if not await all_drivable([(wp_c, end_c) for wp_c in waypoint_coords]):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")

    # Case D: Only waypoints are available
    elif len(waypoint_coords) >= 2:
        if not await all_drivable([(waypoint_coords[i], waypoint_coords[i + 1])
                                   for i in range(len(waypoint_coords) - 1)]):
            raise RouteNotDrivable("This trip has no available routes between the selected destinations.")

    return RoadTripRouteValidationResponse(valid=True)


async def verify_road_trip_route(
    payload: TripCreate,
    places_service: Optional[PlacesService] = None,
) -> None:
    """Verify that a drivable route exists between the stops of a road trip before creating it."""
    req = RoadTripRouteValidationRequest(
        trip_type=payload.trip_type,
        starting_city=payload.starting_city,
        starting_city_place_id=payload.starting_city_place_id,
        ending_city=payload.ending_city,
        ending_city_place_id=payload.ending_city_place_id,
        stops_along_way=payload.stops_along_way,
        stops_along_way_place_ids=payload.stops_along_way_place_ids,
        is_round_trip=payload.is_round_trip or (payload.round_trip is True),
        stops=payload.stops,
    )
    await validate_road_trip_route(req, places_service)



async def create_trip(
    db: FirestoreClient,
    caller: UserOut,
    payload: TripCreate,
    places_service: Optional[PlacesService] = None,
) -> TripOut:
    """Create a new trip owned by the authenticated user. Validates destination/route availability first."""
    if payload.trip_type == "destination":
        await verify_destination_trip(payload, places_service)
    elif payload.trip_type == "road_trip":
        await verify_road_trip_route(payload, places_service)

    if not payload.image_url:
        dest_query = (
            payload.primary_destination
            if payload.trip_type == "destination"
            else (payload.ending_city or payload.name)
        )
        if dest_query:
            try:
                from recommendation_system.api.dependencies import get_photo_finder
                from recommendation_system.domain import LatLng

                photo_finder = get_photo_finder()
                trip_style = payload.preferences.trip_styles[0] if payload.preferences.trip_styles else None

                dest_loc: Optional[LatLng] = None
                if payload.stops:
                    stop_coords, _ = await _resolve_trip_stops([payload.stops[0]], places_service)
                    if stop_coords:
                        dest_loc = LatLng(stop_coords[0][0], stop_coords[0][1])
                if dest_loc is None:
                    known_c = _lookup_known_city_coords(dest_query)
                    if known_c:
                        dest_loc = LatLng(known_c[0], known_c[1])

                photo = await photo_finder.find_destination_photo(
                    dest_query,
                    style=trip_style,
                    location=dest_loc,
                )
                if photo:
                    payload.image_url = photo.url
                    payload.image_credit = photo.credit
                    payload.image_credit_url = photo.credit_url
            except Exception as exc:
                logger.warning("Could not resolve scenic destination photo for %r: %r", dest_query, exc)

    if payload.trip_type == "destination" and payload.preferences.suggest_transport and not payload.flight_route:
        departure = payload.starting_city or getattr(payload.preferences, "starting_city", None)
        destination = payload.primary_destination or (payload.stops[0].name if payload.stops else None)
        dest_cities = [s.name for s in payload.stops] if len(payload.stops) > 1 else ([destination] if destination else [])
        if departure and dest_cities:
            try:
                from app.services.duffel import get_destination_flight_route, get_multi_destination_flight_route
                from app.schemas.flights import FlightRouteResponse

                if len(dest_cities) > 1:
                    flight = await get_multi_destination_flight_route(
                        departure_city=departure,
                        destination_cities=dest_cities,
                        departure_date=payload.start_date,
                        return_date=payload.end_date,
                        preferred_airline=getattr(payload.preferences, "preferred_airline", None),
                    )
                else:
                    flight = await get_destination_flight_route(
                        departure_city=departure,
                        destination_city=dest_cities[0],
                        departure_date=payload.start_date,
                        return_date=payload.end_date,
                        preferred_airline=getattr(payload.preferences, "preferred_airline", None),
                    )
                if flight:
                    opts = getattr(flight, "_available_options", None) or getattr(flight, "options", None) or [flight]
                    suggs = getattr(flight, "_additional_suggestions", None) or getattr(flight, "additional_suggestions", None) or (opts[1:] if len(opts) > 1 else [])
                    payload.flight_route = FlightRouteResponse(
                        has_flight=True,
                        flight=flight,
                        options=opts,
                        additional_suggestions=suggs,
                        provider=flight.provider or "duffel",
                        nearby_origin_used=getattr(flight, "_nearby_origin_used", None) or flight.nearby_origin_used,
                        nearby_destination_used=getattr(flight, "_nearby_destination_used", None) or flight.nearby_destination_used,
                    )
                else:
                    payload.flight_route = FlightRouteResponse(
                        has_flight=False,
                        fallback_reason="No flights found",
                    )
            except Exception as flight_err:
                logger.warning("Could not pre-search flight during trip creation: %r", flight_err)
                payload.flight_route = FlightRouteResponse(
                    has_flight=False,
                    fallback_reason=str(flight_err),
                )

    trip = await asyncio.to_thread(trips_repo.create_trip, db, caller=caller, payload=payload)
    from app.services import suggestions

    suggestions.mark_stale(db, [caller.uid])  # a new trip of theirs changes what they're suggested
    if payload.shared_user_ids:
        # The creator is the only member at creation; anyone named here is invited and joins by accepting.
        await asyncio.to_thread(
            members_service.invite_many, db, caller, trip.id, trip.name, payload.shared_user_ids
        )
    return trip


def get_trip(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
) -> TripOut:
    """Fetch trip by ID for someone who may view it. Fails with 404 if not found, or 403 not_a_member. Routes that
    can use the require_trip_role dependency should: this is for code that has only a caller and an id."""
    return access.load_trip_for_role(db, caller, trip_id, "viewer")


def rename_trip(db: FirestoreClient, caller: UserOut, trip_id: str, name: str, expected_version: int) -> TripOut:
    """Rename a trip (the route has already checked the caller may: editors and owners). TripConflict if the trip
    is no longer at expected_version."""
    updated = trips_repo.set_name(db, trip_id, name, expected_version, caller.uid)
    if updated is None:
        raise TripNotFound()
    return updated


def set_trip_public(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
    is_public: bool,
    is_listed: Optional[bool] = None,
) -> TripOut:
    """Turn link sharing on or off, and listing in Browse Trips. Owners only: 404 if it's gone, 403 for anyone
    else."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()
    member = trip.trip_members.get(caller.uid)
    if member is None or member.role != "owner":
        raise TripAccessDenied()
    updated = trips_repo.set_public(db, trip_id, is_public, is_listed)
    if updated is None:
        raise TripNotFound()
    from app.services import trip_publishing

    if trip_publishing.listing_changed(db, updated):  # its published copy follows the owner's choice
        return trips_repo.get_trip(db, trip_id) or updated
    return updated


def set_trip_description(db: FirestoreClient, caller: UserOut, trip_id: str, description: str) -> TripOut:
    """Write what the trip is about, for its Browse Trips card; blank clears it. Owners only, like listing it: 404 if
    it's gone, 403 for anyone else."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()
    member = trip.trip_members.get(caller.uid)
    if member is None or member.role != "owner":
        raise TripAccessDenied()
    updated = trips_repo.set_description(db, trip_id, " ".join(description.split()) or None)
    if updated is None:
        raise TripNotFound()
    return updated


# The trip's whole budget per traveler, USD: under the first is "budget", from it to the second "moderate", past it
# "premium".
BUDGET_BANDS_USD = (1000.0, 3000.0)


def budget_band(budget: Optional[float], start: date, end: date) -> Optional[BudgetBand]:
    """How much a trip costs in all (its budget per traveler), as a band: listings show this, not the owner's exact
    budget. `start` and `end` aren't used: the band is the trip's total, however long it is."""
    if not budget or budget <= 0:
        return None
    low, high = BUDGET_BANDS_USD
    return "budget" if budget < low else "moderate" if budget < high else "premium"


def listed_budget_band(
    cost_usd: Optional[float], budget: Optional[float], start: date, end: date
) -> Optional[BudgetBand]:
    """A listed trip's band in Browse Trips: from the price its card shows (what its plan comes to for one traveler)
    when that's known, so a trip shown at $800 is under $1,000; else from its owner's budget until it has a price.
    The same order the price sort uses (services/browse.py)."""
    return budget_band(cost_usd if cost_usd and cost_usd > 0 else budget, start, end)


def browse_out(trip: TripOut) -> BrowseTripOut:
    """A listed trip as strangers may see it (see BrowseTripOut)."""
    owner = next((m for m in trip.trip_members.values() if m.role == "owner"), None)
    # The styles the owner chose; for a trip made without any, the ones its plan shows (none yet on a legacy
    # trip whose plan hasn't been read since: it lists without styles, as before, until it's converted).
    chosen = trip.preferences.trip_styles or trip.preferences.styles
    styles = chosen or trip.derived_styles or []
    return BrowseTripOut(
        id=trip.id,
        name=trip.name,
        trip_type=trip.trip_type,
        # Strangers don't see when a trip happens (shared_view): its length, from Day 1.
        start_date=shared_view.ANCHOR,
        end_date=shared_view.ANCHOR + (trip.end_date - trip.start_date),
        destination_summary=trip.destination_summary,
        description=trip.description,
        owner_username=owner.username if owner else None,
        pace=trip.preferences.pace,
        styles=styles,
        styles_inferred=not chosen and bool(styles),
        map_points=trip.map_points or [],
        image_url=trip.image_url,
        image_credit=trip.image_credit,
        image_credit_url=trip.image_credit_url,
        rating_average=round(trip.rating_sum / trip.rating_count, 1) if trip.rating_count else None,
        rating_count=trip.rating_count,
        budget_band=listed_budget_band(trip.cost_usd, trip.preferences.budget, trip.start_date, trip.end_date),
        daily_cost_usd=trip.daily_cost_usd,
        cost_usd=trip.cost_usd,
        updated_at=trip.updated_at,
    )


def list_browse_trips(db: FirestoreClient, limit: int) -> list[BrowseTripOut]:
    """The newest `limit` trips listed in Browse Trips (the homepage's shelf; Browse Trips pages through them with
    services/browse.py): from the shared listing (newest first, read at most every few minutes), not a read of their
    own on every visit to the homepage."""
    from app.services import browse

    return browse.listing(db)[:limit]

def list_user_trips(
    db: FirestoreClient,
    caller: UserOut,
) -> list[TripOut]:
    """List all trips that the caller owns or is a member of."""
    if not caller.uid or caller.uid == "guest":
        return []
    # A trip's published copy (what Browse Trips lists of it) is managed from the trip itself: not one of My Trips.
    return [t for t in trips_repo.list_user_trips(db, caller.uid) if not t.published_from]


def delete_trip(db: FirestoreClient, trip_id: str, members: Optional[list[str]] = None,
                trip: Optional[TripOut] = None) -> None:
    """Delete a trip (the route has already checked the caller is its owner). `members`: who was on it, whose
    suggestions are ranked from it. `trip`: the trip as the route read it, to delete its published copy with it."""
    from app.services import trip_publishing

    trip_publishing.delete_published(db, trip)  # its published copy (what Browse Trips lists) goes with it
    trips_repo.delete_trip(db, trip_id)
    from app.services import suggestions

    suggestions.mark_stale(db, members or [])


def remove_trip_member(
    db: FirestoreClient,
    caller: UserOut,
    trip: TripOut,
    target_user_id: str,
) -> TripOut:
    """Remove a collaborator from the trip. `trip` is the trip as read by the route, which has checked the caller
    is a member. Owners can remove anyone but an owner; members can remove themselves. Removing someone who isn't a
    member is not an error (it cancels their pending invite), and the invite for this user and trip is deleted
    either way."""
    trip_id = trip.id
    if caller.uid != target_user_id and trip.trip_members[caller.uid].role != "owner":
        raise OwnerOnly()

    target_member = trip.trip_members.get(target_user_id)
    if target_member and target_member.role == "owner":
        raise TripAccessDenied("A trip's owner can't be removed.")

    if target_member is None:
        invites_repo.delete_invite(db, trip_id, target_user_id)
        logger.info("member remove trip=%s by=%s target=%s (not a member; invite cleared)", trip_id, caller.uid, target_user_id)
        return trip

    updated = trips_repo.remove_trip_member(db, trip_id, target_user_id, caller.uid)
    from app.services import suggestions

    suggestions.mark_stale(db, [target_user_id])  # off the trip: it no longer counts toward their suggestions
    if updated is None:
        raise TripNotFound()
    personal_plans_repo.delete_for_user(db, trip_id, target_user_id)  # their private plans go with them
    travel_repo.delete_for_user(db, trip_id, target_user_id)  # and their own check-offs and their reviews
    invites_repo.delete_invite(db, trip_id, target_user_id)
    logger.info("member remove trip=%s by=%s target=%s", trip_id, caller.uid, target_user_id)
    return updated


def _raise_for_location_outcome(outcome: membership_repo.LocationOutcome) -> None:
    if outcome == "trip_not_found":
        raise TripNotFound()
    if outcome == "not_a_member":
        raise TripAccessDenied()


def share_location(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
    payload: LocationUpdate,
) -> MemberLocation:
    """Store the caller's position for this trip's members to see, turning sharing on. Members only."""
    now = datetime.now(timezone.utc)
    outcome = membership_repo.set_member_location(
        db,
        trip_id,
        caller.uid,
        latitude=payload.latitude,
        longitude=payload.longitude,
        accuracy=payload.accuracy,
        updated_at=now,
    )
    _raise_for_location_outcome(outcome)
    return MemberLocation(
        user_id=caller.uid,
        latitude=payload.latitude,
        longitude=payload.longitude,
        accuracy=payload.accuracy,
        updated_at=now,
    )


def stop_sharing_location(db: FirestoreClient, caller: UserOut, trip_id: str) -> None:
    """Turn the caller's location sharing off for this trip and delete their last position. Members only."""
    _raise_for_location_outcome(membership_repo.clear_member_location(db, trip_id, caller.uid))


async def vote_on_suggestion(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
    payload: SuggestionVoteIn,
    client: PlacesClient,
    config: RecommenderConfig,
) -> SuggestionVotesOut:
    """Record the caller's vote on a suggested activity (or take it back), and return the trip's votes. Members only.
    A vote that gives the place a majority of the trip's members also puts it on the must-visit list (group_picks),
    unless the owner vetoed it; one that leaves a group pick below a majority takes it off the list again."""
    result = await run_in_threadpool(votes_repo.set_vote, db, trip_id, caller.uid, payload.place_id, payload.vote)
    if result.outcome == "trip_not_found":
        raise TripNotFound()
    if result.outcome == "not_a_member":
        raise TripAccessDenied()
    pick = None
    removed: Optional[str] = None
    if result.has_majority and payload.vote is not None:  # add_if_majority checks it isn't on the list already
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
        if trip is not None:
            near = LatLng(payload.latitude, payload.longitude) if payload.latitude is not None and payload.longitude is not None else None
            pick = await group_picks.add_if_majority(
                db, trip, caller, result, payload.place_id, payload.name, near, client, config)
    elif not result.has_majority and result.picked_as is not None:
        trip = await run_in_threadpool(trips_repo.get_trip, db, trip_id)
        entry = group_picks.group_pick_entry(trip, result.picked_as) if trip is not None else None
        if entry is not None:
            await service.wait_for_pending_save(trip_id)  # a generation still saving bumps the version first
            await run_in_threadpool(trips_repo.remove_group_pick, db, trip_id, result.picked_as, caller.uid)
            removed = entry.name
    votes = await run_in_threadpool(list_suggestion_votes, db, caller, trip_id)
    if pick is not None:
        votes.must_visit_added = pick.added
        votes.must_visit_error = pick.error
    votes.must_visit_removed = removed
    return votes


def list_suggestion_votes(db: FirestoreClient, caller: UserOut, trip_id: str) -> SuggestionVotesOut:
    """The votes on the trip's suggestions, counting only people still on the trip, which of them a majority picked
    for the must-visit list (only those still on it), and which the owner vetoed. Members only."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()
    if caller.uid not in trip.trip_members:
        raise TripAccessDenied()
    stored = votes_repo.read(db, trip_id)
    votes = {
        place_id: {uid: vote for uid, vote in by_uid.items() if uid in trip.trip_members}
        for place_id, by_uid in stored.votes.items()
    }
    return SuggestionVotesOut(votes={place_id: by_uid for place_id, by_uid in votes.items() if by_uid},
                              picked={place_id: mv for place_id, mv in stored.picked.items()
                                      if group_picks.still_picked(trip, mv)},
                              vetoed=sorted(place_id for place_id, mv in stored.picked.items() if mv in stored.vetoed))


def list_shared_locations(db: FirestoreClient, caller: UserOut, trip_id: str) -> list[MemberLocation]:
    """Last shared position of every member sharing their location (the caller included). Members only:
    a public trip's visitors never see where its members are."""
    trip = trips_repo.get_trip(db, trip_id)
    if trip is None:
        raise TripNotFound()
    if caller.uid not in trip.trip_members:
        raise TripAccessDenied()

    locations: list[MemberLocation] = []
    for doc in membership_repo.shared_locations(db, trip_id):
        member = trip.trip_members.get(doc["userId"])
        if member is None or doc.get("locationUpdatedAt") is None:
            continue  # left over from someone no longer in the trip, or never sent a position
        locations.append(
            MemberLocation(
                user_id=doc["userId"],
                username=member.username or doc.get("username"),
                latitude=doc["lastLatitude"],
                longitude=doc["lastLongitude"],
                accuracy=doc.get("locationAccuracy"),
                updated_at=doc["locationUpdatedAt"],
            )
        )
    return locations


async def _value(value: TripOut) -> TripOut:
    return value


def drive_order(latest: dict, stop_count: int, round_trip: bool) -> list[int]:
    """The plan's stops (by index) in the order the trip drives them. A plan is stored with its stops in the order
    they were listed, plus (round trips) the order it drives: start, the places and a way home through the return
    stop it added, then back to the start. A plan without that order is listed stop by stop, and a round trip's still
    comes home at the end, so the route never stops at the last place."""
    saved = (latest.get("routeOrder") or {}).get("order")
    if (isinstance(saved, list) and len(saved) >= 2
            and all(isinstance(i, int) and 0 <= i < stop_count for i in saved)):
        return list(saved)
    order = list(range(stop_count))
    if round_trip and stop_count >= 2:
        order.append(0)
    return order


def _stops_key(coords: list[tuple[float, float]], items: list[TripRouteStop]) -> str:
    """What a stored route was routed through: the stops' rounded coordinates and names."""
    return json.dumps([[round(lat, 5), round(lng, 5), item.name, item.place_id]
                       for (lat, lng), item in zip(coords, items)])


def _saved_route_or_none(db: FirestoreClient, trip_id: str) -> Optional[dict]:
    try:
        return trips_repo.load_saved_route(db, trip_id)
    except Exception as exc:  # a stored route only saves time: never fail the request over it
        logger.warning("Couldn't read trip %s's stored route: %r", trip_id, exc)
        return None


def _keep_route(db: FirestoreClient, trip_id: str, stops_key: str, route: TripRouteResult) -> None:
    """Store the route for next time, after the response (it only saves time later)."""
    data = route.model_dump(by_alias=True, mode="json", exclude={"trip_id"})
    size = len(json.dumps(data))

    def store() -> None:
        try:
            trips_repo.save_route(db, trip_id, stops_key, data, size)
        except Exception as exc:
            logger.warning("Couldn't store trip %s's route: %r", trip_id, exc)
            return
        from app.services import browse_index

        browse_index.trip_changed(db, trip_id)  # its preview gets the route line (in the background)

    asyncio.get_running_loop().run_in_executor(None, store)


async def get_trip_route(
    db: FirestoreClient,
    caller: UserOut,
    trip_id: str,
    places_service: PlacesService,
    trip: Optional[TripOut] = None,
) -> TripRouteResult:
    """Fetch driving route between stops for a trip (Mapbox Directions, Geoapify fallback). The route is kept with
    the trip, so opening it again reads it back instead of routing it again (unless its stops changed). `trip`:
    the trip already read (and its access checked) by the caller."""
    from recommendation_system.api import service as recommender_service
    from recommendation_system.storage import repository as recommender_repo

    await recommender_service.wait_for_pending_save(trip_id)
    # Independent reads, side by side.
    loaded_trip, latest, saved = await asyncio.gather(
        asyncio.to_thread(get_trip, db, caller, trip_id) if trip is None else _value(trip),
        asyncio.to_thread(recommender_repo.load_latest, db, trip_id),
        asyncio.to_thread(_saved_route_or_none, db, trip_id),
    )
    trip = loaded_trip

    # 1. Attempt to gather stops and coordinates from the latest generated itinerary, in the order it drives them
    stop_coords: list[tuple[float, float]] = []
    stop_items: list[TripRouteStop] = []

    if latest and latest.get("stops"):
        plan_stops = latest.get("stops", [])
        by_index: dict[int, tuple[tuple[float, float], TripRouteStop]] = {}
        for i, s in enumerate(plan_stops):
            loc = s.get("location") or {}
            lat = loc.get("lat")
            lng = loc.get("lng")
            if lat is not None and lng is not None:
                by_index[i] = ((float(lat), float(lng)), TripRouteStop(
                    name=s.get("name") or s.get("query") or "Stop",
                    place_id=s.get("placeId"),
                    latitude=float(lat),
                    longitude=float(lng),
                ))
        order = drive_order(latest, len(plan_stops), trip.round_trip is True or trip.is_round_trip is True)
        stop_coords = [by_index[i][0] for i in order if i in by_index]
        stop_items = [by_index[i][1] for i in order if i in by_index]

    # 2. If latest generation has < 2 stops, resolve from trip.stops or city fields
    if len(stop_coords) < 2 and trip.stops:
        stop_coords, stop_items = await _resolve_trip_stops(trip.stops, places_service)

    if len(stop_coords) < 2:
        raise RouteNotComputable()

    # Check if stops cross oceans or isolated island regions without drivable bridges
    _check_coordinates_drivable(stop_coords)

    # 3. The route kept from last time, if it went through these stops
    stops_key = _stops_key(stop_coords, stop_items)
    if saved and saved.get("stopsKey") == stops_key and isinstance(saved.get("route"), dict):
        try:
            return TripRouteResult.model_validate({**saved["route"], "tripId": trip_id})
        except ValueError:
            pass  # stored by an older version: route it again

    # 4. Compute the route via PlacesService
    try:
        route_result = await places_service.calculate_multi_stop_route(stop_coords, raise_on_unroutable=True)
    except RouteNotDrivable as exc:
        raise RouteNotDrivable("This trip has no available routes between the selected destinations.") from exc

    if route_result is not None:
        result = TripRouteResult(
            trip_id=trip_id,
            stops=stop_items,
            distance_meters=route_result.distance_meters,
            duration_seconds=route_result.duration_seconds,
            distance_text=route_result.distance_text,
            duration_text=route_result.duration_text,
            overview_polyline=route_result.overview_polyline,
            points=route_result.points,
        )
        _keep_route(db, trip_id, stops_key, result)
        return result

    if places_service.is_configured():
        raise RouteNotDrivable("This trip has no available routes between the selected destinations.")

    # 5. Fallback calculation if routing is offline/unconfigured (e.g. test environment)
    from recommendation_system.domain import LatLng
    from recommendation_system.geo.distance import haversine_km

    total_km = sum(
        haversine_km(
            LatLng(stop_coords[i][0], stop_coords[i][1]),
            LatLng(stop_coords[i + 1][0], stop_coords[i + 1][1]),
        )
        for i in range(len(stop_coords) - 1)
    )
    total_meters = int(total_km * 1000)
    duration_sec = int((total_km / 80.0) * 3600)  # assume 80 km/h average drive speed
    hours = duration_sec // 3600
    minutes = (duration_sec % 3600) // 60
    duration_text = f"{hours}h {minutes}m" if hours > 0 else f"{max(1, minutes)}m"
    miles = total_meters * 0.000621371
    distance_text = f"{miles:.1f} mi"

    # Encode polyline
    def _encode_val(val: int) -> str:
        val = ~(val << 1) if val < 0 else (val << 1)
        chunks = []
        while val >= 0x20:
            chunks.append(chr((0x20 | (val & 0x1F)) + 63))
            val >>= 5
        chunks.append(chr(val + 63))
        return "".join(chunks)

    poly_parts = []
    plat = plng = 0
    for lat, lng in stop_coords:
        lati = round(lat * 1e5)
        lngi = round(lng * 1e5)
        poly_parts.append(_encode_val(lati - plat))
        poly_parts.append(_encode_val(lngi - plng))
        plat, plng = lati, lngi
    encoded_polyline = "".join(poly_parts)

    return TripRouteResult(
        trip_id=trip_id,
        stops=stop_items,
        distance_meters=total_meters,
        duration_seconds=duration_sec,
        distance_text=distance_text,
        duration_text=duration_text,
        overview_polyline=encoded_polyline,
        points=[{"lat": lat, "lng": lng} for (lat, lng) in stop_coords],
    )


