from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional
from urllib.parse import quote

import httpx

from recommendation_system.schemas import Activity, Day, Recommendation, StopOut

logger = logging.getLogger(__name__)

WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"
WIKIPEDIA_REST_URL = "https://en.wikipedia.org/api/rest_v1/page/summary"
DEFAULT_USER_AGENT = "Waypoint/1.0 (cs307-team10; travel-planner; contact: support@waypoint.travel)"


class WikipediaService:
    """Service for fetching open-access location and attraction photos from Wikipedia / Wikimedia Commons."""

    def __init__(
        self,
        client: Optional[httpx.AsyncClient] = None,
        user_agent: str = DEFAULT_USER_AGENT,
        enabled: bool = False,
    ) -> None:
        self._client = client
        self.user_agent = user_agent
        self.enabled = enabled
        self._cache: dict[str, Optional[str]] = {}

    def is_enabled(self) -> bool:
        """Return True if Wikipedia photo collection is enabled."""
        return self.enabled

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        return httpx.AsyncClient(
            timeout=10.0,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
        )

    async def get_photo_url(
        self,
        query: str,
        location: Optional[tuple[float, float]] = None,
    ) -> Optional[str]:
        """Fetch a thumbnail photo URL from Wikipedia for a given query or coordinate pair."""
        if not self.enabled:
            return None
        cleaned = query.strip()
        if not cleaned:
            return None

        cache_key = f"{cleaned.lower()}|{location[0]:.4f},{location[1]:.4f}" if location else cleaned.lower()
        if cache_key in self._cache:
            return self._cache[cache_key]

        client = await self._get_client()
        should_close = self._client is None

        photo_url: Optional[str] = None
        try:
            # 1. Primary: MediaWiki search with pageimages generator
            photo_url = await self._search_pageimages(client, cleaned)

            # 2. Secondary fallback: Geosearch if coordinates are provided
            if not photo_url and location is not None:
                photo_url = await self._geosearch_pageimages(client, location[0], location[1])

            # 3. Tertiary fallback: REST API summary for exact title matching
            if not photo_url:
                photo_url = await self._rest_summary_image(client, cleaned)

        except Exception as exc:
            logger.warning("Wikipedia photo lookup failed for %r: %s", cleaned, exc)
            photo_url = None
        finally:
            if should_close:
                await client.aclose()

        self._cache[cache_key] = photo_url
        return photo_url

    async def _search_pageimages(self, client: httpx.AsyncClient, query: str) -> Optional[str]:
        """Search Wikipedia articles by keyword and extract thumbnail."""
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": query,
            "gsrlimit": 3,
            "prop": "pageimages",
            "piprop": "thumbnail",
            "pithumbsize": 600,
            "redirects": 1,
        }
        res = await client.get(WIKIPEDIA_API_URL, params=params)
        if res.status_code != 200:
            return None

        data = res.json()
        pages = data.get("query", {}).get("pages", {})
        if not pages:
            return None

        # Sort pages by relevance index if present
        sorted_pages = sorted(pages.values(), key=lambda p: p.get("index", 999))
        for page in sorted_pages:
            thumb = page.get("thumbnail", {}).get("source")
            if thumb:
                return str(thumb)
        return None

    async def _geosearch_pageimages(
        self, client: httpx.AsyncClient, lat: float, lng: float
    ) -> Optional[str]:
        """Find nearby Wikipedia articles by coordinates and return first thumbnail."""
        params = {
            "action": "query",
            "format": "json",
            "generator": "geosearch",
            "ggscoord": f"{lat}|{lng}",
            "ggsradius": 5000,
            "ggslimit": 3,
            "prop": "pageimages",
            "piprop": "thumbnail",
            "pithumbsize": 600,
        }
        res = await client.get(WIKIPEDIA_API_URL, params=params)
        if res.status_code != 200:
            return None

        data = res.json()
        pages = data.get("query", {}).get("pages", {})
        if not pages:
            return None

        for page in pages.values():
            thumb = page.get("thumbnail", {}).get("source")
            if thumb:
                return str(thumb)
        return None

    async def _rest_summary_image(self, client: httpx.AsyncClient, title: str) -> Optional[str]:
        """Try Wikipedia REST summary API for direct title match."""
        formatted_title = quote(title.replace(" ", "_"), safe="")
        url = f"{WIKIPEDIA_REST_URL}/{formatted_title}"
        res = await client.get(url)
        if res.status_code != 200:
            return None

        data = res.json()
        thumb = (data.get("thumbnail") or {}).get("source")
        if thumb:
            return str(thumb)
        orig = (data.get("originalimage") or {}).get("source")
        if orig:
            return str(orig)
        return None

    async def enrich_activities(
        self,
        activities: list[Activity],
        context_city: Optional[str] = None,
    ) -> None:
        """Enrich a list of itinerary activities with Wikipedia photo URLs in-place."""
        if not self.enabled:
            return

        for act in activities:
            if act.image_url:
                continue

            loc = (act.location.lat, act.location.lng) if act.location else None
            # Disambiguate with city context if not already part of activity name
            query = f"{act.name} {context_city}" if context_city and context_city.lower() not in act.name.lower() else act.name
            photo = await self.get_photo_url(query=query, location=loc)
            if not photo and query != act.name:
                photo = await self.get_photo_url(query=act.name, location=loc)

            if photo:
                act.image_url = photo

    async def enrich_days(
        self,
        days: list[Day],
        stops: Optional[list[StopOut]] = None,
    ) -> list[Day]:
        """Enrich an itinerary's days, activities, and stops with Wikipedia photos concurrently."""
        if not self.enabled:
            return days

        tasks: list[asyncio.Future[Any]] = []

        for d in days:
            # 1. Activities in this day
            tasks.append(asyncio.create_task(self.enrich_activities(d.activities, context_city=d.stop_name)))

            # 2. Day-level image (from pillar name or stop name)
            async def _enrich_day(target_day: Day) -> None:
                if not target_day.image_url:
                    q = target_day.pillar_name or target_day.stop_name
                    if q:
                        target_day.image_url = await self.get_photo_url(query=q)

            tasks.append(asyncio.create_task(_enrich_day(d)))

        if stops:
            for s in stops:
                async def _enrich_stop(target_stop: StopOut) -> None:
                    if not target_stop.image_url:
                        loc = (target_stop.location.lat, target_stop.location.lng) if target_stop.location else None
                        target_stop.image_url = await self.get_photo_url(query=target_stop.name or target_stop.query, location=loc)

                tasks.append(asyncio.create_task(_enrich_stop(s)))

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        return days

    async def enrich_recommendations(
        self,
        recommendations: list[Recommendation],
    ) -> list[Recommendation]:
        """Enrich a list of recommendations/swap suggestions with Wikipedia photos."""
        if not self.enabled:
            return recommendations

        tasks = []
        for rec in recommendations:
            async def _enrich_rec(target_rec: Recommendation) -> None:
                if not target_rec.image_url:
                    loc = (target_rec.location.lat, target_rec.location.lng) if target_rec.location else None
                    target_rec.image_url = await self.get_photo_url(query=target_rec.name, location=loc)

            tasks.append(asyncio.create_task(_enrich_rec(rec)))

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        return recommendations
