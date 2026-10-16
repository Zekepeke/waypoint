"""Mapbox Geocoding: instant place suggestions while the traveler types (~0.1-0.2 s, where Geoapify takes 0.5-8 s).

Suggestions only. Mapbox's free (temporary) geocoding may not be stored, so a suggestion is never saved with a
trip: picking one resolves it to the same place in OpenStreetMap via Geoapify (OpenDataPlacesClient.resolve_option),
and that is what the trip keeps. Mapbox doesn't list parks, so parks still come from the full search.

Free tier: 100,000 requests/month, on the backend's MAPBOX_API_KEY (the one Directions uses).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import httpx

from app.errors import PlacesUnavailable

logger = logging.getLogger(__name__)

GEOCODE_URL = "https://api.mapbox.com/search/geocode/v6/forward"
# Areas a trip can stop in, as Mapbox names them. No streets, addresses or postcodes.
FEATURE_TYPES = "country,region,district,place,locality"
TIMEOUT_S = 1.5
LIMIT = 6


@dataclass(frozen=True)
class MapboxSuggestion:
    name: str  # "Dallas"
    description: str  # "Dallas, Texas, United States"
    feature_type: str  # "place", "region", ...
    lat: float
    lng: float
    country_code: Optional[str] = None
    types: list[str] = field(default_factory=list)


class MapboxGeocoder:
    def __init__(self, token: Optional[str], http: httpx.AsyncClient) -> None:
        self._token = token
        self._http = http
        self.request_count = 0

    @property
    def configured(self) -> bool:
        return bool(self._token)

    async def suggest(self, text: str) -> list[MapboxSuggestion]:
        """Areas matching what's been typed so far, best first. PlacesUnavailable if Mapbox can't answer."""
        if not self._token:
            raise PlacesUnavailable()
        self.request_count += 1
        try:
            res = await self._http.get(GEOCODE_URL, timeout=TIMEOUT_S, params={
                "q": text, "access_token": self._token, "autocomplete": "true", "types": FEATURE_TYPES,
                "limit": LIMIT, "language": "en",
            })
            res.raise_for_status()
            features = res.json().get("features") or []
        except Exception as exc:
            logger.warning("Mapbox geocoding failed: %r", exc)
            raise PlacesUnavailable() from exc
        out: list[MapboxSuggestion] = []
        for feature in features:
            props = feature.get("properties") or {}
            coords = props.get("coordinates") or {}
            lat, lng = coords.get("latitude"), coords.get("longitude")
            name = props.get("name")
            if lat is None or lng is None or not name:
                continue
            country = ((props.get("context") or {}).get("country") or {}).get("country_code")
            feature_type = str(props.get("feature_type") or "place")
            out.append(MapboxSuggestion(
                name=str(name),
                description=str(props.get("full_address") or props.get("place_formatted") or name),
                feature_type=feature_type,
                lat=float(lat),
                lng=float(lng),
                country_code=str(country).lower() if country else None,
                types=[_GEOAPIFY_TYPE.get(feature_type, "city"), "area"],
            ))
        return out


# What each Mapbox feature type is called in Geoapify (its reverse geocoding's `type`).
_GEOAPIFY_TYPE = {
    "country": "country",
    "region": "state",
    "district": "county",
    "place": "city",
    "locality": "city",
}


def geoapify_type(suggestion: MapboxSuggestion) -> str:
    return _GEOAPIFY_TYPE.get(suggestion.feature_type, "city")
