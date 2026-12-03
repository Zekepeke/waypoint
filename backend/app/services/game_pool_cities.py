"""The cities the guessing game's pool is drawn from (app/services/game_pool.py): spread over every inhabited
continent, each well covered by Wikipedia and Commons so its famous places have free photos.

Coordinates are the city's center (landmarks are searched within radius_km of it). `aliases` are other names a player
may type for the city bonus (and that the city lookup accepts); `country_names` are other spellings of the country the
place search may use ("Türkiye"). `place_id` is the city's verified area id when known (the ones also used by the
location fallbacks in recommendation_system/api/locations.py); the rest are looked up when seeding, and the seeding
report lists any that weren't found, to fill in here by hand.

Adding a city is a line here, then running scripts/seed_game_pool.py --cities "<name>".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class PoolCity:
    name: str
    country: str
    lat: float
    lng: float
    aliases: tuple[str, ...] = ()
    country_names: tuple[str, ...] = ()
    place_id: Optional[str] = None
    radius_km: float = 6.0


UK = ("UK", "Great Britain", "England", "Scotland")
US = ("USA", "United States of America")

CITIES: list[PoolCity] = [
    # Europe
    PoolCity("Paris", "France", 48.8566, 2.3522, place_id="osm_R71525"),
    PoolCity("Rome", "Italy", 41.8933, 12.4829, ("Roma",), place_id="osm_R41485"),
    PoolCity("Barcelona", "Spain", 41.3874, 2.1686, place_id="osm_R347950"),
    PoolCity("London", "United Kingdom", 51.5074, -0.1278, country_names=UK, place_id="osm_R175342"),
    PoolCity("Amsterdam", "Netherlands", 52.3676, 4.9041, country_names=("The Netherlands",)),
    PoolCity("Prague", "Czechia", 50.0875, 14.4213, ("Praha",), ("Czech Republic",)),
    PoolCity("Istanbul", "Turkey", 41.0082, 28.9784, ("İstanbul", "Constantinople"), ("Türkiye", "Turkiye")),
    PoolCity("Athens", "Greece", 37.9838, 23.7275, ("Athina",)),
    PoolCity("Lisbon", "Portugal", 38.7223, -9.1393, ("Lisboa",)),
    PoolCity("Vienna", "Austria", 48.2082, 16.3738, ("Wien",)),
    PoolCity("Berlin", "Germany", 52.5200, 13.4050),
    PoolCity("Budapest", "Hungary", 47.4979, 19.0402),
    PoolCity("Edinburgh", "United Kingdom", 55.9533, -3.1883, country_names=UK),
    PoolCity("Florence", "Italy", 43.7696, 11.2558, ("Firenze",)),
    PoolCity("Venice", "Italy", 45.4408, 12.3155, ("Venezia",), radius_km=4.0),
    PoolCity("Copenhagen", "Denmark", 55.6761, 12.5683, ("København",)),
    PoolCity("Dubrovnik", "Croatia", 42.6507, 18.0944, radius_km=4.0),
    PoolCity("Seville", "Spain", 37.3891, -5.9845, ("Sevilla",)),
    # Asia
    PoolCity("Tokyo", "Japan", 35.6762, 139.6503, place_id="osm_R1543125", radius_km=10.0),
    PoolCity("Kyoto", "Japan", 35.0116, 135.7681, radius_km=8.0),
    PoolCity("Beijing", "China", 39.9042, 116.4074, ("Peking",), radius_km=10.0),
    PoolCity("Shanghai", "China", 31.2304, 121.4737),
    PoolCity("Seoul", "South Korea", 37.5665, 126.9780, country_names=("Korea", "Republic of Korea")),
    PoolCity("Bangkok", "Thailand", 13.7563, 100.5018),
    PoolCity("Singapore", "Singapore", 1.2903, 103.8519),
    PoolCity("Hanoi", "Vietnam", 21.0278, 105.8342, ("Ha Noi", "Hà Nội"), ("Viet Nam",)),
    PoolCity("Delhi", "India", 28.6139, 77.2090, ("New Delhi",), radius_km=10.0),
    PoolCity("Agra", "India", 27.1767, 78.0081),
    PoolCity("Dubai", "United Arab Emirates", 25.2048, 55.2708, country_names=("UAE",), radius_km=10.0),
    PoolCity("Kathmandu", "Nepal", 27.7172, 85.3240),
    PoolCity("Siem Reap", "Cambodia", 13.3633, 103.8564, radius_km=10.0),
    PoolCity("Kuala Lumpur", "Malaysia", 3.1390, 101.6869, ("KL",)),
    # Africa
    PoolCity("Cairo", "Egypt", 30.0444, 31.2357, radius_km=10.0),
    PoolCity("Marrakesh", "Morocco", 31.6295, -7.9811, ("Marrakech",)),
    PoolCity("Fez", "Morocco", 34.0181, -5.0078, ("Fès", "Fes")),
    PoolCity("Cape Town", "South Africa", -33.9249, 18.4241, radius_km=10.0),
    PoolCity("Nairobi", "Kenya", -1.2921, 36.8219),
    PoolCity("Addis Ababa", "Ethiopia", 9.0300, 38.7400),
    PoolCity("Zanzibar City", "Tanzania", -6.1659, 39.2026, ("Zanzibar", "Stone Town"), radius_km=4.0),
    # The Americas
    PoolCity("New York", "United States", 40.7128, -74.0060, ("New York City", "NYC"), US, place_id="osm_R175905"),
    PoolCity("San Francisco", "United States", 37.7749, -122.4194, ("SF",), US, place_id="osm_R111968"),
    PoolCity("Washington", "United States", 38.8895, -77.0353, ("Washington, D.C.", "Washington DC", "DC"), US),
    PoolCity("Chicago", "United States", 41.8781, -87.6298, country_names=US, place_id="osm_R122604"),
    PoolCity("Los Angeles", "United States", 34.0522, -118.2437, ("LA",), US, place_id="osm_R207359",
             radius_km=10.0),
    PoolCity("Mexico City", "Mexico", 19.4326, -99.1332, ("Ciudad de México", "CDMX"), radius_km=8.0),
    PoolCity("Havana", "Cuba", 23.1136, -82.3666, ("La Habana",)),
    PoolCity("Rio de Janeiro", "Brazil", -22.9068, -43.1729, ("Rio",), ("Brasil",), radius_km=10.0),
    PoolCity("Buenos Aires", "Argentina", -34.6037, -58.3816),
    PoolCity("Lima", "Peru", -12.0464, -77.0428, country_names=("Perú",)),
    # The place search offers Cusco's province (which is the city and its outskirts), not the city itself.
    PoolCity("Cusco", "Peru", -13.5319, -71.9675, ("Cuzco",), ("Perú",), place_id="osm_R1923702"),
    PoolCity("Quebec City", "Canada", 46.8139, -71.2080, ("Québec", "Quebec")),
    PoolCity("Vancouver", "Canada", 49.2827, -123.1207),
    PoolCity("Cartagena", "Colombia", 10.3910, -75.4794),
    PoolCity("Santiago", "Chile", -33.4489, -70.6693),
    # Oceania
    PoolCity("Sydney", "Australia", -33.8688, 151.2093, place_id="osm_R5750005"),
    PoolCity("Melbourne", "Australia", -37.8136, 144.9631),
    PoolCity("Auckland", "New Zealand", -36.8485, 174.7633, country_names=("Aotearoa",)),
]
