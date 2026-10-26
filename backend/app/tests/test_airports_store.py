from __future__ import annotations

import json
from pathlib import Path
import tempfile
import pytest

import httpx

from app.services.duffel.client import DuffelClient
from app.services.flights import airports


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


def test_save_new_city_and_persist(monkeypatch, tmp_path):
    test_file = tmp_path / "airport_codes_test.json"
    monkeypatch.setattr(airports, "AIRPORT_CODES_FILE", test_file)
    monkeypatch.setattr(airports, "DATA_DIR", tmp_path)
    monkeypatch.setattr(airports, "_initialized", False)

    # Initial save of a new city
    airports.save_city_iata("Reykjavik", "KEF", {
        "name": "Keflavík International Airport",
        "city": "Reykjavik",
        "lat": 63.9850,
        "lng": -22.6056,
    })

    assert airports.get_stored_city_iata("Reykjavik") == "KEF"
    assert test_file.exists()

    with open(test_file, "r", encoding="utf-8") as f:
        data = json.load(f)
        assert data["cities"]["reykjavik"] == "KEF"
        assert data["airports"]["KEF"]["city"] == "Reykjavik"

    # Reset cache and verify it reloads from disk
    monkeypatch.setattr(airports, "_initialized", False)
    assert airports.get_stored_city_iata("Reykjavik") == "KEF"


@pytest.mark.anyio
async def test_resolve_city_iata_with_duffel_fallback(monkeypatch, tmp_path):
    test_file = tmp_path / "airport_codes_places.json"
    monkeypatch.setattr(airports, "AIRPORT_CODES_FILE", test_file)
    monkeypatch.setattr(airports, "DATA_DIR", tmp_path)
    monkeypatch.setattr(airports, "_initialized", False)

    mock_places_res = {
        "data": [
            {
                "type": "city",
                "iata_code": "PRG",
                "name": "Prague",
                "latitude": 50.1008,
                "longitude": 14.2600,
            }
        ]
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/places/suggestions"
        assert "prague" in request.url.params.get("query", "").lower()
        return httpx.Response(200, json=mock_places_res)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        duffel = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        code = await airports.resolve_city_iata("Prague, Czech Republic", duffel_client=duffel)
        assert code == "PRG"

        # Verify it was saved to the persistent file
        assert test_file.exists()
        assert airports.get_stored_city_iata("Prague") == "PRG"

