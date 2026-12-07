"""A city's airport code: from the built-in table, else looked up on Duffel (and stored), so a trip to a city the table
lacks still gets its flight searched. The providers are mocked (httpx.MockTransport); nothing leaves the machine."""

from __future__ import annotations

import asyncio
from typing import Any, Iterator

import httpx
import pytest

from app.services.duffel.client import DuffelClient
from app.services.flights import airports
from app.services.flights.ignav import IgnavClient
from app.services.flights.service import get_flight_route_2tier


class FakeDoc:
    def __init__(self, store: dict[str, Any], key: str) -> None:
        self.store, self.key = store, key

    def get(self) -> "FakeDoc":
        return self

    @property
    def exists(self) -> bool:
        return self.key in self.store

    def to_dict(self) -> dict[str, Any]:
        return self.store.get(self.key, {})

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        current = self.store.setdefault(self.key, {})
        for field, value in data.items():
            if merge and isinstance(value, dict) and isinstance(current.get(field), dict):
                current[field].update(value)
            else:
                current[field] = value


class FakeFirestore:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def collection(self, name: str) -> "FakeFirestore":
        self._collection = name
        return self

    def document(self, name: str) -> FakeDoc:
        return FakeDoc(self.docs, f"{self._collection}/{name}")


@pytest.fixture
def stored_codes(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeFirestore]:
    """Fresh airport-code caches over an empty fake system/airport_codes document."""
    db = FakeFirestore()
    airports.set_db_client(db)
    monkeypatch.setattr(airports, "_initialized", False)
    yield db
    airports.set_db_client(None)
    airports._initialized = False


def ushuaia_offer() -> dict[str, Any]:
    return {
        "data": {
            "offers": [{
                "id": "off_ush_1",
                "total_amount": "910.00",
                "total_currency": "USD",
                "owner": {"name": "Aerolineas Argentinas", "iata_code": "AR"},
                "slices": [{
                    "duration": "PT14H0M",
                    "segments": [{
                        "marketing_carrier": {"name": "Aerolineas Argentinas", "iata_code": "AR"},
                        "marketing_carrier_flight_number": "1880",
                        "operating_carrier": {"name": "Aerolineas Argentinas"},
                        "departing_at": "2027-02-10T08:00:00",
                        "arriving_at": "2027-02-10T22:00:00",
                        "duration": "PT14H0M",
                        "origin": {"iata_code": "ORD", "name": "O'Hare International Airport"},
                        "destination": {"iata_code": "USH", "name": "Malvinas Argentinas International Airport"},
                    }],
                }],
            }],
        },
    }


@pytest.mark.parametrize(("city", "code"), [
    ("Guatemala City, Guatemala Department, Guatemala", "GUA"),
    ("Guatemala", "GUA"),
    ("Antigua Guatemala", "GUA"),
    ("Cancún, Quintana Roo, Mexico", "CUN"),
    ("Tulum", "CUN"),
    ("Bogotá", "BOG"),
    ("São Paulo", "GRU"),
    ("Kyoto", "KIX"),
    ("Great Smoky Mountains National Park", "TYS"),
])
def test_demo_cities_have_a_code_without_asking_duffel(stored_codes: FakeFirestore, city: str, code: str) -> None:
    assert airports.get_stored_city_iata(city) == code


def test_a_city_is_matched_as_whole_words_not_as_part_of_another_name(stored_codes: FakeFirestore) -> None:
    # "lima" is inside "limassol", and "rome" inside "romeoville": neither is that city.
    assert airports.get_stored_city_iata("Limassol") is None
    assert airports.get_stored_city_iata("Romeoville") is None
    # A longer name that holds a known city as words still finds it.
    assert airports.get_stored_city_iata("New York City") in {"NYC", "JFK", "EWR", "LGA"}


@pytest.mark.anyio
async def test_a_city_the_table_lacks_is_looked_up_on_duffel_searched_and_stored(stored_codes: FakeFirestore) -> None:
    calls: list[str] = []

    async def duffel_handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/places/suggestions":
            assert request.url.params["query"] == "ushuaia"
            return httpx.Response(200, json={"data": [{
                "type": "city", "iata_code": "USH", "name": "Ushuaia", "latitude": -54.84, "longitude": -68.30,
            }]})
        if request.url.path == "/air/offer_requests":
            slices = __import__("json").loads(request.content)["data"]["slices"]
            assert (slices[0]["origin"], slices[0]["destination"]) == ("CHI", "USH")
            return httpx.Response(201, json=ushuaia_offer())
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(duffel_handler)) as http:
        duffel = DuffelClient(api_token="duffel_test_key", http_client=http)
        resp = await get_flight_route_2tier(
            departure_city="Chicago", destination_city="Ushuaia, Tierra del Fuego, Argentina",
            departure_date="2027-02-10", ignav_client=IgnavClient(api_key=""), duffel_client=duffel,
            geoapify_key="",
        )
        await asyncio.gather(*list(airports._pending_saves))

    assert resp.has_flight and resp.flight is not None
    assert resp.provider == "duffel"
    assert resp.flight.destination_airport.iata == "USH"
    assert calls.count("/places/suggestions") == 1
    # Stored for every later search (and every other backend instance).
    assert stored_codes.docs["system/airport_codes"]["cities"]["ushuaia"] == "USH"
    assert airports.get_stored_city_iata("Ushuaia") == "USH"


@pytest.mark.anyio
async def test_without_a_duffel_client_an_unknown_city_still_has_no_code(stored_codes: FakeFirestore) -> None:
    assert await airports.resolve_city_iata("Ushuaia") is None
