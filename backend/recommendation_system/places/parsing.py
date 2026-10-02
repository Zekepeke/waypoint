"""Google Places (New) / Routes request and response shapes."""

from __future__ import annotations

from typing import Any, Optional

from recommendation_system.domain import LatLng, Place

# Rating, hours and website bump calls into a pricier Places SKU; they are what
# scoring and scheduling need, so keep this list in sync with parse_place.
PLACE_FIELDS = [
    "id",
    "displayName",
    "location",
    "types",
    "primaryType",
    "rating",
    "userRatingCount",
    "priceLevel",
    "regularOpeningHours.periods",
    "businessStatus",
    "websiteUri",
    "formattedAddress",
    "editorialSummary",
]
PLACE_FIELD_MASK = ",".join(f"places.{f}" for f in PLACE_FIELDS)

PRICE_LEVELS = {
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}


def parse_place(raw: dict[str, Any]) -> Place:
    location = raw.get("location") or {}
    hours = raw.get("regularOpeningHours") or {}
    return Place(
        id=raw["id"],
        name=(raw.get("displayName") or {}).get("text") or raw["id"],
        location=LatLng(location.get("latitude", 0.0), location.get("longitude", 0.0)),
        types=tuple(raw.get("types") or ()),
        primary_type=raw.get("primaryType"),
        rating=raw.get("rating"),
        user_rating_count=int(raw.get("userRatingCount") or 0),
        price_level=PRICE_LEVELS.get(raw.get("priceLevel", "")),
        opening_periods=hours.get("periods"),
        business_status=raw.get("businessStatus"),
        website=raw.get("websiteUri"),
        address=raw.get("formattedAddress"),
        summary=(raw.get("editorialSummary") or {}).get("text"),
    )


def parse_viewport(viewport: Optional[dict[str, Any]]) -> Optional[tuple[LatLng, LatLng]]:
    """Places' {"low": {...}, "high": {...}} -> (southwest, northeast)."""
    if not viewport:
        return None
    low, high = viewport["low"], viewport["high"]
    return LatLng(low["latitude"], low["longitude"]), LatLng(high["latitude"], high["longitude"])


def circle(center: LatLng, radius_km: float) -> dict[str, Any]:
    return {
        "circle": {
            "center": {"latitude": center.lat, "longitude": center.lng},
            "radius": round(radius_km * 1000, 1),
        }
    }


def waypoint(point: LatLng) -> dict[str, Any]:
    return {"location": {"latLng": {"latitude": point.lat, "longitude": point.lng}}}


def duration_min(value: Optional[str]) -> float:
    """Routes returns durations as "1234s"."""
    return float(value.rstrip("s")) / 60 if value else 0.0
