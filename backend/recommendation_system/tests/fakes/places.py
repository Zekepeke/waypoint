"""Offline PlacesClient: deterministic synthetic places, so tests and `manual/cli.py --fake` need no network.

The same circle + types always yields the same places, so results are reproducible.
"""

from __future__ import annotations

import hashlib
import math
import random
from typing import Any, Optional

from recommendation_system import geo
from recommendation_system.places.wikimedia import is_region
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route, RouteLeg

# Verified areas the fake autocomplete offers: name -> (lat, lng, viewport half-diagonal km, description, types).
CITY = ["city", "administrative"]
PARK = ["national_park", "natural.protected_area"]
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
    "Durango": (37.2753, -107.8801, 10.0, "Durango, CO, USA", CITY),
}
COUNTRY_CODES = {"Spain": "es", "France": "fr", "Australia": "au", "Japan": "jp", "USA": "us"}


def _country_near(point: LatLng) -> str:
    """The country of the nearest known location (synthetic places need one for local cuisine)."""
    name = min(KNOWN_LOCATIONS, key=lambda n: geo.haversine_km(point, LatLng(*KNOWN_LOCATIONS[n][:2])))
    return COUNTRY_CODES.get(KNOWN_LOCATIONS[name][3].rsplit(", ", 1)[-1], "us")


# A business sharing a city's name: never offered by autocomplete, rejected if sent anyway.
STADIUM_ID = "fake_spotify_camp_nou"


def place_id_for(name: str) -> str:
    return "fake_" + name.lower().replace(" ", "_")

# Real headline sights, so offline runs show landmark search finding them: (name, wikidata, lat, lng, type,
# sitelinks), roughly their real Wikidata numbers.
KNOWN_LANDMARKS: dict[str, list[tuple[str, str, float, float, str, int]]] = {
    "Barcelona": [
        ("Sagrada Família", "Q48435", 41.4036, 2.1744, "church", 109),
        ("Park Güell", "Q212867", 41.4145, 2.1527, "park", 55),
        ("Casa Batlló", "Q461371", 41.3916, 2.1649, "tourist_attraction", 51),
        ("Casa Milà", "Q207870", 41.3954, 2.1620, "tourist_attraction", 52),
        ("Barcelona Cathedral", "Q17155", 41.3840, 2.1762, "church", 44),
        ("Montjuïc Castle", "Q1932311", 41.3634, 2.1658, "historical_landmark", 20),
    ],
    "Grand Canyon National Park": [
        ("Mather Point", "Q6787234", 36.0617, -112.1078, "observation_deck", 6),
        ("Desert View Watchtower", "Q5264377", 36.0441, -111.8264, "historical_landmark", 9),
        ("El Tovar Hotel", "Q5352416", 36.0579, -112.1370, "tourist_attraction", 8),
        ("Bright Angel Trail", "Q4967657", 36.0570, -112.1438, "hiking_area", 10),
    ],
    "Yosemite National Park": [
        ("El Capitan", "Q1124852", 37.7341, -119.6377, "natural_feature", 45),
        ("Half Dome", "Q925252", 37.7459, -119.5332, "natural_feature", 40),
        ("Yosemite Falls", "Q491677", 37.7566, -119.5969, "natural_feature", 30),
    ],
}

# Restaurants famous enough for Wikipedia, which the landmark search also finds: (name, wikidata, lat, lng,
# primary type, sitelinks).
KNOWN_FOOD: dict[str, list[tuple[str, str, float, float, str, int]]] = {
    "Barcelona": [
        ("Els Quatre Gats", "Q1361624", 41.3858, 2.1736, "spanish_restaurant", 8),
        ("7 Portes", "Q11939187", 41.3820, 2.1830, "spanish_restaurant", 3),
        ("Granja M. Viader", "Q11930364", 41.3833, 2.1716, "cafe", 3),
    ],
}

# (south, west, north, east): the contiguous states, Alaska and Hawaii, which KNOWN_DESTINATIONS covers.
US_BOXES: tuple[tuple[float, float, float, float], ...] = (
    (24.0, -125.5, 49.9, -66.5), (51.0, -170.0, 72.0, -129.0), (18.5, -161.0, 22.5, -154.0))

# Cities, parks and landmarks worth a trip of their own, roughly with their real Wikidata fame (Wikipedia editions):
# what search_destinations finds, as the Wikidata query does. (name, wikidata, lat, lng, type, sitelinks, description)
KNOWN_DESTINATIONS: list[tuple[str, str, float, float, str, int, str]] = [
    ("Oklahoma City", "Q34863", 35.4676, -97.5164, "city", 130, "capital city of Oklahoma, United States"),
    ("Amarillo", "Q128306", 35.2220, -101.8313, "city", 62, "city in Texas, United States"),
    ("Lubbock", "Q16739", 33.5779, -101.8552, "city", 70, "city in Texas, United States"),
    ("Albuquerque", "Q34804", 35.0844, -106.6504, "city", 138, "city and county seat in New Mexico, United States"),
    ("Santa Fe", "Q38555", 35.6870, -105.9378, "city", 138, "capital city of New Mexico, United States"),
    ("Carlsbad Caverns National Park", "Q205469", 32.1479, -104.5567, "national_park", 51,
     "national park in New Mexico, United States"),
    ("Mesa Verde National Park", "Q237128", 37.2309, -108.4618, "national_park", 60,
     "national park in Colorado, United States"),
    ("Denver", "Q16554", 39.7392, -104.9903, "city", 180, "capital city of Colorado, United States"),
    ("Fort Worth", "Q16568", 32.7555, -97.3308, "city", 100, "city in Texas, United States"),
    ("Austin", "Q16559", 30.2672, -97.7431, "city", 190, "capital city of Texas, United States"),
    ("Phoenix", "Q16556", 33.4484, -112.0740, "city", 190, "capital city of Arizona, United States"),
    ("Flagstaff", "Q79866", 35.1983, -111.6513, "city", 60, "city in Arizona, United States"),
    ("Las Vegas", "Q23768", 36.1699, -115.1398, "city", 190, "city in Nevada, United States"),
    ("Joshua Tree National Park", "Q179100", 33.8734, -115.9010, "national_park", 60,
     "national park in California, United States"),
    ("San Francisco", "Q62", 37.7749, -122.4194, "city", 250, "city in California, United States"),
    ("Fresno", "Q49240", 36.7378, -119.7871, "city", 90, "city in California, United States"),
    ("Indianapolis", "Q6346", 39.7684, -86.1581, "city", 160, "capital city of Indiana, United States"),
    ("Milwaukee", "Q37836", 43.0389, -87.9065, "city", 150, "city in Wisconsin, United States"),
    ("Cincinnati", "Q43196", 39.1031, -84.5120, "city", 150, "city in Ohio, United States"),
    ("Lyon", "Q456", 45.7640, 4.8357, "city", 200, "city in France"),
    ("Girona", "Q8783", 41.9794, 2.8214, "city", 90, "city in Catalonia, Spain"),
    ("Manhattan (Kansas)", "Q500123", 39.1836, -96.5717, "city", 46, "city in Kansas, United States"),
    ("Montserrat", "Q9253", 41.5934, 1.8370, "tourist_attraction", 55, "mountain range in Catalonia, Spain"),
    # Not places to go, or too small to be worth a trip of their own: the query's own filters drop these.
    ("Bernalillo County", "Q61000", 35.0, -106.6, "city", 59, "county in New Mexico, United States"),
    ("Old Route 66 Museum", "Q99999999", 35.3, -102.4, "tourist_attraction", 6, "museum in Texas"),
]

# People living in the fake cities, roughly, so the "big city or something to see" rule has something to work on.
_POPULATION = {"Oklahoma City": 700_000, "Amarillo": 200_000, "Lubbock": 260_000, "Albuquerque": 560_000,
               "Santa Fe": 90_000, "Denver": 710_000, "Fort Worth": 960_000, "Austin": 960_000, "Phoenix": 1_600_000,
               "Flagstaff": 77_000, "Las Vegas": 640_000, "San Francisco": 870_000, "Fresno": 540_000,
               "Indianapolis": 880_000, "Milwaukee": 570_000, "Cincinnati": 310_000, "Lyon": 520_000,
               "Girona": 103_000, "Manhattan (Kansas)": 54_000}

# What OSM says Barcelona's restaurants serve, sampled (cuisine-less "restaurant" included: most have no tag).
_CUISINES = ["restaurant", "restaurant", "restaurant", "tapas_restaurant", "spanish_restaurant", "italian_restaurant",
             "japanese_restaurant", "american_restaurant", "mexican_restaurant", "pizza_restaurant"]

# Specific places a traveler might want as must-visits, found by name (search_places, like Photon) and loaded
# by the OSM id that returns (place_details, like Geoapify): (name, OSM id, Wikidata id or None, lat, lng,
# Waypoint type or None, address). A place with a Wikidata id loads under it, as the real client does, so the
# Sagrada Família here is the same candidate the landmark search finds.
KNOWN_POIS: list[tuple[str, str, Optional[str], float, float, Optional[str], str]] = [
    ("Sagrada Família", "osm_W23762981", "Q48435", 41.4036, 2.1744, "church", "Carrer de Mallorca, 401, Barcelona, Spain"),
    ("Park Güell", "osm_W24371488", "Q212867", 41.4145, 2.1527, "park", "Carrer d'Olot, Barcelona, Spain"),
    ("Casa Batlló", "osm_W27063412", "Q461371", 41.3916, 2.1649, "tourist_attraction", "Passeig de Gràcia, 43, Barcelona, Spain"),
    # A tiny shop OSM types as nothing Waypoint plans: only a must-visit would ever schedule it.
    ("Llibreria Petita", "osm_N9000001", None, 41.3829, 2.1760, None, "Carrer de la Llibreteria, 7, Barcelona, Spain"),
    ("Quimet & Quimet", "osm_N9000002", None, 41.3743, 2.1644, "tapas_restaurant", "Carrer del Poeta Cabanyes, 25, Barcelona, Spain"),
    # Just past Barcelona's own bounds, in Sant Cugat: only on the trip thanks to the destination buffer.
    ("Monestir de Sant Cugat", "osm_W9000003", None, 41.4736, 2.0857, "church", "Plaça d'Octavià, Sant Cugat del Vallès, Spain"),
    ("Eiffel Tower", "osm_W5013364", "Q243", 48.8584, 2.2945, "tourist_attraction", "Champ de Mars, Paris, France"),
    ("Santa Monica Pier", "osm_W9000004", "Q1150897", 34.0094, -118.4973, "tourist_attraction", "200 Santa Monica Pier, Santa Monica, CA, USA"),
    ("Cadillac Ranch", "osm_N9000005", "Q1026090", 35.1872, -101.9871, "tourist_attraction", "13651 I-40 Frontage Rd, Amarillo, TX, USA"),
    ("Reunion Tower", "osm_W9000006", "Q1336906", 32.7755, -96.8089, "observation_deck", "300 Reunion Blvd E, Dallas, TX, USA"),
]


def poi_id(name: str) -> str:
    """The id a must-visit search returns for a known place (its OSM element)."""
    return next(osm for n, osm, *_ in KNOWN_POIS if n == name)


def _poi(entry: tuple[str, str, Optional[str], float, float, Optional[str], str], details: bool) -> Place:
    """A search result (details=False: OSM id, OSM tag as the type) or its place details (details=True:
    Wikidata id when it has one, Waypoint types, hours)."""
    name, osm, qid, lat, lng, kind, address = entry
    location = LatLng(lat, lng)
    if not details:
        return Place(id=osm, name=name, location=location, types=(f"tourism.{kind or 'yes'}",), primary_type=kind,
                     address=address)
    return Place(id=f"wd_{qid}" if qid else osm, name=name, location=location, types=(kind,) if kind else (),
                 primary_type=kind, wikidata=qid, address=address, country_code=_country_near(location),
                 opening_periods=opening_periods(_HOURS.get(kind or "", "day")))


_ADJECTIVES = ["Old", "Royal", "Grand", "Little", "Golden", "Hidden", "Central", "North", "Riverside", "Sunset",
               "Blue", "Historic", "Modern", "Secret", "Upper", "Harbor"]

# type -> opening periods builder key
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
                                types=["sport.stadium", "building"])
        match = next((name for name in KNOWN_LOCATIONS if place_id_for(name) == place_id), None)
        if match is None:
            return None
        lat, lng, radius, _, types = KNOWN_LOCATIONS[match]
        center = LatLng(lat, lng)
        half_side = radius / math.sqrt(2)  # square viewport with this half-diagonal
        viewport = (geo.offset_km(center, -half_side, -half_side), geo.offset_km(center, half_side, half_side))
        return ResolvedStop(index=index, query=query, name=match, place_id=place_id, location=center,
                            radius_km=radius, viewport=viewport, types=list(types) + ["area"],
                            country_code=_country_near(center))

    async def stored_destinations_cover(self, *points: LatLng) -> bool:
        """The United States: the offline stand-in for the stored list knows US places only, so elsewhere is
        uncovered (as an area the real list has nothing near is)."""
        return all(any(s <= p.lat <= n and w <= p.lng <= e for s, w, n, e in US_BOXES) for p in points)

    async def search_destinations(self, center: LatLng, radius_km: float) -> list[Place]:
        """Offline stand-in for the wide Wikidata query: known cities and parks within radius_km, most famous first.
        Regions and small places are left out here as the real query's filters leave them out."""
        self.request_count += 1
        self.calls.append(("search_destinations", (center, radius_km)))
        cfg = self.config.road_trip.round_trip
        places = [
            Place(id=f"wd_{qid}", name=name, location=LatLng(lat, lng), types=(kind,), primary_type=kind,
                  summary=description, wikidata=qid, notability=links, country_code=_country_near(LatLng(lat, lng)),
                  population=_POPULATION.get(name))
            for name, qid, lat, lng, kind, links, description in KNOWN_DESTINATIONS
            if links >= (cfg.min_sight_notability if kind != "city" else cfg.min_notability) and not is_region(description.lower(), cfg.exclude_descriptions)
            and geo.haversine_km(center, LatLng(lat, lng)) <= radius_km
        ]
        return sorted(places, key=lambda p: -p.notability)

    async def search_landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        """What Wikipedia knows near the point: a known city's real headline sights and famous restaurants,
        or, out on the road, a few notable roadside sights and a famous diner (think Cadillac Ranch or the
        Big Texan), the same ones for the same spot."""
        self.request_count += 1
        self.calls.append(("search_landmarks", (center, radius_km)))
        for city, (lat, lng, half_diag, _, _) in KNOWN_LOCATIONS.items():
            if geo.haversine_km(center, LatLng(lat, lng)) <= half_diag + radius_km and city in KNOWN_LANDMARKS:
                country = _country_near(LatLng(lat, lng))
                sights = [
                    Place(id=f"wd_{qid}", name=name, location=LatLng(plat, plng), types=(kind,), primary_type=kind,
                          wikidata=qid, notability=links, country_code=country,
                          image_url=f"https://commons.example/{qid}.jpg")
                    for name, qid, plat, plng, kind, links in KNOWN_LANDMARKS[city]
                ]
                food = [
                    Place(id=f"wd_{qid}", name=name, location=LatLng(plat, plng), types=(kind,), primary_type=kind,
                          wikidata=qid, notability=links, country_code=country)
                    for name, qid, plat, plng, kind, links in KNOWN_FOOD.get(city, [])
                ]
                return [p for p in sights + food if geo.haversine_km(center, p.location) <= radius_km]
        if any(geo.haversine_km(center, LatLng(lat, lng)) <= half_diag + radius_km
               for lat, lng, half_diag, _, _ in KNOWN_LOCATIONS.values()):
            return []  # a known place without famous sights in this fake
        return self._roadside(center, radius_km)

    async def place_details(self, place_id: str) -> Optional[Place]:
        self.request_count += 1
        self.calls.append(("place_details", place_id))
        entry = next((e for e in KNOWN_POIS if e[1] == place_id), None)
        if entry is not None:
            return _poi(entry, details=True)
        match = next((name for name in KNOWN_LOCATIONS if place_id_for(name) == place_id), None)
        if match is not None:  # a city looked up as a place: an area, not a must-visit
            lat, lng, _, desc, types = KNOWN_LOCATIONS[match]
            return Place(id=place_id, name=match, location=LatLng(lat, lng), types=tuple(types), address=desc,
                         area=True)
        return None

    async def search_places(
        self, query: str, bounds: Optional[tuple[LatLng, LatLng]], near: Optional[LatLng] = None,
    ) -> list[Place]:
        self.request_count += 1
        self.calls.append(("search_places", (query, bounds)))
        needle = query.strip().lower()
        found = [_poi(e, details=False) for e in KNOWN_POIS if needle and needle in e[0].lower()]
        found += [Place(id=place_id_for(name), name=name, location=LatLng(lat, lng), types=tuple(types),
                        address=desc, area=True)
                  for name, (lat, lng, _, desc, types) in KNOWN_LOCATIONS.items() if needle and needle in name.lower()]
        return [p for p in found if bounds is None or geo.within(bounds, p.location)]

    def _roadside(self, center: LatLng, radius_km: float) -> list[Place]:
        rng = random.Random(_seed("roadside", round(center.lat, 3), round(center.lng, 3)))
        places = []
        for i, (kind, label) in enumerate([("tourist_attraction", "Roadside Landmark"),
                                           ("natural_feature", "Canyon Overlook"),
                                           ("american_restaurant", "Diner")]):
            location = geo.offset_km(center, rng.uniform(-0.5, 0.5) * radius_km, rng.uniform(-0.5, 0.5) * radius_km)
            name = f"{rng.choice(_ADJECTIVES)} {label} {i + 1}"
            qid = f"Q{_seed(name, round(location.lat, 5)) % 10**8}"
            places.append(Place(
                id=f"wd_{qid}", name=name, location=location, types=(kind,), primary_type=kind,
                wikidata=qid, notability=rng.randint(4, 30), country_code="us", town="Route 66 Town",
            ))
        return places

    async def search_nearby(self, center: LatLng, radius_km: float, included_types: list[str]) -> list[Place]:
        self.request_count += 1
        self.calls.append(("search_nearby", (center, radius_km, tuple(included_types))))
        rng = random.Random(_seed(round(center.lat, 4), round(center.lng, 4), tuple(included_types)))
        places = []
        country = _country_near(center)
        # Like the real search, a bigger circle finds more places (about one per km², at least
        # results_per_call), up to the per-call result cap.
        meal_types = set(self.config.meal_types())
        mixed = bool(meal_types & set(included_types)) and bool(set(included_types) - meal_types)
        cap = self.config.search.max_activity_results + (self.config.search.max_meal_results if mixed else 0)
        count = min(cap, max(self.results_per_call, round(math.pi * radius_km ** 2)))
        for i in range(count):
            place_type = rng.choice(included_types)
            if place_type == "restaurant":
                place_type = rng.choice(_CUISINES)
            r = radius_km * math.sqrt(rng.random())
            angle = rng.uniform(0, 2 * math.pi)
            location = geo.offset_km(center, r * math.cos(angle), r * math.sin(angle))
            name = f"{rng.choice(_ADJECTIVES)} {place_type.replace('_', ' ').title()} {i + 1}"
            linked = rng.random() < 0.25  # about a quarter of OSM sights carry a wikidata tag
            places.append(Place(
                id=f"osm_N{_seed(name, round(location.lat, 5), round(location.lng, 5)) % 10**10}",
                name=name,
                location=location,
                types=(place_type, "restaurant") if place_type.endswith("_restaurant") else (place_type,),
                primary_type=place_type,
                opening_periods=opening_periods(_HOURS.get(place_type, "restaurant" if "restaurant" in place_type
                                                           else "day")) if rng.random() < 0.6 else None,
                website=f"https://example.com/{i}" if rng.random() < 0.5 else None,
                wikidata=f"Q{rng.randint(10**5, 10**8)}" if linked else None,
                notability=int(rng.lognormvariate(1.5, 1.0)) if linked else 0,
                business_status="OPERATIONAL",
                address=f"{i + 1} Fake St, Town {center.lat:.1f}/{center.lng:.1f}, ST 00000, USA",
                country_code=country,
                town=f"Town {center.lat:.1f}/{center.lng:.1f}",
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
