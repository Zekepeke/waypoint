"""Photon (Komoot's open-source OpenStreetMap geocoder): the location picker's autocomplete.

Measured at 0.1-0.6 s per query against 0.3-7 s for Geoapify's autocomplete, and it finds parks from their
name alone ("Yosemite" -> Yosemite National Park), so one query does what took Geoapify two. No key; the
public instance asks for fair use, so the client falls back to Geoapify if Photon is slow or down.

Ids are the OSM element ("osm_R347950" is Barcelona's boundary relation); Geoapify's place details look the
same element up at generation time, so a picked stop resolves to the same place it was picked as.
"""

from __future__ import annotations

import logging
import time
import re
from typing import Any, Optional

import httpx

from app.errors import PlacesUnavailable
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, LocationOption, Place

logger = logging.getLogger(__name__)

PHOTON_URL = "https://photon.komoot.io/api/"
OSM_ID = re.compile(r"^osm_([NWR])(\d+)$")


def osm_place_id(osm_type: str, osm_id: Any) -> str:
    return f"osm_{osm_type.upper()}{osm_id}"


def parse_osm_place_id(place_id: str) -> Optional[tuple[str, int]]:
    """'osm_R347950' -> ('r', 347950); None for any other id (a Geoapify place id from older trips)."""
    match = OSM_ID.match(place_id)
    return (match.group(1).lower(), int(match.group(2))) if match else None


def _address(props: dict[str, Any]) -> Optional[str]:
    street = " ".join(str(p) for p in (props.get("housenumber"), props.get("street")) if p)
    parts = [street, props.get("city") or props.get("town") or props.get("village"), props.get("state"),
             props.get("country")]
    joined = ", ".join(str(p) for p in parts if p and str(p) != str(props.get("name")))
    return joined or None


# Photon's public server is free but sometimes down or overloaded, and every request then waits out its timeout:
# after a failure it's skipped (callers fall back to Geoapify at once) until PHOTON_RETRY_AFTER_S has passed,
# when the next request tries it again.
PHOTON_RETRY_AFTER_S = 60.0
# After a failure, Photon stays "unreliable" this long: callers that try it again don't wait on it first.
PHOTON_UNRELIABLE_FOR_S = 600.0
_down_until = 0.0
_failed_at: float | None = None


def photon_available() -> bool:
    return time.monotonic() >= _down_until


def photon_unreliable() -> bool:
    """Photon failed in the last PHOTON_UNRELIABLE_FOR_S: worth trying, not worth waiting for."""
    return _failed_at is not None and time.monotonic() - _failed_at < PHOTON_UNRELIABLE_FOR_S


def _mark_down() -> None:
    global _down_until, _failed_at
    _failed_at = time.monotonic()
    _down_until = _failed_at + PHOTON_RETRY_AFTER_S


def reset_availability() -> None:
    """Forget a remembered outage (tests)."""
    global _down_until, _failed_at
    _down_until = 0.0
    _failed_at = None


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

    async def _features(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        if not photon_available():
            raise PlacesUnavailable()  # failed moments ago: don't wait out another timeout
        self.request_count += 1
        try:
            res = await self._http.get(PHOTON_URL, params={"limit": 15, "lang": "en", **params},
                                       headers=self._headers, timeout=self._config.search.autocomplete_timeout_s)
        except httpx.HTTPError as exc:
            logger.warning("Photon request failed: %r", exc)
            _mark_down()
            raise PlacesUnavailable() from exc
        if res.status_code != 200:
            logger.warning("Photon returned %s: %s", res.status_code, res.text[:200])
            if res.status_code >= 500 or res.status_code == 429:
                _mark_down()
            raise PlacesUnavailable()
        return list(res.json().get("features") or [])

    async def search_places(
        self, query: str, bounds: Optional[tuple[LatLng, LatLng]], near: Optional[LatLng] = None,
    ) -> list[Place]:
        """Places of any kind named like `query`, inside `bounds` (southwest, northeast) when given, else
        ranked toward `near`. Towns and regions come back flagged `area` (must_visit.settlement_tags)."""
        params: dict[str, Any] = {"q": query}
        if bounds is not None:
            low, high = bounds
            params["bbox"] = f"{low.lng},{low.lat},{high.lng},{high.lat}"
        elif near is not None:
            params.update(lat=near.lat, lon=near.lng)
        settlement = set(self._config.must_visit.settlement_tags)
        excluded = set(self._config.must_visit.excluded_tags)
        places: list[Place] = []
        seen: set[str] = set()
        for feature in await self._features(params):
            props = feature.get("properties") or {}
            coords = (feature.get("geometry") or {}).get("coordinates") or []
            if not props.get("osm_id") or not props.get("osm_type") or not props.get("name") or len(coords) < 2:
                continue
            place_id = osm_place_id(props["osm_type"], props["osm_id"])
            if place_id in seen:
                continue
            seen.add(place_id)
            key, value = str(props.get("osm_key")), str(props.get("osm_value"))
            if key in excluded or f"{key}={value}" in excluded:  # a street, a station, someone's home
                continue
            places.append(Place(
                id=place_id,
                name=str(props["name"]),
                location=LatLng(float(coords[1]), float(coords[0])),
                types=(f"{key}.{value}",),
                primary_type=value,
                address=_address(props),
                country_code=(str(props.get("countrycode") or "")).lower() or None,
                area=f"{key}={value}" in settlement or key in settlement,
            ))
        return places

    async def autocomplete(self, text: str) -> list[LocationOption]:
        options: list[LocationOption] = []
        seen: set[str] = set()
        for feature in await self._features({"q": text}):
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
