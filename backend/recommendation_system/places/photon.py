"""Photon (Komoot's open-source OpenStreetMap geocoder): the location picker's autocomplete.

Measured at 0.1-0.6 s per query against 0.3-7 s for Geoapify's autocomplete, and it finds parks from their
name alone ("Yosemite" -> Yosemite National Park), so one query does what took Geoapify two. No key; the
public instance asks for fair use, so the client falls back to Geoapify if Photon is slow or down.

Ids are the OSM element ("osm_R347950" is Barcelona's boundary relation); Geoapify's place details look the
same element up at generation time, so a picked stop resolves to the same place it was picked as.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

import httpx

from app.errors import PlacesUnavailable
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LocationOption

logger = logging.getLogger(__name__)

PHOTON_URL = "https://photon.komoot.io/api/"
OSM_ID = re.compile(r"^osm_([NWR])(\d+)$")


def osm_place_id(osm_type: str, osm_id: Any) -> str:
    return f"osm_{osm_type.upper()}{osm_id}"


def parse_osm_place_id(place_id: str) -> Optional[tuple[str, int]]:
    """'osm_R347950' -> ('r', 347950); None for any other id (a Geoapify place id from older trips)."""
    match = OSM_ID.match(place_id)
    return (match.group(1).lower(), int(match.group(2))) if match else None


class PhotonClient:
    def __init__(self, http: httpx.AsyncClient, config: RecommenderConfig, user_agent: str) -> None:
        self._http = http
        self._config = config
        self._headers = {"User-Agent": user_agent}
        self.request_count = 0

    def _is_area(self, props: dict[str, Any]) -> bool:
        """Cities, regions, countries and parks: OSM `key=value` tags or bare keys in search.photon_area_tags."""
        tag = f"{props.get('osm_key')}={props.get('osm_value')}"
        allowed = self._config.search.photon_area_tags
        return tag in allowed or str(props.get("osm_key")) in allowed

    async def autocomplete(self, text: str) -> list[LocationOption]:
        self.request_count += 1
        try:
            res = await self._http.get(PHOTON_URL, params={"q": text, "limit": 15, "lang": "en"},
                                       headers=self._headers, timeout=self._config.search.autocomplete_timeout_s)
        except httpx.HTTPError as exc:
            logger.warning("Photon request failed: %r", exc)
            raise PlacesUnavailable() from exc
        if res.status_code != 200:
            logger.warning("Photon returned %s: %s", res.status_code, res.text[:200])
            raise PlacesUnavailable()
        options: list[LocationOption] = []
        seen: set[str] = set()
        for feature in res.json().get("features") or []:
            props = feature.get("properties") or {}
            if not props.get("osm_id") or not props.get("osm_type") or not props.get("name"):
                continue
            if not self._is_area(props):
                continue
            place_id = osm_place_id(props["osm_type"], props["osm_id"])
            if place_id in seen:  # one element can match on two tags (a park that's also a boundary)
                continue
            seen.add(place_id)
            name = str(props["name"])
            region = [str(p) for p in (props.get("state"), props.get("country")) if p and str(p) != name]
            options.append(LocationOption(
                place_id=place_id,
                name=name,
                description=", ".join([name, *region]),
                types=[str(props.get("type") or "area"), f"{props.get('osm_key')}.{props.get('osm_value')}"],
            ))
        return options[:8]
