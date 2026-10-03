"""Offline PlacesClient: deterministic synthetic places, so tests and `manual/cli.py --fake` need no network.

The same circle + types always yields the same places, so results are reproducible.
"""

from __future__ import annotations

import hashlib
import math
import random
from typing import Any, Optional

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route, RouteLeg

# query -> (lat, lng, viewport half-diagonal km)
# Verified areas the fake autocomplete offers: name -> (lat, lng, viewport half-diagonal km, description, types).
CITY = ["locality", "political"]
PARK = ["national_park", "park"]
KNOWN_LOCATIONS: dict[str, tuple[float, float, float, str, list[str]]] = {
    "Barcelona": (41.3874, 2.1686, 9.0, "Barcelona, Spain", CITY),
    "Paris": (48.8566, 2.3522, 10.0, "Paris, France", CITY),
    "Sydney": (-33.8688, 151.2093, 25.0, "Sydney NSW, Australia", CITY),
    "Tokyo": (35.6762, 139.6503, 20.0, "Tokyo, Japan", CITY),
    "Chicago": (41.8781, -87.6298, 15.0, "Chicago, IL, USA", CITY),
    "Dallas": (32.7767, -96.7970, 20.0, "Dallas, TX, USA", CITY),
    "Grand Canyon National Park": (36.0544, -112.1401, 20.0, "Grand Canyon National Park, Arizona, USA", PARK),
    "Yosemite National Park": (37.8651, -119.5383, 25.0, "Yosemite National Park, California, USA", PARK),
    "Los Angeles": (34.0522, -118.2437, 25.0, "Los Angeles, CA, USA", CITY),
    "West Lafayette": (40.4259, -86.9081, 5.0, "West Lafayette, IN, USA", CITY),
}
# A business sharing a city's name: never offered by autocomplete, rejected if sent anyway.
STADIUM_ID = "fake_spotify_camp_nou"


def place_id_for(name: str) -> str:
    return "fake_" + name.lower().replace(" ", "_")

# Real headline sights, so offline runs show landmark search finding them: (name, lat, lng, type, reviews).
KNOWN_LANDMARKS: dict[str, list[tuple[str, float, float, str, int]]] = {
    "barcelona": [
        ("Sagrada Família", 41.4036, 2.1744, "church", 280000),
        ("Park Güell", 41.4145, 2.1527, "park", 230000),
        ("Casa Batlló", 41.3916, 2.1649, "museum", 150000),
        ("La Pedrera-Casa Milà", 41.3954, 2.1620, "museum", 110000),
        ("Gothic Quarter", 41.3833, 2.1777, "tourist_attraction", 90000),
        ("Montjuïc Castle", 41.3634, 2.1658, "historical_landmark", 60000),
    ],
}

# What "best local food in <city>" returns: (name, lat, lng, primary type, rating, reviews).
KNOWN_FOOD: dict[str, list[tuple[str, float, float, str, float, int]]] = {
    "barcelona": [
        ("Bar Cañete", 41.3790, 2.1735, "spanish_restaurant", 4.6, 6800),
        ("El Xampanyet", 41.3843, 2.1817, "spanish_restaurant", 4.5, 9100),
        ("Cervecería Catalana", 41.3929, 2.1615, "spanish_restaurant", 4.5, 21000),
        ("Can Solé", 41.3793, 2.1882, "seafood_restaurant", 4.5, 3900),
        ("7 Portes", 41.3820, 2.1830, "spanish_restaurant", 4.4, 15000),
        ("Granja M. Viader", 41.3833, 2.1716, "cafe", 4.4, 5200),
    ],
}

_ADJECTIVES = ["Old", "Royal", "Grand", "Little", "Golden", "Hidden", "Central", "North", "Riverside", "Sunset",
               "Blue", "Historic", "Modern", "Secret", "Upper", "Harbor"]

# type -> (opening periods builder key, price levels to draw from)
_HOURS: dict[str, str] = {
    "museum": "museum", "art_gallery": "museum", "planetarium": "museum", "cultural_center": "museum",
    "bar": "night", "night_club": "night",
    "restaurant": "restaurant", "cafe": "cafe", "bakery": "cafe",
    "breakfast_restaurant": "cafe", "brunch_restaurant": "cafe",
    "park": "always", "national_park": "always", "state_park": "always", "hiking_area": "always",
    "beach": "always", "plaza": "always", "tourist_attraction": "day", "historical_landmark": "day",
}


def opening_periods(kind: str) -> Optional[list[dict[str, Any]]]:
    def span(day: int, open_h: int, close_h: int) -> dict[str, Any]:
        close_day = day if close_h > open_h else (day + 1) % 7
        return {"open": {"day": day, "hour": open_h, "minute": 0},
                "close": {"day": close_day, "hour": close_h % 24, "minute": 0}}

    if kind == "always":
        return [{"open": {"day": 0, "hour": 0, "minute": 0}}]
    if kind == "museum":  # closed Mondays
        return [span(d, 10, 18) for d in range(7) if d != 1]
    if kind == "night":
        return [span(d, 18, 2) for d in range(7)]
    if kind == "restaurant":
        return [span(d, 11, 23) for d in range(7)]
    if kind == "cafe":
        return [span(d, 7, 17) for d in range(7)]
    return [span(d, 9, 20) for d in range(7)]


HIGHWAY_KMH = 90


def straight_line_route(stops: list[LatLng], config: RecommenderConfig) -> Route:
    """Straight lines between stops at highway speed, sampled every ~5 km."""
    points: list[LatLng] = []
    legs: list[RouteLeg] = []
    for a, b in zip(stops, stops[1:]):
        km = geo.haversine_km(a, b) * config.travel.detour_factor
        legs.append(RouteLeg(distance_km=km, duration_min=km / HIGHWAY_KMH * 60))
        steps = max(1, math.ceil(geo.haversine_km(a, b) / 5))
        points.extend(LatLng(a.lat + (b.lat - a.lat) * s / steps, a.lng + (b.lng - a.lng) * s / steps)
                      for s in range(steps))
    points.append(stops[-1])
    return Route(polyline=points, legs=legs)


def bowed_route(a: LatLng, b: LatLng, bow_km: float, kmh: float, config: RecommenderConfig) -> Route:
    """A route from a to b through a point bow_km to the side of the midpoint (left of travel if positive)."""
    mid = LatLng((a.lat + b.lat) / 2, (a.lng + b.lng) / 2)
    north, east = b.lat - a.lat, (b.lng - a.lng) * math.cos(math.radians(mid.lat))
    norm = math.hypot(north, east) or 1.0
    via = geo.offset_km(mid, bow_km * east / norm, -bow_km * north / norm)
    route = straight_line_route([a, via, b], config)
    km = sum(leg.distance_km for leg in route.legs)
    return Route(polyline=route.polyline, legs=[RouteLeg(distance_km=km, duration_min=km / kmh * 60)])


def _seed(*parts: object) -> int:
    return int(hashlib.sha1(repr(parts).encode()).hexdigest()[:12], 16)


class FakePlacesClient:
    def __init__(self, config: Optional[RecommenderConfig] = None, results_per_call: int = 14) -> None:
        self.config = config or get_recommender_config()
        self.results_per_call = results_per_call
        self.request_count = 0
        self.calls: list[tuple[str, Any]] = []

    async def __aenter__(self) -> "FakePlacesClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def autocomplete(self, text: str) -> list[LocationOption]:
        self.request_count += 1
        self.calls.append(("autocomplete", text))
        needle = text.strip().lower()
        return [
            LocationOption(place_id=place_id_for(name), name=name, description=desc, types=list(types))
            for name, (_, _, _, desc, types) in KNOWN_LOCATIONS.items()
            if needle in name.lower()
        ][:5]

    async def place_area(self, place_id: str, index: int, query: str) -> Optional[ResolvedStop]:
        self.request_count += 1
        self.calls.append(("place_area", place_id))
        if place_id == STADIUM_ID:
            return ResolvedStop(index, query, "Spotify Camp Nou", place_id, LatLng(41.3809, 2.1228), 1.4,
                                types=["stadium", "point_of_interest"])
        match = next((name for name in KNOWN_LOCATIONS if place_id_for(name) == place_id), None)
        if match is None:
            return None
        lat, lng, radius, _, types = KNOWN_LOCATIONS[match]
        center = LatLng(lat, lng)
        half_side = radius / math.sqrt(2)  # square viewport with this half-diagonal
        viewport = (geo.offset_km(center, -half_side, -half_side), geo.offset_km(center, half_side, half_side))
        return ResolvedStop(index=index, query=query, name=match, place_id=place_id, location=center,
                            radius_km=radius, viewport=viewport, types=list(types))

    async def search_text(self, query: str, center: LatLng, radius_km: float) -> list[Place]:
        self.request_count += 1
        self.calls.append(("search_text", query))
        rt = self.config.road_trip
        if query in (rt.route_attraction_query, rt.route_food_query):
            return self._roadside(query == rt.route_food_query, center, radius_km)
        city = query.lower().rsplit(" in ", 1)[-1].strip()
        if any(query.lower() == q.format(name=city).lower() for q in self.config.search.food_queries):
            return [
                Place(id=f"fake_{_seed(name):x}", name=name, location=LatLng(lat, lng),
                      types=(place_type, "restaurant", "food", "point_of_interest"), primary_type=place_type,
                      rating=rating, user_rating_count=reviews, opening_periods=opening_periods(_HOURS.get(place_type, "restaurant")),
                      business_status="OPERATIONAL")
                for name, lat, lng, place_type, rating, reviews in KNOWN_FOOD.get(city, [])
            ]
        return [
            Place(id=f"fake_{_seed(name):x}", name=name, location=LatLng(lat, lng),
                  types=(place_type, "tourist_attraction", "point_of_interest"), primary_type=place_type,
                  rating=4.7, user_rating_count=reviews, opening_periods=opening_periods("day"),
                  business_status="OPERATIONAL")
            for name, lat, lng, place_type, reviews in KNOWN_LANDMARKS.get(city, [])
        ]

    def _roadside(self, food: bool, center: LatLng, radius_km: float) -> list[Place]:
        """What a text search along a highway finds: a few well-known roadside sights or local restaurants
        (think Cadillac Ranch or the Big Texan), the same ones for the same spot."""
        rng = random.Random(_seed("roadside", food, round(center.lat, 3), round(center.lng, 3)))
        kind, hours = ("american_restaurant", "restaurant") if food else ("tourist_attraction", "day")
        places = []
        for i in range(3):
            location = geo.offset_km(center, rng.uniform(-0.5, 0.5) * radius_km, rng.uniform(-0.5, 0.5) * radius_km)
            name = f"{rng.choice(_ADJECTIVES)} {'Diner' if food else 'Roadside Landmark'} {i + 1}"
            places.append(Place(
                id=f"fake_{_seed(name, round(location.lat, 5), round(location.lng, 5)):x}", name=name,
                location=location, types=(kind, "restaurant" if food else "point_of_interest", "establishment"),
                primary_type=kind, rating=round(rng.uniform(4.4, 4.8), 1), user_rating_count=rng.randint(2000, 30000),
                opening_periods=opening_periods(hours), business_status="OPERATIONAL", address=f"{i + 1} Route 66",
            ))
        return places

    async def search_nearby(self, center: LatLng, radius_km: float, included_types: list[str]) -> list[Place]:
        self.request_count += 1
        self.calls.append(("search_nearby", (center, radius_km, tuple(included_types))))
        rng = random.Random(_seed(round(center.lat, 4), round(center.lng, 4), tuple(included_types)))
        places = []
        for i in range(self.results_per_call):
            place_type = rng.choice(included_types)
            r = radius_km * math.sqrt(rng.random())
            angle = rng.uniform(0, 2 * math.pi)
            location = geo.offset_km(center, r * math.cos(angle), r * math.sin(angle))
            name = f"{rng.choice(_ADJECTIVES)} {place_type.replace('_', ' ').title()} {i + 1}"
            places.append(Place(
                id=f"fake_{_seed(name, round(location.lat, 5), round(location.lng, 5)):x}",
                name=name,
                location=location,
                types=(place_type, "point_of_interest", "establishment"),
                primary_type=place_type,
                rating=round(rng.uniform(3.2, 4.9), 1),
                user_rating_count=int(rng.lognormvariate(6, 1.5)),
                opening_periods=opening_periods(_HOURS.get(place_type, "day")),
                business_status="OPERATIONAL",
                address=f"{i + 1} Fake St, Town {center.lat:.1f}/{center.lng:.1f}, ST 00000, USA",
            ))
        return places

    async def compute_leg_routes(
        self, origin: LatLng, destination: LatLng, *, alternatives: bool = False, avoid_highways: bool = False
    ) -> list[Route]:
        """The straight line; alternatives add a route bowed 40 km to one side (10% slower), and avoiding
        highways bows 60 km to the other side at back-road speed."""
        self.request_count += 1
        self.calls.append(("compute_leg_routes", (alternatives, avoid_highways)))
        if avoid_highways:
            return [bowed_route(origin, destination, -60, 70, self.config)]
        routes = [straight_line_route([origin, destination], self.config)]
        if alternatives:
            routes.append(bowed_route(origin, destination, 40, HIGHWAY_KMH / 1.1, self.config))
        return routes

    async def compute_route(self, stops: list[LatLng]) -> Route:
        self.request_count += 1
        self.calls.append(("compute_route", len(stops)))
        return straight_line_route(stops, self.config)
