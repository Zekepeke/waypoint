from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

import httpx

from recommendation_system.budget.pricing import to_usd
from app.config import get_settings
from app.schemas.flights import AirportLocation, FlightRouteResult, FlightSegment
from app.services.flights.airports import get_airport_location
from app.services.flights.call_log import log_call, route_text

logger = logging.getLogger(__name__)

DEFAULT_IGNAV_BASE_URL = "https://ignav.com/api"
DEFAULT_TIMEOUT_S = 12.0


class IgnavError(Exception):
    """Raised when an Ignav API call fails. `host` is the host called (never the key), for the call's log line."""

    def __init__(self, message: str, status_code: Optional[int] = None, host: Optional[str] = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.host = host


class IgnavClient:
    """Async client for the Ignav Flight Prices & Booking Links REST API (https://ignav.com/docs)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = DEFAULT_IGNAV_BASE_URL,
        http_client: Optional[httpx.AsyncClient] = None,
        timeout: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.api_key = api_key if api_key is not None else get_settings().ignav_api_key
        self.base_url = base_url.rstrip("/")
        self._http_client = http_client
        self._timeout = timeout

    @property
    def is_configured(self) -> bool:
        """True if an Ignav API key is configured."""
        return bool(self.api_key and self.api_key.strip())

    def _headers(self) -> dict[str, str]:
        return {
            "X-Api-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _request(self, method: str, path: str, json_body: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return (await self._request_with_status(method, path, json_body))[1]

    async def _request_with_status(
        self, method: str, path: str, json_body: Optional[dict[str, Any]] = None,
    ) -> tuple[int, dict[str, Any]]:
        """The call's HTTP status and its JSON body; raises IgnavError (with the status, when there was one)."""
        if not self.is_configured:
            raise IgnavError("Ignav API key is not configured.", status_code=401)

        url = f"{self.base_url}{path}"
        host = urlsplit(url).hostname
        headers = self._headers()

        async def _do(client: httpx.AsyncClient) -> httpx.Response:
            return await client.request(method, url, json=json_body, headers=headers, timeout=self._timeout)

        try:
            if self._http_client is not None:
                res = await _do(self._http_client)
            else:
                async with httpx.AsyncClient() as client:
                    res = await _do(client)

            if res.status_code in (401, 403):
                raise IgnavError("Ignav API authentication failed. Verify your X-Api-Key.",
                                 status_code=res.status_code, host=host)
            if res.status_code == 429:
                raise IgnavError("Ignav API rate limit exceeded.", status_code=429, host=host)
            if res.status_code >= 400:
                raise IgnavError(f"Ignav API returned HTTP {res.status_code}: {res.text}",
                                 status_code=res.status_code, host=host)

            return res.status_code, res.json()
        except httpx.RequestError as exc:
            # httpx's network errors often have no message of their own (a ReadTimeout, a ConnectError): name the type.
            detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            raise IgnavError(f"Ignav network request failed: {detail}", host=host) from exc

    async def search_round_trip(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: str,
        cabin_class: str = "economy",
        preferred_airline: Optional[str] = None,
    ) -> list[FlightRouteResult]:
        """Search round-trip flight fares on Ignav."""
        body: dict[str, Any] = {
            "origin": origin.upper(),
            "destination": destination.upper(),
            "departure_date": departure_date,
            "return_date": return_date,
            "cabin_class": cabin_class,
        }
        return await self._search("round_trip", "/fares/round-trip", body, origin, destination, preferred_airline,
                                  dates=f"{departure_date}..{return_date}")

    async def search_one_way(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        cabin_class: str = "economy",
        preferred_airline: Optional[str] = None,
    ) -> list[FlightRouteResult]:
        """Search one-way flight fares on Ignav."""
        body: dict[str, Any] = {
            "origin": origin.upper(),
            "destination": destination.upper(),
            "departure_date": departure_date,
            "cabin_class": cabin_class,
        }
        return await self._search("one_way", "/fares/one-way", body, origin, destination, preferred_airline,
                                  dates=departure_date)

    async def _search(
        self,
        op: str,
        path: str,
        body: dict[str, Any],
        origin: str,
        destination: str,
        preferred_airline: Optional[str],
        *,
        dates: str,
    ) -> list[FlightRouteResult]:
        """One fare search, logged with its status and how many itineraries Ignav answered with."""
        route = route_text(origin.upper(), destination.upper())
        try:
            status, res = await self._request_with_status("POST", path, json_body=body)
        except Exception as exc:
            log_call("ignav", op, route, getattr(exc, "status_code", None), 0, dates=dates, error=exc)
            raise
        itineraries = list(res.get("itineraries") or [])
        log_call("ignav", op, route, status, len(itineraries), dates=dates)
        return parse_ignav_itineraries(itineraries, origin, destination, preferred_airline=preferred_airline)

    async def booking_links(
        self, *, ignav_id: Optional[str] = None, manual: Optional[ManualBookingLookup] = None,
    ) -> list[IgnavBookingOption]:
        """The ways to book one itinerary (POST /fares/booking-links): by the ignav_id of a fare search on this
        account, or by a flight's own details (`manual`). Exactly one of the two; Ignav refuses a request that mixes
        them. Raises IgnavError when the call fails, including 404 when Ignav has no usable link (not billed)."""
        if ignav_id is not None and manual is None:
            body: dict[str, Any] = {"ignav_id": ignav_id}
            op, route = "booking_link_id", ignav_id
        elif manual is not None and ignav_id is None:
            body = manual.body()
            op, route = "booking_link_manual", route_text(manual.origin, manual.destination)
        else:
            raise ValueError("Pass either ignav_id or manual, not both.")
        try:
            status, res = await self._request_with_status("POST", "/fares/booking-links", json_body=body)
        except Exception as exc:
            log_call("ignav", op, route, getattr(exc, "status_code", None), 0, error=exc)
            raise
        options = parse_booking_options(res)
        log_call("ignav", op, route, status, sum(len(o.links) for o in options))
        return options


@dataclass(frozen=True)
class ManualBookingLookup:
    """A flight described by its own details, for a booking-links lookup without an ignav_id: concrete airports
    (not metro codes), one carrier and flight number per direction, and the inbound flight only on a round trip."""

    origin: str
    destination: str
    departure_date: str  # YYYY-MM-DD
    outbound_carrier_code: str
    outbound_flight_number: str
    return_date: Optional[str] = None
    inbound_carrier_code: Optional[str] = None
    inbound_flight_number: Optional[str] = None
    adults: int = 1
    market: str = "US"

    def body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "origin": self.origin.upper(),
            "destination": self.destination.upper(),
            "departure_date": self.departure_date,
            "outbound_carrier_code": self.outbound_carrier_code.upper(),
            "outbound_flight_number": self.outbound_flight_number,
            "adults": self.adults,
            "market": self.market,
        }
        if self.return_date and self.inbound_carrier_code and self.inbound_flight_number:
            body["return_date"] = self.return_date
            body["inbound_carrier_code"] = self.inbound_carrier_code.upper()
            body["inbound_flight_number"] = self.inbound_flight_number
        return body


@dataclass(frozen=True)
class IgnavBookingLink:
    url: str  # always with a scheme (Ignav may answer "aa.com/booking/...")
    provider_name: str
    provider_type: Optional[str] = None  # "airline" or "third_party"
    specificity: Optional[str] = None  # "exact_flight" or "search_results"


@dataclass(frozen=True)
class IgnavBookingOption:
    """One booking that covers `legs` ("outbound", "inbound"); its links are alternatives to each other."""

    legs: tuple[str, ...]
    links: tuple[IgnavBookingLink, ...]


def parse_booking_options(res: dict[str, Any]) -> list[IgnavBookingOption]:
    """booking_options[].links[] from a booking-links answer, in Ignav's order. Links without a URL are left out, and
    options left without a link."""
    options: list[IgnavBookingOption] = []
    for raw in res.get("booking_options") or []:
        if not isinstance(raw, dict):
            continue
        links: list[IgnavBookingLink] = []
        for link in raw.get("links") or []:
            if not isinstance(link, dict):
                continue
            url = str(link.get("url") or "").strip()
            if not url:
                continue
            if not url.lower().startswith(("http://", "https://")):
                url = "https://" + url.lstrip("/")
            links.append(IgnavBookingLink(
                url=url,
                provider_name=str(link.get("provider_name") or "").strip(),
                provider_type=link.get("provider_type") or None,
                specificity=link.get("specificity") or None,
            ))
        if links:
            legs = tuple(str(leg) for leg in raw.get("legs") or [] if leg is not None)
            options.append(IgnavBookingOption(legs=legs or ("outbound",), links=tuple(links)))
    return options


def parse_ignav_itineraries(
    itineraries: list[dict[str, Any]],
    origin_iata: str,
    destination_iata: str,
    preferred_airline: Optional[str] = None,
) -> list[FlightRouteResult]:
    """Parse raw Ignav itineraries JSON into a list of structured FlightRouteResult options."""
    if not itineraries:
        return []

    results: list[FlightRouteResult] = []

    for item in itineraries:
        try:
            price_info = item.get("price") or {}
            price_val = float(price_info.get("amount") or 0.0)
            price_currency = str(price_info.get("currency") or "USD")
            formatted_price = f"${price_val:,.0f}" if price_currency == "USD" else f"{price_currency} {price_val:,.0f}"

            outbound = item.get("outbound") or {}
            carrier_name = str(outbound.get("carrier") or "Airline")
            total_duration_mins = int(outbound.get("duration_minutes") or 0)
            duration_text = (
                f"{total_duration_mins // 60}h {total_duration_mins % 60}m"
                if total_duration_mins > 0
                else "Direct"
            )

            raw_segments = list(outbound.get("segments") or [])
            parsed_segments: list[FlightSegment] = []
            waypoints: list[dict[str, float]] = []

            for seg in raw_segments:
                orig_code = str(seg.get("departure_airport") or origin_iata).upper()
                dest_code = str(seg.get("arrival_airport") or destination_iata).upper()

                orig_loc = get_airport_location(orig_code)
                dest_loc = get_airport_location(dest_code)

                # Collect coordinates along segments
                if orig_loc.latitude != 0.0 or orig_loc.longitude != 0.0:
                    waypoints.append({"lat": orig_loc.latitude, "lng": orig_loc.longitude})
                if dest_loc.latitude != 0.0 or dest_loc.longitude != 0.0:
                    waypoints.append({"lat": dest_loc.latitude, "lng": dest_loc.longitude})

                carrier_code = str(seg.get("marketing_carrier_code") or "").upper()
                flight_num = str(seg.get("flight_number") or "").strip()
                full_flight_num = (
                    f"{carrier_code} {flight_num}".strip()
                    if carrier_code and flight_num and not flight_num.startswith(carrier_code)
                    else (flight_num or carrier_code or "Flight")
                )

                seg_duration = int(seg.get("duration_minutes") or 0)
                seg_duration_text = (
                    f"{seg_duration // 60}h {seg_duration % 60}m"
                    if seg_duration > 0
                    else duration_text
                )

                parsed_segments.append(
                    FlightSegment(
                        origin=orig_loc,
                        destination=dest_loc,
                        airline=str(seg.get("operating_carrier_name") or carrier_name),
                        airline_code=carrier_code or None,
                        flight_number=full_flight_num,
                        departing_at=str(seg.get("departure_time_local") or ""),
                        arriving_at=str(seg.get("arrival_time_local") or ""),
                        duration=seg_duration_text,
                    )
                )

            # Overall origin and destination
            first_origin = parsed_segments[0].origin if parsed_segments else get_airport_location(origin_iata)
            final_destination = parsed_segments[-1].destination if parsed_segments else get_airport_location(destination_iata)
            overall_flight_num = parsed_segments[0].flight_number if parsed_segments else "Flight"

            # Clean ordered waypoints
            clean_waypoints: list[dict[str, float]] = []
            if first_origin.latitude != 0.0 or first_origin.longitude != 0.0:
                clean_waypoints.append({"lat": first_origin.latitude, "lng": first_origin.longitude})
            for s in parsed_segments[:-1]:
                if (s.destination.latitude != 0.0 or s.destination.longitude != 0.0) and (
                    not clean_waypoints or clean_waypoints[-1]["lat"] != s.destination.latitude or clean_waypoints[-1]["lng"] != s.destination.longitude
                ):
                    clean_waypoints.append({"lat": s.destination.latitude, "lng": s.destination.longitude})
            if final_destination.latitude != 0.0 or final_destination.longitude != 0.0:
                if not clean_waypoints or clean_waypoints[-1]["lat"] != final_destination.latitude or clean_waypoints[-1]["lng"] != final_destination.longitude:
                    clean_waypoints.append({"lat": final_destination.latitude, "lng": final_destination.longitude})

            ignav_id = item.get("ignav_id") or ""
            stops_count = max(0, len(parsed_segments) - 1)

            results.append(
                FlightRouteResult(
                    id=ignav_id or overall_flight_num.strip().replace(" ", "").upper(),
                    origin_airport=first_origin,
                    destination_airport=final_destination,
                    airline=carrier_name,
                    flight_number=overall_flight_num,
                    # Fares in another currency are converted, not taken for dollars (None if it's not known).
                    price_usd=to_usd(price_val, price_currency) if price_val > 0 else None,
                    price_formatted=formatted_price if price_val > 0 else None,
                    duration_text=duration_text,
                    stops=stops_count,
                    segments=parsed_segments,
                    waypoints=clean_waypoints if len(clean_waypoints) >= 2 else waypoints,
                    # No URL: Ignav has no page per itinerary. Book asks POST /trips/{id}/flights/{id}/booking-link.
                    booking_url=None,
                    is_live=True,
                    provider="ignav",
                )
            )
        except Exception as exc:
            logger.warning("Failed parsing Ignav itinerary option: %r", exc)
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

    # Sort: Preferred airline first (if matching), then by price ascending
    if preferred_airline:
        target = preferred_airline.strip().lower()
        results.sort(
            key=lambda r: (
                0 if target in r.airline.lower() else 1,
                r.price_usd or 999999.0,
            )
        )
    else:
        results.sort(key=lambda r: r.price_usd or 999999.0)

    return results


def get_ignav_client() -> IgnavClient:
    """Dependency helper to create a default IgnavClient."""
    return IgnavClient()

