"""The places a trip picks by itself (cities on the way, a round trip's destination and way home, the cities and parks
suggested to add) are never ones the traveler excluded."""

import asyncio
from datetime import datetime, timezone

from recommendation_system import engine
from recommendation_system.domain import LatLng, Place
from recommendation_system.schemas import StopInput
from recommendation_system.search import PlacesToAvoid
from recommendation_system.search.exclusions import ExcludedArea
from recommendation_system.search.suggested_places import suggest_places
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import road_trip_request, stop

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)
DALLAS, LOS_ANGELES = LatLng(32.7767, -96.797), LatLng(34.0522, -118.2437)


def run(request, config):
    return asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW))


def test_an_excluded_place_is_kept_out_by_id_name_or_area():
    phoenix = Place(id="wd_phoenix", name="Phoenix", location=LatLng(33.45, -112.07))
    tucson = Place(id="wd_tucson", name="Tucson", location=LatLng(32.22, -110.97))

    async def areas():
        return [ExcludedArea("az", "Arizona south", LatLng(32.2, -110.9), 30.0)]

    avoid = PlacesToAvoid.of([StopInput(place_id="wd_phoenix", name="Phoenix")], areas())
    assert asyncio.run(avoid.keep([phoenix, tucson])) == []  # Phoenix by id, Tucson inside the area
    assert asyncio.run(PlacesToAvoid().keep([phoenix])) == [phoenix]


def test_a_city_the_traveler_excluded_is_never_added_on_the_way(config):
    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14")
    added = [s.name for s in run(request, config).stops if s.name not in ("Dallas", "Los Angeles")]
    assert added, "this trip adds a city on the way"
    excluded = request.model_copy(update={"preferences": request.preferences.model_copy(update={
        "excluded_places": [StopInput(place_id=f"wd_{added[0].replace(' ', '_')}", name=added[0])]})})
    again = [s.name for s in run(excluded, config).stops]
    assert added[0] not in again


def test_suggested_places_leave_out_excluded_locations(config):
    client = FakePlacesClient(config)
    found = asyncio.run(suggest_places("road_trip", [DALLAS, LOS_ANGELES], client, config))
    first = found[0].place
    avoid = PlacesToAvoid.of([StopInput(place_id="other", name=first.name)])
    again = asyncio.run(suggest_places("road_trip", [DALLAS, LOS_ANGELES], client, config, excluded=avoid))
    assert first.name not in {s.place.name for s in again} and len(again) == len(found) - 1


def test_a_stored_road_trip_that_went_somewhere_now_excluded_is_searched_again(config):
    from recommendation_system.api.service import _went_somewhere_excluded

    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14")
    pool = run(request, config).pool
    added = pool.stops[len(request.stops):]
    assert added
    client = FakePlacesClient(config)
    assert not asyncio.run(_went_somewhere_excluded(pool, request, client, config))
    excluded = request.model_copy(update={"preferences": request.preferences.model_copy(update={
        "excluded_places": [StopInput(place_id="someplace", name=added[0].name)]})})
    assert asyncio.run(_went_somewhere_excluded(pool, excluded, client, config))
    own = request.model_copy(update={"preferences": request.preferences.model_copy(update={
        "excluded_places": [StopInput(place_id="someplace", name="Dallas")]})})
    assert not asyncio.run(_went_somewhere_excluded(pool, own, client, config))  # the traveler's own stops stay
