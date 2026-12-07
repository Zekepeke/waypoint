from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
import re
import unicodedata
from typing import Any, Optional

from app.schemas.flights import AirportLocation
from app.services.flights.call_log import log_call

logger = logging.getLogger(__name__)

# Firebase Firestore collection and document for persistent airport code storage
AIRPORT_CODES_COLLECTION = "system"
AIRPORT_CODES_DOCUMENT = "airport_codes"

_firestore_db: Optional[Any] = None
_sync_lock = asyncio.Lock()
# Saves still running: the event loop keeps only a weak reference to a task, so one nobody holds can be collected
# before it writes.
_pending_saves: set[asyncio.Task[None]] = set()
_initialized = False

# Default starter set of verified city-to-IATA mappings
_DEFAULT_CITY_IATA: dict[str, str] = {
    "chicago": "CHI",
    "london": "LON",
    "new york": "NYC",
    "paris": "PAR",
    "tokyo": "TYO",
    "rome": "ROM",
    "milan": "MIL",
    "washington": "WAS",
    "san francisco": "SFO",
    "los angeles": "LAX",
    "miami": "MIA",
    "athens": "ATH",
    "berlin": "BER",
    "madrid": "MAD",
    "barcelona": "BCN",
    "toronto": "YYZ",
    "vancouver": "YVR",
    "seattle": "SEA",
    "boston": "BOS",
    "denver": "DEN",
    "atlanta": "ATL",
    "orlando": "MCO",
    "las vegas": "LAS",
    "dallas": "DFW",
    "houston": "IAH",
    "austin": "AUS",
    "honolulu": "HNL",
    "indianapolis": "IND",
    "west lafayette": "IND",
    "lafayette": "IND",
    "amsterdam": "AMS",
    "dublin": "DUB",
    "frankfurt": "FRA",
    "munich": "MUC",
    "vienna": "VIE",
    "zurich": "ZRH",
    "sydney": "SYD",
    "melbourne": "MEL",
    "singapore": "SIN",
    "bangkok": "BKK",
    "dubai": "DXB",
    "phoenix": "PHX",
    "scottsdale": "PHX",
    "flagstaff": "FLG",
    "prescott": "PRC",
    "tucson": "TUS",
    "calgary": "YYC",
    "edmonton": "YEG",
    "montreal": "YUL",
    "ottawa": "YOW",
    "quebec": "YQB",
    "quebec city": "YQB",
    "victoria": "YYJ",
    "reno": "RNO",
    "sacramento": "SMF",
    "san jose": "SJC",
    "oakland": "OAK",
    "burbank": "BUR",
    "santa ana": "SNA",
    "orange county": "SNA",
    "ontario": "ONT",
    "palm springs": "PSP",
    "santa barbara": "SBA",
    "monterey": "MRY",
    "fresno": "FAT",
    "aspen": "ASE",
    "vail": "EGE",
    "colorado springs": "COS",
    "jackson": "JAC",
    "jackson hole": "JAC",
    "bozeman": "BZN",
    "boise": "BOI",
    "albuquerque": "ABQ",
    "santa fe": "SAF",
    "salt lake city": "SLC",
    "nashville": "BNA",
    "new orleans": "MSY",
    "memphis": "MEM",
    "st louis": "STL",
    "kansas city": "MCI",
    "milwaukee": "MKE",
    "cleveland": "CLE",
    "columbus": "CMH",
    "cincinnati": "CVG",
    "pittsburgh": "PIT",
    "buffalo": "BUF",
    "rochester": "ROC",
    "syracuse": "SYR",
    "albany": "ALB",
    "providence": "PVD",
    "burlington": "BTV",
    "portland": "PDX",
    "raleigh": "RDU",
    "charleston": "CHS",
    "savannah": "SAV",
    "jacksonville": "JAX",
    "fort myers": "RSW",
    "sarasota": "SRQ",
    "key west": "EYW",
    "fort lauderdale": "FLL",
    "san diego": "SAN",
    "tampa": "TPA",
    "baltimore": "BWI",
    "maui": "OGG",
    "kahului": "OGG",
    "kona": "KOA",
    "lihue": "LIH",
    "kauai": "LIH",
    "manchester": "MAN",
    "birmingham": "BHX",
    "edinburgh": "EDI",
    "glasgow": "GLA",
    "girona": "GRO",
    "valencia": "VLC",
    "seville": "SVQ",
    "malaga": "AGP",
    "bilbao": "BIO",
    "palma": "PMI",
    "mallorca": "PMI",
    "ibiza": "IBZ",
    "florence": "FLR",
    "pisa": "PSA",
    "bologna": "BLQ",
    "venice": "VCE",
    "naples": "NAP",
    "catania": "CTA",
    "palermo": "PMO",
    "nice": "NCE",
    "marseille": "MRS",
    "lyon": "LYS",
    "lisbon": "LIS",
    "porto": "OPO",
    "faro": "FAO",
    "hamburg": "HAM",
    "dusseldorf": "DUS",
    "cologne": "CGN",
    "stuttgart": "STR",
    "brussels": "BRU",
    "copenhagen": "CPH",
    "stockholm": "ARN",
    "oslo": "OSL",
    "helsinki": "HEL",
    "prague": "PRG",
    "budapest": "BUD",
    "warsaw": "WAW",
    "krakow": "KRK",
    "santorini": "JTR",
    "mykonos": "JMK",
    "heraklion": "HER",
    "crete": "HER",
    "osaka": "KIX",
    "sapporo": "CTS",
    "fukuoka": "FUK",
    "seoul": "ICN",
    "hong kong": "HKG",
    "taipei": "TPE",
    "brisbane": "BNE",
    "gold coast": "OOL",
    "cairns": "CNS",
    "perth": "PER",
    "auckland": "AKL",
    "queenstown": "ZQN",
    "cancun": "CUN",
    "mexico city": "MEX",
    "cabo san lucas": "SJD",
    "puerto vallarta": "PVR",
    "san jose costa rica": "SJO",
    # Central America and the Caribbean. A country stands for its main international airport only where there is
    # one clear one.
    "guatemala city": "GUA",
    "guatemala": "GUA",
    "antigua guatemala": "GUA",
    "belize city": "BZE",
    "belize": "BZE",
    "san salvador": "SAL",
    "el salvador": "SAL",
    "costa rica": "SJO",
    "havana": "HAV",
    "san juan": "SJU",
    "punta cana": "PUJ",
    "nassau": "NAS",
    "montego bay": "MBJ",
    # Mexico: Tulum and Playa del Carmen are flown to through Cancún.
    "tulum": "CUN",
    "playa del carmen": "CUN",
    "guadalajara": "GDL",
    "oaxaca": "OAX",
    # South America
    "bogota": "BOG",
    "medellin": "MDE",
    "cartagena": "CTG",
    "lima": "LIM",
    "cusco": "CUZ",
    "quito": "UIO",
    "buenos aires": "EZE",
    "rio de janeiro": "GIG",
    "sao paulo": "GRU",
    # Elsewhere, often asked for
    "reykjavik": "KEF",
    "istanbul": "IST",
    "marrakech": "RAK",
    "cairo": "CAI",
    "cape town": "CPT",
    "bali": "DPS",
    "denpasar": "DPS",
    "hanoi": "HAN",
    "ho chi minh city": "SGN",
    # Places in the premade trips that are flown to through a nearby city's airport
    "kyoto": "KIX",
    "amalfi": "NAP",
    "siena": "FLR",
    "sintra": "LIS",
    "santa monica": "LAX",
    "yosemite valley": "FAT",
    "tulsa": "TUL",
    "oklahoma city": "OKC",
    "amarillo": "AMA",
    "great smoky mountains national park": "TYS",
    "gatlinburg": "TYS",
    "knoxville": "TYS",
}

# Default details (name, coordinates, city) for major airports
_DEFAULT_AIRPORT_DETAILS: dict[str, dict[str, Any]] = {
    "ORD": {"name": "O'Hare International Airport", "city": "Chicago", "lat": 41.9742, "lng": -87.9073, "is_hub": True},
    "MDW": {"name": "Chicago Midway International Airport", "city": "Chicago", "lat": 41.7868, "lng": -87.7522},
    "CHI": {"name": "Chicago All Airports", "city": "Chicago", "lat": 41.9742, "lng": -87.9073, "is_hub": True},
    "JFK": {"name": "John F. Kennedy International Airport", "city": "New York", "lat": 40.6413, "lng": -73.7781, "is_hub": True},
    "EWR": {"name": "Newark Liberty International Airport", "city": "New York", "lat": 40.6895, "lng": -74.1745, "is_hub": True},
    "LGA": {"name": "LaGuardia Airport", "city": "New York", "lat": 40.7769, "lng": -73.8740},
    "NYC": {"name": "New York All Airports", "city": "New York", "lat": 40.6413, "lng": -73.7781, "is_hub": True},
    "LHR": {"name": "Heathrow Airport", "city": "London", "lat": 51.4700, "lng": -0.4543, "is_hub": True},
    "LGW": {"name": "Gatwick Airport", "city": "London", "lat": 51.1537, "lng": -0.1821, "is_hub": True},
    "STN": {"name": "London Stansted Airport", "city": "London", "lat": 51.8860, "lng": 0.2389},
    "LTN": {"name": "London Luton Airport", "city": "London", "lat": 51.8747, "lng": -0.3683},
    "LCY": {"name": "London City Airport", "city": "London", "lat": 51.5048, "lng": 0.0495},
    "LON": {"name": "London All Airports", "city": "London", "lat": 51.4700, "lng": -0.4543, "is_hub": True},
    "CDG": {"name": "Charles de Gaulle Airport", "city": "Paris", "lat": 49.0097, "lng": 2.5479, "is_hub": True},
    "ORY": {"name": "Orly Airport", "city": "Paris", "lat": 48.7262, "lng": 2.3652},
    "PAR": {"name": "Paris All Airports", "city": "Paris", "lat": 49.0097, "lng": 2.5479, "is_hub": True},
    "HND": {"name": "Tokyo Haneda Airport", "city": "Tokyo", "lat": 35.5494, "lng": 139.7798, "is_hub": True},
    "NRT": {"name": "Narita International Airport", "city": "Tokyo", "lat": 35.7720, "lng": 140.3929, "is_hub": True},
    "TYO": {"name": "Tokyo All Airports", "city": "Tokyo", "lat": 35.5494, "lng": 139.7798, "is_hub": True},
    "SFO": {"name": "San Francisco International Airport", "city": "San Francisco", "lat": 37.6213, "lng": -122.3790, "is_hub": True},
    "LAX": {"name": "Los Angeles International Airport", "city": "Los Angeles", "lat": 33.9416, "lng": -118.4085, "is_hub": True},
    "FCO": {"name": "Leonardo da Vinci–Fiumicino Airport", "city": "Rome", "lat": 41.8003, "lng": 12.2389, "is_hub": True},
    "ROM": {"name": "Rome All Airports", "city": "Rome", "lat": 41.8003, "lng": 12.2389, "is_hub": True},
    "BCN": {"name": "Josep Tarradellas Barcelona-El Prat Airport", "city": "Barcelona", "lat": 41.2974, "lng": 2.0833, "is_hub": True},
    "MAD": {"name": "Adolfo Suárez Madrid–Barajas Airport", "city": "Madrid", "lat": 40.4839, "lng": -3.5680, "is_hub": True},
    "DFW": {"name": "Dallas/Fort Worth International Airport", "city": "Dallas", "lat": 32.8998, "lng": -97.0403, "is_hub": True},
    "ATL": {"name": "Hartsfield–Jackson Atlanta International Airport", "city": "Atlanta", "lat": 33.6407, "lng": -84.4277, "is_hub": True},
    "MIA": {"name": "Miami International Airport", "city": "Miami", "lat": 25.7959, "lng": -80.2870, "is_hub": True},
    "SEA": {"name": "Seattle–Tacoma International Airport", "city": "Seattle", "lat": 47.4502, "lng": -122.3088, "is_hub": True},
    "BOS": {"name": "Boston Logan International Airport", "city": "Boston", "lat": 42.3656, "lng": -71.0096, "is_hub": True},
    "DEN": {"name": "Denver International Airport", "city": "Denver", "lat": 39.8561, "lng": -104.6737, "is_hub": True},
    "LAS": {"name": "Harry Reid International Airport", "city": "Las Vegas", "lat": 36.0840, "lng": -115.1537, "is_hub": True},
    "IAD": {"name": "Washington Dulles International Airport", "city": "Washington", "lat": 38.9531, "lng": -77.4565, "is_hub": True},
    "DCA": {"name": "Ronald Reagan Washington National Airport", "city": "Washington", "lat": 38.8512, "lng": -77.0402},
    "WAS": {"name": "Washington All Airports", "city": "Washington", "lat": 38.9531, "lng": -77.4565, "is_hub": True},
    "IND": {"name": "Indianapolis International Airport", "city": "Indianapolis", "lat": 39.7173, "lng": -86.2944, "is_hub": True},
    "MCO": {"name": "Orlando International Airport", "city": "Orlando", "lat": 28.4312, "lng": -81.3081, "is_hub": True},
    "HNL": {"name": "Daniel K. Inouye International Airport", "city": "Honolulu", "lat": 21.3187, "lng": -157.9224, "is_hub": True},
    "SYD": {"name": "Sydney Kingsford Smith Airport", "city": "Sydney", "lat": -33.9399, "lng": 151.1753, "is_hub": True},
    "MEL": {"name": "Melbourne Airport", "city": "Melbourne", "lat": -37.6690, "lng": 144.8410, "is_hub": True},
    "AMS": {"name": "Amsterdam Airport Schiphol", "city": "Amsterdam", "lat": 52.3105, "lng": 4.7683, "is_hub": True},
    "FRA": {"name": "Frankfurt Airport", "city": "Frankfurt", "lat": 50.0379, "lng": 8.5622, "is_hub": True},
    "MUC": {"name": "Munich Airport", "city": "Munich", "lat": 48.3537, "lng": 11.7750, "is_hub": True},
    "BER": {"name": "Berlin Brandenburg Airport", "city": "Berlin", "lat": 52.3667, "lng": 13.5033, "is_hub": True},
    "DUB": {"name": "Dublin Airport", "city": "Dublin", "lat": 53.4264, "lng": -6.2499, "is_hub": True},
    "VIE": {"name": "Vienna International Airport", "city": "Vienna", "lat": 48.1103, "lng": 16.5697, "is_hub": True},
    "ZRH": {"name": "Zurich Airport", "city": "Zurich", "lat": 47.4582, "lng": 8.5555, "is_hub": True},
    "ATH": {"name": "Athens International Airport", "city": "Athens", "lat": 37.9364, "lng": 23.9445, "is_hub": True},
    "MXP": {"name": "Milan Malpensa Airport", "city": "Milan", "lat": 45.6301, "lng": 8.7255, "is_hub": True},
    "LIN": {"name": "Milan Linate Airport", "city": "Milan", "lat": 45.4451, "lng": 9.2767},
    "MIL": {"name": "Milan All Airports", "city": "Milan", "lat": 45.6301, "lng": 8.7255, "is_hub": True},
    "IAH": {"name": "George Bush Intercontinental Airport", "city": "Houston", "lat": 29.9902, "lng": -95.3368, "is_hub": True},
    "HOU": {"name": "William P. Hobby Airport", "city": "Houston", "lat": 29.6454, "lng": -95.2789},
    "AUS": {"name": "Austin-Bergstrom International Airport", "city": "Austin", "lat": 30.1975, "lng": -97.6664, "is_hub": True},
    "PHL": {"name": "Philadelphia International Airport", "city": "Philadelphia", "lat": 39.8729, "lng": -75.2437, "is_hub": True},
    "CLT": {"name": "Charlotte Douglas International Airport", "city": "Charlotte", "lat": 35.2144, "lng": -80.9473, "is_hub": True},
    "PHX": {"name": "Phoenix Sky Harbor International Airport", "city": "Phoenix", "lat": 33.4352, "lng": -112.0101, "is_hub": True},
    "FLG": {"name": "Flagstaff Pulliam Airport", "city": "Flagstaff", "lat": 35.1385, "lng": -111.6712},
    "PRC": {"name": "Prescott Regional Airport", "city": "Prescott", "lat": 34.6545, "lng": -112.4196},
    "TUS": {"name": "Tucson International Airport", "city": "Tucson", "lat": 32.1161, "lng": -110.9410},
    "AZA": {"name": "Phoenix-Mesa Gateway Airport", "city": "Phoenix", "lat": 33.3078, "lng": -111.6555},
    "YYC": {"name": "Calgary International Airport", "city": "Calgary", "lat": 51.1215, "lng": -114.0076, "is_hub": True},
    "YEG": {"name": "Edmonton International Airport", "city": "Edmonton", "lat": 53.3097, "lng": -113.5797, "is_hub": True},
    "YUL": {"name": "Montréal-Trudeau International Airport", "city": "Montreal", "lat": 45.4657, "lng": -73.7455, "is_hub": True},
    "YOW": {"name": "Ottawa Macdonald-Cartier International Airport", "city": "Ottawa", "lat": 45.3225, "lng": -75.6692},
    "YQB": {"name": "Québec City Jean Lesage International Airport", "city": "Quebec City", "lat": 46.7911, "lng": -71.3933},
    "YYJ": {"name": "Victoria International Airport", "city": "Victoria", "lat": 48.6469, "lng": -123.4261},
    "RNO": {"name": "Reno-Tahoe International Airport", "city": "Reno", "lat": 39.4991, "lng": -119.7681, "is_hub": True},
    "SMF": {"name": "Sacramento International Airport", "city": "Sacramento", "lat": 38.6954, "lng": -121.5908, "is_hub": True},
    "BUR": {"name": "Hollywood Burbank Airport", "city": "Burbank", "lat": 34.2007, "lng": -118.3587},
    "SNA": {"name": "John Wayne Airport", "city": "Santa Ana", "lat": 33.6757, "lng": -117.8675},
    "ONT": {"name": "Ontario International Airport", "city": "Ontario", "lat": 34.0560, "lng": -117.6012},
    "PSP": {"name": "Palm Springs International Airport", "city": "Palm Springs", "lat": 33.8297, "lng": -116.5067},
    "SBA": {"name": "Santa Barbara Municipal Airport", "city": "Santa Barbara", "lat": 34.4262, "lng": -119.8404},
    "MRY": {"name": "Monterey Regional Airport", "city": "Monterey", "lat": 36.5870, "lng": -121.8430},
    "FAT": {"name": "Fresno Yosemite International Airport", "city": "Fresno", "lat": 36.7762, "lng": -119.7181},
    "ASE": {"name": "Aspen/Pitkin County Airport", "city": "Aspen", "lat": 39.2232, "lng": -106.8689},
    "EGE": {"name": "Eagle County Regional Airport", "city": "Vail", "lat": 39.6426, "lng": -106.9177},
    "COS": {"name": "Colorado Springs Airport", "city": "Colorado Springs", "lat": 38.8058, "lng": -104.7008},
    "JAC": {"name": "Jackson Hole Airport", "city": "Jackson", "lat": 43.6073, "lng": -110.7377},
    "BZN": {"name": "Bozeman Yellowstone International Airport", "city": "Bozeman", "lat": 45.7772, "lng": -111.1530},
    "BOI": {"name": "Boise Airport", "city": "Boise", "lat": 43.5644, "lng": -116.2228},
    "ABQ": {"name": "Albuquerque International Sunport", "city": "Albuquerque", "lat": 35.0402, "lng": -106.6092},
    "SAF": {"name": "Santa Fe Regional Airport", "city": "Santa Fe", "lat": 35.6171, "lng": -106.0883},
    "BNA": {"name": "Nashville International Airport", "city": "Nashville", "lat": 36.1263, "lng": -86.6774, "is_hub": True},
    "MSY": {"name": "Louis Armstrong New Orleans International Airport", "city": "New Orleans", "lat": 29.9934, "lng": -90.2580, "is_hub": True},
    "MEM": {"name": "Memphis International Airport", "city": "Memphis", "lat": 35.0424, "lng": -89.9767},
    "STL": {"name": "St. Louis Lambert International Airport", "city": "St. Louis", "lat": 38.7499, "lng": -90.3700, "is_hub": True},
    "MCI": {"name": "Kansas City International Airport", "city": "Kansas City", "lat": 39.2976, "lng": -94.7139, "is_hub": True},
    "MKE": {"name": "Milwaukee Mitchell International Airport", "city": "Milwaukee", "lat": 42.9475, "lng": -87.8966},
    "CLE": {"name": "Cleveland Hopkins International Airport", "city": "Cleveland", "lat": 41.4109, "lng": -81.8494},
    "CMH": {"name": "John Glenn Columbus International Airport", "city": "Columbus", "lat": 39.9980, "lng": -82.8919},
    "CVG": {"name": "Cincinnati/Northern Kentucky International Airport", "city": "Cincinnati", "lat": 39.0461, "lng": -84.6621},
    "PIT": {"name": "Pittsburgh International Airport", "city": "Pittsburgh", "lat": 40.4915, "lng": -80.2329},
    "BUF": {"name": "Buffalo Niagara International Airport", "city": "Buffalo", "lat": 42.9405, "lng": -78.7322},
    "ROC": {"name": "Greater Rochester International Airport", "city": "Rochester", "lat": 43.1189, "lng": -77.6724},
    "SYR": {"name": "Syracuse Hancock International Airport", "city": "Syracuse", "lat": 43.1112, "lng": -76.1063},
    "ALB": {"name": "Albany International Airport", "city": "Albany", "lat": 42.7481, "lng": -73.8020},
    "PVD": {"name": "Rhode Island T.F. Green International Airport", "city": "Providence", "lat": 41.7240, "lng": -71.4282},
    "BTV": {"name": "Burlington International Airport", "city": "Burlington", "lat": 44.4730, "lng": -73.1503},
    "PWM": {"name": "Portland International Jetport", "city": "Portland", "lat": 43.6462, "lng": -70.3087},
    "RDU": {"name": "Raleigh-Durham International Airport", "city": "Raleigh", "lat": 35.8801, "lng": -78.7880, "is_hub": True},
    "CHS": {"name": "Charleston International Airport", "city": "Charleston", "lat": 32.8986, "lng": -80.0405},
    "SAV": {"name": "Savannah/Hilton Head International Airport", "city": "Savannah", "lat": 32.1276, "lng": -81.2021},
    "JAX": {"name": "Jacksonville International Airport", "city": "Jacksonville", "lat": 30.4941, "lng": -81.6879},
    "RSW": {"name": "Southwest Florida International Airport", "city": "Fort Myers", "lat": 26.5362, "lng": -81.7552},
    "SRQ": {"name": "Sarasota-Bradenton International Airport", "city": "Sarasota", "lat": 27.3954, "lng": -82.5544},
    "EYW": {"name": "Key West International Airport", "city": "Key West", "lat": 24.5556, "lng": -81.7596},
    "OGG": {"name": "Kahului Airport", "city": "Maui", "lat": 20.8986, "lng": -156.4305, "is_hub": True},
    "KOA": {"name": "Ellison Onizuka Kona International Airport", "city": "Kona", "lat": 19.7388, "lng": -156.0456},
    "LIH": {"name": "Lihue Airport", "city": "Kauai", "lat": 21.9760, "lng": -159.3390},
    "MSP": {"name": "Minneapolis-Saint Paul International Airport", "city": "Minneapolis", "lat": 44.8848, "lng": -93.2223, "is_hub": True},
    "DTW": {"name": "Detroit Metropolitan Wayne County Airport", "city": "Detroit", "lat": 42.2162, "lng": -83.3554, "is_hub": True},
    "SLC": {"name": "Salt Lake City International Airport", "city": "Salt Lake City", "lat": 40.7899, "lng": -111.9791, "is_hub": True},
    "SAN": {"name": "San Diego International Airport", "city": "San Diego", "lat": 32.7338, "lng": -117.1933, "is_hub": True},
    "TPA": {"name": "Tampa International Airport", "city": "Tampa", "lat": 27.9772, "lng": -82.5311, "is_hub": True},
    "BWI": {"name": "Baltimore/Washington International Airport", "city": "Baltimore", "lat": 39.1774, "lng": -76.6684, "is_hub": True},
    "FLL": {"name": "Fort Lauderdale-Hollywood International Airport", "city": "Fort Lauderdale", "lat": 26.0742, "lng": -80.1506, "is_hub": True},
    "PDX": {"name": "Portland International Airport", "city": "Portland", "lat": 45.5898, "lng": -122.5951, "is_hub": True},
    "SJC": {"name": "San Jose Mineta International Airport", "city": "San Jose", "lat": 37.3639, "lng": -121.9289, "is_hub": True},
    "OAK": {"name": "Oakland International Airport", "city": "Oakland", "lat": 37.7213, "lng": -122.2207, "is_hub": True},
    "YYZ": {"name": "Toronto Pearson International Airport", "city": "Toronto", "lat": 43.6777, "lng": -79.6248, "is_hub": True},
    "YVR": {"name": "Vancouver International Airport", "city": "Vancouver", "lat": 49.1967, "lng": -123.1815, "is_hub": True},
    "MAN": {"name": "Manchester Airport", "city": "Manchester", "lat": 53.3537, "lng": -2.2750, "is_hub": True},
    "BHX": {"name": "Birmingham Airport", "city": "Birmingham", "lat": 52.4539, "lng": -1.7480},
    "EDI": {"name": "Edinburgh Airport", "city": "Edinburgh", "lat": 55.9508, "lng": -3.3725, "is_hub": True},
    "GLA": {"name": "Glasgow Airport", "city": "Glasgow", "lat": 55.8719, "lng": -4.4331},
    "GRO": {"name": "Girona-Costa Brava Airport", "city": "Girona", "lat": 41.9009, "lng": 2.7606},
    "VLC": {"name": "Valencia Airport", "city": "Valencia", "lat": 39.4893, "lng": -0.4816, "is_hub": True},
    "SVQ": {"name": "Seville Airport", "city": "Seville", "lat": 37.4180, "lng": -5.8931},
    "AGP": {"name": "Málaga-Costa del Sol Airport", "city": "Malaga", "lat": 36.6749, "lng": -4.4991, "is_hub": True},
    "BIO": {"name": "Bilbao Airport", "city": "Bilbao", "lat": 43.3011, "lng": -2.9106},
    "PMI": {"name": "Palma de Mallorca Airport", "city": "Mallorca", "lat": 39.5517, "lng": 2.7388, "is_hub": True},
    "IBZ": {"name": "Ibiza Airport", "city": "Ibiza", "lat": 38.8729, "lng": 1.3731},
    "FLR": {"name": "Florence Airport", "city": "Florence", "lat": 43.8100, "lng": 11.2051, "is_hub": True},
    "PSA": {"name": "Pisa International Airport", "city": "Pisa", "lat": 43.6839, "lng": 10.3927},
    "BLQ": {"name": "Bologna Guglielmo Marconi Airport", "city": "Bologna", "lat": 44.5354, "lng": 11.2887, "is_hub": True},
    "VCE": {"name": "Venice Marco Polo Airport", "city": "Venice", "lat": 45.5053, "lng": 12.3519, "is_hub": True},
    "NAP": {"name": "Naples International Airport", "city": "Naples", "lat": 40.8860, "lng": 14.2908, "is_hub": True},
    "CTA": {"name": "Catania-Fontanarossa Airport", "city": "Catania", "lat": 37.4668, "lng": 15.0664},
    "PMO": {"name": "Falcone Borsellino Airport", "city": "Palermo", "lat": 38.1760, "lng": 13.0910},
    "NCE": {"name": "Nice Côte d'Azur Airport", "city": "Nice", "lat": 43.6584, "lng": 7.2159, "is_hub": True},
    "MRS": {"name": "Marseille Provence Airport", "city": "Marseille", "lat": 43.4367, "lng": 5.2150},
    "LYS": {"name": "Lyon-Saint-Exupéry Airport", "city": "Lyon", "lat": 45.7256, "lng": 5.0811},
    "LIS": {"name": "Lisbon Airport", "city": "Lisbon", "lat": 38.7742, "lng": -9.1342, "is_hub": True},
    "OPO": {"name": "Francisco Sá Carneiro Airport", "city": "Porto", "lat": 41.2481, "lng": -8.6814, "is_hub": True},
    "FAO": {"name": "Faro Airport", "city": "Faro", "lat": 37.0144, "lng": -7.9659},
    "HAM": {"name": "Hamburg Airport", "city": "Hamburg", "lat": 53.6304, "lng": 9.9882, "is_hub": True},
    "DUS": {"name": "Düsseldorf Airport", "city": "Dusseldorf", "lat": 51.2895, "lng": 6.7668, "is_hub": True},
    "CGN": {"name": "Cologne Bonn Airport", "city": "Cologne", "lat": 50.8659, "lng": 7.1427},
    "STR": {"name": "Stuttgart Airport", "city": "Stuttgart", "lat": 48.6899, "lng": 9.2220},
    "BRU": {"name": "Brussels Airport", "city": "Brussels", "lat": 50.9014, "lng": 4.4844, "is_hub": True},
    "CPH": {"name": "Copenhagen Airport", "city": "Copenhagen", "lat": 55.6180, "lng": 12.6560, "is_hub": True},
    "ARN": {"name": "Stockholm Arlanda Airport", "city": "Stockholm", "lat": 59.6498, "lng": 17.9238, "is_hub": True},
    "OSL": {"name": "Oslo Airport", "city": "Oslo", "lat": 60.1975, "lng": 11.1004, "is_hub": True},
    "HEL": {"name": "Helsinki Airport", "city": "Helsinki", "lat": 60.3172, "lng": 24.9633, "is_hub": True},
    "PRG": {"name": "Václav Havel Airport Prague", "city": "Prague", "lat": 50.1008, "lng": 14.2600, "is_hub": True},
    "BUD": {"name": "Budapest Ferenc Liszt International Airport", "city": "Budapest", "lat": 47.4369, "lng": 19.2556, "is_hub": True},
    "WAW": {"name": "Warsaw Chopin Airport", "city": "Warsaw", "lat": 52.1672, "lng": 20.9679, "is_hub": True},
    "KRK": {"name": "Kraków John Paul II International Airport", "city": "Krakow", "lat": 50.0777, "lng": 19.7848},
    "JTR": {"name": "Santorini National Airport", "city": "Santorini", "lat": 36.3992, "lng": 25.4793},
    "JMK": {"name": "Mykonos Airport", "city": "Mykonos", "lat": 37.4351, "lng": 25.3481},
    "HER": {"name": "Heraklion International Airport", "city": "Crete", "lat": 35.3397, "lng": 25.1803},
    "KIX": {"name": "Kansai International Airport", "city": "Osaka", "lat": 34.4320, "lng": 135.2304, "is_hub": True},
    "ITM": {"name": "Itami Osaka International Airport", "city": "Osaka", "lat": 34.7855, "lng": 135.4382},
    "CTS": {"name": "New Chitose Airport", "city": "Sapporo", "lat": 42.7752, "lng": 141.6923},
    "FUK": {"name": "Fukuoka Airport", "city": "Fukuoka", "lat": 33.5859, "lng": 130.4507},
    "ICN": {"name": "Incheon International Airport", "city": "Seoul", "lat": 37.4602, "lng": 126.4407, "is_hub": True},
    "GMP": {"name": "Gimpo International Airport", "city": "Seoul", "lat": 37.5583, "lng": 126.7906},
    "HKG": {"name": "Hong Kong International Airport", "city": "Hong Kong", "lat": 22.3080, "lng": 113.9185, "is_hub": True},
    "TPE": {"name": "Taiwan Taoyuan International Airport", "city": "Taipei", "lat": 25.0797, "lng": 121.2342, "is_hub": True},
    "BNE": {"name": "Brisbane Airport", "city": "Brisbane", "lat": -27.3842, "lng": 153.1175, "is_hub": True},
    "OOL": {"name": "Gold Coast Airport", "city": "Gold Coast", "lat": -28.1644, "lng": 153.5047},
    "CNS": {"name": "Cairns Airport", "city": "Cairns", "lat": -16.8858, "lng": 145.7553},
    "PER": {"name": "Perth Airport", "city": "Perth", "lat": -31.9403, "lng": 115.9668, "is_hub": True},
    "AKL": {"name": "Auckland Airport", "city": "Auckland", "lat": -37.0082, "lng": 174.7850, "is_hub": True},
    "ZQN": {"name": "Queenstown Airport", "city": "Queenstown", "lat": -45.0216, "lng": 168.7451},
    "CUN": {"name": "Cancún International Airport", "city": "Cancun", "lat": 21.0365, "lng": -86.8771, "is_hub": True},
    "MEX": {"name": "Mexico City International Airport", "city": "Mexico City", "lat": 19.4363, "lng": -99.0721, "is_hub": True},
    "SJD": {"name": "Los Cabos International Airport", "city": "Cabo San Lucas", "lat": 23.1518, "lng": -109.7214},
    "PVR": {"name": "Puerto Vallarta International Airport", "city": "Puerto Vallarta", "lat": 20.6801, "lng": -105.2542},
    "SJO": {"name": "Juan Santamaría International Airport", "city": "San Jose", "lat": 9.9939, "lng": -84.2089},
    "SIN": {"name": "Singapore Changi Airport", "city": "Singapore", "lat": 1.3644, "lng": 103.9915, "is_hub": True},
    "BKK": {"name": "Suvarnabhumi Airport", "city": "Bangkok", "lat": 13.6900, "lng": 100.7501, "is_hub": True},
    "DXB": {"name": "Dubai International Airport", "city": "Dubai", "lat": 25.2532, "lng": 55.3657, "is_hub": True},
    "GUA": {"name": "La Aurora International Airport", "city": "Guatemala City", "lat": 14.5833, "lng": -90.5275, "is_hub": True},
    "BZE": {"name": "Philip S. W. Goldson International Airport", "city": "Belize City", "lat": 17.5391, "lng": -88.3082},
    "SAL": {"name": "El Salvador International Airport", "city": "San Salvador", "lat": 13.4409, "lng": -89.0557, "is_hub": True},
    "HAV": {"name": "José Martí International Airport", "city": "Havana", "lat": 22.9892, "lng": -82.4091},
    "SJU": {"name": "Luis Muñoz Marín International Airport", "city": "San Juan", "lat": 18.4394, "lng": -66.0018, "is_hub": True},
    "PUJ": {"name": "Punta Cana International Airport", "city": "Punta Cana", "lat": 18.5674, "lng": -68.3634},
    "NAS": {"name": "Lynden Pindling International Airport", "city": "Nassau", "lat": 25.0390, "lng": -77.4662},
    "MBJ": {"name": "Sangster International Airport", "city": "Montego Bay", "lat": 18.5037, "lng": -77.9134},
    "GDL": {"name": "Guadalajara International Airport", "city": "Guadalajara", "lat": 20.5218, "lng": -103.3112},
    "OAX": {"name": "Oaxaca International Airport", "city": "Oaxaca", "lat": 16.9999, "lng": -96.7266},
    "BOG": {"name": "El Dorado International Airport", "city": "Bogotá", "lat": 4.7016, "lng": -74.1469, "is_hub": True},
    "MDE": {"name": "José María Córdova International Airport", "city": "Medellín", "lat": 6.1645, "lng": -75.4231},
    "CTG": {"name": "Rafael Núñez International Airport", "city": "Cartagena", "lat": 10.4424, "lng": -75.5130},
    "LIM": {"name": "Jorge Chávez International Airport", "city": "Lima", "lat": -12.0219, "lng": -77.1143, "is_hub": True},
    "CUZ": {"name": "Alejandro Velasco Astete International Airport", "city": "Cusco", "lat": -13.5357, "lng": -71.9388},
    "UIO": {"name": "Mariscal Sucre International Airport", "city": "Quito", "lat": -0.1292, "lng": -78.3575},
    "EZE": {"name": "Ministro Pistarini International Airport", "city": "Buenos Aires", "lat": -34.8222, "lng": -58.5358, "is_hub": True},
    "GIG": {"name": "Rio de Janeiro/Galeão International Airport", "city": "Rio de Janeiro", "lat": -22.8100, "lng": -43.2506, "is_hub": True},
    "GRU": {"name": "São Paulo/Guarulhos International Airport", "city": "São Paulo", "lat": -23.4356, "lng": -46.4731, "is_hub": True},
    "KEF": {"name": "Keflavík International Airport", "city": "Reykjavik", "lat": 63.9850, "lng": -22.6056},
    "IST": {"name": "Istanbul Airport", "city": "Istanbul", "lat": 41.2753, "lng": 28.7519, "is_hub": True},
    "RAK": {"name": "Marrakesh Menara Airport", "city": "Marrakech", "lat": 31.6069, "lng": -8.0363},
    "CAI": {"name": "Cairo International Airport", "city": "Cairo", "lat": 30.1219, "lng": 31.4056, "is_hub": True},
    "CPT": {"name": "Cape Town International Airport", "city": "Cape Town", "lat": -33.9715, "lng": 18.6021},
    "DPS": {"name": "Ngurah Rai International Airport", "city": "Denpasar", "lat": -8.7482, "lng": 115.1675},
    "HAN": {"name": "Noi Bai International Airport", "city": "Hanoi", "lat": 21.2212, "lng": 105.8072, "is_hub": True},
    "SGN": {"name": "Tan Son Nhat International Airport", "city": "Ho Chi Minh City", "lat": 10.8188, "lng": 106.6520, "is_hub": True},
    "TUL": {"name": "Tulsa International Airport", "city": "Tulsa", "lat": 36.1984, "lng": -95.8881},
    "OKC": {"name": "Will Rogers World Airport", "city": "Oklahoma City", "lat": 35.3931, "lng": -97.6007},
    "AMA": {"name": "Rick Husband Amarillo International Airport", "city": "Amarillo", "lat": 35.2194, "lng": -101.7059},
    "TYS": {"name": "McGhee Tyson Airport", "city": "Knoxville", "lat": 35.8110, "lng": -83.9940},
}

_city_iata_cache: dict[str, str] = {}
_airport_details_cache: dict[str, dict[str, Any]] = {}


def set_db_client(db: Optional[Any]) -> None:
    """Explicitly set or mock the Firestore client (useful for testing or dependency injection)."""
    global _firestore_db
    _firestore_db = db


def get_db_client() -> Optional[Any]:
    """Retrieve the Firestore client, initializing if needed."""
    global _firestore_db
    if _firestore_db is not None:
        return _firestore_db
    try:
        from app.firebase import get_db
        _firestore_db = get_db()
        return _firestore_db
    except Exception as exc:
        logger.debug("Firestore client unavailable for airport codes: %r", exc)
        return None


def _fold(text: str) -> str:
    """Lowercase, without accents: 'Cancún' and 'Cancun' are the same city."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).strip().lower()


def _clean_city_query(name: str) -> str:
    """Normalize city query string (e.g. 'Paris, France' -> 'paris', 'Bogotá' -> 'bogota')."""
    if not name:
        return ""
    return _fold(name.split(",")[0])


def _contains_words(text: str, words: str) -> bool:
    """`words` appears in `text` as whole words ('new york' in 'new york city', but 'lima' not in 'limassol')."""
    return bool(re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text))


def _ensure_loaded() -> None:
    """Initialize in-memory caches from defaults and load stored mappings from Firebase Firestore."""
    global _initialized, _city_iata_cache, _airport_details_cache
    if _initialized:
        return

    _city_iata_cache = dict(_DEFAULT_CITY_IATA)
    _airport_details_cache = dict(_DEFAULT_AIRPORT_DETAILS)

    db = get_db_client()
    if db is not None:
        try:
            doc = db.collection(AIRPORT_CODES_COLLECTION).document(AIRPORT_CODES_DOCUMENT).get()
            if doc.exists:
                data = doc.to_dict() or {}
                mappings = data.get("cities", {})
                airports = data.get("airports", {})
                if isinstance(mappings, dict):
                    for k, v in mappings.items():
                        if isinstance(k, str) and isinstance(v, str):
                            _city_iata_cache[_fold(k)] = v.upper()
                if isinstance(airports, dict):
                    for k, v in airports.items():
                        if isinstance(k, str) and isinstance(v, dict):
                            _airport_details_cache[k.upper()] = v
                logger.info(
                    "Loaded airport codes from Firebase Firestore (%s/%s): %d cities, %d airports",
                    AIRPORT_CODES_COLLECTION,
                    AIRPORT_CODES_DOCUMENT,
                    len(_city_iata_cache),
                    len(_airport_details_cache),
                )
        except Exception as exc:
            logger.warning("Failed to load airport codes from Firebase Firestore: %r", exc)

    _initialized = True


def _save_to_firebase_sync(updates: dict[str, Any]) -> None:
    """Save city and airport mapping updates to Firebase Firestore."""
    db = get_db_client()
    if db is None:
        return
    try:
        db.collection(AIRPORT_CODES_COLLECTION).document(AIRPORT_CODES_DOCUMENT).set(updates, merge=True)
        logger.info("Persisted airport code updates to Firebase Firestore (%s/%s)", AIRPORT_CODES_COLLECTION, AIRPORT_CODES_DOCUMENT)
    except Exception as exc:
        logger.warning("Failed to save airport codes to Firebase Firestore: %r", exc)


async def _save_async(updates: dict[str, Any]) -> None:
    """Persist updates to Firebase Firestore under an async lock."""
    async with _sync_lock:
        await asyncio.to_thread(_save_to_firebase_sync, updates)


def get_stored_city_iata(city_name: str) -> Optional[str]:
    """Retrieve stored 3-letter IATA code for a city name from memory/Firestore cache without external requests."""
    _ensure_loaded()
    clean = _clean_city_query(city_name)
    if not clean:
        return None

    # Already a 3-letter IATA code
    if len(clean) == 3 and clean.isalpha():
        return clean.upper()

    code = _city_iata_cache.get(clean)
    if code:
        return code

    # Fallback: check cached airport details for matching city or airport name
    for iata_cand, details in list(_airport_details_cache.items()) + list(_DEFAULT_AIRPORT_DETAILS.items()):
        c = _fold(details.get("city") or "")
        n = _fold(details.get("name") or "")
        if c and (clean == c or _contains_words(c, clean) or _contains_words(clean, c)):
            return iata_cand
        if n and (_contains_words(n, clean) or _contains_words(clean, n)):
            return iata_cand

    return None


def save_city_iata(city_name: str, iata: str, airport_info: Optional[dict[str, Any]] = None) -> None:
    """Store a newly discovered city -> IATA mapping in-memory and persist to Firebase Firestore."""
    _ensure_loaded()
    clean = _clean_city_query(city_name)
    iata_code = iata.strip().upper()
    if not clean or len(iata_code) != 3:
        return

    changed = False
    updates: dict[str, Any] = {"cities": {clean: iata_code}}
    if _city_iata_cache.get(clean) != iata_code:
        _city_iata_cache[clean] = iata_code
        changed = True

    if airport_info and isinstance(airport_info, dict):
        if _airport_details_cache.get(iata_code) != airport_info:
            _airport_details_cache[iata_code] = airport_info
            updates["airports"] = {iata_code: airport_info}
            changed = True

    if changed:
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(_save_async(updates))
            _pending_saves.add(task)
            task.add_done_callback(_pending_saves.discard)
        except RuntimeError:
            _save_to_firebase_sync(updates)


def get_airport_details(iata: str) -> Optional[dict[str, Any]]:
    """Retrieve airport details dictionary from cache or defaults."""
    _ensure_loaded()
    code = iata.strip().upper()
    return _airport_details_cache.get(code) or _DEFAULT_AIRPORT_DETAILS.get(code)


def get_airport_location(iata: str, fallback_city: Optional[str] = None) -> AirportLocation:
    """Get AirportLocation schema with coordinates from the local airport database."""
    _ensure_loaded()
    code = iata.strip().upper()
    info = _airport_details_cache.get(code) or _DEFAULT_AIRPORT_DETAILS.get(code)
    if info and (info.get("lat") or info.get("lng")):
        return AirportLocation(
            iata=code,
            name=info.get("name") or f"{code} Airport",
            latitude=float(info.get("lat", 0.0)),
            longitude=float(info.get("lng", 0.0)),
            city_name=info.get("city") or fallback_city,
        )

    if fallback_city:
        fallback_code = get_stored_city_iata(fallback_city)
        if fallback_code and fallback_code != code:
            fb_info = _airport_details_cache.get(fallback_code) or _DEFAULT_AIRPORT_DETAILS.get(fallback_code)
            if fb_info and (fb_info.get("lat") or fb_info.get("lng")):
                return AirportLocation(
                    iata=code,
                    name=(info.get("name") if info else None) or f"{code} Airport",
                    latitude=float(fb_info.get("lat", 0.0)),
                    longitude=float(fb_info.get("lng", 0.0)),
                    city_name=fb_info.get("city") or fallback_city,
                )

    return AirportLocation(
        iata=code,
        name=(info.get("name") if info else None) or f"{code} Airport",
        latitude=0.0,
        longitude=0.0,
        city_name=fallback_city,
    )


def is_public_commercial_airport(name: str, iata: str = "") -> bool:
    """Return False if the place is a seaplane base, water aerodrome, heliport, or non-public/military facility."""
    text = f"{name} {iata}".lower()
    # Reject seaplane / water bases
    seaplane_keywords = (
        "seaplane", "sea plane", "spb", "water aerodrome", "water airport",
        "floatplane", "float plane", "harbour water", "harbor water"
    )
    if any(k in text for k in seaplane_keywords):
        return False
    # Reject heliports
    if "heliport" in text or "helipad" in text:
        return False
    # Reject military / private airfields
    military_private = (
        "air force base", " afb", "army airfield", " aaf",
        "naval air station", " nas ", "private", "airstrip"
    )
    if any(k in text for k in military_private):
        return False
    return True


async def resolve_city_iata(
    city_name: str,
    duffel_client: Optional[Any] = None,
) -> Optional[str]:
    """Resolve city name to 3-letter IATA code:

    1. Checks local persistent storage first (0 external requests).
    2. If not stored and duffel_client is configured: queries Duffel /places/suggestions.
    3. Automatically persists newly discovered city IATA codes to the backend file.
    """
    _ensure_loaded()
    stored = get_stored_city_iata(city_name)
    if stored:
        return stored

    cleaned = _clean_city_query(city_name)
    if not cleaned:
        return None

    if duffel_client is not None and getattr(duffel_client, "is_configured", False):
        try:
            logger.info("Resolving cold city %r via Duffel Places suggestions API", city_name)
            try:
                status, res = await duffel_client.request_with_status(
                    "GET", "/places/suggestions", params={"query": cleaned})
            except Exception as exc:
                log_call("duffel", "places_lookup", cleaned, getattr(exc, "status_code", None), 0, error=exc)
                raise
            data = res.get("data", [])
            log_call("duffel", "places_lookup", cleaned, status, len(data) if isinstance(data, list) else 0)
            if isinstance(data, list) and data:
                # 1. Prefer city / metro code (public commercial airports only)
                for place in data:
                    if isinstance(place, dict) and place.get("type") == "city" and place.get("iata_code"):
                        p_name = place.get("name") or ""
                        iata = str(place["iata_code"]).upper()
                        if is_public_commercial_airport(p_name, iata):
                            save_city_iata(cleaned, iata, {
                                "name": place.get("name") or f"{iata} Airport",
                                "city": place.get("name") or cleaned.title(),
                                "lat": float(place.get("latitude") or 0.0),
                                "lng": float(place.get("longitude") or 0.0),
                            })
                            return iata

                # 2. Or first public airport code (exclude seaplanes, heliports, military bases)
                for place in data:
                    if isinstance(place, dict) and place.get("iata_code"):
                        p_name = place.get("name") or ""
                        iata = str(place["iata_code"]).upper()
                        if is_public_commercial_airport(p_name, iata):
                            save_city_iata(cleaned, iata, {
                                "name": place.get("name") or f"{iata} Airport",
                                "city": place.get("city_name") or cleaned.title(),
                                "lat": float(place.get("latitude") or 0.0),
                                "lng": float(place.get("longitude") or 0.0),
                            })
                            return iata
        except Exception as exc:
            logger.warning("Duffel city IATA lookup failed for %r: %r", city_name, exc)

    return None
