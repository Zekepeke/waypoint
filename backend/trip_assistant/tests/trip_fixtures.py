"""A small, fixed Paris trip for the context tests: 3 days from Monday 2026-11-02, with places chosen to catch the
usual mistakes (a bar open past midnight, a museum closed Mondays, a cafe with no hours, an excluded place, a closed
business, lodging, and one place out of range)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from collections.abc import Sequence
from typing import Any, Optional

from app.schemas.hotels import HotelLocation, HotelOption, HotelSearchResponse
from app.schemas.trips import MustVisitPlace, PlaceItem, TripOut
from recommendation_system.domain import LatLng
from recommendation_system.schemas import Activity, Day, Recommendation
from recommendation_system.schemas.common import LatLngOut
from recommendation_system.schemas.itinerary import DayWeather, StopOut
from trip_assistant.changes.models import PlaceRef
from trip_assistant.tests.helpers import make_trip
from trip_assistant.tools.registry import FoundPlace, OffTripPlace

MONDAY = date(2026, 11, 2)
PARIS = (48.8566, 2.3522)
LOUVRE = (48.8606, 2.3376)


async def search_places(trip: TripOut, query: str) -> tuple[list[FoundPlace], list[OffTripPlace]]:
    """The must-visit search, offline: Musée Picasso is in Paris but not in the trip's data; the Colosseum isn't on
    this trip; the excluded Tourist Trap Diner is found like any place."""
    q = query.lower()
    # Places the trip's data already has are found too, as the real search finds anything by name.
    found = [FoundPlace(place_id=r.place_id, name=r.name, where="In Paris", address=r.address)
             for r in recommendations() if q in r.name.lower()]
    off: list[OffTripPlace] = []
    if "picasso" in q:
        found.append(FoundPlace(place_id="osm_picasso", name="Musée Picasso", where="In Paris",
                                address="5 Rue de Thorigny"))
    if "septime" in q:  # a restaurant from a shared reservation
        found.append(FoundPlace(place_id="osm_septime", name="Septime", where="In Paris",
                                address="80 Rue de Charonne"))
    if "roscioli" in q:  # three places share the name; a reservation's address tells them apart
        found += [FoundPlace(place_id="osm_roscioli_bakery", name="Roscioli", where="In Paris",
                             address="48 Via Buonarroti, Paris"),
                  FoundPlace(place_id="osm_roscioli_cafe", name="Roscioli Caffe", where="In Paris",
                             address="16 Via dei Giubbonari, Paris"),
                  FoundPlace(place_id="osm_roscioli", name="Roscioli Salumeria con Cucina", where="In Paris",
                             address="21 Via dei Giubbonari, Paris")]
    if "colosseum" in q:
        off.append(OffTripPlace(name="Colosseum", reason="In Rome, not on this trip", address="Rome"))
    return found, off


def _activity(place_id: Optional[str], name: str, category: str, start: str, end: str, at: tuple[float, float],
              **extra: Any) -> Activity:
    return Activity(place_id=place_id, name=name, category=category, start_time=start, end_time=end,
                    location=LatLngOut(lat=at[0], lng=at[1]), estimated_cost_usd=extra.pop("cost", 0.0), **extra)


def days() -> list[Day]:
    return [
        Day(date=MONDAY, day_index=0, kind="explore", stop_index=0, stop_name="Paris", activities=[
            _activity("p_louvre", "Louvre Museum", "museum", "09:00", "11:30", LOUVRE,
                      opening_hours="We-Mo 09:00-18:00", cost=24.0, must_visit=True, score=4.9),
            _activity("p_bistro", "Bistro Lunch", "restaurant", "12:30", "13:30", (48.8610, 2.3400), is_meal=True,
                      cost=25.0),
            _activity("p_orsay", "Musée d'Orsay", "museum", "15:00", "17:00", (48.8600, 2.3266),
                      opening_hours="Tu-Su 09:30-18:00", cost=16.0, score=4.6),
        ], weather=DayWeather(max_temperature=55.4, min_temperature=44.6, precipitation_likelihood=60,
                              condition="Light rain", sunrise="2026-11-02T07:38", sunset="2026-11-02T17:22")),
        Day(date=date(2026, 11, 3), day_index=1, kind="explore", stop_index=0, stop_name="Paris", activities=[
            _activity("p_tower", "Eiffel Tower", "landmark", "10:00", "12:00", (48.8584, 2.2945), cost=30.0,
                      score=4.8),
            _activity("p_dinner", "Dinner Place", "restaurant", "19:00", "20:15", (48.8570, 2.3000), is_meal=True,
                      cost=40.0),
        ]),
        Day(date=date(2026, 11, 4), day_index=2, kind="explore", stop_index=0, stop_name="Paris", activities=[
            _activity("p_rodin", "Musée Rodin", "museum", "10:00", "11:30", (48.8553, 2.3159),
                      opening_hours="Tu-Su 10:00-18:30", cost=14.0, score=3.7),
        ]),
    ]


def _rec(place_id: str, name: str, category: str, at: tuple[float, float], rank: int, **extra: Any) -> Recommendation:
    return Recommendation(place_id=place_id, name=name, category=category, location=LatLngOut(lat=at[0], lng=at[1]),
                          score=extra.pop("score", 3.0), score_breakdown={}, reasons=extra.pop("reasons", []),
                          status=extra.pop("status", "suggested"), rank=rank,
                          segment="stop", fetched_at=datetime(2026, 10, 1, tzinfo=timezone.utc), **extra)


def recommendations() -> list[Recommendation]:
    return [
        _rec("p_louvre", "Louvre Museum", "museum", LOUVRE, 1, opening_hours="We-Mo 09:00-18:00", status="scheduled"),
        _rec("p_latebar", "Late Bar", "nightlife", (48.8612, 2.3390), 2, opening_hours="Mo-Su 18:00-02:00",
             address="1 Rue de Rivoli"),
        _rec("p_cafe", "Café Sans Heures", "cafe", (48.8601, 2.3380), 3),  # no hours listed
        _rec("p_monclosed", "Closed Mondays Gallery", "art", (48.8615, 2.3360), 4, opening_hours="Tu-Su 10:00-18:00",
             score=4.4, reasons=["Matches your Museums preference", "One of the area's top sights"], notability=22),
        _rec("p_sainte", "Sainte-Chapelle", "landmark", (48.8554, 2.3450), 10, opening_hours="Mo-Su 09:00-19:00",
             score=4.7, reasons=["One of the area's top sights"], notability=48),
        _rec("p_minor", "Musée du Minor", "museum", (48.8590, 2.3300), 11, score=2.1, status="below_threshold"),
        _rec("p_excluded", "Tourist Trap Diner", "restaurant", (48.8607, 2.3378), 5, opening_hours="Mo-Su 08:00-23:00"),
        _rec("p_gone", "Gone Bakery", "cafe", (48.8603, 2.3372), 6, opening_hours="Mo-Su 07:00-19:00",
             business_status="CLOSED_PERMANENTLY"),
        _rec("p_hotel", "Hôtel du Louvre", "lodging", (48.8630, 2.3355), 7, opening_hours="24/7"),
        _rec("p_far", "Far Away Brasserie", "restaurant", (48.8890, 2.3800), 8, opening_hours="Mo-Su 08:00-23:00"),
        _rec("p_market", "Marché Saint-Honoré", "market", (48.8640, 2.3330), 9, opening_hours="Mo-Sa 08:00-20:00"),
    ]


def latest(**extra: Any) -> dict[str, Any]:
    return {
        "status": "complete",
        "generatedAt": "2026-10-20T12:00:00Z",
        "stops": [StopOut(index=0, query="Paris", name="Paris", location=LatLngOut(lat=PARIS[0], lng=PARIS[1]),
                          radius_km=8.0, days=3).model_dump(by_alias=True, mode="json")],
        "request": {"excludedPlaces": []},
        "warnings": ["Couldn't fit Sacré-Cœur into your plan: it isn't open while you're nearby."],
        **extra,
    }


def trip() -> TripOut:
    return make_trip().model_copy(update={
        "start_date": MONDAY,
        "end_date": date(2026, 11, 4),
        "excluded_locations": [PlaceItem(place_id="p_excluded", name="Tourist Trap Diner")],
        "must_visit": [MustVisitPlace(place_id="p_louvre", name="Louvre Museum"),
                       MustVisitPlace(place_id="p_sacre", name="Sacré-Cœur")],
        "packing_list": ["Umbrella", "Comfortable shoes"],
        "updated_at": datetime(2026, 10, 20, tzinfo=timezone.utc),
    })


HOTEL = HotelOption(
    id="h_louvre", name="Hôtel du Louvre", star_rating=4, review_score=8.6, review_count=1240,
    price_per_night_usd=240, total_price_usd=480, amenities=["Free WiFi", "Breakfast"], tier="recommended",
    location=HotelLocation(latitude=48.8625, longitude=2.3360, address="Place André Malraux", city="Paris",
                           distance_to_center_km=1.2))
HOSTEL = HotelOption(id="h_hostel", name="Le Petit Hostel", property_type="hostel", price_per_night_usd=45,
                     total_price_usd=90, tier="budget",
                     location=HotelLocation(latitude=48.8530, longitude=2.3690, city="Paris"))


def trip_with_hotel() -> TripOut:
    """The trip with a hotel saved, as the trip page stores it (hotelOptions.hotel), by the Louvre."""
    return trip().model_copy(update={"hotel_options": HotelSearchResponse(
        has_hotels=True, destination="Paris", check_in_date="2026-11-02", check_out_date="2026-11-04", nights=2,
        hotel=HOTEL, options=[HOTEL, HOSTEL], provider="booking.com")})


async def find_stop(name: str, near: Sequence[LatLng] = ()) -> Optional[PlaceRef]:
    """The trip form's town search, for a proposed new stop or destination: the towns it knows here."""
    towns = {"florence": PlaceRef(place_id="geo_florence", name="Florence"),
             "versailles": PlaceRef(place_id="geo_versailles", name="Versailles")}
    return towns.get(name.strip().lower().split(",")[0])


async def load_place(place_id: str) -> Optional[Recommendation]:
    """The place details lookup, offline: the places search_places finds that the trip's data doesn't have."""
    from recommendation_system.config import get_recommender_config
    from recommendation_system.domain import LatLng, Place
    from trip_assistant.changes.booking import booked_recommendation

    places = {
        "osm_septime": Place(id="osm_septime", name="Septime", location=LatLng(48.8536, 2.3807), types=("restaurant",),
                             primary_type="restaurant", address="80 Rue de Charonne, Paris", country_code="FR",
                             opening_hours="Mo-Fr 19:30-22:00"),
        "osm_roscioli": Place(id="osm_roscioli", name="Roscioli Salumeria con Cucina", location=LatLng(48.8540, 2.3700),
                              types=("restaurant",), primary_type="restaurant", address="21 Via dei Giubbonari",
                              country_code="FR"),
        "osm_roscioli_bakery": Place(id="osm_roscioli_bakery", name="Roscioli", location=LatLng(48.8500, 2.3900),
                                     types=("bakery",), primary_type="bakery", address="48 Via Buonarroti",
                                     country_code="FR", opening_hours="Mo-Sa 07:30-20:00"),
        "osm_picasso": Place(id="osm_picasso", name="Musée Picasso", location=LatLng(48.8599, 2.3624),
                             types=("museum",), primary_type="museum", address="5 Rue de Thorigny", country_code="FR"),
    }
    place = places.get(place_id)
    return booked_recommendation(place, get_recommender_config()) if place else None
