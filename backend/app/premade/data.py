"""The premade trips, as data: well-known places with their coordinates, grouped into days.

Only what is certain is written down: a place's name, its kind (a category from the recommender's config) and its
coordinates. There are no opening hours, prices, ratings, addresses or reviews; the trip page leaves those blank
for a visit that has none. Times of day are filled in by build.py from each category's usual visit length.

Titles, blurbs, regions and photos are the landing page's own curated content (frontend/src/lib/premadeTrips.ts).
A trip's id is "premade-<slug>", and the slug is what that file keys its content by.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional


@dataclass(frozen=True)
class Visit:
    name: str
    category: str  # a key of recommendation_system/config/defaults.yaml `categories`
    lat: float
    lng: float
    minutes: Optional[int] = None  # None: the category's usual visit length


@dataclass(frozen=True)
class Stop:
    name: str
    lat: float
    lng: float


@dataclass(frozen=True)
class DayPlan:
    stop: int  # index into the trip's stops: where the day is based
    title: str  # shown as the day's place (Day.stopName)
    visits: tuple[Visit, ...]


@dataclass(frozen=True)
class PremadeTrip:
    slug: str
    name: str
    trip_type: Literal["destination", "road_trip"]
    start: date
    summary: str  # destinationSummary
    stops: tuple[Stop, ...]
    days: tuple[DayPlan, ...]
    styles: tuple[str, ...]  # engine style keys, for the trip's preferences
    pace: Literal["relaxed", "moderate", "packed"] = "moderate"
    image_url: Optional[str] = None
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None

    @property
    def trip_id(self) -> str:
        return f"premade-{self.slug}"


def V(name: str, category: str, lat: float, lng: float, minutes: Optional[int] = None) -> Visit:
    return Visit(name, category, lat, lng, minutes)


LISBON = PremadeTrip(
    slug="lisbon",
    name="Five days in Lisbon",
    trip_type="destination",
    start=date(2027, 5, 10),
    summary="Lisbon, Portugal",
    stops=(Stop("Lisbon", 38.7223, -9.1393), Stop("Sintra", 38.7978, -9.3817)),
    days=(
        DayPlan(0, "Alfama and Baixa", (
            V("Praça do Comércio", "plaza", 38.7075, -9.1364),
            V("Lisbon Cathedral", "worship", 38.7098, -9.1330),
            V("Castelo de São Jorge", "landmark", 38.7139, -9.1334),
            V("Miradouro das Portas do Sol", "viewpoint", 38.7120, -9.1294),
        )),
        DayPlan(0, "Belém", (
            V("Jerónimos Monastery", "landmark", 38.6979, -9.2068),
            V("Padrão dos Descobrimentos", "landmark", 38.6936, -9.2058),
            V("Belém Tower", "landmark", 38.6916, -9.2160),
        )),
        DayPlan(1, "Sintra", (
            V("Sintra National Palace", "landmark", 38.7973, -9.3906),
            V("Quinta da Regaleira", "park", 38.7967, -9.3956),
            V("Pena Palace", "landmark", 38.7876, -9.3906),
        )),
        DayPlan(0, "Chiado and Bairro Alto", (
            V("Santa Justa Lift", "viewpoint", 38.7121, -9.1396),
            V("Carmo Convent", "museum", 38.7125, -9.1405),
            V("Miradouro de São Pedro de Alcântara", "viewpoint", 38.7152, -9.1437),
            V("Time Out Market Lisboa", "market", 38.7068, -9.1458),
        )),
        DayPlan(0, "Eastern Lisbon", (
            V("National Tile Museum", "museum", 38.7253, -9.1137),
            V("Miradouro da Senhora do Monte", "viewpoint", 38.7203, -9.1328),
            V("Oceanário de Lisboa", "family", 38.7634, -9.0937),
        )),
    ),
    styles=("sightseeing", "history", "food"),
    image_url="/landing/lisbon-arch.jpg",
    image_credit="Berthold Werner, CC BY-SA 4.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Lisbon_Praça_do_Comércio_BW_2018-10-03_13-33-44.jpg",
)

PCH = PremadeTrip(
    slug="pch",
    name="Pacific Coast Highway",
    trip_type="road_trip",
    start=date(2027, 6, 4),
    summary="San Francisco → San Diego",
    stops=(
        Stop("San Francisco", 37.7749, -122.4194),
        Stop("Monterey", 36.6002, -121.8947),
        Stop("Santa Barbara", 34.4208, -119.6982),
        Stop("Los Angeles", 34.0522, -118.2437),
        Stop("San Diego", 32.7157, -117.1611),
    ),
    days=(
        DayPlan(0, "San Francisco", (
            V("Golden Gate Bridge", "landmark", 37.8199, -122.4783),
            V("Palace of Fine Arts", "landmark", 37.8029, -122.4484),
            V("Ferry Building Marketplace", "market", 37.7955, -122.3937),
        )),
        DayPlan(1, "Santa Cruz and Monterey", (
            V("Santa Cruz Beach Boardwalk", "entertainment", 36.9643, -122.0174),
            V("Monterey Bay Aquarium", "family", 36.6183, -121.9018),
            V("Lone Cypress, 17-Mile Drive", "viewpoint", 36.5686, -121.9647),
        )),
        DayPlan(1, "Big Sur", (
            V("Point Lobos State Natural Reserve", "nature", 36.5152, -121.9391),
            V("Bixby Creek Bridge", "viewpoint", 36.3715, -121.9019),
            V("McWay Falls", "nature", 36.1583, -121.6717),
            V("Hearst Castle", "landmark", 35.6852, -121.1668),
        )),
        DayPlan(2, "Santa Barbara", (
            V("Santa Barbara County Courthouse", "landmark", 34.4240, -119.7020),
            V("Stearns Wharf", "landmark", 34.4098, -119.6853),
            V("Old Mission Santa Barbara", "worship", 34.4381, -119.7130),
        )),
        DayPlan(3, "Los Angeles", (
            V("Santa Monica Pier", "entertainment", 34.0092, -118.4973),
            V("The Getty Center", "museum", 34.0780, -118.4741),
            V("Griffith Observatory", "viewpoint", 34.1184, -118.3004),
        )),
        DayPlan(4, "Laguna Beach and La Jolla", (
            V("Main Beach, Laguna Beach", "beach", 33.5427, -117.7854),
            V("Torrey Pines State Natural Reserve", "nature", 32.9161, -117.2481),
            V("La Jolla Cove", "viewpoint", 32.8508, -117.2713),
        )),
        DayPlan(4, "San Diego", (
            V("Balboa Park", "park", 32.7341, -117.1446),
            V("USS Midway Museum", "museum", 32.7137, -117.1751),
            V("Cabrillo National Monument", "viewpoint", 32.6724, -117.2409),
        )),
    ),
    styles=("sightseeing", "nature", "roadside"),
    pace="relaxed",
    image_url="/landing/pch.jpg",
    image_credit="King of Hearts, CC BY-SA 3.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Bixby_Creek_Bridge_May_2011_001.jpg",
)

SMOKIES = PremadeTrip(
    slug="smokies",
    name="Smoky Mountains weekend",
    trip_type="destination",
    start=date(2027, 9, 17),
    summary="Great Smoky Mountains National Park, Tennessee",
    stops=(Stop("Great Smoky Mountains National Park", 35.6118, -83.4895),),
    days=(
        DayPlan(0, "Gatlinburg side", (
            V("Sugarlands Visitor Center", "landmark", 35.6857, -83.5372, 30),
            V("Laurel Falls", "nature", 35.6775, -83.5931),
            V("Newfound Gap", "viewpoint", 35.6112, -83.4254),
        )),
        DayPlan(0, "High country", (
            V("Clingmans Dome", "viewpoint", 35.5628, -83.4985),
            V("Oconaluftee Visitor Center and Mountain Farm Museum", "landmark", 35.5131, -83.3061),
        )),
        DayPlan(0, "Cades Cove", (
            V("Cades Cove Loop Road", "nature", 35.6029, -83.7758),
            V("Cable Mill Historic Area", "landmark", 35.5855, -83.8425, 60),
        )),
    ),
    styles=("nature", "parks", "adventure"),
    image_url="/landing/smokies.jpg",
    image_credit="Thom McManus, NPS, Public domain",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Oconaluftee_Valley_Overlook_sunrise,_April_2018--Thom_McManus_(27493188788).jpg",
)

TOKYO = PremadeTrip(
    slug="tokyo",
    name="Tokyo on a noodle budget",
    trip_type="destination",
    start=date(2027, 10, 4),
    summary="Tokyo, Japan",
    stops=(Stop("Tokyo", 35.6762, 139.6503),),
    days=(
        DayPlan(0, "Tsukiji and Ginza", (
            V("Tsukiji Outer Market", "market", 35.6655, 139.7707),
            V("Ginza", "shopping", 35.6717, 139.7650),
            V("Tokyo Ramen Street", "market", 35.6803, 139.7686, 60),
        )),
        DayPlan(0, "Asakusa and Ueno", (
            V("Sensō-ji", "worship", 35.7148, 139.7967),
            V("Ueno Park", "park", 35.7148, 139.7737),
            V("Ameya-Yokochō", "market", 35.7101, 139.7745),
        )),
        DayPlan(0, "Harajuku, Shibuya and Shinjuku", (
            V("Meiji Jingu", "worship", 35.6764, 139.6993),
            V("Shibuya Crossing", "landmark", 35.6595, 139.7005, 30),
            V("Isetan Shinjuku", "shopping", 35.6917, 139.7046),
            V("Omoide Yokochō", "nightlife", 35.6930, 139.6998),
        )),
        DayPlan(0, "Toyosu and Kappabashi", (
            V("Toyosu Market", "market", 35.6455, 139.7850),
            V("Kappabashi Kitchen Town", "shopping", 35.7145, 139.7895),
            V("Tokyo Skytree", "viewpoint", 35.7101, 139.8107),
        )),
        DayPlan(0, "Shinjuku", (
            V("Shinjuku Gyoen National Garden", "park", 35.6852, 139.7100),
            V("Tokyo Metropolitan Government Building", "viewpoint", 35.6896, 139.6917),
            V("Golden Gai", "nightlife", 35.6942, 139.7049),
        )),
        DayPlan(0, "Akihabara and Marunouchi", (
            V("Akihabara", "shopping", 35.6984, 139.7731),
            V("Imperial Palace East Gardens", "park", 35.6852, 139.7528),
            V("Tokyo Station Marunouchi Building", "landmark", 35.6812, 139.7671, 30),
        )),
    ),
    styles=("food", "shopping", "sightseeing"),
    image_url="/landing/tokyo.jpg",
    image_credit="MaedaAkihiko, CC BY-SA 4.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Shinjuku-West_Omoide-Yokocho.jpg",
)

CHICAGO = PremadeTrip(
    slug="chicago",
    name="Long weekend in Chicago",
    trip_type="destination",
    start=date(2027, 8, 13),
    summary="Chicago, Illinois",
    stops=(Stop("Chicago", 41.8781, -87.6298),),
    days=(
        DayPlan(0, "The Loop", (
            V("Cloud Gate, Millennium Park", "landmark", 41.8827, -87.6233, 45),
            V("The Art Institute of Chicago", "museum", 41.8796, -87.6237),
            V("Willis Tower Skydeck", "viewpoint", 41.8789, -87.6359),
        )),
        DayPlan(0, "Near North and the lakefront", (
            V("Navy Pier", "entertainment", 41.8917, -87.6086),
            V("Chicago Water Tower", "landmark", 41.8972, -87.6244, 30),
            V("360 Chicago", "viewpoint", 41.8988, -87.6232),
            V("Lincoln Park Zoo", "family", 41.9212, -87.6341),
        )),
        DayPlan(0, "North and South Sides", (
            V("Wrigley Field", "landmark", 41.9484, -87.6553),
            V("Museum of Science and Industry", "museum", 41.7906, -87.5831),
            V("Garfield Park Conservatory", "park", 41.8863, -87.7172),
        )),
    ),
    styles=("sightseeing", "museums", "entertainment"),
    image_url="/landing/chicago-skyline.jpg",
    image_credit="Dough4872, CC BY-SA 4.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Chicago_skyline_from_shore_of_Lake_Michigan_at_Adler_Planetarium.jpeg",
)

ROUTE66 = PremadeTrip(
    slug="route66",
    name="Route 66, the short version",
    trip_type="road_trip",
    start=date(2027, 4, 23),
    summary="Chicago → Santa Monica",
    stops=(
        Stop("Chicago", 41.8781, -87.6298),
        Stop("St. Louis", 38.6270, -90.1994),
        Stop("Tulsa", 36.1540, -95.9928),
        Stop("Oklahoma City", 35.4676, -97.5164),
        Stop("Amarillo", 35.2220, -101.8313),
        Stop("Albuquerque", 35.0844, -106.6504),
        Stop("Flagstaff", 35.1983, -111.6513),
        Stop("Santa Monica", 34.0195, -118.4912),
    ),
    days=(
        DayPlan(0, "Chicago", (
            V("Cloud Gate, Millennium Park", "landmark", 41.8827, -87.6233, 45),
            V("The Art Institute of Chicago", "museum", 41.8796, -87.6237),
            V("Willis Tower Skydeck", "viewpoint", 41.8789, -87.6359),
        )),
        DayPlan(1, "Springfield", (
            V("Abraham Lincoln Presidential Library and Museum", "museum", 39.8010, -89.6457),
            V("Illinois State Capitol", "landmark", 39.7981, -89.6544),
            V("Lincoln Tomb", "landmark", 39.8232, -89.6557, 45),
        )),
        DayPlan(1, "St. Louis", (
            V("Gateway Arch", "landmark", 38.6247, -90.1848),
            V("City Museum", "entertainment", 38.6335, -90.2005),
            V("Forest Park", "park", 38.6382, -90.2847),
        )),
        DayPlan(2, "Route 66 across Missouri to Oklahoma", (
            V("Meramec Caverns", "nature", 38.2455, -91.0900),
            V("Blue Whale of Catoosa", "landmark", 36.1938, -95.7329, 30),
        )),
        DayPlan(3, "Oklahoma City", (
            V("Oklahoma City National Memorial and Museum", "museum", 35.4731, -97.5170),
            V("Bricktown", "entertainment", 35.4640, -97.5090),
        )),
        DayPlan(4, "Amarillo", (
            V("Cadillac Ranch", "landmark", 35.1872, -101.9873, 45),
        )),
        DayPlan(5, "Albuquerque", (
            V("Blue Hole, Santa Rosa", "nature", 34.9405, -104.6732),
            V("Old Town Albuquerque", "plaza", 35.0967, -106.6707),
        )),
        DayPlan(6, "Flagstaff", (
            V("Standin' on the Corner Park, Winslow", "landmark", 35.0233, -110.6975, 30),
            V("Meteor Crater", "nature", 35.0275, -111.0227),
            V("Downtown Flagstaff", "plaza", 35.1983, -111.6513),
        )),
        DayPlan(6, "Arizona's old Route 66", (
            V("Seligman", "landmark", 35.3280, -112.8765),
            V("Oatman", "landmark", 35.0264, -114.3829),
        )),
        DayPlan(7, "Santa Monica", (
            V("Santa Monica Pier", "entertainment", 34.0092, -118.4973),
            V("Venice Beach Boardwalk", "beach", 33.9850, -118.4730),
        )),
    ),
    styles=("roadside", "sightseeing", "history"),
    pace="relaxed",
    image_url="/landing/route66.jpg",
    image_credit="Hermann Luyken, CC0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:2012.09.11.173138_Sign_W_Route_66_Williams_Arizona_USA.jpg",
)

YOSEMITE = PremadeTrip(
    slug="yosemite",
    name="Four days in Yosemite",
    trip_type="destination",
    start=date(2027, 7, 8),
    summary="Yosemite National Park, California",
    stops=(Stop("Yosemite Valley", 37.7456, -119.5936),),
    days=(
        DayPlan(0, "Valley views", (
            V("Tunnel View", "viewpoint", 37.7158, -119.6771, 30),
            V("Bridalveil Fall", "nature", 37.7163, -119.6466),
            V("El Capitan Meadow", "viewpoint", 37.7331, -119.6377, 45),
        )),
        DayPlan(0, "Waterfalls", (
            V("Lower Yosemite Fall", "nature", 37.7514, -119.5971),
            V("Mirror Lake", "nature", 37.7486, -119.5514),
            V("Vernal Fall footbridge", "nature", 37.7261, -119.5516),
        )),
        DayPlan(0, "Glacier Point and the sequoias", (
            V("Glacier Point", "viewpoint", 37.7305, -119.5733),
            V("Mariposa Grove of Giant Sequoias", "nature", 37.5030, -119.6005),
        )),
        DayPlan(0, "Tioga Road", (
            V("Olmsted Point", "viewpoint", 37.8112, -119.4850, 30),
            V("Tenaya Lake", "nature", 37.8363, -119.4503, 90),
            V("Tuolumne Meadows", "nature", 37.8737, -119.3500),
        )),
    ),
    styles=("nature", "parks", "adventure"),
    pace="moderate",
    image_url="/landing/yosemite.jpg",
    image_credit="Diliff, CC BY-SA 3.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Tunnel_View,_Yosemite_Valley,_Yosemite_NP_-_Diliff.jpg",
)

MEXICO_CITY = PremadeTrip(
    slug="mexico-city",
    name="Mexico City, five days of eating",
    trip_type="destination",
    start=date(2027, 3, 8),
    summary="Mexico City, Mexico",
    stops=(Stop("Mexico City", 19.4326, -99.1332),),
    days=(
        DayPlan(0, "Centro Histórico", (
            V("Zócalo", "plaza", 19.4326, -99.1332, 45),
            V("Templo Mayor", "museum", 19.4350, -99.1316),
            V("Palacio de Bellas Artes", "landmark", 19.4352, -99.1412),
            V("Mercado de San Juan", "market", 19.4297, -99.1417),
        )),
        DayPlan(0, "Roma and Condesa", (
            V("Mercado Roma", "market", 19.4163, -99.1634),
            V("Parque México", "park", 19.4115, -99.1700),
        )),
        DayPlan(0, "Chapultepec", (
            V("Chapultepec Castle", "landmark", 19.4204, -99.1819),
            V("National Museum of Anthropology", "museum", 19.4260, -99.1861),
        )),
        DayPlan(0, "Coyoacán", (
            V("Mercado de Coyoacán", "market", 19.3503, -99.1623),
            V("Museo Frida Kahlo", "museum", 19.3555, -99.1626),
        )),
        DayPlan(0, "Xochimilco and La Merced", (
            V("Xochimilco", "nature", 19.2577, -99.1030, 150),
            V("Mercado de la Merced", "market", 19.4263, -99.1239),
        )),
    ),
    styles=("food", "shopping", "history"),
    pace="relaxed",
    image_url="/landing/mexico-city.jpg",
    image_credit="Daniel Case, CC BY-SA 3.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Mexico_City_Metropolitan_Cathedral_from_southwest.jpg",
)

ITALY = PremadeTrip(
    slug="italy",
    name="Tuscany to the Amalfi Coast",
    trip_type="road_trip",
    start=date(2027, 5, 17),
    summary="Florence → Naples",
    stops=(
        Stop("Florence", 43.7696, 11.2558),
        Stop("Siena", 43.3188, 11.3308),
        Stop("Rome", 41.9028, 12.4964),
        Stop("Amalfi", 40.6340, 14.6027),
        Stop("Naples", 40.8518, 14.2681),
    ),
    days=(
        DayPlan(0, "Florence", (
            V("Florence Cathedral", "landmark", 43.7731, 11.2560),
            V("Uffizi Gallery", "museum", 43.7677, 11.2553),
            V("Ponte Vecchio", "landmark", 43.7680, 11.2531, 30),
            V("Piazzale Michelangelo", "viewpoint", 43.7629, 11.2650, 45),
        )),
        DayPlan(1, "San Gimignano and Siena", (
            V("San Gimignano", "landmark", 43.4677, 11.0432, 90),
            V("Siena Cathedral", "worship", 43.3174, 11.3289),
            V("Piazza del Campo", "plaza", 43.3185, 11.3314),
        )),
        DayPlan(1, "Val d'Orcia", (
            V("Pienza", "landmark", 43.0768, 11.6789, 90),
            V("Montepulciano", "landmark", 43.0976, 11.7819, 90),
            V("Bagno Vignoni", "landmark", 43.0281, 11.6187, 45),
        )),
        DayPlan(2, "Orvieto and Rome", (
            V("Orvieto Cathedral", "worship", 42.7166, 12.1121),
            V("Trevi Fountain", "landmark", 41.9009, 12.4833, 30),
        )),
        DayPlan(2, "Rome", (
            V("Colosseum", "landmark", 41.8902, 12.4922),
            V("Roman Forum", "landmark", 41.8925, 12.4853),
            V("Pantheon", "landmark", 41.8986, 12.4769, 45),
            V("St. Peter's Basilica", "worship", 41.9022, 12.4539),
        )),
        DayPlan(3, "Pompeii and Vesuvius", (
            V("Pompeii Archaeological Park", "landmark", 40.7508, 14.4869, 180),
            V("Mount Vesuvius", "nature", 40.8214, 14.4260),
        )),
        DayPlan(3, "Positano, Amalfi and Ravello", (
            V("Positano", "landmark", 40.6280, 14.4849, 90),
            V("Amalfi Cathedral", "worship", 40.6347, 14.6027),
            V("Villa Rufolo, Ravello", "park", 40.6492, 14.6116),
        )),
        DayPlan(3, "Furore and Atrani", (
            V("Fiordo di Furore", "viewpoint", 40.6140, 14.5539, 45),
            V("Villa Cimbrone", "park", 40.6443, 14.6112),
            V("Atrani", "landmark", 40.6364, 14.6068, 60),
        )),
        DayPlan(4, "Sorrento and Naples", (
            V("Sorrento", "landmark", 40.6263, 14.3758, 90),
            V("Piazza del Plebiscito", "plaza", 40.8359, 14.2488, 30),
            V("National Archaeological Museum of Naples", "museum", 40.8535, 14.2506),
        )),
    ),
    styles=("sightseeing", "history", "food"),
    pace="relaxed",
    image_url="/landing/italy-positano.jpg",
    image_credit="Bernard Gagnon, CC BY 4.0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:Positano_(Italy)_03.jpg",
)

KYOTO = PremadeTrip(
    slug="kyoto",
    name="Kyoto in four days",
    trip_type="destination",
    start=date(2027, 11, 9),
    summary="Kyoto, Japan",
    stops=(Stop("Kyoto", 35.0116, 135.7681),),
    days=(
        DayPlan(0, "Higashiyama", (
            V("Kiyomizu-dera", "worship", 34.9949, 135.7850),
            V("Yasaka Shrine", "worship", 35.0037, 135.7785),
            V("Gion", "landmark", 35.0036, 135.7757, 60),
        )),
        DayPlan(0, "Fushimi and central Kyoto", (
            V("Fushimi Inari Taisha", "worship", 34.9671, 135.7727, 150),
            V("Tō-ji", "worship", 34.9806, 135.7478),
            V("Nishiki Market", "market", 35.0050, 135.7646),
        )),
        DayPlan(0, "Arashiyama", (
            V("Arashiyama Bamboo Grove", "nature", 35.0170, 135.6713, 45),
            V("Tenryū-ji", "worship", 35.0158, 135.6738),
            V("Togetsukyō Bridge", "landmark", 35.0129, 135.6778, 30),
        )),
        DayPlan(0, "Temples and palaces", (
            V("Kinkaku-ji", "worship", 35.0394, 135.7292),
            V("Ryōan-ji", "worship", 35.0345, 135.7185),
            V("Nijō Castle", "landmark", 35.0142, 135.7480),
            V("Ginkaku-ji", "worship", 35.0270, 135.7982),
        )),
    ),
    styles=("sightseeing", "history", "nature"),
    image_url="/landing/kyoto.jpg",
    image_credit="Balon Greyjoy, CC0",
    image_credit_url="https://commons.wikimedia.org/wiki/File:20181110_Fushimi_Inari_Torii_12.jpg",
)

TRIPS: tuple[PremadeTrip, ...] = (LISBON, PCH, SMOKIES, TOKYO, CHICAGO, ROUTE66, YOSEMITE, MEXICO_CITY, ITALY, KYOTO)
