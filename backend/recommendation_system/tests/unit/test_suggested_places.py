import asyncio

from recommendation_system.domain import LatLng
from recommendation_system.search.suggested_places import suggest_places
from recommendation_system.tests.fakes.places import FakePlacesClient

DALLAS, LOS_ANGELES = LatLng(32.7767, -96.797), LatLng(34.0522, -118.2437)
ALBUQUERQUE, SANTA_FE = LatLng(35.0844, -106.6504), LatLng(35.687, -105.9378)


def run(config, trip_type, stops, route=None):
    client = FakePlacesClient(config)
    return asyncio.run(suggest_places(trip_type, stops, client, config, route=route)), client


def test_a_destination_trip_is_offered_places_within_600_miles_of_its_destination(config):
    found, _ = run(config, "destination", [ALBUQUERQUE])
    names = [s.place.name for s in found]
    assert {"Santa Fe", "Denver", "Phoenix"} <= set(names)  # a flight away is still within reach
    assert all(0 < s.distance_km <= config.suggested_places.destination_radius_km for s in found)
    santa_fe = next(s for s in found if s.place.name == "Santa Fe")
    assert santa_fe.kind == "city" and santa_fe.distance_km < 100


def test_places_the_trip_already_has_are_not_offered_again(config):
    found, _ = run(config, "destination", [ALBUQUERQUE, SANTA_FE])  # Santa Fe is already an extra destination
    assert found and "Santa Fe" not in [s.place.name for s in found]


def test_a_road_trip_is_offered_places_just_off_its_road_in_driving_order(config):
    found, _ = run(config, "road_trip", [DALLAS, LOS_ANGELES])
    names = [s.place.name for s in found]
    assert "Phoenix" in names and "Joshua Tree National Park" in names
    assert all(s.distance_km <= 50 for s in found)  # off the road
    assert [s.along_km for s in found] == sorted(s.along_km for s in found)
    park = next(s for s in found if s.kind == "park")
    assert park.reason == "National park"


def test_outside_the_stored_list_nothing_is_searched_and_none_is_returned(config):
    found, client = run(config, "destination", [LatLng(41.39, 2.17)])  # Barcelona
    assert found is None and not any(kind == "search_destinations" for kind, _ in client.calls)


# ---- places rated in the stored list: their score, reason and area count ----------------------------------------


class RatedListClient(FakePlacesClient):
    """A stored list that covers everywhere, holding these rated places."""

    def __init__(self, config, places):
        super().__init__(config)
        self.places = places

    async def stored_destinations_cover(self, *points):
        return True

    async def search_destinations(self, center, radius_km):
        from recommendation_system import geo
        return [p for p in self.places if geo.haversine_km(center, p.location) <= radius_km]


def rated(name, at, score, tier="medium", extent=10.0, reason="City", kind="city", fame=60):
    from recommendation_system.domain import Place
    return Place(id=f"wd_{name}", name=name, location=at, types=(kind,), primary_type=kind, notability=fame,
                 population=400_000, tier=tier, worth_score=score, worth_reason=reason, extent_km=extent)


def test_rated_places_are_ranked_by_their_score_and_give_their_reason_and_score(config):
    from recommendation_system.geo import offset_km
    lyon = LatLng(45.76, 4.84)
    places = [rated("Grenoble", offset_km(lyon, -90, 30), 48.0),
              rated("Annecy", offset_km(lyon, 10, 110), 61.0, tier="town", reason="Resort town", fame=45),
              rated("Geneva", offset_km(lyon, 60, 140), 75.0, reason="Major city")]
    found = asyncio.run(suggest_places("destination", [lyon], RatedListClient(config, places), config))
    assert [s.place.name for s in found] == ["Geneva", "Annecy", "Grenoble"]  # by score, not by Wikipedia editions
    assert found[1].reason == "Resort town" and found[1].score == 61.0 and found[1].tier == "town"


def test_a_big_city_whose_area_takes_in_a_stop_is_not_suggested(config):
    from recommendation_system.geo import offset_km
    irving = offset_km(DALLAS, 2, -45)  # 45 km out: past the usual gap, inside a 60 km metro
    places = [rated("Dallas", DALLAS, 80.0, tier="major", extent=60.0)]
    found = asyncio.run(suggest_places("destination", [irving], RatedListClient(config, places), config))
    assert found == []


def test_a_road_through_a_big_citys_area_passes_the_city(config):
    from recommendation_system.geo import offset_km
    city = offset_km(DALLAS, 90, 300)  # 90 km off the straight road, but 50 km across
    road = [DALLAS, offset_km(DALLAS, 0, 600)]
    near = asyncio.run(suggest_places("road_trip", road, RatedListClient(config, [rated("Metro", city, 45.0, extent=50.0)]),
                                      config))
    far = asyncio.run(suggest_places("road_trip", road, RatedListClient(config, [rated("Metro", city, 45.0, extent=5.0)]),
                                     config))
    assert [s.place.name for s in near] == ["Metro"] and near[0].distance_km == 40.0
    assert far == []  # 85 km off the road, and not among the very best



# ---- what a trip is offered: its destinations, its road and its nights -------------------------------------------


def test_the_very_best_within_200_miles_of_a_road_trip_are_offered_though_off_the_road(config):
    from recommendation_system.geo import offset_km
    road = [DALLAS, offset_km(DALLAS, 0, 600)]
    places = [rated("Famous", offset_km(DALLAS, 250, 0), 72.0, tier="major"),     # 250 km from Dallas: among the best
              rated("Good", offset_km(DALLAS, 250, 30), 45.0),                     # as far, but not
              rated("Too far", offset_km(DALLAS, 400, 300), 90.0, tier="major")]   # the best, but over 200 mi from
    # any of the trip's places (the 200 mi are from its stops and nights, not from every point of the road)
    found = asyncio.run(suggest_places("road_trip", road, RatedListClient(config, places), config))
    assert [s.place.name for s in found] == ["Famous"] and found[0].distance_km > 200


def test_a_road_trips_nights_count_as_places_it_is_near(config):
    from recommendation_system.geo import offset_km
    road = [DALLAS, offset_km(DALLAS, 0, 1200)]
    night = offset_km(DALLAS, 150, 600)  # the road bends north to that night's town
    place = rated("North", offset_km(night, 280, 0), 60.0)  # 280 km from the night, 430 from the straight road
    without = asyncio.run(suggest_places("road_trip", road, RatedListClient(config, [place]), config))
    with_night = asyncio.run(suggest_places("road_trip", road, RatedListClient(config, [place]), config,
                                            nights=[night]))
    assert without == [] and [s.place.name for s in with_night] == ["North"]


def test_each_destination_has_its_own_reach(config):
    from recommendation_system.geo import offset_km
    lisbon, rome = LatLng(38.72, -9.14), LatLng(41.9, 12.5)
    places = [rated("Near Rome", offset_km(rome, 300, 300), 60.0), rated("Near Lisbon", offset_km(lisbon, 200, 0), 50.0)]
    found = asyncio.run(suggest_places("destination", [lisbon, rome], RatedListClient(config, places), config))
    assert {s.place.name for s in found} == {"Near Rome", "Near Lisbon"}
    assert next(s for s in found if s.place.name == "Near Rome").distance_km < 500  # from Rome, not from Lisbon


def test_a_trip_is_offered_at_most_25_places(config):
    from recommendation_system.geo import offset_km
    places = [rated(f"Place {i}", offset_km(DALLAS, 60 + 10 * i, 0), 40.0 + i) for i in range(40)]
    found = asyncio.run(suggest_places("destination", [DALLAS], RatedListClient(config, places), config))
    assert len(found) == 25 and found[0].place.name == "Place 39"


def test_suggestions_are_stored_in_the_form_the_api_returns(config):
    from app.schemas.trips import SuggestedPlaceOut
    found, _ = run(config, "destination", [ALBUQUERQUE])
    out = SuggestedPlaceOut.model_validate(found[0].to_json())
    assert out.name == found[0].place.name and out.latitude == found[0].place.location.lat


def test_a_road_trip_path_runs_through_its_stops_and_nights_in_order():
    from types import SimpleNamespace as Day
    from recommendation_system.schemas.common import LatLngOut
    from recommendation_system.search.suggested_places import road_trip_path
    a, b, c = LatLng(32.78, -96.8), LatLng(35.08, -106.65), LatLng(34.05, -118.24)
    days = [Day(stop_index=None, overnight_location=LatLngOut(lat=33.5, lng=-101.85)),  # night on the road
            Day(stop_index=1, overnight_location=None), Day(stop_index=1, overnight_location=None),
            Day(stop_index=None, overnight_location=LatLngOut(lat=35.2, lng=-111.65)),
            Day(stop_index=2, overnight_location=None)]
    path = road_trip_path([a, b, c], [0, 1, 2], days)
    assert path == [a, LatLng(33.5, -101.85), b, LatLng(35.2, -111.65), c]


def test_the_plan_is_made_with_its_suggestions_found_from_its_stops_and_nights(config):
    from recommendation_system import engine
    from recommendation_system.api.service import suggested_places_for
    from recommendation_system.tests.helpers import road_trip_request, stop
    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14")
    client = FakePlacesClient(config)
    result = asyncio.run(engine.generate(request, client, config))
    stored = asyncio.run(suggested_places_for(result, request, client, config))
    names = [s["name"] for s in stored]
    assert names and "Phoenix" not in names  # the planner made it a stop of the trip: not suggested again
    assert all(s["latitude"] and s["longitude"] for s in stored)
    assert [s["alongKm"] for s in stored] == sorted(s["alongKm"] for s in stored)


# ---- their photos: found once, kept with the plan ------------------------------------------------------------------


def test_a_suggested_place_takes_a_photo_found_for_it_and_keeps_one_it_has():
    from recommendation_system.storage.repository import photo_fields, with_photos
    places = [{"placeId": "wd_Q60", "name": "New York City"},
              {"placeId": "wd_Q1", "name": "Kept", "imageUrl": "https://kept.jpg", "photoChecked": True},
              {"placeId": "wd_Q2", "name": "No photo anywhere", "photoChecked": True}]
    photos = {"wd_Q60": photo_fields("https://nyc.jpg", "Wikimedia Commons", None),
              "wd_Q1": photo_fields("https://other.jpg", None, None),
              "wd_Q2": photo_fields("https://late.jpg", None, None)}
    with_photos(places, photos)
    assert places[0]["imageUrl"] == "https://nyc.jpg" and places[0]["photoChecked"]
    assert places[1]["imageUrl"] == "https://kept.jpg"  # its own stays
    assert "imageUrl" not in places[2]  # found to have none: not looked at again


def test_generation_looks_up_each_suggested_places_photo_once_and_says_when_there_is_none():
    from types import SimpleNamespace
    from recommendation_system.api.service import _find_suggestion_photos

    asked = []

    class Finder:
        async def find_settled(self, name, at):
            asked.append(name)
            if name == "Nowhere":
                return None, True  # looked, nothing: a map
            if name == "Down":
                raise RuntimeError("Wikimedia is down")  # tried again from the planning page
            return SimpleNamespace(url=f"https://{name}.jpg", credit="Wikimedia Commons", credit_url=None), True

    places = [{"placeId": "a", "name": "Phoenix", "latitude": 33.4, "longitude": -112.1},
              {"placeId": "b", "name": "Nowhere", "latitude": 1.0, "longitude": 1.0},
              {"placeId": "c", "name": "Down", "latitude": 2.0, "longitude": 2.0},
              {"placeId": "d", "name": "Had one", "latitude": 3.0, "longitude": 3.0, "imageUrl": "https://x.jpg"}]
    found = asyncio.run(_find_suggestion_photos(places, Finder()))
    assert sorted(asked) == ["Down", "Nowhere", "Phoenix"]  # never the one that has a photo
    assert places[0]["imageUrl"] == "https://Phoenix.jpg" and places[1]["photoChecked"] and places[1]["imageUrl"] is None
    assert "photoChecked" not in places[2]
    assert set(found) == {"a", "b"}  # stored if the plan is saved before they're in


def test_a_new_plan_keeps_the_photos_its_last_one_had_for_the_same_places(monkeypatch):
    from recommendation_system.api import service
    latest = {"suggestedPlaces": [{"placeId": "wd_Q60", "imageUrl": "https://nyc.jpg", "photoChecked": True},
                                  {"placeId": "wd_Q61"}]}
    monkeypatch.setattr(service.repo, "load_latest", lambda db, trip_id: latest)
    kept = service._suggestion_photos_before(None, "trip-1")
    assert set(kept) == {"wd_Q60"}  # only those with a photo (or known to have none)
    monkeypatch.setattr(service.repo, "load_latest", lambda db, trip_id: (_ for _ in ()).throw(RuntimeError("down")))
    assert service._suggestion_photos_before(None, "trip-1") == {}
