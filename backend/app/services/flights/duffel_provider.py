from __future__ import annotations

from datetime import date, timedelta
import logging
import re
from typing import Any, Optional, Union

from recommendation_system.budget.pricing import to_usd
from app.schemas.flights import AirportLocation, FlightRouteResult, FlightSegment
from app.services.duffel.client import DuffelClient, get_duffel_client
from app.services.flights.airports import get_airport_location
from app.services.flights.call_log import log_call, route_text

logger = logging.getLogger(__name__)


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


def is_seaplane_flight(flight: FlightRouteResult) -> bool:
    """Return True if flight departs from or arrives at a seaplane base, water airport, or seaplane carrier."""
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


def _parse_slice(
    offer: dict[str, Any], slice_: dict[str, Any], departure_city: str, destination_city: str,
) -> tuple[list[FlightSegment], list[dict[str, float]]]:
    """One slice of an offer (the way there, or the way back) as its segments, and the waypoints drawn for it."""
    segments: list[FlightSegment] = []
    waypoints: list[dict[str, float]] = []
    segments_raw = slice_.get("segments", [])
    for idx, seg in enumerate(segments_raw):
        orig_raw = seg.get("origin") or {}
        dest_raw = seg.get("destination") or {}
        orig_iata = orig_raw.get("iata_code") or ""
        dest_iata = dest_raw.get("iata_code") or ""

        # Prefer stored airport location coordinates if missing
        cached_orig = get_airport_location(orig_iata, fallback_city=departure_city)
        cached_dest = get_airport_location(dest_iata, fallback_city=destination_city)

        orig_lat = float(orig_raw.get("latitude") or cached_orig.latitude or 0.0)
        orig_lng = float(orig_raw.get("longitude") or cached_orig.longitude or 0.0)
        dest_lat = float(dest_raw.get("latitude") or cached_dest.latitude or 0.0)
        dest_lng = float(dest_raw.get("longitude") or cached_dest.longitude or 0.0)

        orig_loc = AirportLocation(
            iata=orig_iata,
            name=orig_raw.get("name") or orig_raw.get("city_name") or cached_orig.name,
            latitude=orig_lat,
            longitude=orig_lng,
            city_name=orig_raw.get("city_name") or cached_orig.city_name,
        )
        dest_loc = AirportLocation(
            iata=dest_iata,
            name=dest_raw.get("name") or dest_raw.get("city_name") or cached_dest.name,
            latitude=dest_lat,
            longitude=dest_lng,
            city_name=dest_raw.get("city_name") or cached_dest.city_name,
        )

        carrier = seg.get("operating_carrier") or seg.get("marketing_carrier") or offer.get("owner") or {}
        flight_num = seg.get("operating_carrier_flight_number") or seg.get("marketing_carrier_flight_number") or ""
        airline_name = carrier.get("name") or (offer.get("owner") or {}).get("name") or "Airline"
        carrier_code = carrier.get("iata_code") or (offer.get("owner") or {}).get("iata_code") or ""
        full_flight_num = (
            f"{carrier_code} {flight_num}".strip()
            if (carrier_code and flight_num and not flight_num.startswith(carrier_code))
            else flight_num
        )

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

    return segments, waypoints


def parse_duffel_offers(
    offers: list[dict[str, Any]],
    departure_city: str,
    destination_city: str,
    preferred_airline: Optional[str] = None,
) -> list[FlightRouteResult]:
    """Parse Duffel offers into structured FlightRouteResult options."""
    if not offers:
        return []

    results: list[FlightRouteResult] = []

    for offer in offers:
        try:
            offer_slices = offer.get("slices", [])
            if not offer_slices:
                continue
            outbound = offer_slices[0]
            if not outbound.get("segments"):
                continue

            segments, waypoints = _parse_slice(offer, outbound, departure_city, destination_city)
            # The way home, when it was searched as a round trip: its times, for the trip's last day.
            return_segments = (_parse_slice(offer, offer_slices[1], destination_city, departure_city)[0]
                               if len(offer_slices) > 1 else [])
            if not segments:
                continue

            total_amount = float(offer.get("total_amount") or 0.0)
            currency = offer.get("total_currency", "USD")

            first_seg = segments[0]
            last_seg = segments[-1]
            stops_count = max(0, len(segments) - 1)
            duration_text = parse_duration_text(outbound.get("duration") or first_seg.duration)
            if stops_count == 0:
                duration_text = f"{duration_text} · Nonstop".strip()
            else:
                duration_text = f"{duration_text} · {stops_count} stop{'s' if stops_count > 1 else ''}".strip()

            primary_airline = first_seg.airline
            dep_date_str = first_seg.departing_at.split("T")[0] if first_seg.departing_at else ""
            q_str = f"Flights to {last_seg.destination.iata} from {first_seg.origin.iata}" + (f" on {dep_date_str}" if dep_date_str else "")
            booking_url = f"https://www.google.com/travel/flights?q={q_str.replace(' ', '%20')}"

            results.append(
                FlightRouteResult(
                    id=offer.get("id") or first_seg.flight_number.strip().replace(" ", "").upper(),
                    origin_airport=first_seg.origin,
                    destination_airport=last_seg.destination,
                    airline=primary_airline,
                    flight_number=first_seg.flight_number,
                    # Fares in another currency are converted, not taken for dollars (None if it's not known).
                    price_usd=to_usd(total_amount, currency) if total_amount > 0 else None,
                    price_formatted=f"${total_amount:,.0f}" if currency == "USD" else f"{currency} {total_amount:,.0f}",
                    duration_text=duration_text,
                    stops=stops_count,
                    segments=segments,
                    return_segments=return_segments,
                    waypoints=waypoints,
                    booking_url=booking_url,
                    is_live=True,
                    provider="duffel",
                )
            )
        except Exception as exc:
            logger.warning("Failed parsing Duffel offer option: %r", exc)
            continue

    if not results:
        return []

    unique_results: list[FlightRouteResult] = []
    seen_ids: set[str] = set()
    for r in results:
        flight_id = r.id
        if not flight_id:
            orig = getattr(getattr(r, "origin_airport", None), "iata", "") or ""
            dest = getattr(getattr(r, "destination_airport", None), "iata", "") or ""
            fn = (r.flight_number or "").strip().replace(" ", "").upper()
            flight_id = f"{orig}_{dest}_{fn}" if orig and dest and fn else fn
        flight_id = flight_id.strip().upper() if flight_id else ""
        if flight_id and flight_id in seen_ids:
            continue
        if flight_id:
            seen_ids.add(flight_id)
        unique_results.append(r)
    results = unique_results

    if preferred_airline:
        target = preferred_airline.strip().lower()
        results.sort(
            key=lambda r: (
                1 if is_seaplane_flight(r) else 0,
                0 if target in r.airline.lower() else 1,
                r.price_usd or 999999.0,
            )
        )
    else:
        results.sort(
            key=lambda r: (
                1 if is_seaplane_flight(r) else 0,
                r.price_usd or 999999.0,
            )
        )

    return results


async def search_duffel_flights(
    origin_iata: str,
    dest_iata: str,
    departure_date: Optional[Union[date, str]] = None,
    return_date: Optional[Union[date, str]] = None,
    departure_city: str = "",
    destination_city: str = "",
    preferred_airline: Optional[str] = None,
    client: Optional[DuffelClient] = None,
) -> list[FlightRouteResult]:
    """Execute flight search against Duffel Air API."""
    duffel = client or get_duffel_client()
    if not duffel.is_configured:
        return []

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
            "max_connections": 2,
        }
    }

    route = route_text(origin_iata, dest_iata)
    dates = dep_date.isoformat() + (f"..{ret_date.isoformat()}" if ret_date else "")
    op = "round_trip" if len(slices) > 1 else "one_way"
    try:
        try:
            status, res = await duffel.request_with_status("POST", "/air/offer_requests", json=body)
        except Exception as exc:
            log_call("duffel", op, route, getattr(exc, "status_code", None), 0, dates=dates, error=exc)
            raise
        data = res.get("data", {})
        offers = data.get("offers", [])
        log_call("duffel", op, route, status, len(offers) if isinstance(offers, list) else 0, dates=dates)
        if not isinstance(offers, list):
            return []
        return parse_duffel_offers(offers, departure_city, destination_city, preferred_airline=preferred_airline)
    except Exception as exc:
        logger.warning("Duffel flight search failed: %r", exc)
        return []

