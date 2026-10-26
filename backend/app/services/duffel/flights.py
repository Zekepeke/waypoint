from datetime import date, timedelta
import logging
import re
from typing import Any, Optional, Union

from app.schemas.flights import AirportLocation, FlightRouteResult, FlightSegment
from app.services.duffel.client import DuffelClient, DuffelError, get_duffel_client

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
        return res.flight
    return None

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
