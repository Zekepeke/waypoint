from datetime import date, timedelta
import logging
import re
from typing import Any, Optional, Union

from app.schemas.flights import ESTIMATED_AIRLINE, AirportLocation, FlightRouteResult, FlightSegment
from app.services.duffel.client import DuffelClient, DuffelError, get_duffel_client
from app.services.flights.call_log import log_fallback

logger = logging.getLogger(__name__)

# In-memory city query -> IATA code cache to minimize external queries
_CITY_IATA_CACHE: dict[str, Optional[str]] = {
    "chicago": "CHI",
    "london": "LON",
    "new york": "NYC",
    "paris": "PAR",
    "tokyo": "TYO",
    "rome": "ROM",
    "milan": "MIL",
    "washington": "WAS",
    "san francisco": "SFO",
    "los angeles": "LAX",
    "miami": "MIA",
    "athens": "ATH",
    "berlin": "BER",
    "madrid": "MAD",
    "barcelona": "BCN",
    "toronto": "YTO",
    "vancouver": "YVR",
    "seattle": "SEA",
    "boston": "BOS",
    "denver": "DEN",
    "atlanta": "ATL",
    "orlando": "MCO",
}


def _clean_query(name: str) -> str:
    """Strip country/state suffixes like 'London, UK' -> 'London'."""
    if not name:
        return ""
    parts = name.split(",")
    return parts[0].strip()


def parse_duration_text(iso_duration: str) -> str:
    """Format ISO 8601 duration (e.g. 'PT9H9M' -> '9h 9m')."""
    if not iso_duration:
        return ""
    match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", iso_duration)
    if not match:
        return iso_duration
    hours, minutes = match.groups()
    parts = []
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    return " ".join(parts) or iso_duration


from app.services.flights.airports import (
    _clean_city_query,
    get_stored_city_iata,
    resolve_city_iata as _resolve_iata_store,
)


async def resolve_city_iata(city_name: str, client: Optional[DuffelClient] = None) -> Optional[str]:
    """Resolve a city name to an IATA metro or airport code using local persistent storage and Duffel Places API."""
    duffel = client or get_duffel_client()
    return await _resolve_iata_store(city_name, duffel_client=duffel)


async def get_destination_flight_route(
    departure_city: str,
    destination_city: str,
    departure_date: Optional[Union[date, str]] = None,
    return_date: Optional[Union[date, str]] = None,
    preferred_airline: Optional[str] = None,
    client: Optional[DuffelClient] = None,
) -> Optional[FlightRouteResult]:
    """Retrieve actual flight route data for a destination trip via the 2-tier flight system.

    Tries Ignav (Tier 1) first, then falls back to Duffel (Tier 2).
    Returns None if neither provider finds flights, allowing the frontend to seamlessly use the geodesic fallback.
    """
    duffel = client or get_duffel_client()
    from app.services.flights.service import get_flight_route_2tier

    res = await get_flight_route_2tier(
        departure_city=departure_city,
        destination_city=destination_city,
        departure_date=departure_date,
        return_date=return_date,
        preferred_airline=preferred_airline,
        duffel_client=duffel,
    )
    if res.has_flight and res.flight:
        object.__setattr__(res.flight, "_available_options", res.options)
        object.__setattr__(res.flight, "_additional_suggestions", res.additional_suggestions)
        object.__setattr__(res.flight, "_nearby_origin_used", res.nearby_origin_used)
        object.__setattr__(res.flight, "_nearby_destination_used", res.nearby_destination_used)
        return res.flight
    # The caller decides what "no flight" becomes (a stored has_flight=False, a geodesic line on the map).
    log_fallback("search", "no_flight", f"{departure_city!r}->{destination_city!r}",
                 repr(res.fallback_reason or "unknown"))
    return None


async def get_multi_destination_flight_route(
    departure_city: str,
    destination_cities: list[str],
    departure_date: Optional[Union[date, str]] = None,
    return_date: Optional[Union[date, str]] = None,
    preferred_airline: Optional[str] = None,
    client: Optional[DuffelClient] = None,
) -> Optional[FlightRouteResult]:
    """Retrieve multi-destination flight route data with additional flights between each location.

    Hops:
    - Hop 0: departure_city -> destination_cities[0]
    - Hop 1 to N-1: destination_cities[i] -> destination_cities[i+1] (inter-destination flights)
    - Hop N: destination_cities[-1] -> departure_city (return flight home)
    """
    clean_dests = [c.strip() for c in destination_cities if c and c.strip()]
    if not clean_dests:
        return None
    if len(clean_dests) == 1:
        return await get_destination_flight_route(
            departure_city=departure_city,
            destination_city=clean_dests[0],
            departure_date=departure_date,
            return_date=return_date,
            preferred_airline=preferred_airline,
            client=client,
        )

    from app.services.flights.airports import get_airport_location
    from recommendation_system.geo.distance import haversine_km
    from recommendation_system.domain import LatLng

    today = date.today()
    dep_date: date
    if isinstance(departure_date, str):
        try:
            dep_date = date.fromisoformat(departure_date.split("T")[0])
        except Exception:
            dep_date = today + timedelta(days=30)
    elif isinstance(departure_date, date):
        dep_date = departure_date
    else:
        dep_date = today + timedelta(days=30)
    if dep_date <= today:
        dep_date = today + timedelta(days=30)

    ret_date: date
    if isinstance(return_date, str):
        try:
            ret_date = date.fromisoformat(return_date.split("T")[0])
        except Exception:
            ret_date = dep_date + timedelta(days=7)
    elif isinstance(return_date, date):
        ret_date = return_date
    else:
        ret_date = dep_date + timedelta(days=7)
    if ret_date <= dep_date:
        ret_date = dep_date + timedelta(days=max(len(clean_dests) * 2, 7))

    # City hop chain: Departure -> Dest 0 -> Dest 1 -> ... -> Dest N-1 -> Departure
    hops: list[tuple[str, str]] = []
    hops.append((departure_city, clean_dests[0]))
    for i in range(len(clean_dests) - 1):
        hops.append((clean_dests[i], clean_dests[i + 1]))
    hops.append((clean_dests[-1], departure_city))

    num_hops = len(hops)
    total_days = max(num_hops, (ret_date - dep_date).days)

    segments: list[FlightSegment] = []
    total_price = 0.0
    total_duration_minutes = 0
    # Whether any part of the route is Waypoint's own guess rather than a fare a provider gave: a hop with no flight
    # found, a flight without a price, or a hop between cities with no known airport (left out). Then the whole route
    # is an estimate, and says so (is_live=False, provider="estimate").
    estimated = False
    duffel = client or get_duffel_client()

    for idx, (from_c, to_c) in enumerate(hops):
        hop_date = dep_date + timedelta(days=round(idx * total_days / num_hops)) if idx < num_hops - 1 else ret_date
        step_flight = await get_destination_flight_route(
            departure_city=from_c,
            destination_city=to_c,
            departure_date=hop_date,
            return_date=None,
            preferred_airline=preferred_airline,
            client=client,
        )

        if step_flight and step_flight.origin_airport and step_flight.destination_airport:
            orig_apt = step_flight.origin_airport
            dest_apt = step_flight.destination_airport
            if step_flight.price_usd is None:
                estimated = True
                log_fallback("search", "estimated_price", f"{from_c!r}->{to_c!r}", f"hop_{idx}_no_fare")
            price = step_flight.price_usd or 200.0
            if step_flight.segments:
                for sub_seg in step_flight.segments:
                    segments.append(sub_seg)
            else:
                # A flight found without its segments: its times here are placeholders.
                estimated = True
                segments.append(
                    FlightSegment(
                        origin=orig_apt,
                        destination=dest_apt,
                        airline=step_flight.airline or ESTIMATED_AIRLINE,
                        flight_number=step_flight.flight_number or "",
                        departing_at=hop_date.isoformat() + "T09:30:00Z",
                        arriving_at=hop_date.isoformat() + "T12:00:00Z",
                        duration=step_flight.duration_text or "2h 30m",
                    )
                )
            total_price += price
        else:
            estimated = True
            log_fallback("search", "estimated_hop", f"{from_c!r}->{to_c!r}", f"hop_{idx}_no_flight")
            from_iata = await resolve_city_iata(from_c, duffel)
            to_iata = await resolve_city_iata(to_c, duffel)
            if not from_iata or not to_iata:
                # No airport known at one end: nothing to draw or price (no stand-in airports in another city).
                log_fallback("estimated_hop", "skipped", f"{from_c!r}->{to_c!r}", "unresolved_iata")
                continue
            orig_loc = get_airport_location(from_iata)
            dest_loc = get_airport_location(to_iata)
            dist_km = haversine_km(LatLng(orig_loc.latitude, orig_loc.longitude), LatLng(dest_loc.latitude, dest_loc.longitude))
            dur_mins = max(45, int((dist_km / 800.0) * 60 + 40))
            dur_text = f"{dur_mins // 60}h {dur_mins % 60}m" if dur_mins >= 60 else f"{dur_mins}m"
            price = round(max(85.0, dist_km * 0.12 + 60.0), 2)

            segments.append(
                FlightSegment(
                    origin=orig_loc,
                    destination=dest_loc,
                    airline=ESTIMATED_AIRLINE,
                    flight_number="",
                    departing_at=hop_date.isoformat() + "T10:00:00Z",
                    arriving_at=hop_date.isoformat() + f"T{10 + dur_mins // 60:02d}:{dur_mins % 60:02d}:00Z",
                    duration=dur_text,
                )
            )
            total_price += price
            total_duration_minutes += dur_mins

    if not segments:
        return None

    waypoints: list[dict[str, float]] = []
    for s in segments:
        waypoints.append({"lat": s.origin.latitude, "lng": s.origin.longitude})
    waypoints.append({"lat": segments[-1].destination.latitude, "lng": segments[-1].destination.longitude})

    tot_hours = total_duration_minutes // 60
    tot_mins = total_duration_minutes % 60
    duration_summary = f"{tot_hours}h {tot_mins}m" if tot_hours > 0 else f"{tot_mins}m"

    f_num = " / ".join(s.flight_number for s in segments[:3] if s.flight_number)
    route_id = "_".join([segments[0].origin.iata, *(s.destination.iata for s in segments)])
    result = FlightRouteResult(
        id=(f"EST_{route_id}" if estimated else (f_num.strip().replace(" ", "").upper() or route_id)),
        origin_airport=segments[0].origin,
        destination_airport=segments[-1].destination,
        # An estimate isn't on any airline, the traveler's preferred one included.
        airline=segments[0].airline if estimated else (preferred_airline or segments[0].airline),
        flight_number=f_num,
        price_usd=round(total_price, 2),
        price_formatted=f"${int(total_price):,}",
        duration_text=duration_summary if total_duration_minutes > 0 else segments[0].duration,
        stops=len(segments) - 1,
        segments=segments,
        waypoints=waypoints,
        is_live=not estimated,
        provider="estimate" if estimated else "duffel",
        estimated=estimated,
    )
    return result

    today = date.today()
    dep_date: date
    if isinstance(departure_date, str):
        try:
            dep_date = date.fromisoformat(departure_date.split("T")[0])
        except Exception:
            dep_date = today + timedelta(days=30)
    elif isinstance(departure_date, date):
        dep_date = departure_date
    else:
        dep_date = today + timedelta(days=30)

    # Duffel requires departure_date to not be in the past
    if dep_date <= today:
        dep_date = today + timedelta(days=30)

    ret_date: Optional[date] = None
    if isinstance(return_date, str):
        try:
            parsed = date.fromisoformat(return_date.split("T")[0])
            if parsed > dep_date:
                ret_date = parsed
        except Exception:
            pass
    elif isinstance(return_date, date):
        if return_date > dep_date:
            ret_date = return_date

    slices: list[dict[str, Any]] = [
        {
            "origin": origin_iata,
            "destination": dest_iata,
            "departure_date": dep_date.isoformat(),
        }
    ]
    if ret_date and ret_date > dep_date:
        slices.append(
            {
                "origin": dest_iata,
                "destination": origin_iata,
                "departure_date": ret_date.isoformat(),
            }
        )

    body = {
        "data": {
            "slices": slices,
            "passengers": [{"type": "adult"}],
            "cabin_class": "economy",
        }
    }

    try:
        res = await duffel.post("/air/offer_requests", json=body)
        data = res.get("data", {})
        offers = data.get("offers", [])
        if not offers or not isinstance(offers, list):
            return None

        # Filter by preferred airline if specified
        chosen_offer = None
        if preferred_airline:
            target = preferred_airline.strip().lower()
            matching = [
                o
                for o in offers
                if target in str(o.get("owner", {}).get("name", "")).lower()
                or any(
                    target in str(seg.get("operating_carrier", {}).get("name", "")).lower()
                    for sl in o.get("slices", [])
                    for seg in sl.get("segments", [])
                )
            ]
            if matching:
                chosen_offer = min(matching, key=lambda o: float(o.get("total_amount", 999999)))

        if not chosen_offer:
            chosen_offer = min(offers, key=lambda o: float(o.get("total_amount", 999999)))

        # Parse the outbound slice (the flight route to destination)
        offer_slices = chosen_offer.get("slices", [])
        if not offer_slices:
            return None
        outbound = offer_slices[0]
        segments_raw = outbound.get("segments", [])
        if not segments_raw:
            return None

        segments: list[FlightSegment] = []
        waypoints: list[dict[str, float]] = []

        for idx, seg in enumerate(segments_raw):
            orig_raw = seg.get("origin") or {}
            dest_raw = seg.get("destination") or {}
            orig_lat = float(orig_raw.get("latitude") or 0.0)
            orig_lng = float(orig_raw.get("longitude") or 0.0)
            dest_lat = float(dest_raw.get("latitude") or 0.0)
            dest_lng = float(dest_raw.get("longitude") or 0.0)

            orig_loc = AirportLocation(
                iata=orig_raw.get("iata_code") or "",
                name=orig_raw.get("name") or orig_raw.get("city_name") or departure_city,
                latitude=orig_lat,
                longitude=orig_lng,
                city_name=orig_raw.get("city_name"),
            )
            dest_loc = AirportLocation(
                iata=dest_raw.get("iata_code") or "",
                name=dest_raw.get("name") or dest_raw.get("city_name") or destination_city,
                latitude=dest_lat,
                longitude=dest_lng,
                city_name=dest_raw.get("city_name"),
            )

            carrier = seg.get("operating_carrier") or seg.get("marketing_carrier") or chosen_offer.get("owner") or {}
            flight_num = seg.get("operating_carrier_flight_number") or seg.get("marketing_carrier_flight_number") or ""
            airline_name = carrier.get("name") or (chosen_offer.get("owner") or {}).get("name") or "Airline"
            carrier_code = carrier.get("iata_code") or (chosen_offer.get("owner") or {}).get("iata_code") or ""
            full_flight_num = f"{carrier_code} {flight_num}".strip() if (carrier_code and flight_num and not flight_num.startswith(carrier_code)) else flight_num

            segment = FlightSegment(
                origin=orig_loc,
                destination=dest_loc,
                airline=airline_name,
                airline_code=carrier_code or None,
                flight_number=full_flight_num,
                departing_at=seg.get("departing_at") or "",
                arriving_at=seg.get("arriving_at") or "",
                duration=parse_duration_text(seg.get("duration") or ""),
            )
            segments.append(segment)

            if idx == 0 and orig_lat and orig_lng:
                waypoints.append({"lat": orig_lat, "lng": orig_lng})
            if dest_lat and dest_lng:
                waypoints.append({"lat": dest_lat, "lng": dest_lng})

        if not segments:
            return None

        total_amount = float(chosen_offer.get("total_amount") or 0.0)
        currency = chosen_offer.get("total_currency", "USD")

        first_seg = segments[0]
        last_seg = segments[-1]
        stops_count = max(0, len(segments) - 1)
        duration_text = parse_duration_text(outbound.get("duration") or first_seg.duration)
        if stops_count == 0:
            duration_text = f"{duration_text} · Nonstop".strip()
        else:
            duration_text = f"{duration_text} · {stops_count} stop{'s' if stops_count > 1 else ''}".strip()

        return FlightRouteResult(
            origin_airport=first_seg.origin,
            destination_airport=last_seg.destination,
            airline=first_seg.airline,
            flight_number=first_seg.flight_number,
            price_usd=total_amount if currency == "USD" else None,
            price_formatted=f"{currency} {total_amount:,.2f}",
            duration_text=duration_text,
            stops=stops_count,
            segments=segments,
            waypoints=waypoints,
            is_live=True,
        )

    except DuffelError as exc:
        logger.warning("Duffel flight search failed (%s -> %s): %s", departure_city, destination_city, exc)
        return None
    except Exception as exc:
        logger.warning("Unexpected error during Duffel flight search: %r", exc)
        return None
