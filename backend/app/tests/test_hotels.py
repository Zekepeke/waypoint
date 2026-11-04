from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import Settings
from app.schemas.hotels import HotelOption, HotelSearchResponse, HotelSelectRequest
from app.services.hotels.booking_client import BookingComClient
from app.services.hotels.fallback_provider import OsmHotelFallbackProvider
from app.services.hotels.service import HotelService


@pytest.fixture(autouse=True)
def _fresh_lodging_cache():
    """Lodging found at a place is kept for every later stay there (fallback_provider._fetch_osm_lodgings): each test
    starts without what the others found."""
    from app.services.hotels import fallback_provider
    fallback_provider._lodging_cache.clear()
    fallback_provider._lodging_in_flight.clear()
    yield


@pytest.fixture(autouse=True)
def _no_live_lodging_search(monkeypatch):
    """Settings read the repo's .env, whose Geoapify key would send these tests to the real API (costing quota, and
    failing whenever it is slow or throttling). Without a key the fallback answers with its stand-in hotels."""
    monkeypatch.setenv("GEOAPIF_API_KEY", "")
    monkeypatch.setenv("GEOAPIFY_API_KEY", "")


@pytest.fixture
def mock_settings():
    return Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
        enable_booking_api=False,
        rapidapi_booking_key="test-key",
        rapidapi_booking_host="booking-com15.p.rapidapi.com",
    )


@pytest.mark.anyio
async def test_booking_client_parsing():
    client = BookingComClient(api_key="mock_key", host="booking-com15.p.rapidapi.com")
    assert client.is_configured() is True

    raw_hotel = {
        "property": {
            "id": "12345",
            "name": "The Plaza Grand Hotel",
            "latitude": 40.7645,
            "longitude": -73.9744,
            "starRating": 5,
            "reviewScore": 9.2,
            "reviewCount": 1250,
            "photoUrls": ["https://example.com/photo.jpg"],
            "priceBreakdown": {
                "grossPrice": {
                    "value": 450.00,
                    "currency": "USD",
                }
            },
            "amenities": ["Free WiFi", "Spa", "Pool"],
        }
    }

    opt = client._extract_hotel_option(
        raw_hotel,
        nights=2,
        destination="New York",
        check_in="2026-11-01",
        check_out="2026-11-03",
        adults=2,
    )

    assert opt is not None
    assert opt.id == "12345"
    assert opt.name == "The Plaza Grand Hotel"
    assert opt.star_rating == 5.0
    assert opt.review_score == 9.2
    assert opt.total_price_usd == 450.00
    assert opt.price_per_night_usd == 225.00
    assert opt.tier == "luxury"  # 5 stars
    assert opt.photo_url == "https://example.com/photo.jpg"
    assert "booking.com" in opt.booking_url
    assert opt.provider == "booking.com"
    assert opt.is_benchmark_price is False


@pytest.mark.anyio
async def test_osm_fallback_provider():
    provider = OsmHotelFallbackProvider()
    resp = await provider.search_hotels(
        destination="Seattle",
        check_in_date="2026-11-10",
        check_out_date="2026-11-13",
        adults=2,
    )

    assert resp.has_hotels is True
    assert resp.destination == "Seattle"
    assert resp.nights == 3
    assert resp.provider == "osm_benchmark"
    assert resp.is_fallback is True
    assert len(resp.options) >= 3
    assert resp.hotel is not None
    assert resp.hotel.total_price_usd == round(resp.hotel.price_per_night_usd * 3, 2)
    assert resp.hotel.is_benchmark_price is True
    assert len(resp.budget_options) > 0
    assert len(resp.recommended_options) > 0
    assert len(resp.luxury_options) > 0


@pytest.mark.anyio
async def test_hotel_service_toggle_off(monkeypatch):
    monkeypatch.setenv("ENABLE_BOOKING_API", "false")
    settings = Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
    )
    # When enable_booking_api is False, BookingComClient should NOT be queried
    mock_booking_client = MagicMock(spec=BookingComClient)
    mock_booking_client.is_configured.return_value = True
    mock_booking_client.search_hotels = AsyncMock()

    service = HotelService(
        settings=settings,
        booking_client=mock_booking_client,
    )

    assert service.is_booking_api_enabled() is False

    resp = await service.search_hotels(
        destination="Denver",
        check_in_date="2026-12-01",
        check_out_date="2026-12-04",
        use_cache=False,
    )

    mock_booking_client.search_hotels.assert_not_called()
    assert resp.has_hotels is True
    assert resp.provider == "osm_benchmark"
    assert resp.is_fallback is True
    assert "ENABLE_BOOKING_API=false" in (resp.fallback_reason or "")


@pytest.mark.anyio
async def test_hotel_service_toggle_on_success(monkeypatch):
    monkeypatch.setenv("ENABLE_BOOKING_API", "true")
    monkeypatch.setenv("RAPIDAPI_BOOKING_KEY", "valid-key")
    settings = Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
    )

    mock_booking_client = MagicMock(spec=BookingComClient)
    mock_booking_client.is_configured.return_value = True

    fake_hotel = HotelOption(
        id="book_123",
        name="Booking.com Premier Resort",
        price_per_night_usd=195.0,
        total_price_usd=390.0,
        tier="recommended",
        provider="booking.com",
    )
    fake_resp = HotelSearchResponse(
        has_hotels=True,
        destination="Miami",
        nights=2,
        hotel=fake_hotel,
        options=[fake_hotel],
        provider="booking.com",
        is_fallback=False,
    )
    mock_booking_client.search_hotels = AsyncMock(return_value=fake_resp)

    service = HotelService(
        settings=settings,
        booking_client=mock_booking_client,
    )

    assert service.is_booking_api_enabled() is True

    resp = await service.search_hotels(
        destination="Miami",
        check_in_date="2026-12-10",
        check_out_date="2026-12-12",
        use_cache=False,
    )

    mock_booking_client.search_hotels.assert_called_once()
    assert resp.has_hotels is True
    assert resp.provider == "booking.com"
    assert resp.is_fallback is False
    assert resp.hotel.name == "Booking.com Premier Resort"


@pytest.mark.anyio
async def test_hotel_service_toggle_on_fallback_on_error(monkeypatch):
    monkeypatch.setenv("ENABLE_BOOKING_API", "true")
    monkeypatch.setenv("RAPIDAPI_BOOKING_KEY", "valid-key")
    settings = Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
    )

    mock_booking_client = MagicMock(spec=BookingComClient)
    mock_booking_client.is_configured.return_value = True
    # Simulate API failure / exception
    mock_booking_client.search_hotels = AsyncMock(side_effect=Exception("RapidAPI 503 Service Unavailable"))

    service = HotelService(
        settings=settings,
        booking_client=mock_booking_client,
    )

    resp = await service.search_hotels(
        destination="Boston",
        check_in_date="2026-12-10",
        check_out_date="2026-12-12",
        use_cache=False,
    )

    mock_booking_client.search_hotels.assert_called_once()
    assert resp.has_hotels is True
    assert resp.provider == "osm_benchmark"
    assert resp.is_fallback is True


@pytest.mark.anyio
async def test_osm_fallback_accommodations_inclusion():
    provider = OsmHotelFallbackProvider()
    resp = await provider.search_hotels(
        destination="Austin",
        check_in_date="2026-11-10",
        check_out_date="2026-11-13",
        adults=2,
        accommodations=["Motel"],
    )

    assert resp.has_hotels is True
    assert resp.hotel is not None
    assert resp.hotel.property_type == "motel"
    assert any(o.property_type == "motel" for o in resp.options)


@pytest.mark.anyio
async def test_osm_fallback_accommodations_exclusion():
    provider = OsmHotelFallbackProvider()
    resp = await provider.search_hotels(
        destination="Austin",
        check_in_date="2026-11-10",
        check_out_date="2026-11-13",
        adults=2,
        excluded_accommodations=["Hostel", "Motel"],
    )

    assert resp.has_hotels is True
    for opt in resp.options:
        assert opt.property_type not in ("hostel", "motel")
    assert resp.hotel.property_type not in ("hostel", "motel")


def test_hotels_in_an_excluded_area_are_dropped():
    from app.schemas.hotels import HotelLocation, HotelOption, HotelSearchResponse
    from app.services.hotels import drop_excluded_hotels
    from recommendation_system.domain import LatLng
    from recommendation_system.search import ExcludedArea

    def option(id: str, lat: float) -> HotelOption:
        return HotelOption(id=id, name=id, price_per_night_usd=100, total_price_usd=100,
                           location=HotelLocation(latitude=lat, longitude=2.0))

    near, far = option("near", 41.0), option("far", 41.5)
    resp = HotelSearchResponse(has_hotels=True, hotel=near, options=[near, far], recommended_options=[near, far])
    kept = drop_excluded_hotels(resp, [ExcludedArea("x", "Old Town", LatLng(41.0, 2.0), 5.0)])
    assert [o.id for o in kept.options] == ["far"] and kept.hotel.id == "far"
    assert [o.id for o in kept.recommended_options] == ["far"]
    assert [o.id for o in resp.options] == ["near", "far"]  # the stored response is left whole
    gone = drop_excluded_hotels(resp, [ExcludedArea("x", "Everywhere", LatLng(41.2, 2.0), 100.0)])
    assert not gone.has_hotels and gone.hotel is None


def _saved_stay(check_in: str, kind: str = "stop", hotel_ids=("a", "b")):
    from app.schemas.hotels import HotelLocation, HotelOption, HotelSearchResponse, StayHotels

    options = [HotelOption(id=i, name=i, price_per_night_usd=90, total_price_usd=90,
                           location=HotelLocation(latitude=36.0, longitude=-112.0)) for i in hotel_ids]
    return StayHotels(kind=kind, name="Williams", latitude=36.0, longitude=-112.0, check_in_date=check_in,
                      check_out_date="2026-11-05", nights=1, dates=[check_in],
                      hotels=HotelSearchResponse(has_hotels=True, hotel=options[0], options=options))


def test_a_pick_is_saved_for_its_stay_only():
    from app.services.hotels.stays import pick_hotel

    saved = [_saved_stay("2026-11-04"), _saved_stay("2026-11-03", kind="road")]
    updated = pick_hotel(saved, "2026-11-04", "stop", "b")
    assert [s.hotels.hotel.id for s in updated] == ["b", "a"]  # the other stay keeps its own
    assert saved[0].hotels.hotel.id == "a"  # the input isn't changed
    assert pick_hotel(saved, "2026-11-04", "stop", "nope") is None
    assert pick_hotel(saved, "2030-01-01", "stop", "a") is None


def test_a_regenerated_plan_that_sleeps_in_the_same_place_reuses_the_saved_hotels():
    from datetime import date

    from app.services.hotels.stays import Stay, key_of_saved, key_of_stay

    saved = _saved_stay("2026-11-04")
    same = Stay("stop", "Williams", 36.001, -112.001, date(2026, 11, 4), date(2026, 11, 5), stop_index=1)
    by_name = Stay("stop", "williams", None, None, date(2026, 11, 4), date(2026, 11, 5), stop_index=1)
    other_night = Stay("stop", "Williams", 36.0, -112.0, date(2026, 11, 5), date(2026, 11, 6), stop_index=1)
    other_town = Stay("stop", "Flagstaff", 36.0, -112.0, date(2026, 11, 4), date(2026, 11, 5), stop_index=1)
    assert key_of_stay(same) == key_of_stay(by_name) == key_of_saved(saved)  # same town, same nights
    assert key_of_stay(other_night) != key_of_saved(saved)  # new dates are searched again
    assert key_of_stay(other_town) != key_of_saved(saved)  # a different town too


def test_a_point_a_distance_along_a_route_is_found_scaled_to_the_roads_length():
    from app.services.hotels.stays import point_at_km

    line = [(30.0, -100.0), (30.0, -99.0), (30.0, -98.0)]  # ~192 km of line
    assert point_at_km(line, 0, 200) == (30.0, -100.0)
    assert point_at_km(line, 200, 200) == (30.0, -98.0)
    lat, lng = point_at_km(line, 100, 200)  # halfway along the road: halfway along the line
    assert lat == pytest.approx(30.0) and lng == pytest.approx(-99.0, abs=0.01)
    assert point_at_km(line, 50, 0) is None and point_at_km(line[:1], 50, 200) is None  # nothing to measure


def test_every_night_on_the_road_has_a_place_to_look_for_a_hotel_even_where_the_planner_found_no_town():
    import asyncio
    from datetime import datetime, timezone

    from app.services.hotels.stays import stays_from_plan
    from recommendation_system import engine
    from recommendation_system.config import get_recommender_config
    from recommendation_system.search.route_frame import RouteFrame
    from recommendation_system.tests.fakes.places import FakePlacesClient
    from recommendation_system.tests.helpers import road_trip_request, stop

    config = get_recommender_config()
    client = FakePlacesClient(config)
    request = road_trip_request(stops=[stop("Dallas"), stop("Durango")], roundTrip=True, endDate="2026-11-14")
    result = asyncio.run(engine.generate(request, client, config, now=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    route = asyncio.run(client.compute_route([result.pool.stops[i].location for i in result.pool.order]))
    points = [(p.lat, p.lng) for p in route.polyline]
    for day in result.days:  # a plan where the planner knew of no town, or its hotels, at any stop on the road
        day.overnight, day.overnight_location = None, None

    without_route = [s for s in stays_from_plan(result.days, result.stops) if s.kind == "road"]
    with_route = [s for s in stays_from_plan(result.days, result.stops, points) if s.kind == "road"]
    nights = [d for d in result.days if d.kind == "transit" and d.stop_index is None and d is not result.days[-1]]
    assert nights and without_route == []  # nowhere to look: no search, rather than a guess
    assert len(with_route) == len(nights)  # a hotel search for every night on the road
    assert all(s.lat is not None and s.lng is not None for s in with_route)
    total = max(d.route_to_km or 0 for d in result.days)
    for stay, day in zip(with_route, nights):  # and each is on the day it is slept
        assert stay.check_in == day.date and stay.name == "En route"
        assert 20 < stay.lat < 50 and -125 < stay.lng < -80 and total > 0


def _provider(by_radius, key="geoapify-key"):
    from app.services.hotels.fallback_provider import OsmHotelFallbackProvider

    provider = OsmHotelFallbackProvider(geoapify_key=key)
    asked = []

    async def fetch(center, radius_km=60.0, limit=20, accommodations=None, excluded_accommodations=None):
        asked.append(radius_km)
        return [{"id": f"osm_{i}", "name": f"Motel {i}", "lat": center.lat, "lng": center.lng, "address": None,
                 "types": ["accommodation.motel"], "primary_type": "motel"} for i in range(by_radius.get(radius_km, 0))]

    provider._fetch_osm_lodgings = fetch  # type: ignore[method-assign]
    return provider, asked


def test_a_town_with_few_hotels_is_searched_wider_before_settling():
    import asyncio

    provider, asked = _provider({60.0: 2, 120.0: 6})
    result = asyncio.run(provider.search_hotels("Tiny Town", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert asked == [60.0, 120.0] and len(result.options) == 6
    assert not any(o.id.startswith("osm_synth") for o in result.options)

    provider, asked = _provider({60.0: 8})
    asyncio.run(provider.search_hotels("Big Town", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert asked == [60.0]  # enough at once: no wider search


def test_real_results_are_never_padded_with_invented_hotels_when_a_lodging_source_is_configured():
    import asyncio

    provider, _ = _provider({60.0: 0, 120.0: 1})
    result = asyncio.run(provider.search_hotels("Tiny Town", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert [o.name for o in result.options] == ["Motel 0"]  # the one real motel, not "The Grand Tiny Town Hotel"
    nothing, _ = _provider({})
    empty = asyncio.run(nothing.search_hotels("Nowhere", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert empty.has_hotels is False and empty.options == []


def test_with_no_lodging_source_at_all_the_stand_in_options_still_keep_the_page_working():
    import asyncio

    provider, _ = _provider({}, key="")
    result = asyncio.run(provider.search_hotels("Paris", "2026-11-10", "2026-11-11", 1, 48.86, 2.35))
    assert result.has_hotels and any(o.id.startswith("osm_synth") for o in result.options)


class _FakeGeoapify:
    """Answers lodging searches by category, and remembers what was asked."""

    def __init__(self, by_category, center_lat=35.0, center_lng=-103.0):
        from types import SimpleNamespace
        self.by_category, self.asked, self._ns = by_category, [], SimpleNamespace
        self.lat, self.lng = center_lat, center_lng

    async def search(self, center, radius_km, categories, limit):
        self.asked.append(list(categories))
        found = []
        for category in categories:
            for i, (name, km_north) in enumerate(self.by_category.get(category, [])):
                found.append(self._ns(id=f"{category}:{i}", name=name, types=[category], primary_type=category,
                                      address=None, location=self._ns(lat=center.lat + km_north / 111.0, lng=center.lng)))
        return found


def _provider_with(by_category):
    from app.services.hotels.fallback_provider import OsmHotelFallbackProvider
    provider = OsmHotelFallbackProvider(geoapify_key="key")
    geo = _FakeGeoapify(by_category)
    provider._open_data = lambda: type("C", (), {"geoapify": geo})()  # type: ignore[method-assign]
    return provider, geo


def test_what_the_traveler_prefers_ranks_hotels_it_does_not_decide_whether_there_are_any():
    import asyncio

    # a town with two motels and no campsites, for a traveler who wants to camp
    provider, geo = _provider_with({"accommodation.motel": [("Sunset Motel", 1.0), ("Route 66 Motel", 2.0)],
                                    "accommodation.hotel": [("Plains Inn", 0.5)]})
    result = asyncio.run(provider.search_hotels("Tucumcari", "2026-11-10", "2026-11-11", 1, 35.0, -103.0,
                                                accommodations=["Camping"]))
    assert {o.name for o in result.options} == {"Sunset Motel", "Route 66 Motel", "Plains Inn"}  # not 0 options
    assert len(geo.asked) == 1  # what was preferred and the everyday kinds, in one request
    assert geo.asked[0][:2] == ["camping.camp_site", "camping.caravan_site"] and "accommodation.hotel" in geo.asked[0]


def test_preferred_places_are_ranked_first_when_there_are_some():
    import asyncio

    provider, geo = _provider_with({
        "camping.camp_site": [("Pine Campground", 3.0)] * 8,
        "accommodation.hotel": [("Grand", 0.1)]})
    result = asyncio.run(provider.search_hotels("Pinewood", "2026-11-10", "2026-11-11", 1, 35.0, -103.0,
                                                accommodations=["Camping"]))
    assert len(geo.asked) == 1 and result.options[0].property_type in ("camping", "glamping")


def test_only_categories_geoapify_has_are_ever_asked_for():
    from app.services.hotels.fallback_provider import ACCOMMODATION_TYPE_TO_CATEGORIES, DEFAULT_LODGING_CATEGORIES

    unsupported = {"accommodation.camping", "leisure.resort"}  # Geoapify answers 400 for these
    used = {c for cats in ACCOMMODATION_TYPE_TO_CATEGORIES.values() for c in cats} | set(DEFAULT_LODGING_CATEGORIES)
    assert not used & unsupported
    assert ACCOMMODATION_TYPE_TO_CATEGORIES["camping"][0] == "camping.camp_site"


def test_the_hotel_picked_for_a_night_is_the_nearest_good_one_and_each_says_how_far_it_is():
    import asyncio

    provider, _ = _provider_with({"accommodation.hotel": [("Far Hotel", 20.0), ("Near Hotel", 0.4), ("Mid Hotel", 6.0)]})
    result = asyncio.run(provider.search_hotels("Tucumcari", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert result.hotel is not None and result.hotel.name == "Near Hotel"
    distances = {o.name: o.location.distance_to_center_km for o in result.options}
    assert distances["Near Hotel"] < distances["Mid Hotel"] < distances["Far Hotel"]
    assert distances["Near Hotel"] == pytest.approx(0.4, abs=0.1)


def test_a_traveler_who_excludes_a_kind_never_gets_it_in_the_everyday_search_either():
    import asyncio

    provider, geo = _provider_with({"accommodation.motel": [("Sunset Motel", 1.0)], "accommodation.hotel": [("Plains Inn", 0.5)]})
    result = asyncio.run(provider.search_hotels("Tucumcari", "2026-11-10", "2026-11-11", 1, 35.0, -103.0,
                                                excluded_accommodations=["Motel"]))
    assert all("accommodation.motel" not in asked for asked in geo.asked)
    assert [o.name for o in result.options] == ["Plains Inn"]


def _destination_days(total=10, extra_days=2):
    """A destination trip's days: the hub (stop 0), a side trip to an extra (stop 1), back at the hub for the last day."""
    from datetime import date, timedelta
    from recommendation_system.schemas import Day

    hub_before = total - extra_days - 1
    seq = [0] * hub_before + [1] * extra_days + [0]
    return [Day(date=date(2026, 6, 1) + timedelta(days=i), day_index=i, kind="explore", stop_index=stop,
                stop_name="Paris" if stop == 0 else "Nice") for i, stop in enumerate(seq)]


def _stop_outs():
    from recommendation_system.schemas import LatLngOut, StopOut
    return [StopOut(index=0, query="Paris", name="Paris", place_id="p", location=LatLngOut(lat=48.85, lng=2.35),
                    radius_km=10),
            StopOut(index=1, query="Nice", name="Nice", place_id="n", location=LatLngOut(lat=43.7, lng=7.26),
                    radius_km=10)]


def test_a_destination_trip_sleeps_in_the_main_destination_then_the_extra_and_each_has_its_own_stay():
    from datetime import date
    from app.services.hotels.stays import stays_from_plan

    stays = stays_from_plan(_destination_days(), _stop_outs(), None, "destination")
    assert [(s.name, s.check_in, s.check_out) for s in stays] == [
        ("Paris", date(2026, 6, 1), date(2026, 6, 8)),   # seven nights before the side trip
        ("Nice", date(2026, 6, 8), date(2026, 6, 10)),   # two nights on the side trip
    ]
    assert [s.nights for s in stays] == [7, 2]
    assert all(s.kind == "stop" and s.lat is not None for s in stays)


def test_the_last_day_of_a_destination_trip_has_no_night_to_book_and_none_overlap():
    from app.services.hotels.stays import stays_from_plan

    stays = stays_from_plan(_destination_days(), _stop_outs(), None, "destination")
    nights = sorted(d for s in stays for d in s.dates)
    assert len(nights) == len(set(nights)) == 9  # ten days, nine nights: the flight home leaves on the last
    assert max(nights) < _destination_days()[-1].date


def test_the_main_destination_is_two_stays_when_a_longer_gap_splits_its_days():
    from datetime import date, timedelta
    from app.services.hotels.stays import stays_from_plan
    from recommendation_system.schemas import Day

    # hub 3 days, extra 2 days, hub 2 more days (the last day is a flight home day)
    seq = [0, 0, 0, 1, 1, 0, 0]
    days = [Day(date=date(2026, 6, 1) + timedelta(days=i), day_index=i, kind="explore", stop_index=s, stop_name=str(s))
            for i, s in enumerate(seq)]
    stays = stays_from_plan(days, _stop_outs(), None, "destination")
    assert [(s.name, s.nights) for s in stays] == [("Paris", 3), ("Nice", 2), ("Paris", 1)]  # Paris twice, one night after


def test_a_single_destination_is_one_stay_for_every_night():
    from datetime import date, timedelta
    from app.services.hotels.stays import stays_from_plan
    from recommendation_system.schemas import Day

    days = [Day(date=date(2026, 6, 1) + timedelta(days=i), day_index=i, kind="explore", stop_index=0, stop_name="Paris")
            for i in range(5)]
    stays = stays_from_plan(days, _stop_outs()[:1], None, "destination")
    assert [(s.name, s.nights) for s in stays] == [("Paris", 4)]


def test_road_trips_are_unchanged_by_the_destination_rule():
    from app.services.hotels.stays import stays_from_plan
    # the default trip type is a road trip: its start (stop 0) is never a stay
    assert all(s.stop_index != 0 for s in stays_from_plan(_destination_days(), _stop_outs()))


class _RefusingGeoapify(_FakeGeoapify):
    """Refuses the first `refusals` searches (as Geoapify does past its rate limit), then answers."""

    def __init__(self, by_category, refusals):
        super().__init__(by_category)
        self.refusals = refusals

    async def search(self, center, radius_km, categories, limit):
        from app.errors import PlacesUnavailable
        if self.refusals > 0:
            self.refusals -= 1
            self.asked.append(["refused"])
            raise PlacesUnavailable()
        return await super().search(center, radius_km, categories, limit)


def _refusing_provider(by_category, refusals, monkeypatch):
    from app.services.hotels import fallback_provider
    monkeypatch.setattr(fallback_provider, "LOOKUP_RETRY_DELAYS_S", (0.0, 0.0))
    provider = fallback_provider.OsmHotelFallbackProvider(geoapify_key="key")
    geo = _RefusingGeoapify(by_category, refusals)
    provider._open_data = lambda: type("C", (), {"geoapify": geo})()  # type: ignore[method-assign]
    return provider, geo


def test_a_refused_lodging_search_is_asked_again_rather_than_taken_as_no_hotels(monkeypatch):
    import asyncio
    motels = {"accommodation.motel": [(f"Motel {i}", i) for i in range(4)]}
    provider, geo = _refusing_provider(motels, refusals=1, monkeypatch=monkeypatch)
    result = asyncio.run(provider.search_hotels("En route", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert result.has_hotels and len(result.options) == 4
    assert geo.asked[0] == ["refused"]


def test_a_lodging_search_that_keeps_failing_says_so_and_is_not_widened(monkeypatch):
    import asyncio
    provider, geo = _refusing_provider({}, refusals=99, monkeypatch=monkeypatch)
    result = asyncio.run(provider.search_hotels("En route", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert result.has_hotels is False and "failed" in (result.fallback_reason or "")
    assert len(geo.asked) == 3  # the first try and its two retries, at the first radius only


def test_a_place_is_searched_once_for_every_stay_there_whatever_the_dates():
    import asyncio
    provider, geo = _provider_with({"accommodation.hotel": [(f"Hotel {i}", i) for i in range(10)]})

    async def two_stays_at_once():
        return await asyncio.gather(
            provider.search_hotels("Albuquerque", "2026-11-10", "2026-11-12", 1, 35.0, -103.0),
            provider.search_hotels("Albuquerque", "2026-11-15", "2026-11-16", 1, 35.0, -103.0),
        )

    first, second = asyncio.run(two_stays_at_once())
    later = asyncio.run(provider.search_hotels("Albuquerque", "2026-12-01", "2026-12-04", 1, 35.0, -103.0))
    assert len(geo.asked) == 1  # one search, shared by the stays asked for together and reused for the later one
    assert [o.name for o in first.options] == [o.name for o in second.options] == [o.name for o in later.options]
    assert first.options[0].total_price_usd != later.options[0].total_price_usd  # priced per stay: 2 nights vs 3


def test_one_search_keeps_a_towns_own_hotels_when_it_has_enough_and_reaches_further_when_it_does_not():
    import asyncio
    near_and_far = {"accommodation.hotel": [("Main St Hotel", 1.0), ("Depot Inn", 3.0), ("Lake Lodge", 10.0),
                                            ("Next Town Hotel", 45.0)]}
    provider, geo = _provider_with(near_and_far)
    result = asyncio.run(provider.search_hotels("Tucumcari", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert len(geo.asked) == 1
    assert {o.name for o in result.options} == {"Main St Hotel", "Depot Inn", "Lake Lodge"}  # not the next town's

    provider, geo = _provider_with({"accommodation.hotel": [("Main St Hotel", 1.0), ("Next Town Hotel", 45.0),
                                                            ("Far Motel", 55.0)]})
    result = asyncio.run(provider.search_hotels("Tiny Town", "2026-11-10", "2026-11-11", 1, 36.0, -104.0))
    assert len(geo.asked) == 1 and len(result.options) == 3  # one hotel in town: the nearby towns' too


def _found(name, km_north, lat=35.0, lng=-103.0):
    return {"id": name, "name": name, "lat": lat + km_north / 111.0, "lng": lng, "address": None,
            "types": ["lodging", "hotel"], "primary_type": "hotel"}


def test_lodging_the_plan_already_found_near_a_night_is_used_instead_of_searching():
    import asyncio
    from app.services.hotels.fallback_provider import remember_lodgings
    from recommendation_system.domain import LatLng

    provider, geo = _provider_with({"accommodation.hotel": [("Searched Hotel", 1.0)] * 5})
    route_hotels = [_found("Route Motel", 1.0), _found("Route Inn", 2.0), _found("Route Hotel", 4.0),
                    _found("Far Hotel", 80.0)]
    assert remember_lodgings(LatLng(35.0, -103.0), route_hotels)
    result = asyncio.run(provider.search_hotels("En route", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert geo.asked == []
    assert {o.name for o in result.options} == {"Route Motel", "Route Inn", "Route Hotel"}


def test_found_lodging_is_not_used_when_too_little_is_near_or_the_traveler_wants_something_it_did_not_look_for():
    from app.services.hotels.fallback_provider import remember_lodgings
    from recommendation_system.domain import LatLng

    at = LatLng(35.0, -103.0)
    assert not remember_lodgings(at, [_found("Route Motel", 1.0), _found("Far Hotel", 40.0)])
    plenty = [_found(f"Hotel {i}", i) for i in range(5)]
    assert not remember_lodgings(at, plenty, accommodations=["Camping"])
    assert remember_lodgings(at, plenty, accommodations=["Motel"])


def test_requests_for_a_trips_hotels_while_they_are_being_found_share_that_search(monkeypatch):
    import asyncio
    from app.schemas.hotels import TripStayHotels
    from app.services.hotels import stay_search

    calls = []

    async def find(db, trip, caller, places_client, places_service, refresh=False):
        calls.append(refresh)
        await asyncio.sleep(0.01)
        return TripStayHotels()

    async def no_pending_save(trip_id):
        return False

    monkeypatch.setattr(stay_search, "find_stay_hotels", find)
    monkeypatch.setattr(stay_search.recommender_service, "wait_for_pending_save", no_pending_save)
    trip = MagicMock(id="trip-1")

    async def three_requests():
        return await asyncio.gather(*(stay_search.stay_hotels(None, trip, None, None, None) for _ in range(2)),
                                    stay_search.stay_hotels(None, trip, None, None, None, refresh=True))

    asyncio.run(three_requests())
    assert calls == [False, True]  # the two reads share one search; a refresh searches anew


def test_a_road_trips_nights_reuse_the_hotels_its_plan_found_along_the_route():
    import asyncio
    from datetime import date
    from app.services.hotels import stay_search
    from app.services.hotels.stays import Stay

    trip = MagicMock()
    trip.preferences.accommodations, trip.preferences.excluded_accommodations = [], []
    stays = [Stay("road", "Tucumcari", 35.0, -103.0, date(2026, 11, 10), date(2026, 11, 11)),
             Stay("road", "Nowhere", 40.0, -110.0, date(2026, 11, 11), date(2026, 11, 12)),
             Stay("stop", "Santa Fe", 35.0, -103.0, date(2026, 11, 12), date(2026, 11, 14))]
    found = [_found("Route Motel", 1.0), _found("Route Inn", 2.0), _found("Route Hotel", 4.0)]
    assert stay_search._reuse_route_lodging(stays, found, trip) == 1  # the night with hotels near it; not the stop's

    provider, geo = _provider_with({"accommodation.hotel": [("Searched", 1.0)] * 5})
    asyncio.run(provider.search_hotels("Tucumcari", "2026-11-10", "2026-11-11", 1, 35.0, -103.0))
    assert geo.asked == []
