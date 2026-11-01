from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app.schemas.flights import AirportLocation, FlightRouteResponse, FlightRouteResult, FlightSegment
from app.services.flights.nearby_search import (
    compute_distance_km,
    find_nearby_airport_cities,
    get_city_coordinates,
    search_flight_with_nearby_expansion,
)
from app.services.flights.service import get_flight_route_2tier


def _mock_segment(orig: str, dest: str) -> FlightSegment:
    return FlightSegment(
        origin=AirportLocation(iata=orig, name=f"{orig} Airport", latitude=40.0, longitude=-74.0, city_name=orig),
        destination=AirportLocation(iata=dest, name=f"{dest} Airport", latitude=48.0, longitude=2.0, city_name=dest),
        airline="United Airlines",
        airline_code="UA",
        flight_number="UA 100",
        departing_at="2026-06-15T08:00:00",
        arriving_at="2026-06-15T16:00:00",
        duration="8h",
    )


def _mock_flight(orig: str, dest: str) -> FlightRouteResult:
    seg = _mock_segment(orig, dest)
    return FlightRouteResult(
        origin_airport=seg.origin,
        destination_airport=seg.destination,
        airline=seg.airline,
        flight_number=seg.flight_number,
        duration_text=seg.duration,
        stops=0,
        segments=[seg],
        price_usd=450.0,
        price_formatted="$450",
    )


def test_compute_distance_km():
    # Distance between Chicago O'Hare (41.9742, -87.9073) and Midway (41.7868, -87.7522)
    dist = compute_distance_km(41.9742, -87.9073, 41.7868, -87.7522)
    assert 20.0 < dist < 40.0

    # West Lafayette (40.4259, -86.9081) to Indianapolis (39.7173, -86.2944) ~95km
    d_ind = compute_distance_km(40.4259, -86.9081, 39.7173, -86.2944)
    assert 90.0 < d_ind < 105.0

    # West Lafayette to Chicago O'Hare (41.9742, -87.9073) ~191km (> 150km)
    d_ord = compute_distance_km(40.4259, -86.9081, 41.9742, -87.9073)
    assert d_ord > 150.0


@pytest.mark.anyio
async def test_get_city_coordinates():
    # Known cities
    coords = await get_city_coordinates("West Lafayette")
    assert coords is not None
    assert round(coords[0], 2) == 40.43

    # Airport IATA code lookup
    coords_jfk = await get_city_coordinates("JFK")
    assert coords_jfk is not None
    assert round(coords_jfk[0], 2) == 40.64


@pytest.mark.anyio
async def test_find_nearby_airport_cities_respects_150km_limit():
    # From West Lafayette, IND is ~95km (within 150km), ORD is ~191km (strictly excluded)
    candidates = await find_nearby_airport_cities("West Lafayette", max_radius_km=150.0)
    iatas = [c.iata for c in candidates]
    distances = [c.distance_km for c in candidates]

    assert "IND" in iatas
    assert "ORD" not in iatas
    assert "MDW" not in iatas
    assert all(d <= 150.0 for d in distances)


@pytest.mark.anyio
async def test_search_flight_direct_available():
    # When direct flight is available, return immediately without nearby expansion
    mock_runner = AsyncMock(return_value=FlightRouteResponse(
        has_flight=True,
        flight=_mock_flight("ORD", "CDG"),
        provider="ignav",
    ))

    res = await search_flight_with_nearby_expansion(
        departure_city="Chicago",
        destination_city="Paris",
        search_single_pair_fn=mock_runner,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert res.flight.origin_airport.iata == "ORD"
    # Called only once for the direct pair
    assert mock_runner.call_count == 1


@pytest.mark.anyio
async def test_search_flight_phase1_nearby_start():
    # Direct "West Lafayette" -> "Paris" has no direct flights,
    # but nearby city "Indianapolis" (IND, ~95km away, <= 150km) has a flight.
    async def mock_search(departure_city: str, destination_city: str, **kwargs):
        if departure_city.lower() in ("west lafayette", "lafayette"):
            return FlightRouteResponse(has_flight=False, fallback_reason="No flights from regional town")
        if "indianapolis" in departure_city.lower() or departure_city.upper() == "IND":
            return FlightRouteResponse(
                has_flight=True,
                flight=_mock_flight("IND", "CDG"),
                provider="ignav",
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No flights")

    res = await search_flight_with_nearby_expansion(
        departure_city="West Lafayette",
        destination_city="Paris",
        search_single_pair_fn=mock_search,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert res.flight.origin_airport.iata == "IND"
    assert res.nearby_origin_used is not None
    assert "Indianapolis" in res.nearby_origin_used
    assert "IND" in res.nearby_origin_used
    assert "away" in res.nearby_origin_used


@pytest.mark.anyio
async def test_search_flight_phase2_nearby_destination():
    # Direct "New York" -> "Girona" has no direct flights,
    # but destination Girona expands to nearby Barcelona (BCN, ~96km away, <= 150km).
    async def mock_search(departure_city: str, destination_city: str, **kwargs):
        if destination_city.lower() == "girona":
            return FlightRouteResponse(has_flight=False, fallback_reason="Girona has no direct transatlantic flights")
        if "barcelona" in destination_city.lower() or destination_city.upper() == "BCN":
            return FlightRouteResponse(
                has_flight=True,
                flight=_mock_flight("JFK", "BCN"),
                provider="duffel",
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No flights")

    res = await search_flight_with_nearby_expansion(
        departure_city="New York",
        destination_city="Girona",
        search_single_pair_fn=mock_search,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert res.flight.destination_airport.iata == "BCN"
    assert res.nearby_destination_used is not None
    assert "Barcelona" in res.nearby_destination_used or "BCN" in res.nearby_destination_used


@pytest.mark.anyio
async def test_search_flight_past_150km_returns_no_flight():
    # When no flights are available within 150km, returns has_flight=False
    async def always_empty_search(departure_city: str, destination_city: str, **kwargs):
        return FlightRouteResponse(has_flight=False, fallback_reason="Provider empty")

    res = await search_flight_with_nearby_expansion(
        departure_city="West Lafayette",
        destination_city="Paris",
        search_single_pair_fn=always_empty_search,
        max_radius_km=150.0,
    )

    assert res.has_flight is False
    assert "150km" in res.fallback_reason


@pytest.mark.anyio
async def test_search_flight_surrounding_destinations_sedona_to_phoenix():
    # Sedona, AZ has no commercial airport code.
    # It must expand to surrounding cities: Flagstaff (FLG, regional), Prescott (PRC), and Phoenix (PHX, hub).
    # If Flagstaff has no flights from Chicago, Phoenix (the larger hub) must be tested and returned!
    tested_dest_iatas: list[str] = []

    async def mock_search(departure_city: str, destination_city: str, dest_iata: str = None, **kwargs):
        tested_dest_iatas.append(dest_iata)
        if dest_iata == "FLG":
            return FlightRouteResponse(has_flight=False, fallback_reason="No flights to Flagstaff")
        if dest_iata == "PRC":
            return FlightRouteResponse(has_flight=False, fallback_reason="No flights to Prescott")
        if dest_iata == "PHX":
            return FlightRouteResponse(
                has_flight=True,
                flight=_mock_flight("ORD", "PHX"),
                provider="ignav",
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No flights")

    res = await search_flight_with_nearby_expansion(
        departure_city="Chicago",
        destination_city="Sedona, AZ",
        search_single_pair_fn=mock_search,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert res.flight.destination_airport.iata == "PHX"
    assert "PHX" in tested_dest_iatas
    assert res.nearby_destination_used is not None
    assert "Phoenix" in res.nearby_destination_used
    assert "PHX" in res.nearby_destination_used


@pytest.mark.anyio
async def test_search_flight_aggregates_multiple_surrounding_cities():
    # When multiple surrounding cities (e.g. Reno and Sacramento for Lake Tahoe) have flights,
    # options should be aggregated across the tested surrounding cities.
    async def mock_search(departure_city: str, destination_city: str, dest_iata: str = None, **kwargs):
        if dest_iata == "RNO":
            return FlightRouteResponse(
                has_flight=True,
                flight=_mock_flight("ORD", "RNO"),
                provider="ignav",
            )
        if dest_iata == "SMF":
            return FlightRouteResponse(
                has_flight=True,
                flight=_mock_flight("ORD", "SMF"),
                provider="duffel",
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No flights")

    res = await search_flight_with_nearby_expansion(
        departure_city="Chicago",
        destination_city="Lake Tahoe",
        search_single_pair_fn=mock_search,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert len(res.options) >= 2
    option_iatas = [o.destination_airport.iata for o in res.options]
    assert "RNO" in option_iatas
    assert "SMF" in option_iatas


@pytest.mark.anyio
async def test_search_flight_banff_expands_to_calgary():
    # Banff has no airport; must discover and test Calgary (YYC)
    tested_dests = []

    async def mock_search(departure_city: str, destination_city: str, dest_iata: str = None, **kwargs):
        tested_dests.append(dest_iata)
        if dest_iata == "YYC":
            return FlightRouteResponse(
                has_flight=True,
                flight=_mock_flight("ORD", "YYC"),
                provider="duffel",
            )
        return FlightRouteResponse(has_flight=False, fallback_reason="No flights")

    res = await search_flight_with_nearby_expansion(
        departure_city="Chicago",
        destination_city="Banff",
        search_single_pair_fn=mock_search,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert res.flight.destination_airport.iata == "YYC"
    assert "Calgary" in res.nearby_destination_used or "YYC" in res.nearby_destination_used


@pytest.mark.anyio
async def test_find_nearby_airport_cities_prioritizes_closer_then_larger():
    # From Sedona, AZ:
    # Closer cities: Flagstaff (FLG, ~31km), Prescott (PRC, ~66km)
    # Larger cities: Phoenix (PHX, ~160km, is_hub=True)
    candidates = await find_nearby_airport_cities("Sedona", max_radius_km=165.0)
    iatas = [c.iata for c in candidates]

    # FLG is closest (<75km) -> must come before PRC (<75km)
    assert "FLG" in iatas
    assert "PHX" in iatas
    assert iatas.index("FLG") < iatas.index("PRC")
    # PHX is within 165km
    phx_cand = next(c for c in candidates if c.iata == "PHX")
    assert phx_cand.is_hub is True
    assert phx_cand.distance_km <= 165.0


@pytest.mark.anyio
async def test_connecting_flights_accepted():
    # Verify connecting flights (with layovers / stops > 0) are accepted and returned
    seg1 = FlightSegment(
        origin=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.90, city_name="Chicago"),
        destination=AirportLocation(iata="DEN", name="Denver", latitude=39.85, longitude=-104.67, city_name="Denver"),
        airline="United Airlines",
        airline_code="UA",
        flight_number="UA 101",
        departing_at="2026-06-15T08:00:00",
        arriving_at="2026-06-15T09:30:00",
        duration="2h 30m",
    )
    seg2 = FlightSegment(
        origin=AirportLocation(iata="DEN", name="Denver", latitude=39.85, longitude=-104.67, city_name="Denver"),
        destination=AirportLocation(iata="FLG", name="Flagstaff", latitude=35.14, longitude=-111.67, city_name="Flagstaff"),
        airline="United Airlines",
        airline_code="UA",
        flight_number="UA 202",
        departing_at="2026-06-15T11:00:00",
        arriving_at="2026-06-15T12:45:00",
        duration="1h 45m",
    )
    connecting_flight = FlightRouteResult(
        origin_airport=seg1.origin,
        destination_airport=seg2.destination,
        airline="United Airlines",
        flight_number="UA 101 / UA 202",
        duration_text="4h 45m · 1 stop",
        stops=1,
        segments=[seg1, seg2],
        price_usd=320.0,
        price_formatted="$320",
    )

    async def mock_connecting_search(departure_city: str, destination_city: str, **kwargs):
        return FlightRouteResponse(
            has_flight=True,
            flight=connecting_flight,
            options=[connecting_flight],
            provider="ignav",
        )

    res = await search_flight_with_nearby_expansion(
        departure_city="Chicago",
        destination_city="Flagstaff",
        search_single_pair_fn=mock_connecting_search,
    )

    assert res.has_flight is True
    assert res.flight is not None
    assert res.flight.stops == 1
    assert len(res.flight.segments) == 2

