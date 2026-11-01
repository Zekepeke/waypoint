from __future__ import annotations

import logging
import math
import urllib.parse
from datetime import date
from typing import Any, Optional

import httpx

from app.schemas.hotels import HotelLocation, HotelOption, HotelSearchResponse

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 4.0


def _parse_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    try:
        return date.fromisoformat(val[:10])
    except Exception:
        return None


def _calculate_nights(check_in: Optional[str], check_out: Optional[str]) -> int:
    d_in = _parse_date(check_in)
    d_out = _parse_date(check_out)
    if d_in and d_out and d_out > d_in:
        return (d_out - d_in).days
    return 1


def _classify_tier(price_per_night: float, star_rating: Optional[float]) -> str:
    if star_rating and star_rating >= 4.5 or price_per_night >= 260.0:
        return "luxury"
    if star_rating and star_rating <= 2.5 or price_per_night < 120.0:
        return "budget"
    return "recommended"


def _format_currency(usd: float) -> str:
    return f"${round(usd):,}"


def _matches_preference(property_type: str, preference: str, name: str = "") -> bool:
    norm_pref = preference.lower().replace("&", "and").replace("_", " ").strip()
    pt = property_type.lower()
    nl = name.lower()

    if norm_pref in ("hotel",):
        return pt in ("hotel", "resort", "boutique_inn")
    if norm_pref in ("motel",):
        return pt == "motel" or "motel" in nl
    if norm_pref in ("hostel",):
        return pt == "hostel" or "hostel" in nl
    if norm_pref in ("boutique inn", "boutique", "inn"):
        return pt in ("boutique_inn", "hotel", "bed_and_breakfast") or "boutique" in nl or "inn" in nl
    if norm_pref in ("vacation rental", "apartment", "rental"):
        return pt in ("vacation_rental", "apartment", "chalet")
    if norm_pref in ("camping", "campsite"):
        return pt in ("camping", "glamping")
    if norm_pref in ("glamping",):
        return pt in ("glamping", "camping")
    if norm_pref in ("resort",):
        return pt in ("resort", "hotel") or "resort" in nl
    if norm_pref in ("bed and breakfast", "bed & breakfast", "b&b", "guest house"):
        return pt in ("bed_and_breakfast", "guest_house", "boutique_inn") or "b&b" in nl or "bed" in nl
    return norm_pref in pt or pt in norm_pref


class BookingComClient:
    """RapidAPI Booking.com client for searching real hotel accommodations."""

    def __init__(self, api_key: str, host: str = "booking-com15.p.rapidapi.com") -> None:
        self.api_key = api_key.strip()
        self.host = host.strip() or "booking-com15.p.rapidapi.com"

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def _get(
        self,
        endpoint: str,
        params: dict[str, Any],
        client: Optional[httpx.AsyncClient] = None,
    ) -> Optional[dict[str, Any]]:
        headers = {
            "x-rapidapi-key": self.api_key,
            "x-rapidapi-host": self.host,
        }
        url = f"https://{self.host}/{endpoint.lstrip('/')}"
        should_close = False
        if client is None:
            client = httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
            should_close = True

        try:
            res = await client.get(url, params=params, headers=headers)
            if res.status_code == 200:
                return res.json()
            logger.warning(
                "Booking.com RapidAPI call to %s returned HTTP %s: %s",
                endpoint,
                res.status_code,
                res.text[:200],
            )
            return None
        except Exception as exc:
            logger.warning("Booking.com RapidAPI request failed: %r", exc)
            return None
        finally:
            if should_close:
                await client.aclose()

    async def search_destination_id(
        self,
        query: str,
        client: Optional[httpx.AsyncClient] = None,
    ) -> Optional[tuple[str, str]]:
        """Look up dest_id and search_type for a city name or region.

        Returns (dest_id, search_type) e.g. ("-2601889", "city").
        """
        # Try searchDestination endpoint
        data = await self._get(
            "/api/v1/hotels/searchDestination",
            {"query": query},
            client=client,
        )
        if not data:
            # Fallback to locations endpoint if host supports it (e.g. ApiDojo booking-com.p.rapidapi.com)
            data = await self._get(
                "/v1/hotels/locations",
                {"name": query, "locale": "en-us"},
                client=client,
            )
        if not data:
            data = await self._get(
                "/v1/hotels/search-destination",
                {"query": query},
                client=client,
            )

        if not data:
            return None

        # Parse from response
        items = data.get("data") or data.get("result") or []
        if isinstance(items, list) and items:
            for item in items:
                dest_id = str(item.get("dest_id") or item.get("destId") or "")
                dest_type = str(item.get("search_type") or item.get("dest_type") or "city")
                if dest_id:
                    return dest_id, dest_type

        return None

    def _extract_hotel_option(
        self,
        raw: dict[str, Any],
        nights: int,
        destination: str,
        check_in: Optional[str],
        check_out: Optional[str],
        adults: int,
    ) -> Optional[HotelOption]:
        # Handle various RapidAPI Booking.com shapes
        prop = raw.get("property") or raw
        hotel_id = str(prop.get("id") or raw.get("hotel_id") or prop.get("hotel_id") or "")
        name = prop.get("name") or raw.get("hotel_name") or raw.get("name")
        if not name:
            return None

        # Price parsing
        price_val: Optional[float] = None
        price_breakdown = prop.get("priceBreakdown") or raw.get("composite_price_breakdown") or {}
        if isinstance(price_breakdown, dict):
            gross = price_breakdown.get("grossPrice") or price_breakdown.get("gross_amount") or {}
            if isinstance(gross, dict) and "value" in gross:
                try:
                    price_val = float(gross["value"])
                except (ValueError, TypeError):
                    pass

        if price_val is None:
            raw_price = (
                prop.get("price")
                or raw.get("min_total_price")
                or raw.get("price")
            )
            if isinstance(raw_price, (int, float)):
                price_val = float(raw_price)
            elif isinstance(raw_price, dict) and "lead" in raw_price:
                try:
                    price_val = float(raw_price["lead"].get("amount", 0))
                except (ValueError, TypeError):
                    pass

        if price_val is None or price_val <= 0:
            price_val = 145.0 * nights

        total_price = round(price_val, 2)
        price_per_night = round(total_price / max(1, nights), 2)

        # Star rating & review score
        star_rating: Optional[float] = None
        raw_stars = (
            prop.get("starRating")
            or prop.get("qualityClass")
            or prop.get("propertyClass")
            or raw.get("class")
        )
        if raw_stars is not None:
            try:
                star_rating = float(raw_stars)
            except (ValueError, TypeError):
                pass

        review_score: Optional[float] = None
        raw_score = prop.get("reviewScore") or prop.get("score") or raw.get("review_score")
        if raw_score is not None:
            try:
                review_score = round(float(raw_score), 1)
            except (ValueError, TypeError):
                pass

        review_count: Optional[int] = None
        raw_count = prop.get("reviewCount") or raw.get("review_nr")
        if raw_count is not None:
            try:
                review_count = int(raw_count)
            except (ValueError, TypeError):
                pass

        # Photos
        photo_url: Optional[str] = None
        photo_urls = prop.get("photoUrls") or raw.get("photo_urls") or []
        if photo_urls and isinstance(photo_urls, list):
            photo_url = str(photo_urls[0])
        elif prop.get("mainPhotoUrl") or raw.get("main_photo_url") or raw.get("max_photo_url"):
            photo_url = str(prop.get("mainPhotoUrl") or raw.get("main_photo_url") or raw.get("max_photo_url"))

        # Location
        lat = prop.get("latitude") or raw.get("latitude")
        lng = prop.get("longitude") or raw.get("longitude")
        address = prop.get("address") or raw.get("address")
        location: Optional[HotelLocation] = None
        if lat is not None and lng is not None:
            try:
                location = HotelLocation(
                    latitude=float(lat),
                    longitude=float(lng),
                    address=str(address) if address else None,
                    city=destination,
                )
            except (ValueError, TypeError):
                pass

        # Booking deep link
        encoded_query = urllib.parse.quote_plus(f"{destination} {name}")
        encoded_city = urllib.parse.quote_plus(destination)
        check_in_param = f"&checkin={check_in}" if check_in else ""
        check_out_param = f"&checkout={check_out}" if check_out else ""
        booking_url = (
            f"https://www.booking.com/searchresults.html?ss={encoded_query}"
            f"{check_in_param}{check_out_param}&group_adults={adults}&no_rooms=1"
        )

        tier = _classify_tier(price_per_night, star_rating)

        # Amenities
        amenities: list[str] = []
        raw_amenities = prop.get("amenities") or prop.get("facilities") or raw.get("facilities") or []
        if isinstance(raw_amenities, list):
            for a in raw_amenities[:5]:
                if isinstance(a, str):
                    amenities.append(a)
                elif isinstance(a, dict) and "name" in a:
                    amenities.append(str(a["name"]))

        raw_pt = str(prop.get("propertyType") or raw.get("property_type_name") or raw.get("accommodation_type_name") or "").lower()
        nl = name.lower()
        if "hostel" in raw_pt or "hostel" in nl:
            ptype = "hostel"
        elif "motel" in raw_pt or "motel" in nl:
            ptype = "motel"
        elif "resort" in raw_pt or "resort" in nl:
            ptype = "resort"
        elif any(w in raw_pt or w in nl for w in ["apartment", "villa", "vacation rental", "chalet"]):
            ptype = "vacation_rental"
        elif any(w in raw_pt or w in nl for w in ["b&b", "bed and breakfast", "bed & breakfast", "guest house"]):
            ptype = "bed_and_breakfast"
        elif "boutique" in raw_pt or "boutique" in nl or ("inn" in nl and "motel" not in nl):
            ptype = "boutique_inn"
        elif any(w in raw_pt or w in nl for w in ["camp", "glamp"]):
            ptype = "camping"
        else:
            ptype = "hotel"

        return HotelOption(
            id=hotel_id or f"hotel_{abs(hash(name)) % 1000000}",
            name=name,
            property_type=ptype,
            star_rating=star_rating,
            review_score=review_score,
            review_count=review_count,
            price_per_night_usd=price_per_night,
            total_price_usd=total_price,
            currency="USD",
            price_formatted=_format_currency(price_per_night),
            is_benchmark_price=False,
            photo_url=photo_url,
            booking_url=booking_url,
            tier=tier,
            provider="booking.com",
            amenities=amenities,
            location=location,
        )

    async def search_hotels(
        self,
        destination: str,
        check_in_date: Optional[str] = None,
        check_out_date: Optional[str] = None,
        adults: int = 1,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        client: Optional[httpx.AsyncClient] = None,
        accommodations: Optional[list[str]] = None,
        excluded_accommodations: Optional[list[str]] = None,
    ) -> Optional[HotelSearchResponse]:
        """Search hotels via RapidAPI Booking.com."""
        if not self.is_configured():
            return None

        nights = _calculate_nights(check_in_date, check_out_date)
        arrival = check_in_date or date.today().isoformat()
        departure = check_out_date or date.fromordinal(date.today().toordinal() + nights).isoformat()

        should_close = False
        if client is None:
            client = httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
            should_close = True

        try:
            # 1. Search destination id
            dest_info = await self.search_destination_id(destination, client=client)
            hotels_data: Optional[dict[str, Any]] = None

            if dest_info:
                dest_id, dest_type = dest_info
                params = {
                    "dest_id": dest_id,
                    "search_type": dest_type,
                    "arrival_date": arrival,
                    "departure_date": departure,
                    "adults": str(adults),
                    "room_qty": "1",
                    "page_number": "1",
                    "currency_code": "USD",
                    "units": "metric",
                }
                hotels_data = await self._get("/api/v1/hotels/searchHotels", params, client=client)
                if not hotels_data:
                    # Try ApiDojo booking-com.p.rapidapi.com endpoint format
                    apidojo_params = {
                        "dest_id": dest_id,
                        "dest_type": dest_type,
                        "checkin_date": arrival,
                        "checkout_date": departure,
                        "adults_number": str(adults),
                        "room_number": "1",
                        "filter_by_currency": "USD",
                        "locale": "en-us",
                        "units": "metric",
                        "page_number": "0",
                    }
                    hotels_data = await self._get("/v1/hotels/search", apidojo_params, client=client)

            # If dest_id search failed and coordinates exist, try searchHotelsByCoordinates
            if not hotels_data and lat is not None and lng is not None:
                coord_params = {
                    "latitude": str(lat),
                    "longitude": str(lng),
                    "arrival_date": arrival,
                    "departure_date": departure,
                    "adults": str(adults),
                    "room_qty": "1",
                    "currency_code": "USD",
                }
                hotels_data = await self._get(
                    "/api/v1/hotels/searchHotelsByCoordinates",
                    coord_params,
                    client=client,
                )

            if not hotels_data:
                return None

            raw_hotels = (
                (hotels_data.get("data") or {}).get("hotels")
                or hotels_data.get("data")
                or hotels_data.get("result")
                or []
            )
            if not isinstance(raw_hotels, list) or not raw_hotels:
                return None

            parsed_options: list[HotelOption] = []
            for item in raw_hotels:
                if not isinstance(item, dict):
                    continue
                opt = self._extract_hotel_option(
                    item,
                    nights=nights,
                    destination=destination,
                    check_in=check_in_date,
                    check_out=check_out_date,
                    adults=adults,
                )
                if opt:
                    if excluded_accommodations and any(_matches_preference(opt.property_type, exc, name=opt.name) for exc in excluded_accommodations):
                        continue
                    parsed_options.append(opt)

            if not parsed_options:
                return None

            # Sort options: prioritize accommodation preferences, good review scores and sensible pricing
            if accommodations:
                parsed_options.sort(
                    key=lambda o: (
                        0 if any(_matches_preference(o.property_type, pref, name=o.name) for pref in accommodations) else 1,
                        -(o.review_score or 7.0),
                        o.price_per_night_usd,
                    )
                )
            else:
                parsed_options.sort(
                    key=lambda o: (
                        -(o.review_score or 7.0),
                        o.price_per_night_usd,
                    )
                )

            budget_opts = [o for o in parsed_options if o.tier == "budget"]
            rec_opts = [o for o in parsed_options if o.tier == "recommended"]
            lux_opts = [o for o in parsed_options if o.tier == "luxury"]

            preferred_opts = [
                o for o in parsed_options
                if any(_matches_preference(o.property_type, pref, name=o.name) for pref in (accommodations or []))
            ] if accommodations else []

            if preferred_opts:
                rec_pref = [o for o in preferred_opts if o.tier == "recommended"]
                primary = rec_pref[0] if rec_pref else preferred_opts[0]
            else:
                primary = rec_opts[0] if rec_opts else parsed_options[0]

            return HotelSearchResponse(
                has_hotels=True,
                destination=destination,
                check_in_date=check_in_date,
                check_out_date=check_out_date,
                nights=nights,
                adults=adults,
                hotel=primary,
                options=parsed_options[:15],
                budget_options=budget_opts[:5],
                recommended_options=rec_opts[:5],
                luxury_options=lux_opts[:5],
                provider="booking.com",
                is_fallback=False,
            )
        except Exception as exc:
            logger.warning("Error running Booking.com search: %r", exc)
            return None
        finally:
            if should_close:
                await client.aclose()

