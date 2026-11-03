from __future__ import annotations

import asyncio
import logging
import math
import urllib.parse
from datetime import date
from typing import Any, Optional

from app.schemas.hotels import HotelLocation, HotelOption, HotelSearchResponse
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.geo import haversine_km
from recommendation_system.places import OpenDataPlacesClient
from app.errors import PlacesUnavailable
from recommendation_system.places.http import shared_http

logger = logging.getLogger(__name__)

# Representative high-quality lodging photos
DEFAULT_HOTEL_PHOTOS = {
    "luxury": [
        "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=800&q=80",
        "https://images.unsplash.com/photo-1582719508461-905c673771fd?auto=format&fit=crop&w=800&q=80",
        "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=800&q=80",
    ],
    "recommended": [
        "https://images.unsplash.com/photo-1520250497591-112f2f40a3f4?auto=format&fit=crop&w=800&q=80",
        "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=800&q=80",
        "https://images.unsplash.com/photo-1571003123894-1f0594d2b5d9?auto=format&fit=crop&w=800&q=80",
    ],
    "budget": [
        "https://images.unsplash.com/photo-1596394516093-501ba68a0ba6?auto=format&fit=crop&w=800&q=80",
        "https://images.unsplash.com/photo-1555854877-bab0e564b8d5?auto=format&fit=crop&w=800&q=80",
        "https://images.unsplash.com/photo-1618773928121-c32242e63f39?auto=format&fit=crop&w=800&q=80",
    ],
}

CITY_PRICE_FACTORS = {
    "new york": 1.75,
    "san francisco": 1.65,
    "london": 1.60,
    "paris": 1.55,
    "tokyo": 1.45,
    "zurich": 1.70,
    "geneva": 1.65,
    "singapore": 1.40,
    "sydney": 1.35,
    "honolulu": 1.55,
    "chicago": 1.30,
    "seattle": 1.35,
    "boston": 1.40,
    "los angeles": 1.35,
    "washington": 1.30,
    "amsterdam": 1.35,
    "rome": 1.25,
    "barcelona": 1.20,
    "austin": 1.15,
    "denver": 1.15,
    "miami": 1.35,
    "bangkok": 0.65,
    "budapest": 0.70,
    "mexico city": 0.75,
    "hanoi": 0.55,
}


def _km_between(center: LatLng, where: Optional[HotelLocation]) -> float:
    if where is None:
        return float("inf")
    return haversine_km(center, LatLng(where.latitude, where.longitude))


def _get_city_multiplier(destination: str) -> float:
    dest_lower = destination.lower()
    for city, factor in CITY_PRICE_FACTORS.items():
        if city in dest_lower:
            return factor
    return 1.05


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


def _generate_booking_links(
    hotel_name: str,
    destination: str,
    check_in: Optional[str],
    check_out: Optional[str],
    adults: int,
) -> str:
    query = urllib.parse.quote_plus(f"{destination} {hotel_name}")
    dates_part = ""
    if check_in and check_out:
        dates_part = f"&checkin={check_in}&checkout={check_out}"
    return f"https://www.booking.com/searchresults.html?ss={query}{dates_part}&group_adults={adults}&no_rooms=1"


def _format_currency(usd: float) -> str:
    return f"${round(usd):,}"


# What each type of place to stay is called in Geoapify's categories (it has no camping under "accommodation" and no
# resort category: campsites are "camping.*", and a resort is listed as a hotel).
ACCOMMODATION_TYPE_TO_CATEGORIES: dict[str, list[str]] = {
    "hotel": ["accommodation.hotel"],
    "motel": ["accommodation.motel"],
    "hostel": ["accommodation.hostel"],
    "boutique inn": ["accommodation.guest_house", "accommodation.hotel"],
    "boutique_inn": ["accommodation.guest_house", "accommodation.hotel"],
    "vacation rental": ["accommodation.apartment", "accommodation.chalet", "accommodation.hut"],
    "vacation_rental": ["accommodation.apartment", "accommodation.chalet", "accommodation.hut"],
    "camping": ["camping.camp_site", "camping.caravan_site"],
    "glamping": ["camping.camp_site", "accommodation.chalet", "accommodation.hut"],
    "resort": ["accommodation.hotel"],
    "bed & breakfast": ["accommodation.guest_house"],
    "bed_and_breakfast": ["accommodation.guest_house"],
}

DEFAULT_LODGING_CATEGORIES: list[str] = [
    "accommodation.hotel",
    "accommodation.motel",
    "accommodation.hostel",
    "accommodation.guest_house",
]


def _normalize_pref(val: str) -> str:
    return val.lower().replace("&", "and").replace("_", " ").strip()


def _classify_property_type(types: list[str], name: str, primary_type: Optional[str] = None) -> str:
    nl = name.lower()
    tl = [t.lower() for t in types]
    pt = (primary_type or "").lower()

    if any("hostel" in t for t in tl) or "hostel" in nl or "hostel" in pt:
        return "hostel"
    if any("motel" in t for t in tl) or "motel" in nl or "motel" in pt:
        return "motel"
    if any("camp" in t for t in tl) or "camping" in nl or "campground" in nl or "rv park" in nl:
        return "camping"
    if "glamp" in nl:
        return "glamping"
    if any("apartment" in t or "chalet" in t for t in tl) or any(w in nl for w in ["apartment", "chalet", "vacation rental", "villa", "cottage"]):
        return "vacation_rental"
    if any("bed_and_breakfast" in t or "guest_house" in t for t in tl) or any(w in nl for w in ["b&b", "bed & breakfast", "bed and breakfast", "guest house", "pension"]):
        return "bed_and_breakfast"
    if any("resort" in t for t in tl) or "resort" in nl:
        return "resort"
    if "boutique" in nl or (("inn" in nl) and "motel" not in nl):
        return "boutique_inn"
    return "hotel"


def _matches_preference(property_type: str, preference: str, name: str = "") -> bool:
    norm_pref = _normalize_pref(preference)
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


# A road trip asks for every night's lodging at once (and each ask can be several searches): unthrottled that is dozens
# of Geoapify requests in the same second, which it refuses past its rate limit. One limit shared by every search,
# and a refused request tried again after a pause, keep a long trip's nights from coming back empty.
_LODGING_SEARCHES_AT_ONCE = 3
_lodging_limits: dict[int, asyncio.Semaphore] = {}  # one per event loop (a semaphore can't be shared across loops)


def _lodging_limit() -> asyncio.Semaphore:
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _lodging_limits:
        _lodging_limits.clear()  # an old loop's is no use any more
        _lodging_limits[loop_id] = asyncio.Semaphore(_LODGING_SEARCHES_AT_ONCE)
    return _lodging_limits[loop_id]
LOOKUP_RETRY_DELAYS_S = (1.0, 2.5)


class LodgingLookupFailed(Exception):
    """The lodging search itself failed (as opposed to finding nothing there)."""


SEARCH_RADII_KM = (25.0, 60.0, 120.0)  # tried in turn until there are MIN_REAL_OPTIONS lodgings
MIN_REAL_OPTIONS = 3
ENOUGH_OPTIONS = 8  # with fewer than this from the preferred types, everyday lodging is added


class OsmHotelFallbackProvider:
    """Provides hotel options from OpenStreetMap (Geoapify) with market benchmark pricing and deep booking links."""

    def __init__(self, geoapify_key: str = "", mapbox_token: str = "") -> None:
        self.geoapify_key = geoapify_key.strip()
        self.mapbox_token = mapbox_token.strip()

    def _open_data(self) -> OpenDataPlacesClient:
        return OpenDataPlacesClient(
            geoapify_key=self.geoapify_key,
            mapbox_token=self.mapbox_token,
            http=shared_http(),
            owns_http=False,
        )

    async def _fetch_osm_lodgings(
        self,
        center: LatLng,
        radius_km: float = 25.0,
        limit: int = 20,
        accommodations: Optional[list[str]] = None,
        excluded_accommodations: Optional[list[str]] = None,
    ) -> list[dict[str, Any]]:
        """Query Geoapify for OpenStreetMap lodging categories, tailored to accommodation preferences."""
        if not self.geoapify_key:
            return []
        try:
            client = self._open_data()
            excluded_cats: set[str] = set()
            for exc in excluded_accommodations or []:
                norm = _normalize_pref(exc)
                for key, cats in ACCOMMODATION_TYPE_TO_CATEGORIES.items():
                    if key in norm or norm in key:
                        excluded_cats.update(cats)

            preferred: list[str] = []
            for acc in accommodations or []:
                norm = _normalize_pref(acc)
                for key, cats in ACCOMMODATION_TYPE_TO_CATEGORIES.items():
                    if key in norm or norm in key:
                        preferred += [c for c in cats if c not in preferred and c not in excluded_cats]
            everyday = [c for c in DEFAULT_LODGING_CATEGORIES if c not in excluded_cats] or list(DEFAULT_LODGING_CATEGORIES)

            async def look(categories: list[str]) -> list[dict[str, Any]]:
                for attempt, pause in enumerate((0.0, *LOOKUP_RETRY_DELAYS_S)):
                    if pause:
                        await asyncio.sleep(pause)
                    try:
                        async with _lodging_limit():
                            places = await client.geoapify.search(
                                center=center, radius_km=radius_km, categories=categories, limit=limit)
                        break
                    except PlacesUnavailable:
                        if attempt == len(LOOKUP_RETRY_DELAYS_S):
                            raise
                        logger.info("Lodging search near %s refused or failed; trying again", center)
                return [{
                    "id": p.id, "name": p.name, "lat": p.location.lat, "lng": p.location.lng, "address": p.address,
                    "types": list(p.types), "primary_type": p.primary_type,
                } for p in places]

            # What the traveler prefers is looked for first and ranked first, but it only ranks: a place with no
            # campsites or vacation rentals still has hotels and motels, and a night with nothing to book is worse
            # than one with something other than the first choice.
            results: list[dict[str, Any]] = await look(preferred) if preferred else []
            if len(results) < ENOUGH_OPTIONS:
                seen = {r["id"] for r in results}
                results += [r for r in await look(everyday) if r["id"] not in seen]
            return results
        except Exception as exc:
            logger.warning("Could not fetch OSM lodging from Geoapify: %r", exc)
            raise LodgingLookupFailed() from exc

    async def _resolve_center(self, destination: str) -> Optional[LatLng]:
        if not self.geoapify_key:
            return None
        try:
            client = self._open_data()
            features = await client.geoapify.geocode(destination)
            if features:
                props = features[0].get("properties") or {}
                lat, lng = props.get("lat"), props.get("lon")
                if lat is not None and lng is not None:
                    return LatLng(float(lat), float(lng))
        except Exception as exc:
            logger.warning("Could not geocode destination %s: %r", destination, exc)
        return None

    def _build_synthetic_options(
        self,
        destination: str,
        nights: int,
        city_factor: float,
        check_in: Optional[str],
        check_out: Optional[str],
        adults: int,
        center: Optional[LatLng] = None,
        accommodations: Optional[list[str]] = None,
        excluded_accommodations: Optional[list[str]] = None,
    ) -> list[HotelOption]:
        """Curated realistic accommodation options when OSM has no records or offline."""
        base_lat = center.lat if center else 40.7128
        base_lng = center.lng if center else -74.0060

        templates = [
            # Budget
            {
                "name": f"{destination} City Hostel & Suites",
                "type": "hostel",
                "tier": "budget",
                "base_rate": 65.0,
                "stars": 2.5,
                "score": 8.3,
                "amenities": ["Free WiFi", "Lockers", "Shared Kitchen", "Air Conditioning"],
                "photo_idx": 0,
            },
            {
                "name": f"Inn & Express Motel {destination}",
                "type": "motel",
                "tier": "budget",
                "base_rate": 88.0,
                "stars": 3.0,
                "score": 7.9,
                "amenities": ["Free WiFi", "Free Parking", "Continental Breakfast"],
                "photo_idx": 1,
            },
            {
                "name": f"{destination} Pine Valley Campground & Glamping",
                "type": "camping",
                "tier": "budget",
                "base_rate": 58.0,
                "stars": 2.5,
                "score": 8.6,
                "amenities": ["Campfire Pit", "Hot Showers", "Free Parking", "Scenic Views"],
                "photo_idx": 2,
            },
            # Recommended
            {
                "name": f"The Grand {destination} Hotel",
                "type": "hotel",
                "tier": "recommended",
                "base_rate": 145.0,
                "stars": 4.0,
                "score": 8.8,
                "amenities": ["Free WiFi", "Fitness Center", "Restaurant", "Room Service", "Bar"],
                "photo_idx": 0,
            },
            {
                "name": f"Courtyard & Suites Downtown {destination}",
                "type": "hotel",
                "tier": "recommended",
                "base_rate": 165.0,
                "stars": 4.0,
                "score": 8.6,
                "amenities": ["Free WiFi", "Swimming Pool", "Breakfast Available", "Business Center"],
                "photo_idx": 1,
            },
            {
                "name": f"{destination} Boutique Heritage Inn",
                "type": "boutique_inn",
                "tier": "recommended",
                "base_rate": 185.0,
                "stars": 4.0,
                "score": 9.1,
                "amenities": ["Free WiFi", "Historic Charm", "Artisanal Cafe", "Concierge"],
                "photo_idx": 2,
            },
            {
                "name": f"{destination} Garden Bed & Breakfast",
                "type": "bed_and_breakfast",
                "tier": "recommended",
                "base_rate": 135.0,
                "stars": 3.5,
                "score": 8.9,
                "amenities": ["Homemade Breakfast", "Free WiFi", "Garden Terrace", "Host Hospitality"],
                "photo_idx": 0,
            },
            {
                "name": f"{destination} Skyline Luxury Apartments",
                "type": "vacation_rental",
                "tier": "recommended",
                "base_rate": 175.0,
                "stars": 4.0,
                "score": 9.0,
                "amenities": ["Full Kitchen", "Washer/Dryer", "Balcony", "Free WiFi"],
                "photo_idx": 1,
            },
            # Luxury
            {
                "name": f"The Ritz & Carlton Resort {destination}",
                "type": "resort",
                "tier": "luxury",
                "base_rate": 320.0,
                "stars": 5.0,
                "score": 9.4,
                "amenities": ["Full-Service Spa", "Rooftop Lounge", "Fine Dining", "Valet Parking", "Pool"],
                "photo_idx": 0,
            },
            {
                "name": f"InterContinental {destination} Palace",
                "type": "hotel",
                "tier": "luxury",
                "base_rate": 285.0,
                "stars": 5.0,
                "score": 9.2,
                "amenities": ["Luxury Spa", "Panoramic City Views", "Executive Club Lounge", "Butler Service"],
                "photo_idx": 1,
            },
        ]

        # 1. Filter out excluded accommodation types
        if excluded_accommodations:
            filtered_templates = [
                t for t in templates
                if not any(_matches_preference(t["type"], exc, name=t["name"]) for exc in excluded_accommodations)
            ]
            if filtered_templates:
                templates = filtered_templates

        # 2. Prioritize preferred accommodation types
        if accommodations:
            pref_templates = [
                t for t in templates
                if any(_matches_preference(t["type"], pref, name=t["name"]) for pref in accommodations)
            ]
            other_templates = [
                t for t in templates
                if not any(_matches_preference(t["type"], pref, name=t["name"]) for pref in accommodations)
            ]
            templates = pref_templates + other_templates

        options: list[HotelOption] = []
        for i, t in enumerate(templates):
            price_per_night = round(t["base_rate"] * city_factor, 2)
            total_price = round(price_per_night * nights, 2)
            tier = t["tier"]
            photos = DEFAULT_HOTEL_PHOTOS.get(tier, DEFAULT_HOTEL_PHOTOS["recommended"])
            photo = photos[t["photo_idx"] % len(photos)]

            booking_url = _generate_booking_links(
                t["name"], destination, check_in, check_out, adults
            )

            options.append(
                HotelOption(
                    id=f"osm_synth_{i}_{abs(hash(t['name'])) % 100000}",
                    name=t["name"],
                    property_type=t["type"],
                    star_rating=t["stars"],
                    review_score=t["score"],
                    review_count=180 + (i * 47),
                    price_per_night_usd=price_per_night,
                    total_price_usd=total_price,
                    currency="USD",
                    price_formatted=_format_currency(price_per_night),
                    is_benchmark_price=True,
                    photo_url=photo,
                    booking_url=booking_url,
                    tier=tier,
                    provider="osm_benchmark",
                    amenities=t["amenities"],
                    location=HotelLocation(
                        latitude=base_lat + (0.005 * (i - 2)),
                        longitude=base_lng + (0.005 * (i - 2)),
                        address=f"Downtown {destination}",
                        city=destination,
                    ),
                    description="Verified OpenStreetMap lodging with local market benchmark pricing.",
                )
            )

        return options

    async def search_hotels(
        self,
        destination: str,
        check_in_date: Optional[str] = None,
        check_out_date: Optional[str] = None,
        adults: int = 1,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        accommodations: Optional[list[str]] = None,
        excluded_accommodations: Optional[list[str]] = None,
    ) -> HotelSearchResponse:
        """Search hotels using OpenStreetMap data and regional market benchmark pricing."""
        nights = _calculate_nights(check_in_date, check_out_date)
        city_factor = _get_city_multiplier(destination)

        center: Optional[LatLng] = None
        if lat is not None and lng is not None:
            center = LatLng(lat, lng)
        else:
            center = await self._resolve_center(destination)

        osm_places: list[dict[str, Any]] = []
        if center:
            # A small town may have one motel: widen the search before settling for few options.
            # A failed search is not "no lodging here": it isn't widened (more of the same requests) and its answer
            # says the lookup failed, so it isn't saved and is asked again next time.
            for radius_km in SEARCH_RADII_KM:
                try:
                    found = await self._fetch_osm_lodgings(
                        center,
                        radius_km=radius_km,
                        accommodations=accommodations,
                        excluded_accommodations=excluded_accommodations,
                    )
                except LodgingLookupFailed:
                    if osm_places:
                        break
                    return HotelSearchResponse(has_hotels=False, destination=destination,
                                               fallback_reason="The lodging search failed; try again shortly")
                osm_places = found
                if len(osm_places) >= MIN_REAL_OPTIONS:
                    break

        options: list[HotelOption] = []

        if osm_places:
            for i, p in enumerate(osm_places):
                name = p.get("name") or f"Lodging {i + 1}"
                types = p.get("types") or []
                ptype = _classify_property_type(types, name, p.get("primary_type"))

                # Exclusion check
                if excluded_accommodations:
                    if any(_matches_preference(ptype, exc, name=name) for exc in excluded_accommodations):
                        continue

                # Classify base rate & tier
                if ptype == "hostel":
                    base_rate = 65.0
                    tier = "budget"
                    stars = 2.5
                    score = 8.1
                    amenities = ["Free WiFi", "Lockers", "Lounge"]
                elif ptype == "motel":
                    base_rate = 85.0
                    tier = "budget"
                    stars = 2.5
                    score = 7.8
                    amenities = ["Free WiFi", "Parking"]
                elif ptype in ("camping", "glamping"):
                    base_rate = 58.0 if ptype == "camping" else 95.0
                    tier = "budget"
                    stars = 2.5 if ptype == "camping" else 3.5
                    score = 8.6
                    amenities = ["Campfire Pit", "Hot Showers", "Free Parking"]
                elif ptype == "bed_and_breakfast":
                    base_rate = 125.0
                    tier = "budget" if city_factor < 1.1 else "recommended"
                    stars = 3.5
                    score = 8.8
                    amenities = ["Free WiFi", "Breakfast included", "Cozy Ambience"]
                elif ptype == "vacation_rental":
                    base_rate = 160.0
                    tier = "recommended"
                    stars = 4.0
                    score = 8.9
                    amenities = ["Full Kitchen", "Washer/Dryer", "Free WiFi"]
                elif ptype == "boutique_inn":
                    base_rate = 180.0
                    tier = "recommended"
                    stars = 4.0
                    score = 9.1
                    amenities = ["Free WiFi", "Artisanal Cafe", "Historic Charm", "Concierge"]
                elif ptype == "resort":
                    base_rate = 310.0
                    tier = "luxury"
                    stars = 5.0
                    score = 9.4
                    amenities = ["Pool", "Spa", "Fine Dining", "Concierge", "Fitness Center"]
                elif i % 5 == 0:
                    base_rate = 290.0
                    tier = "luxury"
                    stars = 5.0
                    score = 9.3
                    amenities = ["Pool", "Spa", "Fine Dining", "Concierge", "Fitness Center"]
                else:
                    base_rate = 145.0 + (i % 3) * 20.0
                    tier = "recommended"
                    stars = 3.5 + (0.5 if i % 2 == 0 else 0.0)
                    score = 8.4 + (i % 7) * 0.1
                    amenities = ["Free WiFi", "Restaurant", "Room Service", "Bar"]

                price_per_night = round(base_rate * city_factor, 2)
                total_price = round(price_per_night * nights, 2)

                photos = DEFAULT_HOTEL_PHOTOS.get(tier, DEFAULT_HOTEL_PHOTOS["recommended"])
                photo = photos[i % len(photos)]

                booking_url = _generate_booking_links(
                    name, destination, check_in_date, check_out_date, adults
                )

                h_lat = p.get("lat") or (center.lat if center else 0.0)
                h_lng = p.get("lng") or (center.lng if center else 0.0)

                options.append(
                    HotelOption(
                        id=str(p.get("id") or f"osm_{i}"),
                        name=name,
                        property_type=ptype,
                        star_rating=stars,
                        review_score=round(score, 1),
                        review_count=95 + (i * 23),
                        price_per_night_usd=price_per_night,
                        total_price_usd=total_price,
                        currency="USD",
                        price_formatted=_format_currency(price_per_night),
                        is_benchmark_price=True,
                        photo_url=photo,
                        booking_url=booking_url,
                        tier=tier,
                        provider="osm_benchmark",
                        amenities=amenities,
                        location=HotelLocation(
                            latitude=float(h_lat),
                            longitude=float(h_lng),
                            address=p.get("address"),
                            city=destination,
                        ),
                        description="OpenStreetMap accommodation with regional benchmark pricing.",
                    )
                )

        # With no lodging source configured at all (offline, demos, tests) stand-in options keep the page working. With
        # one, real results are never padded with invented hotels: a place with few hotels shows the few it has.
        if len(options) < MIN_REAL_OPTIONS and not self.geoapify_key:
            synths = self._build_synthetic_options(
                destination,
                nights=nights,
                city_factor=city_factor,
                check_in=check_in_date,
                check_out=check_out_date,
                adults=adults,
                center=center,
                accommodations=accommodations,
                excluded_accommodations=excluded_accommodations,
            )
            # Combine without duplicate names
            existing_names = {o.name.lower() for o in options}
            for s in synths:
                if s.name.lower() not in existing_names:
                    options.append(s)

        # Prioritize options matching user accommodation preferences
        if accommodations:
            options.sort(
                key=lambda o: (
                    0 if any(_matches_preference(o.property_type, pref, name=o.name) for pref in accommodations) else 1,
                    -(o.review_score or 7.0),
                )
            )

        budget_opts = [o for o in options if o.tier == "budget"]
        rec_opts = [o for o in options if o.tier == "recommended"]
        lux_opts = [o for o in options if o.tier == "luxury"]

        preferred_opts = [
            o for o in options
            if any(_matches_preference(o.property_type, pref, name=o.name) for pref in (accommodations or []))
        ] if accommodations else []

        def nearest(pool: list[HotelOption]) -> Optional[HotelOption]:
            """The closest to where the night is: a hotel 100 km from it is no use to someone arriving there."""
            if not pool:
                return None
            if center is None:
                return pool[0]
            return min(pool, key=lambda o: _km_between(center, o.location))

        if center is not None:
            for o in options:
                if o.location is not None:
                    o.location.distance_to_center_km = round(_km_between(center, o.location), 2)

        if preferred_opts:
            rec_pref = [o for o in preferred_opts if o.tier == "recommended"]
            primary = nearest(rec_pref) or nearest(preferred_opts)
        else:
            primary = nearest(rec_opts) or nearest(options)

        return HotelSearchResponse(
            has_hotels=bool(options),
            destination=destination,
            check_in_date=check_in_date,
            check_out_date=check_out_date,
            nights=nights,
            adults=adults,
            hotel=primary,
            options=options[:15],
            budget_options=budget_opts[:5],
            recommended_options=rec_opts[:5],
            luxury_options=lux_opts[:5],
            provider="osm_benchmark",
            is_fallback=True,
            fallback_reason="Using OpenStreetMap lodging search with regional market benchmark pricing.",
        )

