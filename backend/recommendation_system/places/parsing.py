"""Geoapify (OpenStreetMap) responses -> Place, and the type mapping between OSM categories and Waypoint types."""

from __future__ import annotations

import re
from typing import Any, Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.places.unsuitable import osm_says_gone

# Waypoint types whose places are named for their cuisine ("tapas" -> "tapas_restaurant").
CUISINE_TYPES = {"restaurant"}


def place_id(wikidata: Optional[str], osm_type: Optional[str], osm_id: Optional[int], fallback: str) -> str:
    """One id per real place across sources: its Wikidata item when it has one (so the OSM and Wikipedia
    sightings of the Sagrada Familia merge), else its OSM element ("osm_N42"). Firestore- and URL-safe."""
    if wikidata and re.fullmatch(r"Q\d+", wikidata):
        return f"wd_{wikidata}"
    if osm_type and osm_id is not None:
        return f"osm_{osm_type[0].upper()}{osm_id}"  # "osm_R347950", as Photon and the location search write it
    return "geo_" + re.sub(r"[^A-Za-z0-9_-]", "", fallback)[:200]


def text(*values: Any) -> Optional[str]:
    """The first non-empty value as a string. OSM tags are free text, and Geoapify sends ones that look
    numeric (a restaurant named "1881", a bakery chain branded "365") as JSON numbers."""
    for value in values:
        if value is not None and value != "":
            return str(value)
    return None


def _matches(category: str, parent: str) -> bool:
    return category == parent or category.startswith(parent + ".")


def classify(categories: list[str], has_wikidata: bool, config: RecommenderConfig) -> tuple[list[str], Optional[str]]:
    """(Waypoint types, primary type) for a place's Geoapify categories. The primary type is the most
    specific match. Types only reached through sources.geoapify_require_wikidata need a Wikidata link."""
    src = config.sources
    best: dict[str, int] = {}  # type -> length of the most specific category that matched it
    for waypoint_type, parents in src.geoapify_types.items():
        for category in categories:
            for parent in parents:
                if not _matches(category, parent):
                    continue
                gated = any(_matches(category, g) for g in src.geoapify_require_wikidata)
                if gated and not has_wikidata:
                    continue
                best[waypoint_type] = max(best.get(waypoint_type, -1), len(parent))
    if not best:
        return [], None
    order = list(src.geoapify_types)
    types = sorted(best, key=lambda t: (-best[t], order.index(t)))
    return types, types[0]


def cuisines(raw: dict[str, Any], categories: list[str]) -> list[str]:
    """OSM cuisine values: 'spanish;tapas' plus any catering.restaurant.<cuisine> category, normalized."""
    found = [c.strip().lower().replace(" ", "_") for c in (text(raw.get("cuisine")) or "").split(";") if c.strip()]
    for category in categories:
        parts = category.split(".")
        if len(parts) == 3 and parts[0] == "catering" and parts[1] in ("restaurant", "fast_food"):
            found.append(parts[2].replace("-", "_"))
    return list(dict.fromkeys(found))


def street_address(formatted: Optional[str], name: str) -> Optional[str]:
    """Geoapify's formatted address without the place's own name in front ("Els Quatre Gats, Carrer de
    Montsió, 3, ..." -> "Carrer de Montsió, 3, ...")."""
    if formatted and formatted.lower().startswith(name.lower() + ", "):
        return formatted[len(name) + 2:] or None
    return formatted


def description(raw: dict[str, Any]) -> Optional[str]:
    """OSM's description tag when it says something: mappers often write just the kind ("restaurant")."""
    found = text(raw.get("description:en"), raw.get("description"))
    return found if found and len(found.split()) >= 3 else None


FREE_FEES = {"no", "free", "donation", "donations", "voluntary", "0"}


def fee(raw: dict[str, Any]) -> Optional[bool]:
    """OSM's fee tag: True when entry is charged, False when it's free (or by donation), None when untagged.
    Mappers also write conditions ("yes @ (Su off)") and amounts ("10 EUR"), which count as charged."""
    value = (text(raw.get("fee")) or "").strip().lower()
    if not value:
        return None
    return value not in FREE_FEES


def parse_place(feature: dict[str, Any], config: RecommenderConfig, allow_untyped: bool = False) -> Optional[Place]:
    """A Geoapify Places feature -> Place, or None if it maps to no Waypoint type (memorial plaques,
    drinking fountains, unnamed things). With allow_untyped (a place the traveler asked for by name), an
    untyped place is kept, typed "other" by the scheduler."""
    props = feature.get("properties") or {}
    raw = (props.get("datasource") or {}).get("raw") or {}
    name = text(props.get("name"), raw.get("name"))
    if name is None or props.get("lat") is None or props.get("lon") is None:
        return None
    if osm_says_gone(raw):  # a disused:/abandoned:/was: tag, or an end_date past: it isn't there any more
        return None
    categories = list(props.get("categories") or [])
    wikidata = text(raw.get("wikidata"), (props.get("wiki_and_media") or {}).get("wikidata"))
    types, primary = classify(categories, bool(wikidata), config)
    if not primary and not allow_untyped:
        return None
    hours = text(raw.get("opening_hours"))
    periods = parse_opening_hours(hours)
    served = cuisines(raw, categories)
    if primary is not None and primary in CUISINE_TYPES and served:
        cuisine_types = [f"{c}_restaurant" for c in served]
        types = list(dict.fromkeys(cuisine_types + types))
        primary = cuisine_types[0]
    return Place(
        id=place_id(wikidata, raw.get("osm_type"), raw.get("osm_id"), props.get("place_id") or name),
        name=name,
        location=LatLng(float(props["lat"]), float(props["lon"])),
        types=tuple(types),
        primary_type=primary,
        opening_periods=periods,
        # Closed every day per OSM ("off", a museum shut for renovation): never a candidate.
        business_status="CLOSED" if periods == [] else None,
        website=text(raw.get("website"), raw.get("contact:website"), props.get("website")),
        phone=text(raw.get("phone"), raw.get("contact:phone")),
        opening_hours=hours,
        fee=fee(raw),
        charge=text(raw.get("charge"), raw.get("fee:amount")),
        summary=description(raw),
        address=street_address(text(props.get("formatted")), name),
        wikidata=wikidata if wikidata and re.fullmatch(r"Q\d+", wikidata) else None,
        brand=text(raw.get("brand"), raw.get("brand:wikidata")),
        country_code=(text(props.get("country_code")) or "").lower() or None,
        town=text(props.get("city"), props.get("town"), props.get("village")),
    )


def parse_bbox(bbox: Optional[list[float]]) -> Optional[tuple[LatLng, LatLng]]:
    """GeoJSON [west, south, east, north] -> (southwest, northeast)."""
    if not bbox or len(bbox) != 4:
        return None
    west, south, east, north = bbox
    return LatLng(south, west), LatLng(north, east)


def matches_any(categories: list[str], parents: list[str]) -> bool:
    """Whether any category is one of `parents` or under one ("populated_place.city" under "populated_place")."""
    return any(_matches(c, p) for c in categories for p in parents)


def rect_filter(bounds: tuple[LatLng, LatLng]) -> str:
    low, high = bounds
    return f"rect:{low.lng},{low.lat},{high.lng},{high.lat}"


def circle_filter(center: LatLng, radius_km: float) -> str:
    return f"circle:{center.lng},{center.lat},{round(radius_km * 1000)}"
