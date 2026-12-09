from __future__ import annotations

import asyncio
import logging
from typing import Optional

from app.config import Settings, get_settings
from app.schemas.hotels import HotelSearchResponse
from app.services.hotels.booking_client import BookingComClient
from app.services.hotels.fallback_provider import OsmHotelFallbackProvider
from recommendation_system.places.cache import TTLCache

logger = logging.getLogger(__name__)

# Cache hotel searches for 2 hours (keyed by destination, check_in, check_out, adults)
_HOTEL_CACHE: TTLCache[HotelSearchResponse] = TTLCache(7200.0, 500)
# Searches running now, by the same key: a second ask for one (the planner's own hotel lookup, sent while the trip's
# workspace is still looking) waits for it instead of asking the providers again.
_HOTEL_SEARCHES: dict[str, "asyncio.Task[HotelSearchResponse]"] = {}


class HotelService:
    """Service for searching hotel accommodations with Booking.com API (RapidAPI) and OpenStreetMap benchmark fallback."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        booking_client: Optional[BookingComClient] = None,
        fallback_provider: Optional[OsmHotelFallbackProvider] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.booking_client = booking_client or BookingComClient(
            api_key=self.settings.rapidapi_booking_key,
            host=self.settings.rapidapi_booking_host,
        )
        self.fallback_provider = fallback_provider or OsmHotelFallbackProvider(
            geoapify_key=self.settings.geoapify_api_key,
            mapbox_token=self.settings.mapbox_api_key,
        )

    def is_booking_api_enabled(self) -> bool:
        """Returns True if the Booking.com API toggle is active in settings and key is provided."""
        return bool(self.settings.enable_booking_api and self.booking_client.is_configured())

    async def search_hotels(
        self,
        destination: str,
        check_in_date: Optional[str] = None,
        check_out_date: Optional[str] = None,
        adults: int = 1,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        use_cache: bool = True,
        accommodations: Optional[list[str]] = None,
        excluded_accommodations: Optional[list[str]] = None,
    ) -> HotelSearchResponse:
        """Search hotels.
        
        Attempts Booking.com API if ENABLE_BOOKING_API=true and key is set;
        automatically falls back to OpenStreetMap + benchmark pricing if disabled,
        unconfigured, or on failure.
        """
        dest_clean = destination.strip()
        acc_part = ",".join(sorted(accommodations or []))
        exc_part = ",".join(sorted(excluded_accommodations or []))
        # where it is matters as much as what it is called: two nights "En route" are different places
        where = f"{lat:.2f},{lng:.2f}" if lat is not None and lng is not None else "-"
        cache_key = f"{dest_clean.lower()}:{where}:{check_in_date}:{check_out_date}:{adults}:{acc_part}:{exc_part}"
        if use_cache:
            cached = _HOTEL_CACHE.get(cache_key)
            if cached is not None:
                return cached
            running = _HOTEL_SEARCHES.get(cache_key)
            if running is None:
                running = asyncio.ensure_future(self._search_hotels(
                    dest_clean, check_in_date, check_out_date, adults, lat, lng, accommodations,
                    excluded_accommodations, cache_key))
                _HOTEL_SEARCHES[cache_key] = running
                running.add_done_callback(
                    lambda task: _HOTEL_SEARCHES.pop(cache_key, None) if _HOTEL_SEARCHES.get(cache_key) is task else None)
            # Shielded: one asker giving up (its request cancelled) doesn't stop the search for the others.
            return await asyncio.shield(running)
        return await self._search_hotels(dest_clean, check_in_date, check_out_date, adults, lat, lng,
                                         accommodations, excluded_accommodations, None)

    async def _search_hotels(
        self,
        dest_clean: str,
        check_in_date: Optional[str],
        check_out_date: Optional[str],
        adults: int,
        lat: Optional[float],
        lng: Optional[float],
        accommodations: Optional[list[str]],
        excluded_accommodations: Optional[list[str]],
        cache_key: Optional[str],
    ) -> HotelSearchResponse:
        """The providers' answer (Booking.com, else OpenStreetMap), kept under `cache_key` when it has hotels."""
        resp: Optional[HotelSearchResponse] = None

        # 1. Try Booking.com API if enabled via toggle and configured
        if self.is_booking_api_enabled():
            logger.info("Querying Booking.com API for hotels in %s", dest_clean)
            try:
                resp = await self.booking_client.search_hotels(
                    destination=dest_clean,
                    check_in_date=check_in_date,
                    check_out_date=check_out_date,
                    adults=adults,
                    lat=lat,
                    lng=lng,
                    accommodations=accommodations,
                    excluded_accommodations=excluded_accommodations,
                )
            except Exception as exc:
                logger.warning("Booking.com search failed: %r; falling back to OSM", exc)

        # 2. If disabled, failed, or 0 results, use OpenStreetMap benchmark fallback
        if not resp or not resp.has_hotels or not resp.options:
            reason = (
                "Booking.com API disabled (ENABLE_BOOKING_API=false)"
                if not self.settings.enable_booking_api
                else "Booking.com API unconfigured or unavailable; using OpenStreetMap fallback"
            )
            logger.info("Using OSM lodging fallback for %s: %s", dest_clean, reason)
            resp = await self.fallback_provider.search_hotels(
                destination=dest_clean,
                check_in_date=check_in_date,
                check_out_date=check_out_date,
                adults=adults,
                lat=lat,
                lng=lng,
                accommodations=accommodations,
                excluded_accommodations=excluded_accommodations,
            )
            resp.fallback_reason = reason

        if cache_key is not None and resp and resp.has_hotels:
            _HOTEL_CACHE.put(cache_key, resp)

        return resp
