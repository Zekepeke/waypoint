from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date
import logging
import math
import os
from typing import Any, Callable, Coroutine, Optional, Union

import httpx

from app.schemas.flights import FlightRouteResponse, FlightRouteResult
from recommendation_system.places.geoapify_usage import credits_for, usage as geoapify_usage
from app.services.flights.airports import (
    _DEFAULT_AIRPORT_DETAILS,
    _DEFAULT_CITY_IATA,
    _clean_city_query,
    get_airport_details,
    is_public_commercial_airport,
    resolve_city_iata,
)
from app.services.flights.call_log import log_fallback, route_text

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0088
MAX_SEARCH_RADIUS_KM = 165.0


def deduplicate_flight_options(options: list[FlightRouteResult]) -> list[FlightRouteResult]:
    """Remove duplicate flight options based on their flight ID or normalized flight number."""
    seen: set[str] = set()
    unique: list[FlightRouteResult] = []
    for opt in options:
        flight_id = opt.id
        if not flight_id:
            orig = getattr(getattr(opt, "origin_airport", None), "iata", "") or ""
            dest = getattr(getattr(opt, "destination_airport", None), "iata", "") or ""
            fn = (opt.flight_number or "").strip().replace(" ", "").upper()
            flight_id = f"{orig}_{dest}_{fn}" if orig and dest and fn else fn
        flight_id = flight_id.strip().upper() if flight_id else ""
        if flight_id and flight_id in seen:
            continue
        if flight_id:
            seen.add(flight_id)
        unique.append(opt)
    return unique


def is_seaplane_flight(flight: FlightRouteResult) -> bool:
    """Return True if flight departs from or arrives at a seaplane base or water airport."""
    seaplane_keywords = (
        "seaplane", "sea plane", "spb", "water aerodrome", "water airport",
        "floatplane", "float plane", "harbour water", "harbor water"
    )
    for seg in flight.segments or []:
        orig_name = (seg.origin.name or "").lower()
        dest_name = (seg.destination.name or "").lower()
        airline_name = (seg.airline or "").lower()
        if any(k in orig_name or k in dest_name or k in airline_name for k in seaplane_keywords):
            return True
    orig_top = (flight.origin_airport.name or "").lower()
    dest_top = (flight.destination_airport.name or "").lower()
    airline_top = (flight.airline or "").lower()
    return any(k in orig_top or k in dest_top or k in airline_top for k in seaplane_keywords)

# Known city coordinates used for instantaneous open-data location resolution
_KNOWN_CITY_COORDS: dict[str, tuple[float, float]] = {
    # Tourist & regional destinations often lacking direct commercial airports
    "sedona": (34.8697, -111.7610),
    "flagstaff": (35.1983, -111.6513),
    "prescott": (34.5400, -112.4685),
    "phoenix": (33.4484, -112.0740),
    "tucson": (32.2226, -110.9747),
    "banff": (51.1784, -115.5708),
    "calgary": (51.0447, -114.0719),
    "edmonton": (53.5461, -113.4938),
    "lake tahoe": (39.0968, -120.0324),
    "south lake tahoe": (38.9399, -119.9772),
    "reno": (39.5296, -119.8138),
    "sacramento": (38.5816, -121.4944),
    "whistler": (50.1163, -122.9574),
    "aspen": (39.1911, -106.8175),
    "vail": (39.6403, -106.3742),
    "jackson hole": (43.4799, -110.7624),
    "jackson": (43.4799, -110.7624),
    "bozeman": (45.6770, -111.0429),
    "niagara falls": (43.0962, -79.0377),
    "buffalo": (42.8864, -78.8784),
    "key west": (24.5551, -81.7800),
    "maui": (20.7984, -156.3319),
    "kahului": (20.8893, -156.4729),
    "honolulu": (21.3069, -157.8583),
    "siena": (43.3188, 11.3308),
    "pisa": (43.7228, 10.4017),
    "amalfi": (40.6340, 14.6027),
    "positano": (40.6281, 14.4850),
    "naples": (40.8518, 14.2681),
    "sorrento": (40.6263, 14.3758),
    "cannes": (43.5528, 7.0174),
    "nice": (43.7102, 7.2620),
    "nara": (34.6851, 135.8048),
    "santorini": (36.3932, 25.4615),
    "mykonos": (37.4467, 25.3289),
    "porto": (41.1579, -8.6291),
    "faro": (37.0194, -7.9322),
    "valencia": (39.4699, -0.3763),
    "seville": (37.3891, -5.9845),
    "malaga": (36.7212, -4.4214),
    "girona": (41.9794, 2.8214),
    "tarragona": (41.1189, 1.2445),
    "toledo": (39.8628, -4.0273),
    "oxford": (51.7520, -1.2577),
    "cambridge": (52.2053, 0.1218),
    "brighton": (50.8225, -0.1372),
    "west lafayette": (40.4259, -86.9081),
    "lafayette": (40.4167, -86.8753),
    "bloomington": (39.1653, -86.5264),
    "south bend": (41.6764, -86.2520),
    "rockford": (42.2711, -89.0940),
    "naperville": (41.7508, -88.1535),
    "potsdam": (52.3906, 13.0645),
    "augsburg": (48.3705, 10.8978),
    "mainz": (49.9929, 8.2473),
    "bratislava": (48.1486, 17.1077),
    "basel": (47.5596, 7.5886),
    "yokohama": (35.4437, 139.6380),
    "chiba": (35.6074, 140.1065),
    "rotterdam": (51.9244, 4.4777),
    "the hague": (52.0705, 4.3007),
    # Major hubs & metro cities
    "paris": (48.8566, 2.3522),
    "london": (51.5072, -0.1276),
    "chicago": (41.8781, -87.6298),
    "new york": (40.7128, -74.0060),
    "los angeles": (34.0522, -118.2437),
    "san francisco": (37.7749, -122.4194),
    "san jose": (37.3382, -121.8863),
    "oakland": (37.8044, -122.2712),
    "santa ana": (33.7455, -117.8677),
    "burbank": (34.1808, -118.3090),
    "palm springs": (33.8303, -116.5453),
    "santa barbara": (34.4208, -119.6982),
    "monterey": (36.6002, -121.8947),
    "seattle": (47.6062, -122.3321),
    "boston": (42.3601, -71.0589),
    "miami": (25.7617, -80.1918),
    "atlanta": (33.7490, -84.3880),
    "dallas": (32.7767, -96.7970),
    "denver": (39.7392, -104.9903),
    "austin": (30.2672, -97.7431),
    "houston": (29.7604, -95.3698),
    "philadelphia": (39.9526, -75.1652),
    "washington": (38.9072, -77.0369),
    "indianapolis": (39.7684, -86.1581),
    "milwaukee": (43.0389, -87.9065),
    "barcelona": (41.3874, 2.1686),
    "madrid": (40.4168, -3.7038),
    "rome": (41.9028, 12.4964),
    "florence": (43.7696, 11.2558),
    "milan": (45.4642, 9.1900),
    "bologna": (44.4949, 11.3426),
    "tokyo": (35.6762, 139.6503),
    "kyoto": (35.0116, 135.7681),
    "osaka": (34.6937, 135.5023),
    "toronto": (43.6532, -79.3832),
    "montreal": (45.5017, -73.5673),
    "ottawa": (45.4215, -75.6972),
    "quebec": (46.8139, -71.2080),
    "vancouver": (49.2827, -123.1207),
    "sydney": (-33.8688, 151.2093),
    "melbourne": (-37.8136, 144.9631),
    "amsterdam": (52.3676, 4.9041),
    "berlin": (52.5200, 13.4050),
    "munich": (48.1351, 11.5820),
    "frankfurt": (50.1109, 8.6821),
    "vienna": (48.2082, 16.3738),
    "zurich": (47.3769, 8.5417),
    "dublin": (53.3498, -6.2603),
    "nashville": (36.1627, -86.7816),
    "new orleans": (29.9511, -90.0715),
    "salt lake city": (40.7608, -111.8910),
    "portland": (45.5152, -122.6784),
    "minneapolis": (44.9778, -93.2650),
    "detroit": (42.3314, -83.0458),
    "cancun": (21.1619, -86.8515),
    "cabo san lucas": (22.8905, -109.9167),
    "puerto vallarta": (20.6534, -105.2253),
}


def compute_distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two GPS coordinates using the Haversine formula."""
    r_lat1, r_lat2 = math.radians(lat1), math.radians(lat2)
    dlat = r_lat2 - r_lat1
    dlng = math.radians(lng2 - lng1)
    h = math.sin(dlat / 2) ** 2 + math.cos(r_lat1) * math.cos(r_lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


@dataclass
class NearbyCandidate:
    city_name: str
    iata: str
    airport_name: str
    distance_km: float
    latitude: float
    longitude: float
    is_hub: bool = False


async def get_city_coordinates(
    city_name: str,
    geoapify_key: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> Optional[tuple[float, float]]:
    """Resolve city GPS coordinates using open-source mapping services:
    1. Local known cities database.
    2. Local airport database coordinates if the query is an airport IATA or city.
    3. Photon (OpenStreetMap free geocoding API).
    4. Geoapify open geocoding API if key is available.
    """
    if not city_name:
        return None

    cleaned = _clean_city_query(city_name)
    raw_upper = city_name.strip().upper()
    geo_key = geoapify_key or os.getenv("GEOAPIF_API_KEY") or os.getenv("GEOAPIFY_API_KEY")

    # 1. Local known city dictionary
    if cleaned in _KNOWN_CITY_COORDS:
        return _KNOWN_CITY_COORDS[cleaned]

    # 2. Local airport details
    if raw_upper in _DEFAULT_AIRPORT_DETAILS:
        dt = _DEFAULT_AIRPORT_DETAILS[raw_upper]
        return float(dt["lat"]), float(dt["lng"])

    for code, dt in _DEFAULT_AIRPORT_DETAILS.items():
        c = (dt.get("city") or "").lower().strip()
        if c and (cleaned == c or cleaned in c or c in cleaned):
            return float(dt["lat"]), float(dt["lng"])

    # 3. Geoapify open geocoding (if key available)
    if geo_key:
        try:
            client = http_client or httpx.AsyncClient(timeout=5.0)
            close_client = http_client is None
            try:
                resp = await client.get(
                    "https://api.geoapify.com/v1/geocode/search",
                    params={"text": city_name, "apiKey": geo_key, "limit": 1},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    geoapify_usage.record(credits_for("/v1/geocode/search", data))
                    features = data.get("features") or []
                    if features:
                        props = features[0].get("properties") or {}
                        lat, lon = props.get("lat"), props.get("lon")
                        if lat is not None and lon is not None:
                            return float(lat), float(lon)
            finally:
                if close_client:
                    await client.aclose()
        except Exception as exc:
            logger.debug("Geoapify geocoding fallback for %s failed: %r", city_name, exc)

    # 4. Photon (OpenStreetMap open geocoder)
    try:
        client = http_client or httpx.AsyncClient(timeout=5.0)
        close_client = http_client is None
        try:
            resp = await client.get(
                "https://photon.komoot.io/api/",
                params={"q": city_name, "limit": 1},
                headers={"User-Agent": "WaypointTravelApp/1.0"},
            )
            if resp.status_code == 200:
                data = resp.json()
                features = data.get("features") or []
                if features:
                    coords = features[0].get("geometry", {}).get("coordinates")
                    if coords and len(coords) >= 2:
                        return float(coords[1]), float(coords[0])
        finally:
            if close_client:
                await client.aclose()
    except Exception as exc:
        logger.debug("Photon geocoding for %s failed: %r", city_name, exc)

    return None


async def find_nearby_airport_cities(
    city_name: str,
    max_radius_km: float = MAX_SEARCH_RADIUS_KM,
    geoapify_key: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> list[NearbyCandidate]:
    """Find nearby cities with airports within `max_radius_km` using open-source mapping APIs.
    Any airport/city located past `max_radius_km` (default 150 km) is strictly excluded,
    except major international hubs which are extended up to 165 km when searching at the 150 km tier.
    Returns candidates representing distinct airports and surrounding cities sorted by distance.
    """
    geo_key = geoapify_key or os.getenv("GEOAPIF_API_KEY") or os.getenv("GEOAPIFY_API_KEY")
    coords = await get_city_coordinates(city_name, geoapify_key=geo_key, http_client=http_client)
    if not coords:
        logger.info("Could not resolve coordinates for %s; nearby airport expansion unavailable", city_name)
        return []

    city_lat, city_lng = coords
    candidates: dict[str, NearbyCandidate] = {}

    # 1. Search local OpenStreetMap/open airport database
    for iata, details in _DEFAULT_AIRPORT_DETAILS.items():
        if "All Airports" in details.get("name", ""):
            continue
        apt_lat = float(details["lat"])
        apt_lng = float(details["lng"])
        dist = compute_distance_km(city_lat, city_lng, apt_lat, apt_lng)

        hub = bool(details.get("is_hub", False))
        if 0.5 < dist <= max_radius_km:
            apt_name = details.get("name") or f"{iata} Airport"
            if not is_public_commercial_airport(apt_name, iata):
                continue
            cand = NearbyCandidate(
                city_name=details.get("city") or iata,
                iata=iata,
                airport_name=apt_name,
                distance_km=round(dist, 1),
                latitude=apt_lat,
                longitude=apt_lng,
                is_hub=hub,
            )
            if iata not in candidates or dist < candidates[iata].distance_km:
                candidates[iata] = cand

    # 2. Search Geoapify OpenStreetMap places API if key is available
    if geo_key:
        try:
            client = http_client or httpx.AsyncClient(timeout=6.0)
            close_client = http_client is None
            try:
                radius_meters = int(max_radius_km * 1000)
                resp = await client.get(
                    "https://api.geoapify.com/v2/places",
                    params={
                        "categories": "airport,airport.international",
                        "filter": f"circle:{city_lng},{city_lat},{radius_meters}",
                        "bias": f"proximity:{city_lng},{city_lat}",
                        "limit": 10,
                        "apiKey": geo_key,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    geoapify_usage.record(credits_for("/v2/places", data))
                    for feature in data.get("features") or []:
                        props = feature.get("properties") or {}
                        f_lat = props.get("lat")
                        f_lon = props.get("lon")
                        if f_lat is None or f_lon is None:
                            continue
                        dist = compute_distance_km(city_lat, city_lng, float(f_lat), float(f_lon))
                        if 0.5 < dist <= max_radius_km:
                            iata_code = (props.get("iata") or "").upper().strip()
                            name = props.get("name") or props.get("formatted") or "Airport"
                            c_name = props.get("city") or props.get("name") or city_name
                            hub_prop = "international" in (props.get("categories") or [])
                            if not is_public_commercial_airport(name, iata_code):
                                continue
                            if not iata_code:
                                for code, dt in _DEFAULT_AIRPORT_DETAILS.items():
                                    if dt["name"].lower() in name.lower() or name.lower() in dt["name"].lower():
                                        iata_code = code
                                        hub_prop = hub_prop or bool(dt.get("is_hub", False))
                                        break
                            if iata_code and iata_code not in candidates:
                                candidates[iata_code] = NearbyCandidate(
                                    city_name=c_name,
                                    iata=iata_code,
                                    airport_name=name,
                                    distance_km=round(dist, 1),
                                    latitude=float(f_lat),
                                    longitude=float(f_lon),
                                    is_hub=hub_prop,
                                )
            finally:
                if close_client:
                    await client.aclose()
        except Exception as exc:
            logger.debug("Geoapify nearby airport search for %s failed: %r", city_name, exc)

    # Prioritize closer cities first (distance <= 75km), then larger cities/hubs, then remaining cities
    result = list(candidates.values())
    result.sort(
        key=lambda c: (
            0 if c.distance_km <= 75.0 else (1 if c.is_hub else 2),
            c.distance_km,
        )
    )
    return result


async def search_flight_with_nearby_expansion(
    departure_city: str,
    destination_city: str,
    departure_date: Optional[Union[date, str]] = None,
    return_date: Optional[Union[date, str]] = None,
    preferred_airline: Optional[str] = None,
    search_single_pair_fn: Optional[Callable[..., Coroutine[Any, Any, FlightRouteResponse]]] = None,
    geoapify_key: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
    max_radius_km: float = MAX_SEARCH_RADIUS_KM,
    duffel_client: Optional[Any] = None,
    should_stop: Callable[[], bool] = lambda: False,
) -> FlightRouteResponse:
    """Pre-flight searching expansion system:
    1. First tries direct flight search between start (departure_city) and end (destination_city) if both have airports.
    2. If direct flight is unavailable:
       - If destination lacks a commercial airport, expands destination first to surrounding cities (e.g. Phoenix for Sedona).
       - Otherwise, searches nearby cities on the START first to END, expanding radius up to 150 km using open mapping APIs.
       - Then expands the END destination search for flights as well up to 150 km (or 165 km for major hubs).
       - Tests multiple distinct surrounding cities and aggregates their options into the response.
    3. Then tests nearby START to nearby END combinations.
    4. Past 150 km, returns no flights available.

    `duffel_client` looks up the airport code of a city the built-in table and the stored codes don't have (and
    stores it); without one such a city has no code, and its direct route is never searched.

    `should_stop` is asked before each pair and each phase: once it says so (the search has used its provider calls,
    see service.MAX_PAIRS_PER_SEARCH) no further pair is searched, and the answer is what was found by then, or none.
    """
    if not search_single_pair_fn:
        return FlightRouteResponse(has_flight=False, fallback_reason="No flight search function provided")

    def stopped_at(step: str) -> FlightRouteResponse:
        log_fallback(step, "none", route_text(orig_code, dest_code), "search_call_cap_reached")
        return FlightRouteResponse(
            has_flight=False,
            fallback_reason="No flights found within the airports searched (the search's provider call limit was reached)",
        )

    geo_key = geoapify_key or os.getenv("GEOAPIF_API_KEY") or os.getenv("GEOAPIFY_API_KEY")

    orig_code = await resolve_city_iata(departure_city, duffel_client=duffel_client)
    dest_code = await resolve_city_iata(destination_city, duffel_client=duffel_client)

    # Step 1: Attempt direct flight search if both locations have resolved airport codes
    if orig_code and dest_code and orig_code != dest_code:
        logger.info("Checking direct flight route between %s (%s) and %s (%s)", departure_city, orig_code, destination_city, dest_code)
        direct_res = await search_single_pair_fn(
            departure_city=departure_city,
            destination_city=destination_city,
            departure_date=departure_date,
            return_date=return_date,
            preferred_airline=preferred_airline,
            origin_iata=orig_code,
            dest_iata=dest_code,
        )
        if direct_res.has_flight:
            return direct_res
        if should_stop():
            return stopped_at("direct")
        log_fallback("direct", "nearby_origin", route_text(orig_code, dest_code), "no_offers")
    else:
        # Without both airport codes no provider is called for the direct route.
        log_fallback("direct", "nearby_origin", route_text(orig_code, dest_code),
                     "same_airport" if orig_code and orig_code == dest_code else "unresolved_iata")

    logger.info(
        "Direct flight unavailable between %s and %s (orig_code=%s, dest_code=%s). Starting nearby expansion...",
        departure_city,
        destination_city,
        orig_code,
        dest_code,
    )

    # Step 2 (Phase 1): Search nearby cities on the START first to END within max_radius_km (default 165 km)
    # Only applicable if destination itself has a valid airport code!
    if dest_code is not None:
        tested_origins: set[str] = set()
        found_origin_options: list[FlightRouteResult] = []
        first_origin_label: Optional[str] = None

        logger.info("Phase 1: Searching nearby origin cities within %.0f km around %s", max_radius_km, departure_city)
        nearby_origins = await find_nearby_airport_cities(
            departure_city,
            max_radius_km=max_radius_km,
            geoapify_key=geo_key,
            http_client=http_client,
        )

        for candidate in nearby_origins:
            if should_stop():
                break
            cand_key = candidate.city_name.lower().strip()
            if cand_key in tested_origins:
                continue
            tested_origins.add(cand_key)

            logger.info(
                "Phase 1: Testing flight from nearby start city %s (%s, %.1f km from %s) -> %s (%s)",
                candidate.city_name,
                candidate.iata,
                candidate.distance_km,
                departure_city,
                destination_city,
                dest_code,
            )
            alt_res = await search_single_pair_fn(
                departure_city=candidate.city_name,
                destination_city=destination_city,
                departure_date=departure_date,
                return_date=return_date,
                preferred_airline=preferred_airline,
                origin_iata=candidate.iata,
                dest_iata=dest_code,
            )
            if alt_res.has_flight and alt_res.flight:
                label = f"{candidate.city_name} ({candidate.iata}, {candidate.distance_km:.0f}km away)"
                if not first_origin_label:
                    first_origin_label = label
                alt_res.flight.nearby_origin_used = label
                for opt in alt_res.options or [alt_res.flight]:
                    opt.nearby_origin_used = label
                    found_origin_options.append(opt)
                if len(found_origin_options) >= 3:
                    break

        if found_origin_options:
            found_origin_options = deduplicate_flight_options(found_origin_options)
            found_origin_options.sort(key=lambda f: (1 if is_seaplane_flight(f) else 0, f.price_usd or 999999.0))
            primary = found_origin_options[0]
            return FlightRouteResponse(
                has_flight=True,
                flight=primary,
                options=found_origin_options,
                additional_suggestions=found_origin_options[1:] if len(found_origin_options) > 1 else [],
                provider=primary.provider or "duffel",
                nearby_origin_used=primary.nearby_origin_used or first_origin_label,
                fallback_reason=f"Direct flight unavailable from {departure_city}. Found alternative departure via {primary.nearby_origin_used or first_origin_label}.",
            )

    if should_stop():
        return stopped_at("nearby_origin")
    log_fallback("nearby_origin", "nearby_destination", route_text(orig_code, dest_code),
                 "no_offers" if dest_code is not None else "skipped_unresolved_destination")

    # Step 3 (Phase 2): Search surrounding destination cities within max_radius_km (default 165 km)
    # Tests closer and larger surrounding cities to find flights for destination
    if orig_code is not None:
        tested_dests: set[str] = set()
        found_dest_options: list[FlightRouteResult] = []
        first_dest_label: Optional[str] = None

        logger.info("Phase 2: Searching surrounding destination cities within %.0f km around %s", max_radius_km, destination_city)
        nearby_dests = await find_nearby_airport_cities(
            destination_city,
            max_radius_km=max_radius_km,
            geoapify_key=geo_key,
            http_client=http_client,
        )

        for candidate in nearby_dests:
            if should_stop():
                break
            cand_key = candidate.city_name.lower().strip()
            if cand_key in tested_dests:
                continue
            tested_dests.add(cand_key)

            logger.info(
                "Phase 2: Testing surrounding destination %s (%s, %.1f km from %s, hub=%s)",
                candidate.city_name,
                candidate.iata,
                candidate.distance_km,
                destination_city,
                candidate.is_hub,
            )
            alt_res = await search_single_pair_fn(
                departure_city=departure_city,
                destination_city=candidate.city_name,
                departure_date=departure_date,
                return_date=return_date,
                preferred_airline=preferred_airline,
                origin_iata=orig_code,
                dest_iata=candidate.iata,
            )
            if alt_res.has_flight and alt_res.flight:
                label = f"{candidate.city_name} ({candidate.iata}, {candidate.distance_km:.0f}km away)"
                if not first_dest_label:
                    first_dest_label = label
                alt_res.flight.nearby_destination_used = label
                for opt in alt_res.options or [alt_res.flight]:
                    opt.nearby_destination_used = label
                    found_dest_options.append(opt)
                if len(found_dest_options) >= 3:
                    break

        if found_dest_options:
            found_dest_options = deduplicate_flight_options(found_dest_options)
            found_dest_options.sort(key=lambda f: (1 if is_seaplane_flight(f) else 0, f.price_usd or 999999.0))
            primary = found_dest_options[0]
            return FlightRouteResponse(
                has_flight=True,
                flight=primary,
                options=found_dest_options,
                additional_suggestions=found_dest_options[1:] if len(found_dest_options) > 1 else [],
                provider=primary.provider or "duffel",
                nearby_destination_used=primary.nearby_destination_used or first_dest_label,
                fallback_reason=f"Direct flight unavailable to {destination_city}. Found alternative destination via {primary.nearby_destination_used or first_dest_label}.",
            )

    if should_stop():
        return stopped_at("nearby_destination")
    log_fallback("nearby_destination", "nearby_both", route_text(orig_code, dest_code),
                 "no_offers" if orig_code is not None else "skipped_unresolved_origin")

    # Step 4 (Phase 3 combo): Test nearby start to nearby destination within 165 km
    all_starts = await find_nearby_airport_cities(
        departure_city,
        max_radius_km=max_radius_km,
        geoapify_key=geo_key,
        http_client=http_client,
    )
    all_dests = await find_nearby_airport_cities(
        destination_city,
        max_radius_km=max_radius_km,
        geoapify_key=geo_key,
        http_client=http_client,
    )

    tested_combos: set[tuple[str, str]] = set()
    found_combo_options: list[FlightRouteResult] = []
    combo_orig_label: Optional[str] = None
    combo_dest_label: Optional[str] = None

    for c_start in all_starts[:3]:
        for c_dest in all_dests[:3]:
            if should_stop():
                break
            pair_key = (c_start.iata, c_dest.iata)
            if pair_key in tested_combos:
                continue
            tested_combos.add(pair_key)

            logger.info(
                "Phase 3 combo: Testing nearby start %s (%s) -> nearby destination %s (%s)",
                c_start.city_name,
                c_start.iata,
                c_dest.city_name,
                c_dest.iata,
            )
            combo_res = await search_single_pair_fn(
                departure_city=c_start.city_name,
                destination_city=c_dest.city_name,
                departure_date=departure_date,
                return_date=return_date,
                preferred_airline=preferred_airline,
                origin_iata=c_start.iata,
                dest_iata=c_dest.iata,
            )
            if combo_res.has_flight and combo_res.flight:
                o_label = f"{c_start.city_name} ({c_start.iata}, {c_start.distance_km:.0f}km away)"
                d_label = f"{c_dest.city_name} ({c_dest.iata}, {c_dest.distance_km:.0f}km away)"
                if not combo_orig_label:
                    combo_orig_label = o_label
                if not combo_dest_label:
                    combo_dest_label = d_label
                combo_res.flight.nearby_origin_used = o_label
                combo_res.flight.nearby_destination_used = d_label
                for opt in combo_res.options or [combo_res.flight]:
                    opt.nearby_origin_used = o_label
                    opt.nearby_destination_used = d_label
                    found_combo_options.append(opt)
                if len(found_combo_options) >= 3:
                    break
        if found_combo_options:
            break

    if found_combo_options:
        found_combo_options = deduplicate_flight_options(found_combo_options)
        found_combo_options.sort(key=lambda f: (1 if is_seaplane_flight(f) else 0, f.price_usd or 999999.0))
        primary = found_combo_options[0]
        return FlightRouteResponse(
            has_flight=True,
            flight=primary,
            options=found_combo_options,
            additional_suggestions=found_combo_options[1:] if len(found_combo_options) > 1 else [],
            provider=primary.provider or "duffel",
            nearby_origin_used=primary.nearby_origin_used or combo_orig_label,
            nearby_destination_used=primary.nearby_destination_used or combo_dest_label,
            fallback_reason=f"Found alternative route between nearby airports: {combo_orig_label} -> {combo_dest_label}.",
        )

    if should_stop():
        return stopped_at("nearby_both")

    # Step 5: Past 150 km -> No flights available
    logger.info("Search radius exceeded 150km without available flights; returning no flights available")
    log_fallback("nearby_both", "none", route_text(orig_code, dest_code),
                 f"no_offers starts={len(all_starts)} destinations={len(all_dests)}")
    return FlightRouteResponse(
        has_flight=False,
        fallback_reason=f"No flights available within {int(max_radius_km)}km of origin or destination; falling back to geodesic route",
    )
