from __future__ import annotations

from datetime import date
import logging
import os
from typing import Optional, Union

from app.schemas.flights import FlightRouteResponse, FlightRouteResult
from app.services.duffel.client import DuffelClient, get_duffel_client
from app.services.flights.airports import resolve_city_iata
from app.services.flights.duffel_provider import is_seaplane_flight, search_duffel_flights
from app.services.flights.ignav import IgnavClient, get_ignav_client
from app.services.flights.nearby_search import search_flight_with_nearby_expansion

logger = logging.getLogger(__name__)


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


# What a search keeps: a busy route (Washington's three airports to London's five) can return hundreds of offers, and
# every one kept is stored with the trip, whose Firestore document holds at most 1 MiB. The cheapest MAX_CHEAPEST, and
# then the cheapest of each other airline up to MAX_OPTIONS, so a swap or a preferred airline still has its choice.
MAX_CHEAPEST = 25
MAX_OPTIONS = 40


def keep_best_options(options: list[FlightRouteResult]) -> list[FlightRouteResult]:
    """The options worth keeping, in the order given (best first): the first MAX_CHEAPEST, then the first of each
    airline not among them, up to MAX_OPTIONS."""
    kept = options[:MAX_CHEAPEST]
    airlines = {(o.airline or "").strip().lower() for o in kept}
    for option in options[MAX_CHEAPEST:]:
        if len(kept) >= MAX_OPTIONS:
            break
        airline = (option.airline or "").strip().lower()
        if airline not in airlines:
            kept.append(option)
            airlines.add(airline)
    return kept


async def _search_single_pair(
    departure_city: str,
    destination_city: str,
    departure_date: Optional[Union[date, str]] = None,
    return_date: Optional[Union[date, str]] = None,
    preferred_airline: Optional[str] = None,
    origin_iata: Optional[str] = None,
    dest_iata: Optional[str] = None,
    ignav: Optional[IgnavClient] = None,
    duffel: Optional[DuffelClient] = None,
) -> FlightRouteResponse:
    """Execute direct flight search for a single city pair using the 2-tier flight system."""
    duffel_c = duffel or get_duffel_client()
    ignav_c = ignav or get_ignav_client()

    # Step 1: Resolve city IATA codes (from persistent local cache / file first if not passed)
    if not origin_iata:
        origin_iata = await resolve_city_iata(departure_city, duffel_c)
    if not dest_iata:
        dest_iata = await resolve_city_iata(destination_city, duffel_c)

    if not origin_iata or not dest_iata or origin_iata == dest_iata:
        return FlightRouteResponse(
            has_flight=False,
            fallback_reason=f"Could not resolve airport IATA codes for {departure_city!r} -> {destination_city!r}",
        )

    # Format dates
    dep_str = departure_date.isoformat() if isinstance(departure_date, date) else str(departure_date or "")
    ret_str = return_date.isoformat() if isinstance(return_date, date) else str(return_date or "")

    if "T" in dep_str:
        dep_str = dep_str.split("T")[0]
    if "T" in ret_str:
        ret_str = ret_str.split("T")[0]

    # --- Tier 1: Try Ignav API ---
    if ignav_c.is_configured:
        try:
            logger.info("Tier 1: Searching flights via Ignav for %s -> %s", origin_iata, dest_iata)
            ignav_options: list[FlightRouteResult] = []
            if ret_str and ret_str > dep_str:
                ignav_options = await ignav_c.search_round_trip(
                    origin=origin_iata,
                    destination=dest_iata,
                    departure_date=dep_str,
                    return_date=ret_str,
                    preferred_airline=preferred_airline,
                )
            elif dep_str:
                ignav_options = await ignav_c.search_one_way(
                    origin=origin_iata,
                    destination=dest_iata,
                    departure_date=dep_str,
                    preferred_airline=preferred_airline,
                )

            if ignav_options:
                ignav_options = deduplicate_flight_options(ignav_options)
                logger.info("Tier 1 (Ignav) returned %d flight options", len(ignav_options))
                # Ensure public land airport flights are prioritized and seaplanes are not default
                ignav_options.sort(key=lambda f: (1 if is_seaplane_flight(f) else 0, f.price_usd or 999999.0))
                ignav_options = keep_best_options(ignav_options)
                default_flight = ignav_options[0]
                return FlightRouteResponse(
                    has_flight=True,
                    flight=default_flight,
                    options=ignav_options,
                    additional_suggestions=ignav_options[1:] if len(ignav_options) > 1 else [],
                    provider="ignav",
                )
            logger.info("Tier 1 (Ignav) returned 0 flights; proceeding to Tier 2 fallback")
        except Exception as exc:
            logger.warning("Tier 1 (Ignav) flight search failed or rate-limited: %r; falling back to Tier 2 (Duffel)", exc)

    # --- Tier 2: Try Duffel API ---
    if duffel_c.is_configured:
        try:
            logger.info("Tier 2: Searching flights via Duffel for %s -> %s", origin_iata, dest_iata)
            duffel_options = await search_duffel_flights(
                origin_iata=origin_iata,
                dest_iata=dest_iata,
                departure_date=departure_date,
                return_date=return_date,
                departure_city=departure_city,
                destination_city=destination_city,
                preferred_airline=preferred_airline,
                client=duffel_c,
            )
            if duffel_options:
                duffel_options = deduplicate_flight_options(duffel_options)
                logger.info("Tier 2 (Duffel) returned %d flight options", len(duffel_options))
                # Ensure public land airport flights are prioritized and seaplanes are not default
                duffel_options.sort(key=lambda f: (1 if is_seaplane_flight(f) else 0, f.price_usd or 999999.0))
                duffel_options = keep_best_options(duffel_options)
                default_flight = duffel_options[0]
                return FlightRouteResponse(
                    has_flight=True,
                    flight=default_flight,
                    options=duffel_options,
                    additional_suggestions=duffel_options[1:] if len(duffel_options) > 1 else [],
                    provider="duffel",
                )
            logger.info("Tier 2 (Duffel) returned 0 flights")
        except Exception as exc:
            logger.warning("Tier 2 (Duffel) flight search failed: %r", exc)

    elif not duffel_c.is_configured:
        logger.warning("Tier 2 (Duffel) skipped: DUFFEL_API_TOKEN is not set")

    # --- Tier 3: No live flights found on either provider ---
    return FlightRouteResponse(
        has_flight=False,
        fallback_reason="No live flights found on Ignav or Duffel",
    )


async def get_flight_route_2tier(
    departure_city: str,
    destination_city: str,
    departure_date: Optional[Union[date, str]] = None,
    return_date: Optional[Union[date, str]] = None,
    preferred_airline: Optional[str] = None,
    ignav_client: Optional[IgnavClient] = None,
    duffel_client: Optional[DuffelClient] = None,
    geoapify_key: Optional[str] = None,
    expand_nearby: bool = True,
) -> FlightRouteResponse:
    """Retrieve live flight route options using the 2-tier flight system with nearby airport expansion:
    1. Direct flight search between start and end destination (Ignav Tier 1, Duffel Tier 2).
    2. If flight is unavailable, searches for nearby cities on the start first to end,
       expanding search radius up to 150 km using open source mapping APIs.
    3. Then expands the end destination search for flights as well up to 150 km.
    4. Past 150 km, returns no flights available.
    """
    duffel = duffel_client or get_duffel_client()
    ignav = ignav_client or get_ignav_client()
    geo_key = geoapify_key or os.getenv("GEOAPIF_API_KEY") or os.getenv("GEOAPIFY_API_KEY")

    async def _pair_runner(
        departure_city: str,
        destination_city: str,
        departure_date: Optional[Union[date, str]] = None,
        return_date: Optional[Union[date, str]] = None,
        preferred_airline: Optional[str] = None,
        origin_iata: Optional[str] = None,
        dest_iata: Optional[str] = None,
        **kwargs: Any,
    ) -> FlightRouteResponse:
        return await _search_single_pair(
            departure_city=departure_city,
            destination_city=destination_city,
            departure_date=departure_date,
            return_date=return_date,
            preferred_airline=preferred_airline,
            origin_iata=origin_iata,
            dest_iata=dest_iata,
            ignav=ignav,
            duffel=duffel,
        )

    if not expand_nearby:
        return await _pair_runner(
            departure_city=departure_city,
            destination_city=destination_city,
            departure_date=departure_date,
            return_date=return_date,
            preferred_airline=preferred_airline,
        )

    return await search_flight_with_nearby_expansion(
        departure_city=departure_city,
        destination_city=destination_city,
        departure_date=departure_date,
        return_date=return_date,
        preferred_airline=preferred_airline,
        search_single_pair_fn=_pair_runner,
        geoapify_key=geo_key,
    )
