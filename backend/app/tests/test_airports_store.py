from __future__ import annotations

from __future__ import annotations

from typing import Any
import pytest

import httpx

from app.services.duffel.client import DuffelClient
from app.services.flights import airports


class MockDocSnapshot:
    def __init__(self, data: dict[str, Any]):
        self._data = data
        self.exists = bool(data)

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)


class MockDocRef:
    def __init__(self, store: dict[str, Any], doc_id: str):
        self.store = store
        self.doc_id = doc_id

    def get(self) -> MockDocSnapshot:
        return MockDocSnapshot(self.store.get(self.doc_id, {}))

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self.doc_id in self.store:
            existing = self.store[self.doc_id]
            for k, v in data.items():
                if isinstance(v, dict) and isinstance(existing.get(k), dict):
                    existing[k].update(v)
                else:
                    existing[k] = v
        else:
            self.store[self.doc_id] = dict(data)


class MockCollection:
    def __init__(self, store: dict[str, Any]):
        self.store = store

    def document(self, doc_id: str) -> MockDocRef:
        return MockDocRef(self.store, doc_id)


class MockFirestore:
    def __init__(self) -> None:
        self.collections: dict[str, dict[str, Any]] = {}

    def collection(self, name: str) -> MockCollection:
        if name not in self.collections:
            self.collections[name] = {}
        return MockCollection(self.collections[name])


def test_stored_city_iata_lookup():
    # Metro and city lookups
    assert airports.get_stored_city_iata("Chicago") == "CHI"
    assert airports.get_stored_city_iata("Paris, France") == "PAR"
    assert airports.get_stored_city_iata("Tokyo") == "TYO"
    assert airports.get_stored_city_iata("London, UK") == "LON"

    # Direct 3-letter IATA code
    assert airports.get_stored_city_iata("SFO") == "SFO"
    assert airports.get_stored_city_iata(" jfk ") == "JFK"


def test_airport_location_retrieval():
    ord_loc = airports.get_airport_location("ORD")
    assert ord_loc.iata == "ORD"
    assert ord_loc.city_name == "Chicago"
    assert abs(ord_loc.latitude - 41.9742) < 0.01
    assert abs(ord_loc.longitude - -87.9073) < 0.01

    lhr_loc = airports.get_airport_location("LHR")
    assert lhr_loc.iata == "LHR"
    assert lhr_loc.city_name == "London"
    assert abs(lhr_loc.latitude - 51.4700) < 0.01


def test_save_new_city_and_persist(monkeypatch):
    mock_db = MockFirestore()
    airports.set_db_client(mock_db)
    monkeypatch.setattr(airports, "_initialized", False)

    # Initial save of a new city
    airports.save_city_iata("Reykjavik", "KEF", {
        "name": "Keflavík International Airport",
        "city": "Reykjavik",
        "lat": 63.9850,
        "lng": -22.6056,
    })

    # Available in memory cache
    assert airports.get_stored_city_iata("Reykjavik") == "KEF"

    # Persisted to Firebase Firestore
    saved_doc = mock_db.collections["system"]["airport_codes"]
    assert saved_doc["cities"]["reykjavik"] == "KEF"
    assert saved_doc["airports"]["KEF"]["city"] == "Reykjavik"

    # Reset in-memory cache and verify it reloads from Firebase Firestore
    monkeypatch.setattr(airports, "_initialized", False)
    assert airports.get_stored_city_iata("Reykjavik") == "KEF"


@pytest.mark.anyio
async def test_resolve_city_iata_with_duffel_fallback(monkeypatch):
    mock_db = MockFirestore()
    airports.set_db_client(mock_db)
    monkeypatch.setattr(airports, "_initialized", False)

    mock_places_res = {
        "data": [
            {
                "type": "city",
                "iata_code": "ZAG",
                "name": "Zagreb",
                "latitude": 45.8150,
                "longitude": 15.9819,
            }
        ]
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/places/suggestions"
        assert "zagreb" in request.url.params.get("query", "").lower()
        return httpx.Response(200, json=mock_places_res)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        duffel = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        code = await airports.resolve_city_iata("Zagreb, Croatia", duffel_client=duffel)
        assert code == "ZAG"

        # Allow background save task to complete
        import asyncio
        await asyncio.sleep(0.05)

        # Verify it was saved to Firebase Firestore
        saved_doc = mock_db.collections["system"]["airport_codes"]
        assert saved_doc["cities"]["zagreb"] == "ZAG"
        assert airports.get_stored_city_iata("Zagreb") == "ZAG"

